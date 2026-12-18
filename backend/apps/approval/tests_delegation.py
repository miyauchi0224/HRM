"""
approval/tests_delegation.py
============================
代理承認（承認の委任）のテスト。

- 委任の登録・解除と権限（本人 / 人事 / 他人）
- 判定ヘルパー（apps.approval.delegation）
- 稟議の代理承認・却下と履歴（decided_by / is_proxy）、通知
"""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework import status

from conftest import (
    EmployeeFactory, HREmployeeFactory, ManagerEmployeeFactory,
    CustomerUserFactory, ApprovalRequestFactory,
)
from apps.approval.models import ApprovalDelegation, ApprovalStep
from apps.approval import delegation as helper
from apps.notifications.models import Notification

REQ_BASE = '/api/v1/approval/requests/'
DLG_BASE = '/api/v1/approval/delegations/'


def today():
    return timezone.localdate()


def make_delegation(delegator, delegate, start_offset=-1, end_offset=1):
    """今日を基準に、開始日・終了日をずらした委任を作る（既定は「いま有効」）"""
    return ApprovalDelegation.objects.create(
        delegator=delegator, delegate=delegate,
        start_date=today() + timedelta(days=start_offset),
        end_date=today() + timedelta(days=end_offset),
    )


def make_pending_request(approver, applicant=None):
    """approver が 1 番目の承認者になっている審査中の稟議を作る"""
    req = ApprovalRequestFactory(applicant=applicant or EmployeeFactory(), status='pending')
    step = ApprovalStep.objects.create(request=req, approver=approver, order=1)
    return req, step


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 判定ヘルパー
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestDelegationHelper:
    def test_approver_self_can_approve(self):
        boss = ManagerEmployeeFactory()
        assert helper.can_approve_as(boss.user, boss) is True

    def test_delegate_can_approve_within_period(self):
        boss, deputy = ManagerEmployeeFactory(), EmployeeFactory()
        make_delegation(boss, deputy)
        assert helper.can_approve_as(deputy.user, boss) is True
        assert list(helper.get_delegators(deputy.user)) == [boss]
        assert list(helper.get_active_delegates(boss)) == [deputy]
        assert set(helper.acting_approver_ids(deputy.user)) == {deputy.pk, boss.pk}

    def test_period_boundaries_are_inclusive(self):
        """開始日当日・終了日当日も有効"""
        boss, deputy = ManagerEmployeeFactory(), EmployeeFactory()
        make_delegation(boss, deputy, start_offset=0, end_offset=0)
        assert helper.can_approve_as(deputy.user, boss) is True

    def test_not_started_or_expired_is_invalid(self):
        boss, deputy = ManagerEmployeeFactory(), EmployeeFactory()
        make_delegation(boss, deputy, start_offset=1, end_offset=5)    # まだ始まっていない
        make_delegation(boss, deputy, start_offset=-5, end_offset=-1)  # もう終わった
        assert helper.can_approve_as(deputy.user, boss) is False
        assert list(helper.get_delegators(deputy.user)) == []

    def test_released_delegation_is_invalid(self):
        """解除（論理削除）した委任は効かない"""
        boss, deputy = ManagerEmployeeFactory(), EmployeeFactory()
        d = make_delegation(boss, deputy)
        d.soft_delete()
        assert helper.can_approve_as(deputy.user, boss) is False

    def test_unrelated_user_cannot_approve(self):
        boss, other = ManagerEmployeeFactory(), EmployeeFactory()
        assert helper.can_approve_as(other.user, boss) is False

    def test_user_without_employee(self):
        boss = ManagerEmployeeFactory()
        customer = CustomerUserFactory()  # Employee を持たないユーザー
        assert helper.can_approve_as(customer, boss) is False
        assert helper.acting_approver_ids(customer) == []


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 委任の登録・解除 API
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestDelegationAPI:
    def _payload(self, delegate, **extra):
        data = {
            'delegate': str(delegate.id),
            'start_date': str(today()),
            'end_date': str(today() + timedelta(days=3)),
            'reason': '出張のため',
        }
        data.update(extra)
        return data

    def test_create_own_delegation_and_notify_delegate(self, auth_client, employee_user):
        deputy = EmployeeFactory()
        res = auth_client.post(DLG_BASE, self._payload(deputy), format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['delegator'] == employee_user.id      # 省略すると本人になる
        assert res.data['period_status'] == 'active'
        # 代理人に通知が届く
        assert Notification.objects.filter(user=deputy.user, title='代理承認者に指名されました').exists()

    def test_cannot_delegate_to_self(self, auth_client, employee_user):
        res = auth_client.post(DLG_BASE, self._payload(employee_user), format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_reversed_period_is_rejected(self, auth_client):
        deputy = EmployeeFactory()
        res = auth_client.post(DLG_BASE, self._payload(
            deputy, start_date=str(today() + timedelta(days=5)), end_date=str(today() + timedelta(days=2)),
        ), format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_past_period_is_rejected(self, auth_client):
        deputy = EmployeeFactory()
        res = auth_client.post(DLG_BASE, self._payload(
            deputy, start_date=str(today() - timedelta(days=5)), end_date=str(today() - timedelta(days=2)),
        ), format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_employee_cannot_set_others_delegation(self, auth_client):
        boss, deputy = ManagerEmployeeFactory(), EmployeeFactory()
        res = auth_client.post(DLG_BASE, self._payload(deputy, delegator=str(boss.id)), format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN
        assert ApprovalDelegation.objects.count() == 0

    def test_hr_can_set_others_delegation(self, hr_client):
        boss, deputy = ManagerEmployeeFactory(), EmployeeFactory()
        res = hr_client.post(DLG_BASE, self._payload(deputy, delegator=str(boss.id)), format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['delegator'] == boss.id
        # 代理人にも委任元にも通知される
        assert Notification.objects.filter(user=deputy.user).exists()
        assert Notification.objects.filter(user=boss.user, title='代理承認が設定されました').exists()

    def test_customer_cannot_be_delegate(self, auth_client):
        customer_emp = EmployeeFactory(user=CustomerUserFactory())
        res = auth_client.post(DLG_BASE, self._payload(customer_emp), format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_list_shows_only_related(self, auth_client, employee_user):
        mine = make_delegation(employee_user, EmployeeFactory())
        to_me = make_delegation(ManagerEmployeeFactory(), employee_user)
        make_delegation(ManagerEmployeeFactory(), EmployeeFactory())  # 無関係
        res = auth_client.get(DLG_BASE)
        ids = {r['id'] for r in res.data.get('results', res.data)}
        assert ids == {str(mine.id), str(to_me.id)}

    def test_hr_scope_all_lists_everything(self, hr_client):
        make_delegation(ManagerEmployeeFactory(), EmployeeFactory())
        res = hr_client.get(DLG_BASE + '?scope=all')
        assert len(res.data.get('results', res.data)) == 1

    def test_delegator_can_release(self, auth_client, employee_user):
        deputy = EmployeeFactory()
        d = make_delegation(employee_user, deputy)
        res = auth_client.delete(f'{DLG_BASE}{d.id}/')
        assert res.status_code == status.HTTP_204_NO_CONTENT
        assert helper.can_approve_as(deputy.user, employee_user) is False
        # 論理削除なので記録は残る
        assert ApprovalDelegation.all_objects.filter(id=d.id, is_deleted=True).exists()

    def test_delegate_cannot_release_or_restore(self, auth_client, employee_user):
        boss = ManagerEmployeeFactory()
        d = make_delegation(boss, employee_user)
        assert auth_client.delete(f'{DLG_BASE}{d.id}/').status_code == status.HTTP_403_FORBIDDEN
        d.soft_delete()
        # 解除された委任を、元代理人が勝手に復元することはできない
        assert auth_client.post(f'{DLG_BASE}{d.id}/restore/').status_code == status.HTTP_403_FORBIDDEN

    def test_acting_and_candidates(self, auth_client, employee_user):
        boss = ManagerEmployeeFactory()
        make_delegation(boss, employee_user)
        res = auth_client.get(DLG_BASE + 'acting/')
        assert [r['id'] for r in res.data] == [str(boss.id)]
        res = auth_client.get(DLG_BASE + 'candidates/')
        assert str(boss.id) in [r['id'] for r in res.data]


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 稟議の代理承認
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestProxyDecide:
    def test_delegate_can_approve_and_history_is_recorded(self, auth_client, employee_user):
        boss = ManagerEmployeeFactory()
        make_delegation(boss, employee_user)
        req, step = make_pending_request(boss)

        res = auth_client.patch(f'{REQ_BASE}{req.id}/decide/',
                                {'decision': 'approved', 'comment': '代理で承認'}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'approved'

        step.refresh_from_db()
        assert step.decision == 'approved'
        assert step.approver == boss               # 承認者は委任元のまま
        assert step.decided_by == employee_user    # 実際に処理したのは代理人
        assert step.is_proxy is True
        # API でも「誰の代理で誰が処理したか」が分かる
        step_data = res.data['steps'][0]
        assert step_data['is_proxy'] is True
        assert step_data['decided_by_name'] == employee_user.full_name
        # 委任元に通知される
        assert Notification.objects.filter(user=boss.user, title='代理承認のお知らせ').exists()

    def test_delegate_can_reject(self, auth_client, employee_user):
        boss = ManagerEmployeeFactory()
        make_delegation(boss, employee_user)
        req, step = make_pending_request(boss)
        res = auth_client.patch(f'{REQ_BASE}{req.id}/decide/',
                                {'decision': 'rejected', 'comment': '却下'}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'rejected'
        assert Notification.objects.filter(user=boss.user, title='代理却下のお知らせ').exists()

    def test_expired_delegate_cannot_decide(self, auth_client, employee_user):
        boss = ManagerEmployeeFactory()
        make_delegation(boss, employee_user, start_offset=-5, end_offset=-1)
        req, _ = make_pending_request(boss)
        res = auth_client.patch(f'{REQ_BASE}{req.id}/decide/', {'decision': 'approved'}, format='json')
        # 一般社員なので申請自体が見えない（404）か、承認者でない（403）
        assert res.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)

    def test_cannot_proxy_approve_own_request(self, auth_client, employee_user):
        """自分の申請を、上司の代理として自分で承認することはできない"""
        boss = ManagerEmployeeFactory()
        make_delegation(boss, employee_user)
        req, step = make_pending_request(boss, applicant=employee_user)
        res = auth_client.patch(f'{REQ_BASE}{req.id}/decide/', {'decision': 'approved'}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN
        step.refresh_from_db()
        assert step.decision == 'pending'

    def test_self_decide_is_not_proxy(self, api_client):
        boss = ManagerEmployeeFactory()
        req, step = make_pending_request(boss)
        api_client.force_authenticate(user=boss.user)
        res = api_client.patch(f'{REQ_BASE}{req.id}/decide/', {'decision': 'approved'}, format='json')
        assert res.status_code == status.HTTP_200_OK
        step.refresh_from_db()
        assert step.decided_by == boss
        assert step.is_proxy is False

    def test_invalid_decision_is_rejected(self, api_client):
        boss = ManagerEmployeeFactory()
        req, _ = make_pending_request(boss)
        api_client.force_authenticate(user=boss.user)
        res = api_client.patch(f'{REQ_BASE}{req.id}/decide/', {'decision': 'skipped'}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_pending_for_me_includes_proxy(self, auth_client, employee_user):
        boss = ManagerEmployeeFactory()
        make_delegation(boss, employee_user)
        proxy_req, _ = make_pending_request(boss)
        own_req, _ = make_pending_request(employee_user)
        make_pending_request(ManagerEmployeeFactory())                 # 無関係
        make_pending_request(boss, applicant=employee_user)            # 自分の申請は出さない

        res = auth_client.get(REQ_BASE + 'pending-for-me/')
        assert res.status_code == status.HTTP_200_OK
        by_id = {r['id']: r for r in res.data}
        assert set(by_id) == {str(proxy_req.id), str(own_req.id)}
        assert by_id[str(proxy_req.id)]['my_step']['is_proxy'] is True
        assert by_id[str(proxy_req.id)]['my_step']['approver_name'] == boss.full_name
        assert by_id[str(own_req.id)]['my_step']['is_proxy'] is False

    def test_pending_for_me_waits_for_previous_step(self, auth_client, employee_user):
        """前の承認者がまだ未決なら、自分の番ではないので出てこない"""
        req, _ = make_pending_request(ManagerEmployeeFactory())
        ApprovalStep.objects.create(request=req, approver=employee_user, order=2)
        res = auth_client.get(REQ_BASE + 'pending-for-me/')
        assert res.data == []

    def test_submit_notifies_delegate_too(self, auth_client, employee_user):
        boss, deputy = ManagerEmployeeFactory(), EmployeeFactory()
        make_delegation(boss, deputy)
        req = ApprovalRequestFactory(applicant=employee_user)
        ApprovalStep.objects.create(request=req, approver=boss, order=1)
        res = auth_client.post(f'{REQ_BASE}{req.id}/submit/')
        assert res.status_code == status.HTTP_200_OK
        assert Notification.objects.filter(user=boss.user, title='稟議申請').exists()
        assert Notification.objects.filter(user=deputy.user, title='稟議申請（代理）').exists()
