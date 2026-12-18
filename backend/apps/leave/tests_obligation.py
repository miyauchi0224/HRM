"""
leave/tests_obligation.py
=========================
有給「年5日取得チェック」の判定ロジック・API・通知（管理コマンド）のテスト。
"""
import datetime
from decimal import Decimal

import pytest
from django.core.management import call_command
from rest_framework import status

from conftest import EmployeeFactory, ManagerEmployeeFactory, LeaveBalanceFactory
from apps.leave import obligation as svc
from apps.leave.models import LeaveObligationNotice
from apps.notifications.models import Notification

BASE = '/api/v1/leave/obligation/'


def this_fy() -> int:
    """テスト実行日の年度"""
    return svc.fiscal_year_of(datetime.date.today())


class TestJudgeLogic:
    """DB を使わない純粋な判定ロジックのテスト"""

    def test_fiscal_year_of(self):
        assert svc.fiscal_year_of(datetime.date(2026, 4, 1)) == 2026
        assert svc.fiscal_year_of(datetime.date(2027, 3, 31)) == 2026

    def test_obligation_period(self):
        base, deadline = svc.obligation_period(2026)
        assert base == datetime.date(2026, 4, 1)
        assert deadline == datetime.date(2027, 3, 31)

    @pytest.mark.parametrize('shortage, days_left, expected', [
        (0,   10,  'achieved'),   # 不足なし
        (1,   30,  'danger'),     # 残り30日以内
        (1,   -5,  'danger'),     # 期限超過
        (3,   90,  'danger'),     # 残り90日以内で不足3日以上
        (2,   90,  'warning'),    # 残り90日以内
        (5,   180, 'warning'),    # 残り180日以内で不足3日以上
        (2,   180, 'on_track'),
        (5,   300, 'on_track'),
    ])
    def test_judge_status(self, shortage, days_left, expected):
        assert svc.judge_status(Decimal(shortage), days_left) == expected


@pytest.mark.django_db
class TestBuildRow:
    def test_shortage_and_half_day(self):
        """半休（0.5日）も取得日数に数える"""
        balance = LeaveBalanceFactory(fiscal_year=2026, granted_days=20, used_days=Decimal('2.5'))
        row = svc.build_row(balance, today=datetime.date(2026, 6, 1))
        assert row['taken_days'] == 2.5
        assert row['shortage_days'] == 2.5
        assert row['deadline'] == '2027-03-31'
        assert row['status'] == 'on_track'

    def test_overdue(self):
        balance = LeaveBalanceFactory(fiscal_year=2025, granted_days=10, used_days=4)
        row = svc.build_row(balance, today=datetime.date(2026, 4, 10))
        assert row['is_overdue'] is True
        assert row['status'] == 'danger'

    def test_target_excludes_under_10_days_and_retired(self):
        LeaveBalanceFactory(fiscal_year=2026, granted_days=9)                # 付与10日未満
        retired = EmployeeFactory(retire_date=datetime.date(2026, 5, 31))    # 退職済み
        LeaveBalanceFactory(employee=retired, fiscal_year=2026, granted_days=20)
        target = LeaveBalanceFactory(fiscal_year=2026, granted_days=10)
        ids = list(svc.target_balances(2026, today=datetime.date(2026, 6, 1)).values_list('id', flat=True))
        assert ids == [target.id]


