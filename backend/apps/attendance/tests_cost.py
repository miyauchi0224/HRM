"""
attendance/tests_cost.py
========================
プロジェクト原価管理（人件費の集計・権限・予算編集・CSV・時間単価マスタ）のテスト。
"""
import datetime

import factory
import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.attendance.cost import RateResolver
from apps.attendance.models import (
    AttendanceProjectRecord, EmployeeHourlyRate, ProjectManager,
)
from apps.salary.models import SalaryGrade
from conftest import (
    AttendanceRecordFactory, CustomerUserFactory, EmployeeFactory,
    ManagerEmployeeFactory, ProjectFactory, UserFactory,
)

COSTS = '/api/v1/attendance/project-costs/'
RATES = '/api/v1/attendance/hourly-rates/'


class AccountingUserFactory(UserFactory):
    """経理ロールのユーザー（共通の conftest に無いので、このテスト用に定義）"""
    role  = 'accounting'
    roles = ['accounting']


class AccountingEmployeeFactory(EmployeeFactory):
    user = factory.SubFactory(AccountingUserFactory)


def client_for(employee):
    client = APIClient()
    client.force_authenticate(user=employee.user)
    return client


def add_work(employee, project, day, minutes):
    """社員がその日にプロジェクトで minutes 分作業した記録を作る"""
    record = AttendanceRecordFactory(employee=employee, date=day)
    return AttendanceProjectRecord.objects.create(attendance=record, project=project, minutes=minutes)


def set_rate(employee, rate, valid_from=datetime.date(2020, 1, 1)):
    return EmployeeHourlyRate.objects.create(employee=employee, hourly_rate=rate, valid_from=valid_from)


def find(rows, project):
    return next(r for r in rows if r['project_id'] == str(project.id))


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 時間単価の決め方
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestRateResolver:
    def test_uses_rate_valid_on_the_date(self):
        emp = EmployeeFactory()
        set_rate(emp, 3000, datetime.date(2026, 1, 1))
        set_rate(emp, 4000, datetime.date(2026, 5, 1))   # 5 月から昇給
        resolver = RateResolver()
        assert resolver.rate_for(emp, datetime.date(2026, 4, 30)) == (3000, 'table')
        assert resolver.rate_for(emp, datetime.date(2026, 5, 1)) == (4000, 'table')

    def test_falls_back_to_grade_base_salary(self):
        emp = EmployeeFactory(grade=3)
        SalaryGrade.objects.create(grade=3, base_salary=320000, valid_from=datetime.date(2020, 4, 1))
        # 320,000 円 ÷ 160 時間 = 2,000 円/時
        assert RateResolver().rate_for(emp, datetime.date(2026, 4, 10)) == (2000, 'grade')

    def test_before_first_valid_from_falls_back(self):
        emp = EmployeeFactory(grade=3)
        set_rate(emp, 5000, datetime.date(2026, 6, 1))
        # 単価の適用開始前で、等級マスタも無い → 未設定
        assert RateResolver().rate_for(emp, datetime.date(2026, 4, 10)) == (0, 'none')

    def test_none_when_nothing_registered(self):
        assert RateResolver().rate_for(EmployeeFactory(), datetime.date(2026, 4, 10)) == (0, 'none')


