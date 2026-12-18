"""
attendance/tests_closing.py
===========================
勤怠の月締め（申請 → 承認 / 差戻し）と、ロック・給与計算との連携のテスト。

テストの対象月は過去の月（2026-04）に固定している。
「今月」を使うと実行した日によって結果が変わってしまうため。
"""
import datetime

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.attendance.models import AttendanceModRequest, AttendanceRecord, MonthlyClosing
from apps.notifications.models import Notification
from conftest import (
    AttendanceRecordFactory, CustomerUserFactory, EmployeeFactory,
    HREmployeeFactory, ManagerEmployeeFactory,
)

BASE    = '/api/v1/attendance/'
CLOSING = BASE + 'closings/'
YM      = '2026-04'
DAY     = datetime.date(2026, 4, 10)


def client_for(employee):
    """指定した社員としてログイン済みの API クライアントを作る"""
    client = APIClient()
    client.force_authenticate(user=employee.user)
    return client


def make_closing(employee, status_=MonthlyClosing.Status.SUBMITTED, year=2026, month=4):
    return MonthlyClosing.objects.create(employee=employee, year=year, month=month, status=status_)


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 本人の操作（状態の確認・申請・取り下げ）
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestClosingSubmit:
    def test_default_status_is_draft(self):
        emp = EmployeeFactory()
        res = client_for(emp).get(CLOSING + f'my/?year_month={YM}')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'draft'
        assert res.data['is_locked'] is False

    def test_invalid_year_month_returns_400(self):
        emp = EmployeeFactory()
        res = client_for(emp).get(CLOSING + 'my/?year_month=2026-13')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_submit_locks_month_and_notifies_manager(self):
        boss = EmployeeFactory()
        emp = EmployeeFactory()
        emp.managers.add(boss)
        AttendanceRecordFactory(employee=emp, date=DAY)

        res = client_for(emp).post(CLOSING + 'submit/', {'year_month': YM}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'submitted'
        assert res.data['is_locked'] is True
        assert res.data['submitted_at'] is not None
        # 上司に通知が届く
        assert Notification.objects.filter(user=boss.user, title='勤怠の締め申請').count() == 1

    def test_submit_without_manager_notifies_manager_role_users(self):
        manager = ManagerEmployeeFactory()
        emp = EmployeeFactory()
        client_for(emp).post(CLOSING + 'submit/', {'year_month': YM}, format='json')
        assert Notification.objects.filter(user=manager.user, title='勤怠の締め申請').exists()

    def test_submit_future_month_rejected(self):
        emp = EmployeeFactory()
        res = client_for(emp).post(CLOSING + 'submit/', {'year_month': '2099-01'}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_submit_with_missing_clock_out_rejected(self):
        emp = EmployeeFactory()
        AttendanceRecordFactory(employee=emp, date=DAY, clock_out=None)
        res = client_for(emp).post(CLOSING + 'submit/', {'year_month': YM}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert '4/10' in res.data['error']

    def test_submit_with_pending_mod_request_rejected(self):
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=DAY)
        AttendanceModRequest.objects.create(
            attendance=record, applicant=emp,
            requested_clock_in='09:00', requested_clock_out='19:00', reason='修正',
        )
        res = client_for(emp).post(CLOSING + 'submit/', {'year_month': YM}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_submit_twice_rejected(self):
        emp = EmployeeFactory()
        client = client_for(emp)
        client.post(CLOSING + 'submit/', {'year_month': YM}, format='json')
        res = client.post(CLOSING + 'submit/', {'year_month': YM}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_resubmit_after_reject_clears_comment(self):
        emp = EmployeeFactory()
        closing = make_closing(emp, MonthlyClosing.Status.REJECTED)
        closing.comment = '4/10 の退勤が違います'
        closing.save()
        res = client_for(emp).post(CLOSING + 'submit/', {'year_month': YM}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'submitted'
        assert res.data['comment'] == ''
        assert MonthlyClosing.objects.filter(employee=emp).count() == 1

    def test_withdraw_unlocks(self):
        emp = EmployeeFactory()
        make_closing(emp)
        res = client_for(emp).post(CLOSING + 'withdraw/', {'year_month': YM}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'draft'

    def test_withdraw_approved_rejected(self):
        emp = EmployeeFactory()
        make_closing(emp, MonthlyClosing.Status.APPROVED)
        res = client_for(emp).post(CLOSING + 'withdraw/', {'year_month': YM}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_customer_cannot_access(self):
        client = APIClient()
        client.force_authenticate(user=CustomerUserFactory())
        res = client.get(CLOSING + f'my/?year_month={YM}')
        assert res.status_code == status.HTTP_403_FORBIDDEN


# ─────────────────────────────────────────────────────────────────────────────
# ▌ ロック（申請中・承認済の月は勤怠を変更できない）
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestClosingLock:
    @pytest.mark.parametrize('locked_status', ['submitted', 'approved'])
    def test_patch_record_blocked(self, locked_status):
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=DAY)
        make_closing(emp, locked_status)
        res = client_for(emp).patch(f'{BASE}{record.id}/', {'clock_out': '20:00:00'}, format='json')
        assert res.status_code == status.HTTP_409_CONFLICT
        assert '2026年4月' in res.data['detail']
        record.refresh_from_db()
        assert record.clock_out == datetime.time(18, 0)

    def test_manager_also_blocked(self):
        """上司であっても、ロック中の月は直接編集できない（差戻し・承認取消が必要）"""
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=DAY)
        make_closing(emp, MonthlyClosing.Status.APPROVED)
        manager = ManagerEmployeeFactory()
        res = client_for(manager).patch(
            f'{BASE}{record.id}/?employee_id={emp.id}', {'clock_out': '20:00:00'}, format='json')
        assert res.status_code == status.HTTP_409_CONFLICT

    @pytest.mark.parametrize('open_status', ['draft', 'rejected'])
    def test_patch_record_allowed_when_not_locked(self, open_status):
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=DAY)
        make_closing(emp, open_status)
        res = client_for(emp).patch(f'{BASE}{record.id}/', {'clock_out': '20:00:00'}, format='json')
        assert res.status_code == status.HTTP_200_OK

    def test_other_month_not_affected(self):
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=datetime.date(2026, 5, 11))
        make_closing(emp)  # 4 月だけロック
        res = client_for(emp).patch(f'{BASE}{record.id}/', {'clock_out': '20:00:00'}, format='json')
        assert res.status_code == status.HTTP_200_OK

    def test_moving_record_into_locked_month_blocked(self):
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=datetime.date(2026, 5, 11))
        make_closing(emp)
        res = client_for(emp).patch(f'{BASE}{record.id}/', {'date': '2026-04-20'}, format='json')
        assert res.status_code == status.HTTP_409_CONFLICT

    def test_mod_request_blocked(self):
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=DAY)
        make_closing(emp)
        res = client_for(emp).post(BASE + 'modification-requests/', {
            'attendance': str(record.id),
            'requested_clock_in': '09:00:00', 'requested_clock_out': '19:00:00', 'reason': '打刻漏れ',
        }, format='json')
        assert res.status_code == status.HTTP_409_CONFLICT
        assert AttendanceModRequest.objects.count() == 0

    def test_mod_request_approval_blocked(self):
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=DAY)
        mod = AttendanceModRequest.objects.create(
            attendance=record, applicant=emp,
            requested_clock_in='09:00', requested_clock_out='19:00', reason='修正',
        )
        make_closing(emp, MonthlyClosing.Status.APPROVED)
        manager = ManagerEmployeeFactory()
        res = client_for(manager).patch(
            f'{BASE}modification-requests/{mod.id}/approve/', {'action': 'approve'}, format='json')
        assert res.status_code == status.HTTP_409_CONFLICT
        record.refresh_from_db()
        assert record.clock_out == datetime.time(18, 0)

    def test_worksheet_commit_blocked(self):
        emp = EmployeeFactory()
        make_closing(emp)
        res = client_for(emp).post(BASE + 'worksheet-commit/', {
            'projects': [],
            'attendance': [
                {'date': '2026-04-10', 'clock_in': '09:00', 'clock_out': '18:00', 'break_minutes': 60},
                {'date': '2026-05-11', 'clock_in': '09:00', 'clock_out': '18:00', 'break_minutes': 60},
            ],
        }, format='json')
        assert res.status_code == status.HTTP_409_CONFLICT
        # ロックされていない 5 月分も含め、何も登録されない
        assert AttendanceRecord.objects.filter(employee=emp).count() == 0

    def test_csv_upload_skips_locked_rows(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        emp = EmployeeFactory()
        make_closing(emp)
        csv_text = (
            '日付,曜日,出勤,退勤,休憩,労働,残業,PJ,備考\n'
            '2026/04/10,金,09:00,18:00,60,,,,\n'
            '2026/05/11,月,09:00,18:00,60,,,,\n'
        )
        file = SimpleUploadedFile('a.csv', csv_text.encode('utf-8'), content_type='text/csv')
        res = client_for(emp).post(BASE + 'upload/', {'file': file}, format='multipart')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['created'] == 1
        assert len(res.data['errors']) == 1
        assert not AttendanceRecord.objects.filter(employee=emp, date=DAY).exists()

    def test_clock_in_blocked_when_current_month_locked(self):
        emp = EmployeeFactory()
        today = datetime.date.today()
        make_closing(emp, year=today.year, month=today.month)
        res = client_for(emp).post(BASE + 'clock-in/', {}, format='json')
        assert res.status_code == status.HTTP_409_CONFLICT


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 承認・差戻し・承認取消
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestClosingDecision:
    def test_manager_role_can_approve(self):
        emp = EmployeeFactory()
        closing = make_closing(emp)
        manager = ManagerEmployeeFactory()
        res = client_for(manager).post(f'{CLOSING}{closing.id}/approve/', {}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'approved'
        assert res.data['approver_name'] == manager.full_name
        assert Notification.objects.filter(user=emp.user, title='勤怠の締めが承認されました').exists()

    def test_direct_boss_without_manager_role_can_approve(self):
        boss = EmployeeFactory()   # ロールは一般社員だが、上司として登録されている
        emp = EmployeeFactory()
        emp.managers.add(boss)
        closing = make_closing(emp)
        res = client_for(boss).post(f'{CLOSING}{closing.id}/approve/', {}, format='json')
        assert res.status_code == status.HTTP_200_OK

    def test_unrelated_employee_cannot_approve(self):
        closing = make_closing(EmployeeFactory())
        other = EmployeeFactory()
        res = client_for(other).post(f'{CLOSING}{closing.id}/approve/', {}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_cannot_approve_own_closing(self):
        manager = ManagerEmployeeFactory()
        closing = make_closing(manager)
        res = client_for(manager).post(f'{CLOSING}{closing.id}/approve/', {}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_reject_requires_comment(self):
        closing = make_closing(EmployeeFactory())
        manager = ManagerEmployeeFactory()
        res = client_for(manager).post(f'{CLOSING}{closing.id}/reject/', {'comment': ' '}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_reject_unlocks_and_notifies(self):
        emp = EmployeeFactory()
        record = AttendanceRecordFactory(employee=emp, date=DAY)
        closing = make_closing(emp)
        manager = ManagerEmployeeFactory()
        res = client_for(manager).post(
            f'{CLOSING}{closing.id}/reject/', {'comment': '4/10 の退勤を確認してください'}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'rejected'
        assert res.data['comment'] == '4/10 の退勤を確認してください'
        note = Notification.objects.get(user=emp.user, title='勤怠の締めが差戻されました')
        assert '4/10 の退勤を確認してください' in note.message
        # 差戻し後は再び編集できる
        res = client_for(emp).patch(f'{BASE}{record.id}/', {'clock_out': '19:00:00'}, format='json')
        assert res.status_code == status.HTTP_200_OK

    def test_cannot_decide_twice(self):
        closing = make_closing(EmployeeFactory(), MonthlyClosing.Status.APPROVED)
        manager = ManagerEmployeeFactory()
        res = client_for(manager).post(f'{CLOSING}{closing.id}/approve/', {}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_pending_list_scope(self):
        boss = EmployeeFactory()
        sub = EmployeeFactory()
        sub.managers.add(boss)
        other = EmployeeFactory()
        make_closing(sub)
        make_closing(other)
        make_closing(boss)   # 自分の申請は一覧に出ない
        manager = ManagerEmployeeFactory()

        # 上司（一般ロール）は部下の分だけ
        res = client_for(boss).get(CLOSING + 'pending/')
        assert [c['employee_id'] for c in res.data] == [str(sub.id)]
        # 管理職ロールは全員分
        res = client_for(manager).get(CLOSING + 'pending/')
        assert len(res.data) == 3
        # 無関係な一般社員は 0 件
        res = client_for(other).get(CLOSING + 'pending/')
        assert res.data == []

    def test_reopen_only_hr(self):
        emp = EmployeeFactory()
        closing = make_closing(emp, MonthlyClosing.Status.APPROVED)
        manager = ManagerEmployeeFactory()
        res = client_for(manager).post(f'{CLOSING}{closing.id}/reopen/', {}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN

        hr = HREmployeeFactory()
        res = client_for(hr).post(f'{CLOSING}{closing.id}/reopen/', {}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'rejected'
        assert res.data['is_locked'] is False
        assert Notification.objects.filter(user=emp.user, title='勤怠の締め承認が取り消されました').exists()

    def test_reopen_requires_approved(self):
        closing = make_closing(EmployeeFactory())
        hr = HREmployeeFactory()
        res = client_for(hr).post(f'{CLOSING}{closing.id}/reopen/', {}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_overview(self):
        approved = EmployeeFactory(hire_date=datetime.date(2020, 4, 1))
        pending = EmployeeFactory(hire_date=datetime.date(2020, 4, 1))
        EmployeeFactory(hire_date=datetime.date(2020, 4, 1),
                        retire_date=datetime.date(2026, 3, 31))           # 退職済み → 対象外
        EmployeeFactory(user=CustomerUserFactory())                        # 顧客 → 対象外
        make_closing(approved, MonthlyClosing.Status.APPROVED)
        make_closing(pending)
        manager = ManagerEmployeeFactory(hire_date=datetime.date(2020, 4, 1))

        res = client_for(manager).get(CLOSING + f'overview/?year_month={YM}')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['total'] == 3            # approved / pending / manager 本人
        assert res.data['approved_count'] == 1
        assert res.data['unapproved_count'] == 2
        assert res.data['counts']['submitted'] == 1
        assert res.data['counts']['draft'] == 1

    def test_overview_forbidden_for_employee(self):
        res = client_for(EmployeeFactory()).get(CLOSING + f'overview/?year_month={YM}')
        assert res.status_code == status.HTTP_403_FORBIDDEN


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 給与計算との連携（承認済の社員だけ計算できる）
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestSalaryRequiresApprovedClosing:
    URL = '/api/v1/salary/payslips/calculate/'

    def _hr(self):
        return HREmployeeFactory(hire_date=datetime.date(2020, 4, 1))

    def test_single_employee_not_approved_returns_400(self):
        from apps.salary.models import Payslip
        emp = EmployeeFactory(hire_date=datetime.date(2020, 4, 1))
        make_closing(emp)   # 申請中（未承認）
        res = client_for(self._hr()).post(
            self.URL, {'year': 2026, 'month': 4, 'employee_id': str(emp.id)}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['calculated'] == 0
        assert res.data['skipped'][0]['full_name'] == emp.full_name
        assert res.data['skipped'][0]['status'] == 'submitted'
        assert res.data['skipped'][0]['status_label'] == '申請中'
        assert not Payslip.objects.filter(employee=emp).exists()

    def test_single_employee_approved_is_calculated(self):
        from apps.salary.models import Payslip
        emp = EmployeeFactory(hire_date=datetime.date(2020, 4, 1))
        AttendanceRecordFactory(employee=emp, date=DAY)
        make_closing(emp, MonthlyClosing.Status.APPROVED)
        res = client_for(self._hr()).post(
            self.URL, {'year': 2026, 'month': 4, 'employee_id': str(emp.id)}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['calculated'] == 1
        assert res.data['skipped'] == []
        assert Payslip.objects.get(employee=emp, year=2026, month=4).work_days == 1

    def test_bulk_calculates_only_approved(self):
        from apps.salary.models import Payslip
        approved = EmployeeFactory(hire_date=datetime.date(2020, 4, 1))
        rejected = EmployeeFactory(hire_date=datetime.date(2020, 4, 1))
        EmployeeFactory(user=CustomerUserFactory())   # 顧客は計算対象にもスキップ一覧にも出ない
        make_closing(approved, MonthlyClosing.Status.APPROVED)
        make_closing(rejected, MonthlyClosing.Status.REJECTED)
        hr = self._hr()

        res = client_for(hr).post(self.URL, {'year': 2026, 'month': 4}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['calculated'] == 1
        skipped = {s['employee_id']: s['status'] for s in res.data['skipped']}
        assert skipped == {str(rejected.id): 'rejected', str(hr.id): 'draft'}
        assert Payslip.objects.count() == 1

    def test_other_month_approval_does_not_count(self):
        emp = EmployeeFactory(hire_date=datetime.date(2020, 4, 1))
        make_closing(emp, MonthlyClosing.Status.APPROVED, month=3)
        res = client_for(self._hr()).post(
            self.URL, {'year': 2026, 'month': 4, 'employee_id': str(emp.id)}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_employee_role_cannot_calculate(self):
        res = client_for(EmployeeFactory()).post(self.URL, {'year': 2026, 'month': 4}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN


# ── 代理承認（上司の不在中に代理人が月締めを承認する） ─────────────────────

@pytest.mark.django_db
class TestClosingDelegation:
    """apps.approval の代理承認設定が、月締めの承認にも効くことを確認する"""

    def _delegate(self, boss, deputy, start, end):
        from apps.approval.models import ApprovalDelegation
        return ApprovalDelegation.objects.create(
            delegator=boss, delegate=deputy, start_date=start, end_date=end)

    def _setup(self, days_from=-1, days_to=1):
        today = datetime.date.today()
        boss, deputy, emp = EmployeeFactory(), EmployeeFactory(), EmployeeFactory()
        emp.managers.add(boss)
        self._delegate(boss, deputy,
                       today + datetime.timedelta(days=days_from),
                       today + datetime.timedelta(days=days_to))
        return boss, deputy, emp

    def test_delegate_can_see_and_approve(self):
        boss, deputy, emp = self._setup()
        closing = make_closing(emp)
        client = client_for(deputy)
        res = client.get(CLOSING + 'pending/')
        assert [row['id'] for row in res.data] == [str(closing.id)]
        res = client.post(CLOSING + f'{closing.id}/approve/', {}, format='json')
        assert res.status_code == status.HTTP_200_OK
        closing.refresh_from_db()
        assert closing.status == MonthlyClosing.Status.APPROVED
        assert closing.approver == deputy   # 実際に承認した人（代理人）が記録される

    def test_expired_delegation_is_not_effective(self):
        boss, deputy, emp = self._setup(days_from=-10, days_to=-1)   # 昨日で期間終了
        closing = make_closing(emp)
        client = client_for(deputy)
        assert client.get(CLOSING + 'pending/').data == []
        res = client.post(CLOSING + f'{closing.id}/approve/', {}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_delegate_cannot_approve_own_closing(self):
        """代理人が自分自身の申請を承認することはできない"""
        today = datetime.date.today()
        boss, emp = EmployeeFactory(), EmployeeFactory()
        emp.managers.add(boss)
        self._delegate(boss, emp, today, today)
        closing = make_closing(emp)
        res = client_for(emp).post(CLOSING + f'{closing.id}/approve/', {}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_submit_notifies_delegate_too(self):
        boss, deputy, emp = self._setup()
        res = client_for(emp).post(CLOSING + 'submit/', {'year_month': YM}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert Notification.objects.filter(user=boss.user, title='勤怠の締め申請').exists()
        assert Notification.objects.filter(user=deputy.user, title='勤怠の締め申請').exists()
