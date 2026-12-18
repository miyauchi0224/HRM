"""
attendance/views_closing.py
===========================
勤怠の月締め API。

流れ:
    本人が「締め申請」 → 上司が「承認」または「差戻し」 → 承認済になると給与計算ができる

    GET  /api/v1/attendance/closings/my/?year_month=2026-04   自分のその月の締め状態
    POST /api/v1/attendance/closings/submit/                  締め申請        Body: {year_month}
    POST /api/v1/attendance/closings/withdraw/                申請の取り下げ  Body: {year_month}
    GET  /api/v1/attendance/closings/pending/                 自分が承認できる申請中の一覧
    GET  /api/v1/attendance/closings/overview/?year_month=    全対象社員の締め状況（管理職以上）
    POST /api/v1/attendance/closings/{id}/approve/            承認            Body: {comment（任意）}
    POST /api/v1/attendance/closings/{id}/reject/             差戻し          Body: {comment（必須）}
    POST /api/v1/attendance/closings/{id}/reopen/             承認取消（人事）Body: {comment（任意）}
"""
from datetime import date

from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.permissions import IsNotCustomer
from apps.approval.delegation import acting_approver_ids
from apps.notifications.models import Notification
from .closing import (
    approver_users, can_decide, closing_overview, get_closing, parse_year_month,
)
from .models import AttendanceModRequest, AttendanceRecord, MonthlyClosing
from .serializers import MonthlyClosingSerializer

# 締めの通知は「勤怠に関する申請」として既存の通知種別を使う（通知種別を増やさない）
NOTIFY_TYPE = Notification.NotificationType.ATTENDANCE_MOD


def _error(message, code=status.HTTP_400_BAD_REQUEST, **extra):
    """エラー応答を作る小さなヘルパー（{'error': メッセージ} の形に統一）"""
    return Response({'error': message, **extra}, status=code)