# ─────────────────────────────────────────────────────────────────────────────
# ▌ サマリー・詳細
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestCostSummary:
    def _scenario(self):
        """PJ-A: 社員 a が 4 月に 10h（単価 3,000）、社員 b が 5 月に 5h（単価 4,000）"""
        project = ProjectFactory(code='PJ-A', budget_amount=40000, contract_amount=100000)
        a, b = EmployeeFactory(), EmployeeFactory()
        set_rate(a, 3000)
        set_rate(b, 4000)
        add_work(a, project, datetime.date(2026, 4, 10), 600)
        add_work(b, project, datetime.date(2026, 5, 11), 300)
        return project, a, b

    def test_manager_sees_amounts(self):
        project, _, _ = self._scenario()
        res = client_for(ManagerEmployeeFactory()).get(COSTS)
        assert res.status_code == status.HTTP_200_OK
        assert res.data['can_view_amount'] is True
        assert res.data['can_view_breakdown'] is False
        row = find(res.data['projects'], project)
        assert row['minutes'] == 900
        assert row['hours'] == 15.0
        assert row['labor_cost'] == 50000          # 30,000 + 20,000
        assert row['budget_amount'] == 40000
        assert row['consumption_rate'] == 125.0
        assert row['remaining'] == -10000
        assert row['over_budget'] is True
        assert row['gross_profit'] == 50000
        assert row['gross_margin'] == 50.0
        assert row['unpriced_minutes'] == 0
        assert res.data['totals']['labor_cost'] == 50000
        assert res.data['totals']['over_budget_count'] == 1

    def test_period_filter(self):
        project, _, _ = self._scenario()
        res = client_for(ManagerEmployeeFactory()).get(COSTS + '?from=2026-05&to=2026-05')
        row = find(res.data['projects'], project)
        assert row['minutes'] == 300
        assert row['labor_cost'] == 20000
        assert row['over_budget'] is False

    def test_invalid_period_returns_400(self):
        client = client_for(ManagerEmployeeFactory())
        assert client.get(COSTS + '?from=2026-05&to=2026-04').status_code == status.HTTP_400_BAD_REQUEST
        assert client.get(COSTS + '?from=abc').status_code == status.HTTP_400_BAD_REQUEST

    def test_project_without_budget(self):
        project = ProjectFactory()
        emp = EmployeeFactory()
        set_rate(emp, 3000)
        add_work(emp, project, datetime.date(2026, 4, 10), 60)
        row = find(client_for(ManagerEmployeeFactory()).get(COSTS).data['projects'], project)
        assert row['labor_cost'] == 3000
        assert row['budget_amount'] is None
        assert row['consumption_rate'] is None
        assert row['remaining'] is None
        assert row['over_budget'] is False
        assert row['gross_profit'] is None

    def test_unpriced_employee_counts_as_zero_cost_with_warning(self):
        project = ProjectFactory()
        add_work(EmployeeFactory(), project, datetime.date(2026, 4, 10), 120)
        row = find(client_for(ManagerEmployeeFactory()).get(COSTS).data['projects'], project)
        assert row['minutes'] == 120
        assert row['labor_cost'] == 0
        assert row['unpriced_minutes'] == 120

    def test_grade_fallback_is_flagged_as_estimate(self):
        project = ProjectFactory()
        emp = EmployeeFactory(grade=5)
        SalaryGrade.objects.create(grade=5, base_salary=320000, valid_from=datetime.date(2020, 4, 1))
        add_work(emp, project, datetime.date(2026, 4, 10), 90)
        row = find(client_for(ManagerEmployeeFactory()).get(COSTS).data['projects'], project)
        assert row['labor_cost'] == 3000            # 1.5h × 2,000 円
        assert row['estimated_minutes'] == 90
        assert row['unpriced_minutes'] == 0

    def test_soft_deleted_records_are_excluded(self):
        project = ProjectFactory()
        emp = EmployeeFactory()
        set_rate(emp, 3000)
        work = add_work(emp, project, datetime.date(2026, 4, 10), 60)
        add_work(emp, project, datetime.date(2026, 4, 13), 60).attendance.soft_delete()
        work.refresh_from_db()
        row = find(client_for(ManagerEmployeeFactory()).get(COSTS).data['projects'], project)
        assert row['minutes'] == 60

    def test_plain_employee_sees_nothing(self):
        self._scenario()
        res = client_for(EmployeeFactory()).get(COSTS)
        assert res.status_code == status.HTTP_200_OK
        assert res.data['can_view_amount'] is False
        assert res.data['projects'] == []

    def test_project_manager_sees_minutes_but_not_amounts(self):
        project, _, _ = self._scenario()
        other = ProjectFactory()
        pm = EmployeeFactory()
        ProjectManager.objects.create(project=project, employee=pm, role=ProjectManager.Role.PRIMARY)

        res = client_for(pm).get(COSTS)
        assert [r['project_id'] for r in res.data['projects']] == [str(project.id)]
        row = res.data['projects'][0]
        assert row['minutes'] == 900
        assert row['labor_cost'] is None
        assert row['budget_amount'] is None
        assert row['gross_profit'] is None
        assert 'labor_cost' not in res.data['totals']

        # 詳細: 自分のプロジェクトは作業時間だけ見える。他のプロジェクトは 403
        detail = client_for(pm).get(f'{COSTS}{project.id}/')
        assert detail.status_code == status.HTTP_200_OK
        assert detail.data['monthly'][0]['labor_cost'] is None
        assert detail.data['members'][0]['minutes'] == 600
        assert detail.data['members'][0]['labor_cost'] is None
        assert client_for(pm).get(f'{COSTS}{other.id}/').status_code == status.HTTP_403_FORBIDDEN

    def test_detail_for_manager_hides_member_cost(self):
        project, a, _ = self._scenario()
        res = client_for(ManagerEmployeeFactory()).get(f'{COSTS}{project.id}/')
        assert res.status_code == status.HTTP_200_OK
        assert [m['year_month'] for m in res.data['monthly']] == ['2026-04', '2026-05']
        assert [m['labor_cost'] for m in res.data['monthly']] == [30000, 20000]
        assert [m['cumulative_cost'] for m in res.data['monthly']] == [30000, 50000]
        assert res.data['summary']['labor_cost'] == 50000
        # 管理職は社員別の作業時間までは見えるが、金額は見えない
        top = res.data['members'][0]
        assert top['employee_id'] == str(a.id)
        assert top['minutes'] == 600
        assert top['labor_cost'] is None
        assert top['average_rate'] is None

    def test_detail_for_accounting_shows_member_cost(self):
        project, a, b = self._scenario()
        res = client_for(AccountingEmployeeFactory()).get(f'{COSTS}{project.id}/')
        assert res.data['can_view_breakdown'] is True
        members = {m['employee_id']: m for m in res.data['members']}
        assert members[str(a.id)]['labor_cost'] == 30000
        assert members[str(a.id)]['average_rate'] == 3000
        assert members[str(a.id)]['rate_source'] == 'table'
        assert members[str(b.id)]['labor_cost'] == 20000

    def test_detail_not_found(self):
        client = client_for(ManagerEmployeeFactory())
        assert client.get(f'{COSTS}not-a-uuid/').status_code == status.HTTP_404_NOT_FOUND
        assert client.get(f'{COSTS}00000000-0000-0000-0000-000000000000/').status_code == status.HTTP_404_NOT_FOUND

    def test_customer_forbidden(self):
        client = APIClient()
        client.force_authenticate(user=CustomerUserFactory())
        assert client.get(COSTS).status_code == status.HTTP_403_FORBIDDEN


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 予算編集・CSV
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestBudgetAndCsv:
    def test_manager_can_update_budget(self):
        project = ProjectFactory()
        res = client_for(ManagerEmployeeFactory()).patch(
            f'{COSTS}{project.id}/budget/', {'budget_amount': 5000000, 'contract_amount': 8000000},
            format='json')
        assert res.status_code == status.HTTP_200_OK
        project.refresh_from_db()
        assert project.budget_amount == 5000000
        assert project.contract_amount == 8000000

    def test_budget_can_be_cleared_with_null(self):
        project = ProjectFactory(budget_amount=100, contract_amount=200)
        res = client_for(ManagerEmployeeFactory()).patch(
            f'{COSTS}{project.id}/budget/', {'budget_amount': None}, format='json')
        assert res.status_code == status.HTTP_200_OK
        project.refresh_from_db()
        assert project.budget_amount is None
        assert project.contract_amount == 200     # 送っていない項目は変わらない

    def test_negative_budget_rejected(self):
        project = ProjectFactory()
        res = client_for(ManagerEmployeeFactory()).patch(
            f'{COSTS}{project.id}/budget/', {'budget_amount': -1}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_employee_cannot_update_budget(self):
        project = ProjectFactory()
        pm = EmployeeFactory()
        ProjectManager.objects.create(project=project, employee=pm, role=ProjectManager.Role.PRIMARY)
        res = client_for(pm).patch(f'{COSTS}{project.id}/budget/', {'budget_amount': 1}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_project_api_does_not_expose_budget(self):
        """通常のプロジェクト API（全社員が見られる）には予算・受注額を出さない"""
        project = ProjectFactory(budget_amount=123456)
        res = client_for(EmployeeFactory()).get(f'/api/v1/attendance/projects/{project.id}/')
        assert res.status_code == status.HTTP_200_OK
        assert 'budget_amount' not in res.data
        assert 'contract_amount' not in res.data

    def test_summary_csv(self):
        project = ProjectFactory(code='PJ-CSV', name='CSVテスト', budget_amount=10000)
        emp = EmployeeFactory()
        set_rate(emp, 3000)
        add_work(emp, project, datetime.date(2026, 4, 10), 300)
        res = client_for(ManagerEmployeeFactory()).get(COSTS + 'export-csv/?from=2026-04&to=2026-04')
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'].startswith('text/csv')
        lines = res.content.decode('utf-8-sig').splitlines()
        assert lines[0] == '期間,2026-04 〜 2026-04'
        # 5h × 3,000 = 15,000 円。予算 10,000 → 消化率 150%・残額 -5,000・超過
        assert 'PJ-CSV,CSVテスト,5.0,15000,10000,150.0,-5000,超過,,,,0.0' in lines

    def test_summary_csv_forbidden_for_employee(self):
        res = client_for(EmployeeFactory()).get(COSTS + 'export-csv/')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_members_csv_only_for_accounting(self):
        project = ProjectFactory(code='PJ-M')
        emp = EmployeeFactory()
        set_rate(emp, 3000)
        add_work(emp, project, datetime.date(2026, 4, 10), 120)

        res = client_for(ManagerEmployeeFactory()).get(COSTS + 'export-csv/?breakdown=members')
        assert res.status_code == status.HTTP_403_FORBIDDEN

        res = client_for(AccountingEmployeeFactory()).get(COSTS + 'export-csv/?breakdown=members')
        assert res.status_code == status.HTTP_200_OK
        text = res.content.decode('utf-8-sig')
        assert f'{emp.employee_number},' in text
        assert ',2.0,6000,3000,単価テーブル' in text


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 時間単価マスタ
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestHourlyRateAPI:
    def test_accounting_can_create_and_list(self):
        emp = EmployeeFactory()
        client = client_for(AccountingEmployeeFactory())
        res = client.post(RATES, {
            'employee': str(emp.id), 'hourly_rate': 3500, 'valid_from': '2026-04-01',
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['employee_name'] == emp.full_name

        res = client.get(f'{RATES}?employee_id={emp.id}')
        assert res.status_code == status.HTTP_200_OK
        assert [r['hourly_rate'] for r in res.data] == [3500]

    def test_manager_and_employee_forbidden(self):
        assert client_for(ManagerEmployeeFactory()).get(RATES).status_code == status.HTTP_403_FORBIDDEN
        assert client_for(EmployeeFactory()).get(RATES).status_code == status.HTTP_403_FORBIDDEN

    def test_duplicate_valid_from_rejected(self):
        emp = EmployeeFactory()
        set_rate(emp, 3000, datetime.date(2026, 4, 1))
        res = client_for(AccountingEmployeeFactory()).post(RATES, {
            'employee': str(emp.id), 'hourly_rate': 3500, 'valid_from': '2026-04-01',
        }, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_update_and_soft_delete_then_recreate(self):
        emp = EmployeeFactory()
        rate = set_rate(emp, 3000, datetime.date(2026, 4, 1))
        client = client_for(AccountingEmployeeFactory())

        res = client.patch(f'{RATES}{rate.id}/', {'hourly_rate': 3200}, format='json')
        assert res.status_code == status.HTTP_200_OK

        res = client.delete(f'{RATES}{rate.id}/')
        assert res.status_code == status.HTTP_204_NO_CONTENT
        assert EmployeeHourlyRate.objects.count() == 0
        assert EmployeeHourlyRate.all_objects.count() == 1    # 論理削除なので行は残る

        # 同じ適用開始日で登録し直す → 削除済みの行が復活して上書きされる（一意制約エラーにならない）
        res = client.post(RATES, {
            'employee': str(emp.id), 'hourly_rate': 4000, 'valid_from': '2026-04-01',
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert EmployeeHourlyRate.all_objects.count() == 1
        assert EmployeeHourlyRate.objects.get().hourly_rate == 4000

    def test_current_rates_lists_all_staff_with_source(self):
        with_rate = EmployeeFactory()
        set_rate(with_rate, 3000)
        from_grade = EmployeeFactory(grade=7)
        SalaryGrade.objects.create(grade=7, base_salary=400000, valid_from=datetime.date(2020, 4, 1))
        without = EmployeeFactory(grade=9)
        EmployeeFactory(user=CustomerUserFactory())    # 顧客は一覧に出ない

        accountant = AccountingEmployeeFactory(grade=9)
        res = client_for(accountant).get(RATES + 'current/')
        assert res.status_code == status.HTTP_200_OK
        rows = {r['employee_id']: r for r in res.data}
        assert len(rows) == 4
        assert (rows[str(with_rate.id)]['hourly_rate'], rows[str(with_rate.id)]['rate_source']) == (3000, 'table')
        assert (rows[str(from_grade.id)]['hourly_rate'], rows[str(from_grade.id)]['rate_source']) == (2500, 'grade')
        assert (rows[str(without.id)]['hourly_rate'], rows[str(without.id)]['rate_source']) == (0, 'none')
