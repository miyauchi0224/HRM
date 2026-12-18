"""
attendance/views_cost.py
========================
プロジェクト原価管理 API。

    GET   /api/v1/attendance/project-costs/?from=2026-04&to=2026-09   プロジェクト別サマリー
    GET   /api/v1/attendance/project-costs/{project_id}/?from=&to=    詳細（月別推移・社員別内訳）
    GET   /api/v1/attendance/project-costs/export-csv/?from=&to=      サマリー CSV
          （&breakdown=members を付けると社員別内訳の CSV。経理以上）
    PATCH /api/v1/attendance/project-costs/{project_id}/budget/       予算額・受注額の更新

    /api/v1/attendance/hourly-rates/           社員の時間単価の一覧・登録・更新・削除（経理以上）
    GET /api/v1/attendance/hourly-rates/current/   全社員の「今日時点の単価」一覧

誰が何を見られるか:
    - 管理職以上（is_manager）       … 全プロジェクトの作業時間と金額（人件費・予算・粗利）
    - 経理以上（is_accounting）      … 上に加えて、社員別の人件費内訳と単価
    - プロジェクトの主・従管理者     … 自分が管理するプロジェクトの作業時間だけ（金額は見えない）
    人件費は給与の情報に近いので、見られる範囲を絞っている。
"""
import csv
import io
from datetime import date

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.permissions import IsAccounting, IsNotCustomer
from apps.common.mixins import SoftDeleteViewSetMixin
from apps.employees.models import Employee
from .cost import (
    RATE_SOURCE_GRADE, RATE_SOURCE_NONE, RATE_SOURCE_TABLE,
    RateResolver, aggregate_costs, parse_period, project_summary_row, to_yen,
)
from .models import EmployeeHourlyRate, Project, ProjectManager
from .serializers import EmployeeHourlyRateSerializer, ProjectBudgetSerializer


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({'error': message}, status=code)


def _get_project(pk):
    """ID からプロジェクトを探す。ID の形式が不正（UUID でない）な場合も None を返す。"""
    try:
        return Project.objects.filter(pk=pk).first()
    except (DjangoValidationError, ValueError):
        return None


def _csv_response(rows, filename):
    """
    行のリストを CSV ファイルの応答にする。
    charset=utf-8-sig を指定すると、Django が先頭に BOM（Excel での文字化けを防ぐ目印）を付けてくれる。
    """
    output = io.StringIO()
    csv.writer(output).writerows(rows)
    response = HttpResponse(output.getvalue(), content_type='text/csv; charset=utf-8-sig')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def _source_of(bucket):
    """集計結果 1 件が、どの単価で計算されたかをまとめる（画面の注意書き用）"""
    if bucket['unpriced_minutes'] == bucket['minutes']:
        return RATE_SOURCE_NONE
    if bucket['unpriced_minutes'] or bucket['grade_minutes']:
        # 一部でも概算・未設定が混ざっていれば、弱いほうを表示する
        return RATE_SOURCE_NONE if bucket['unpriced_minutes'] else RATE_SOURCE_GRADE
    return RATE_SOURCE_TABLE


