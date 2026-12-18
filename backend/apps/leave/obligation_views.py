"""
leave/obligation_views.py
=========================
有給休暇「年5日取得義務」の状況を返す API。
（休暇申請の views.py とは別ファイルに分けている）
"""
import csv
import datetime
import io

from django.http import HttpResponse
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.permissions import IsNotCustomer, IsSupervisor, IsHR
from . import obligation as svc
from .models import LeaveBalance


class LeaveObligationViewSet(viewsets.ViewSet):
    """
    年5日取得チェック。ViewSet（URL と処理をまとめるクラス）で 4 つの API を提供する。

    - GET  /api/v1/leave/obligation/          一覧（人事＝全社員、上司＝部下のみ）
    - GET  /api/v1/leave/obligation/export/   一覧の CSV ダウンロード
    - GET  /api/v1/leave/obligation/me/       自分の状況
    - POST /api/v1/leave/obligation/notify/   不足者への通知を手動実行（人事のみ）
    """

    def get_permissions(self):
        # アクション（処理の種類）ごとに必要な権限を切り替える
        if self.action == 'notify':
            return [IsHR()]
        if self.action in ('list', 'export'):
            return [IsSupervisor()]
        return [IsNotCustomer()]

    # ----- 共通処理 -----
    def _fiscal_year(self, request) -> int:
        """クエリ ?fiscal_year= を読む。未指定・不正なら今年度"""
        try:
            return int(request.query_params.get('fiscal_year'))
        except (TypeError, ValueError):
            return svc.fiscal_year_of(datetime.date.today())

    def _rows(self, request) -> tuple[int, list[dict], list[dict]]:
        """権限と絞り込み条件を反映した一覧を作る。戻り値: (年度, 絞り込み前, 絞り込み後)"""
        user        = request.user
        fiscal_year = self._fiscal_year(request)
        balances    = svc.target_balances(fiscal_year)

        # 人事以外（上司）は、自分が上司として登録されている部下の分だけ
        if not user.is_hr:
            me = getattr(user, 'employee', None)
            balances = balances.filter(employee__managers=me) if me else balances.none()

        department = request.query_params.get('department')
        if department:
            balances = balances.filter(employee__department__icontains=department)

        all_rows = svc.build_rows(balances)
        rows = all_rows
        # 状態での絞り込み（?status=danger,warning のようにカンマ区切りで複数指定可）
        status_param = request.query_params.get('status')
        if status_param:
            wanted = {s.strip() for s in status_param.split(',') if s.strip()}
            rows = [r for r in rows if r['status'] in wanted]
        # 不足している人だけ（?shortage_only=true）
        if request.query_params.get('shortage_only') in ('true', '1'):
            rows = [r for r in rows if r['shortage_days'] > 0]
        return fiscal_year, all_rows, rows

    # ----- API -----
    def list(self, request):
        """一覧。summary（状態ごとの人数）は絞り込み前の全体で数える"""
        fiscal_year, all_rows, rows = self._rows(request)
        base, deadline = svc.obligation_period(fiscal_year)
        return Response({
            'fiscal_year': fiscal_year,
            'base_date':   base.isoformat(),
            'deadline':    deadline.isoformat(),
            'summary':     svc.summarize(all_rows),
            'results':     rows,
        })

    @action(detail=False, methods=['get'], url_path='export')
    def export(self, request):
        """一覧を CSV でダウンロード（画面と同じ絞り込み条件が使える）"""
        fiscal_year, _all, rows = self._rows(request)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['社員番号', '氏名', '部署', '年度', '付与日数', '取得済み日数',
                         '不足日数', '基準日', '取得期限', '期限までの残り日数', '状態'])
        for r in rows:
            writer.writerow([
                r['employee_number'], r['employee_name'], r['department'], r['fiscal_year'],
                r['granted_days'], r['taken_days'], r['shortage_days'],
                r['base_date'], r['deadline'], r['days_left'],
                r['status_label'] + ('（期限超過）' if r['is_overdue'] else ''),
            ])
        # 先頭に BOM（\ufeff）を付ける: Excel で開いたときの文字化け防止
        response = HttpResponse('\ufeff' + output.getvalue(), content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="leave_obligation_{fiscal_year}.csv"'
        return response

    @action(detail=False, methods=['get'], url_path='me')
    def me(self, request):
        """
        自分の年5日取得の状況。
        applicable=False は「対象外」（付与が10日未満、または有給残高が未登録）。
        """
        fiscal_year = self._fiscal_year(request)
        employee = getattr(request.user, 'employee', None)
        balance = (
            LeaveBalance.objects.select_related('employee')
            .filter(employee=employee, fiscal_year=fiscal_year).first()
            if employee else None
        )
        if balance is None or balance.granted_days < svc.OBLIGATION_MIN_GRANTED:
            return Response({'fiscal_year': fiscal_year, 'applicable': False})
        return Response({'applicable': True, **svc.build_row(balance)})

    @action(detail=False, methods=['post'], url_path='notify')
    def notify(self, request):
        """
        不足している本人と上司への通知を手動実行する（管理コマンドと同じ処理）。
        body: {"fiscal_year": 2026, "dry_run": true}（どちらも省略可）
        """
        fiscal_year = request.data.get('fiscal_year')
        try:
            fiscal_year = int(fiscal_year) if fiscal_year not in (None, '') else None
        except (TypeError, ValueError):
            return Response({'error': 'fiscal_year は数値で指定してください'},
                            status=status.HTTP_400_BAD_REQUEST)
        dry_run = request.data.get('dry_run') in (True, 'true', '1', 1)
        return Response(svc.send_obligation_notifications(fiscal_year=fiscal_year, dry_run=dry_run))