@pytest.mark.django_db
class TestObligationAPI:
    def test_me_applicable(self, auth_client, employee_user):
        LeaveBalanceFactory(employee=employee_user, fiscal_year=this_fy(), granted_days=20, used_days=2)
        res = auth_client.get(f'{BASE}me/')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['applicable'] is True
        assert res.data['shortage_days'] == 3.0

    def test_me_not_applicable(self, auth_client, employee_user):
        """付与10日未満・残高未登録は対象外"""
        res = auth_client.get(f'{BASE}me/')
        assert res.data['applicable'] is False
        LeaveBalanceFactory(employee=employee_user, fiscal_year=this_fy(), granted_days=5)
        res = auth_client.get(f'{BASE}me/')
        assert res.data['applicable'] is False

    def test_list_forbidden_for_employee(self, auth_client):
        assert auth_client.get(BASE).status_code == status.HTTP_403_FORBIDDEN
        assert auth_client.get(f'{BASE}export/').status_code == status.HTTP_403_FORBIDDEN

    def test_unauthenticated(self, api_client):
        assert api_client.get(BASE).status_code == status.HTTP_401_UNAUTHORIZED

    def test_hr_sees_all(self, hr_client):
        LeaveBalanceFactory(fiscal_year=this_fy(), granted_days=20, used_days=5)
        LeaveBalanceFactory(fiscal_year=this_fy(), granted_days=20, used_days=0)
        LeaveBalanceFactory(fiscal_year=this_fy(), granted_days=5)   # 対象外
        res = hr_client.get(BASE)
        assert res.status_code == status.HTTP_200_OK
        assert res.data['summary']['total'] == 2
        assert res.data['summary']['achieved'] == 1
        assert len(res.data['results']) == 2

    def test_manager_sees_only_subordinates(self, manager_client, manager_user):
        sub = EmployeeFactory()
        sub.managers.add(manager_user)
        other = EmployeeFactory()
        LeaveBalanceFactory(employee=sub, fiscal_year=this_fy())
        LeaveBalanceFactory(employee=other, fiscal_year=this_fy())
        res = manager_client.get(BASE)
        assert [r['employee_id'] for r in res.data['results']] == [str(sub.id)]

    def test_filters(self, hr_client):
        LeaveBalanceFactory(fiscal_year=this_fy(), used_days=5,
                            employee=EmployeeFactory(department='設計部'))
        LeaveBalanceFactory(fiscal_year=this_fy(), used_days=0,
                            employee=EmployeeFactory(department='調査部'))
        res = hr_client.get(f'{BASE}?status=achieved')
        assert [r['status'] for r in res.data['results']] == ['achieved']
        assert res.data['summary']['total'] == 2          # 集計は絞り込み前の全体
        res = hr_client.get(f'{BASE}?shortage_only=true')
        assert all(r['shortage_days'] > 0 for r in res.data['results'])
        res = hr_client.get(f'{BASE}?department=調査')
        assert [r['department'] for r in res.data['results']] == ['調査部']

    def test_fiscal_year_param(self, hr_client):
        LeaveBalanceFactory(fiscal_year=2020)
        res = hr_client.get(f'{BASE}?fiscal_year=2020')
        assert res.data['fiscal_year'] == 2020
        assert len(res.data['results']) == 1
        assert res.data['results'][0]['is_overdue'] is True

    def test_export_csv_with_bom(self, hr_client):
        LeaveBalanceFactory(fiscal_year=this_fy(), employee=EmployeeFactory(last_name='宮内'))
        res = hr_client.get(f'{BASE}export/')
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'].startswith('text/csv')
        assert res.content.startswith(b'\xef\xbb\xbf')     # BOM（Excel の文字化け防止）
        text = res.content.decode('utf-8-sig')
        assert '社員番号' in text and '宮内' in text

    def test_notify_requires_hr(self, manager_client):
        res = manager_client.post(f'{BASE}notify/', {}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_notify_dry_run(self, hr_client):
        LeaveBalanceFactory(fiscal_year=2020, used_days=0)
        res = hr_client.post(f'{BASE}notify/', {'fiscal_year': 2020, 'dry_run': True}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['notified_count'] == 1
        assert Notification.objects.count() == 0
        assert LeaveObligationNotice.objects.count() == 0

    def test_notify_sends(self, hr_client):
        LeaveBalanceFactory(fiscal_year=2020, used_days=0)
        res = hr_client.post(f'{BASE}notify/', {'fiscal_year': 2020}, format='json')
        assert res.data['notified_count'] == 1
        assert Notification.objects.filter(type='leave_alert').count() == 1


@pytest.mark.django_db
class TestObligationNotification:
    def _setup(self):
        manager = ManagerEmployeeFactory()
        emp = EmployeeFactory()
        emp.managers.add(manager)
        LeaveBalanceFactory(employee=emp, fiscal_year=2026, granted_days=20, used_days=1)
        return manager, emp

    def test_no_notification_when_far_from_deadline(self):
        self._setup()
        result = svc.send_obligation_notifications(2026, today=datetime.date(2026, 6, 1))
        assert result['notified_count'] == 0
        assert Notification.objects.count() == 0

    def test_notifies_employee_and_manager_once_per_stage(self):
        manager, emp = self._setup()
        day = datetime.date(2027, 1, 15)     # 期限まで75日 → 90日前の段階
        result = svc.send_obligation_notifications(2026, today=day)
        assert result['notified_count'] == 1 and result['manager_count'] == 1
        assert Notification.objects.filter(user=emp.user, type='leave_alert').count() == 1
        assert Notification.objects.filter(user=manager.user, type='leave_alert').count() == 1

        # 翌日にもう一度実行しても、同じ段階なので重複して送らない
        svc.send_obligation_notifications(2026, today=day + datetime.timedelta(days=1))
        assert Notification.objects.count() == 2

        # 30日前の段階に入ると、もう一度送る
        svc.send_obligation_notifications(2026, today=datetime.date(2027, 3, 5))
        assert Notification.objects.filter(user=emp.user).count() == 2
        assert set(LeaveObligationNotice.objects.values_list('stage', flat=True)) == {'d90', 'd30'}

    def test_achieved_employee_not_notified(self):
        LeaveBalanceFactory(fiscal_year=2026, granted_days=20, used_days=5)
        result = svc.send_obligation_notifications(2026, today=datetime.date(2027, 3, 20))
        assert result['notified_count'] == 0

    def test_management_command(self, capsys):
        _manager, emp = self._setup()
        # 2020年度は期限超過なので、いつ実行しても通知対象になる
        LeaveBalanceFactory(employee=emp, fiscal_year=2020, granted_days=20, used_days=0)
        call_command('notify_leave_obligation', '--fiscal-year', '2020', '--dry-run')
        assert Notification.objects.count() == 0
        call_command('notify_leave_obligation', '--fiscal-year', '2020')
        assert Notification.objects.filter(user=emp.user).count() == 1
        assert LeaveObligationNotice.objects.filter(stage='overdue').count() == 1
        call_command('notify_leave_obligation', '--fiscal-year', '2020')   # 2回目は重複なし
        assert Notification.objects.filter(user=emp.user).count() == 1