class ProjectCostViewSet(viewsets.ViewSet):
    """
    プロジェクト原価の集計。

    ViewSet（Model が付かない素の ViewSet）= DB の 1 テーブルをそのまま出すのではなく、
    集計結果のような「計算して作るデータ」を返すときに使う。
    """
    permission_classes = [IsNotCustomer]

    # ── 権限まわり ──

    def _scope(self, request):
        """
        ログインユーザーが見られる範囲を返す。
        戻り値: (金額を見られるか, 社員別の金額を見られるか, 見られるプロジェクトID の集合 or None=全部)
        """
        user = request.user
        if user.is_manager:
            return True, user.is_accounting, None
        employee = getattr(user, 'employee', None)
        managed = set()
        if employee:
            managed = set(ProjectManager.objects.filter(employee=employee).values_list('project_id', flat=True))
        return False, False, managed

    def _period(self, request):
        """クエリパラメータ from / to（YYYY-MM）を日付の範囲に変換する"""
        return parse_period(request.query_params.get('from'), request.query_params.get('to'))

    def _summary(self, request):
        """サマリーの本体（一覧 API と CSV 出力の両方から使う）"""
        can_amount, can_breakdown, visible_ids = self._scope(request)
        date_from, date_to = self._period(request)

        projects = Project.objects.all()
        if visible_ids is not None:
            projects = projects.filter(id__in=visible_ids)
        agg = aggregate_costs(date_from, date_to, project_ids=visible_ids)

        rows = []
        for project in projects.order_by('code'):
            bucket = agg['by_project'].get(project.id)
            # 終了済み（is_active=False）で、期間内に作業も無いプロジェクトは一覧に出さない
            if not project.is_active and not bucket:
                continue
            rows.append(project_summary_row(project, bucket, can_amount))

        totals = {'minutes': sum(r['minutes'] for r in rows)}
        totals['hours'] = round(totals['minutes'] / 60, 2)
        if can_amount:
            totals['labor_cost']       = sum(r['labor_cost'] for r in rows)
            totals['budget_amount']    = sum(r['budget_amount'] or 0 for r in rows)
            totals['contract_amount']  = sum(r['contract_amount'] or 0 for r in rows)
            totals['unpriced_minutes'] = sum(r['unpriced_minutes'] for r in rows)
            totals['over_budget_count'] = sum(1 for r in rows if r['over_budget'])
        return {
            'from': request.query_params.get('from') or None,
            'to':   request.query_params.get('to') or None,
            'can_view_amount':    can_amount,
            'can_view_breakdown': can_breakdown,
            'can_edit_budget':    can_amount,
            'projects': rows,
            'totals':   totals,
        }

    # ── API ──

    def list(self, request):
        """プロジェクト別サマリー（作業時間・人件費・予算・消化率・残額・粗利）"""
        try:
            return Response(self._summary(request))
        except ValueError as e:
            return _error(str(e))

    def retrieve(self, request, pk=None):
        """プロジェクト 1 件の詳細（月別推移と社員別内訳）"""
        can_amount, can_breakdown, visible_ids = self._scope(request)
        project = _get_project(pk)
        if not project:
            return _error('プロジェクトが見つかりません', status.HTTP_404_NOT_FOUND)
        if visible_ids is not None and project.id not in visible_ids:
            return _error('このプロジェクトの原価を見る権限がありません', status.HTTP_403_FORBIDDEN)
        try:
            date_from, date_to = self._period(request)
        except ValueError as e:
            return _error(str(e))

        agg = aggregate_costs(date_from, date_to, project_ids=[project.id])

        # 月別推移（古い月 → 新しい月）。累計は「その月までに使った人件費」。
        monthly, cumulative = [], 0
        for (_, ym), bucket in sorted(agg['by_month'].items(), key=lambda kv: kv[0][1]):
            cost = to_yen(bucket['yen_minutes'])
            cumulative += cost
            monthly.append({
                'year_month':      ym,
                'minutes':         bucket['minutes'],
                'hours':           round(bucket['minutes'] / 60, 2),
                'labor_cost':      cost if can_amount else None,
                'cumulative_cost': cumulative if can_amount else None,
            })

        # 社員別内訳（作業時間の多い順）。金額と単価は経理以上にだけ返す。
        members = []
        for (_, emp_id), bucket in agg['by_employee'].items():
            emp  = agg['employees'][emp_id]
            cost = to_yen(bucket['yen_minutes'])
            hours = bucket['minutes'] / 60
            members.append({
                'employee_id':     str(emp.id),
                'employee_number': emp.employee_number,
                'full_name':       emp.full_name,
                'department':      emp.department,
                'minutes':         bucket['minutes'],
                'hours':           round(hours, 2),
                'labor_cost':      cost if can_breakdown else None,
                # 平均単価 = 人件費 ÷ 時間（期間中に単価が変わった場合のならした値）
                'average_rate':    (round(cost / hours) if hours else 0) if can_breakdown else None,
                'rate_source':     _source_of(bucket) if can_breakdown else None,
            })
        members.sort(key=lambda m: m['minutes'], reverse=True)

        return Response({
            'can_view_amount':    can_amount,
            'can_view_breakdown': can_breakdown,
            'summary': project_summary_row(project, agg['by_project'].get(project.id), can_amount),
            'monthly': monthly,
            'members': members,
        })

    @action(detail=False, methods=['get'], url_path='export-csv')
    def export_csv(self, request):
        """原価サマリー（または社員別内訳）を CSV でダウンロード"""
        if not request.user.is_manager:
            return _error('原価の CSV 出力は管理職以上のみ行えます。', status.HTTP_403_FORBIDDEN)
        try:
            if request.query_params.get('breakdown') == 'members':
                return self._export_members(request)
            summary = self._summary(request)
        except ValueError as e:
            return _error(str(e))

        blank = lambda v: '' if v is None else v   # None は空欄で出す
        rows = [
            ['期間', f'{summary["from"] or "最初"} 〜 {summary["to"] or "最新"}'],
            [],
            ['件番', 'プロジェクト名', '作業時間(h)', '人件費(円)', '予算額(円)', '消化率(%)',
             '残額(円)', '予算超過', '受注額(円)', '粗利(円)', '粗利率(%)', '単価未設定の時間(h)'],
        ]
        for r in summary['projects']:
            rows.append([
                r['code'], r['name'], r['hours'], r['labor_cost'],
                blank(r['budget_amount']), blank(r['consumption_rate']), blank(r['remaining']),
                '超過' if r['over_budget'] else '',
                blank(r['contract_amount']), blank(r['gross_profit']), blank(r['gross_margin']),
                round(r['unpriced_minutes'] / 60, 2),
            ])
        t = summary['totals']
        rows.append(['合計', '', t['hours'], t['labor_cost'], t['budget_amount'], '', '', '',
                     t['contract_amount'], '', '', round(t['unpriced_minutes'] / 60, 2)])
        return _csv_response(rows, f'project_costs_{date.today():%Y%m%d}.csv')

    def _export_members(self, request):
        """社員別の人件費内訳 CSV（経理以上）"""
        if not request.user.is_accounting:
            return _error('社員別内訳の CSV 出力は経理以上のみ行えます。', status.HTTP_403_FORBIDDEN)
        date_from, date_to = self._period(request)
        agg = aggregate_costs(date_from, date_to)
        projects = {p.id: p for p in Project.objects.all()}
        source_label = {RATE_SOURCE_TABLE: '単価テーブル', RATE_SOURCE_GRADE: '等級から概算',
                        RATE_SOURCE_NONE: '単価未設定あり'}

        rows = [['件番', 'プロジェクト名', '社員番号', '氏名', '部署',
                 '作業時間(h)', '人件費(円)', '平均単価(円/h)', '単価の種類']]
        items = sorted(
            agg['by_employee'].items(),
            key=lambda kv: (projects[kv[0][0]].code, agg['employees'][kv[0][1]].employee_number),
        )
        for (project_id, emp_id), bucket in items:
            project, emp = projects[project_id], agg['employees'][emp_id]
            cost  = to_yen(bucket['yen_minutes'])
            hours = bucket['minutes'] / 60
            rows.append([
                project.code, project.name, emp.employee_number, emp.full_name, emp.department,
                round(hours, 2), cost, round(cost / hours) if hours else 0,
                source_label[_source_of(bucket)],
            ])
        return _csv_response(rows, f'project_costs_members_{date.today():%Y%m%d}.csv')

    @action(detail=True, methods=['patch'], url_path='budget')
    def budget(self, request, pk=None):
        """予算額・受注額の更新（管理職以上）。null を送ると未設定に戻る。"""
        if not request.user.is_manager:
            return _error('予算・受注額の編集は管理職以上のみ行えます。', status.HTTP_403_FORBIDDEN)
        project = _get_project(pk)
        if not project:
            return _error('プロジェクトが見つかりません', status.HTTP_404_NOT_FOUND)
        # partial=True … 送られてきた項目だけ更新する（PATCH の動き）
        serializer = ProjectBudgetSerializer(project, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class EmployeeHourlyRateViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    """社員の時間単価マスタ（経理・人事・管理者のみ。給与に近い情報のため）"""
    serializer_class   = EmployeeHourlyRateSerializer
    permission_classes = [IsAccounting]
    pagination_class   = None   # 件数が少ないマスタなのでページ分割しない

    def get_queryset(self):
        qs = EmployeeHourlyRate.objects.select_related('employee')
        emp_id = self.request.query_params.get('employee_id')
        if emp_id:
            qs = qs.filter(employee_id=emp_id)
        return qs

    @action(detail=False, methods=['get'], url_path='current')
    def current(self, request):
        """
        全社員の「今日時点で有効な単価」一覧。
        単価テーブルに無い社員は、等級からの概算（grade）か未設定（none）として返す。
        """
        resolver = RateResolver()
        today = date.today()
        result = []
        for emp in Employee.objects.select_related('user').order_by('employee_number'):
            if emp.user.is_customer:
                continue  # 顧客は原価計算の対象外
            rate, source = resolver.rate_for(emp, today)
            result.append({
                'employee_id':     str(emp.id),
                'employee_number': emp.employee_number,
                'full_name':       emp.full_name,
                'department':      emp.department,
                'grade':           emp.grade,
                'hourly_rate':     rate,
                'rate_source':     source,
            })
        return Response(result)