class MonthlyClosingViewSet(viewsets.GenericViewSet):
    """
    月締めの申請・承認。

    GenericViewSet = 一覧・作成などの標準機能を持たない「土台だけ」の ViewSet。
    締めは「申請する」「承認する」といった操作単位の API なので、@action で 1 つずつ定義する。
    """
    serializer_class   = MonthlyClosingSerializer
    permission_classes = [IsNotCustomer]
    queryset           = MonthlyClosing.objects.select_related('employee__user', 'approver')

    # ── 共通処理 ──

    def _employee_and_month(self, request, raw_year_month):
        """
        ログイン中の社員と対象年月を取り出す。
        問題があれば (None, None, None, エラー応答) を返す。
        """
        employee = getattr(request.user, 'employee', None)
        if not employee:
            return None, None, None, _error('社員情報が登録されていません。管理者にお問い合わせください。',
                                            status.HTTP_404_NOT_FOUND)
        try:
            year, month = parse_year_month(raw_year_month)
        except ValueError as e:
            return None, None, None, _error(str(e))
        return employee, year, month, None

    def _state(self, employee, year, month):
        """締め状態を画面用の辞書にする（レコードが無い月は「未提出」として返す）"""
        closing = get_closing(employee, year, month)
        if closing:
            return MonthlyClosingSerializer(closing).data
        return {
            'id': None, 'year': year, 'month': month, 'year_month': f'{year}-{month:02d}',
            'status': MonthlyClosing.Status.DRAFT,
            'status_label': MonthlyClosing.Status.DRAFT.label,
            'is_locked': False,
            'employee_id': str(employee.id),
            'employee_number': employee.employee_number,
            'employee_name': employee.full_name,
            'department': employee.department,
            'submitted_at': None, 'approver_name': None, 'approved_at': None, 'comment': '',
        }

    # ── 本人の操作 ──

    @action(detail=False, methods=['get'], url_path='my')
    def my(self, request):
        """自分のその月の締め状態"""
        employee, year, month, err = self._employee_and_month(
            request, request.query_params.get('year_month'))
        if err:
            return err
        return Response(self._state(employee, year, month))

    @action(detail=False, methods=['post'], url_path='submit')
    def submit(self, request):
        """締め申請。申請するとその月の勤怠は編集できなくなる。"""
        employee, year, month, err = self._employee_and_month(request, request.data.get('year_month'))
        if err:
            return err

        today = date.today()
        if (year, month) > (today.year, today.month):
            return _error('まだ始まっていない月は締め申請できません。')

        closing = get_closing(employee, year, month)
        if closing and closing.status == MonthlyClosing.Status.SUBMITTED:
            return _error('この月はすでに締め申請中です。')
        if closing and closing.status == MonthlyClosing.Status.APPROVED:
            return _error('この月はすでに承認済です。')

        # 入力もれの確認: 出勤だけあって退勤が無い日が残っていないか
        incomplete = AttendanceRecord.objects.filter(
            employee=employee, date__year=year, date__month=month,
            clock_in__isnull=False, clock_out__isnull=True,
        ).order_by('date').values_list('date', flat=True)
        if incomplete:
            days = '、'.join(f'{d.month}/{d.day}' for d in incomplete)
            return _error(f'退勤時刻が未入力の日があります（{days}）。入力してから申請してください。')

        # 承認待ちの打刻修正申請が残っていると、締めたあとに勤怠が変わってしまう
        if AttendanceModRequest.objects.filter(
            applicant=employee, status=AttendanceModRequest.Status.PENDING,
            attendance__date__year=year, attendance__date__month=month,
        ).exists():
            return _error('この月に承認待ちの打刻修正申請があります。承認または却下されてから申請してください。')

        # 論理削除済みの行が残っていても一意制約に引っかからないよう all_objects で探す
        closing, _ = MonthlyClosing.all_objects.update_or_create(
            employee=employee, year=year, month=month,
            defaults={
                'status': MonthlyClosing.Status.SUBMITTED,
                'submitted_at': timezone.now(),
                'approver': None, 'approved_at': None, 'comment': '',
                'is_deleted': False, 'deleted_at': None, 'deleted_by': None,
            },
        )

        for user in approver_users(employee):
            Notification.send(
                user=user, type_=NOTIFY_TYPE,
                title='勤怠の締め申請',
                message=f'{employee.full_name}さんから{year}年{month}月の勤怠の締め申請が届きました。',
                related_url='/attendance',
            )
        return Response(MonthlyClosingSerializer(closing).data)

    @action(detail=False, methods=['post'], url_path='withdraw')
    def withdraw(self, request):
        """申請の取り下げ（承認される前だけ可能）。取り下げると再び編集できる。"""
        employee, year, month, err = self._employee_and_month(request, request.data.get('year_month'))
        if err:
            return err
        closing = get_closing(employee, year, month)
        if not closing or closing.status != MonthlyClosing.Status.SUBMITTED:
            return _error('取り下げできるのは申請中の月だけです。')
        closing.status = MonthlyClosing.Status.DRAFT
        closing.submitted_at = None
        closing.save()
        return Response(MonthlyClosingSerializer(closing).data)

    # ── 承認者の操作 ──

    @action(detail=False, methods=['get'], url_path='pending')
    def pending(self, request):
        """自分が承認できる「申請中」の一覧（上司なら部下の分、管理職ロールなら全員分）"""
        qs = self.get_queryset().filter(status=MonthlyClosing.Status.SUBMITTED)
        own = getattr(request.user, 'employee', None)
        if own:
            qs = qs.exclude(employee=own)          # 自分の申請は自分では承認できない
        if not request.user.is_manager:
            if not own:
                return Response([])
            # 直属の部下の申請 + 代理している上司の部下の申請（代理承認）
            # distinct() = 上司が複数いる社員が二重に出ないよう重複行をまとめる
            qs = qs.filter(employee__managers__in=acting_approver_ids(request.user)).distinct()
        qs = qs.order_by('year', 'month', 'employee__employee_number')
        return Response(MonthlyClosingSerializer(qs, many=True).data)

    @action(detail=False, methods=['get'], url_path='overview')
    def overview(self, request):
        """対象社員全員の締め状況（給与計算の前に「誰が未承認か」を確認する）"""
        if not request.user.is_manager:
            return _error('権限がありません', status.HTTP_403_FORBIDDEN)
        try:
            year, month = parse_year_month(request.query_params.get('year_month'))
        except ValueError as e:
            return _error(str(e))

        rows = closing_overview(year, month)
        counts = {s.value: 0 for s in MonthlyClosing.Status}
        employees = []
        for row in rows:
            counts[row['status']] += 1
            emp, closing = row['employee'], row['closing']
            employees.append({
                'closing_id':      str(closing.id) if closing else None,
                'employee_id':     str(emp.id),
                'employee_number': emp.employee_number,
                'full_name':       emp.full_name,
                'department':      emp.department,
                'status':          row['status'],
                'status_label':    row['status_label'],
                'submitted_at':    closing.submitted_at if closing else None,
                'approved_at':     closing.approved_at if closing else None,
            })
        approved = counts[MonthlyClosing.Status.APPROVED]
        return Response({
            'year_month':       f'{year}-{month:02d}',
            'total':            len(rows),
            'approved_count':   approved,
            'unapproved_count': len(rows) - approved,
            'counts':           counts,
            'employees':        employees,
        })

    def _decide(self, request, new_status, title, message_tmpl, require_comment=False):
        """承認・差戻しの共通処理"""
        closing = self.get_object()
        if not can_decide(request.user, closing):
            return _error('この申請を承認・差戻しする権限がありません。', status.HTTP_403_FORBIDDEN)
        if closing.status != MonthlyClosing.Status.SUBMITTED:
            return _error('申請中のものだけ承認・差戻しできます。')
        comment = str(request.data.get('comment', '') or '').strip()
        if require_comment and not comment:
            return _error('差戻しの理由（コメント）を入力してください。')

        closing.status      = new_status
        closing.approver    = getattr(request.user, 'employee', None)
        closing.approved_at = timezone.now()
        closing.comment     = comment
        closing.save()

        message = message_tmpl.format(year=closing.year, month=closing.month)
        if comment:
            message += f'\nコメント: {comment}'
        Notification.send(
            user=closing.employee.user, type_=NOTIFY_TYPE,
            title=title, message=message, related_url='/attendance',
        )
        return Response(MonthlyClosingSerializer(closing).data)

    @action(detail=True, methods=['post'], url_path='approve')
    def approve(self, request, pk=None):
        """承認。承認済になると、その月の給与計算ができるようになる。"""
        return self._decide(
            request, MonthlyClosing.Status.APPROVED,
            title='勤怠の締めが承認されました',
            message_tmpl='{year}年{month}月の勤怠の締め申請が承認されました。',
        )

    @action(detail=True, methods=['post'], url_path='reject')
    def reject(self, request, pk=None):
        """差戻し（コメント必須）。本人が勤怠を直して再申請できる。"""
        return self._decide(
            request, MonthlyClosing.Status.REJECTED,
            title='勤怠の締めが差戻されました',
            message_tmpl='{year}年{month}月の勤怠の締め申請が差戻されました。内容を確認して再申請してください。',
            require_comment=True,
        )

    @action(detail=True, methods=['post'], url_path='reopen')
    def reopen(self, request, pk=None):
        """
        承認取消（人事以上のみ）。承認済 → 差戻し に戻し、本人が修正・再申請できるようにする。
        すでに計算済みの給与明細は自動では変わらないので、再承認後に給与計算をやり直す。
        """
        if not request.user.is_hr:
            return _error('承認取消は人事担当以上のみ行えます。', status.HTTP_403_FORBIDDEN)
        closing = self.get_object()
        if closing.status != MonthlyClosing.Status.APPROVED:
            return _error('承認済のものだけ承認取消できます。')

        comment = str(request.data.get('comment', '') or '').strip() or '人事により承認が取り消されました。'
        closing.status      = MonthlyClosing.Status.REJECTED
        closing.approver    = getattr(request.user, 'employee', None)
        closing.approved_at = timezone.now()
        closing.comment     = comment
        closing.save()

        Notification.send(
            user=closing.employee.user, type_=NOTIFY_TYPE,
            title='勤怠の締め承認が取り消されました',
            message=(f'{closing.year}年{closing.month}月の勤怠の承認が取り消されました。'
                     f'内容を確認して再申請してください。\nコメント: {comment}'),
            related_url='/attendance',
        )
        return Response(MonthlyClosingSerializer(closing).data)
