"""
employees/tests_personnel.py
============================
人事異動・退職手続きのテスト（API と管理コマンド）。
"""
from datetime import timedelta

import factory
import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework import status

from conftest import (
    EmployeeFactory, ManagerEmployeeFactory, ProjectFactory, ExpenseRequestFactory,
    ApprovalRequestFactory,
)
from apps.employees import services
from apps.employees.models import PersonnelChange, RetirementProcedure

CHG_BASE = '/api/v1/employees/personnel-changes/'
RET_BASE = '/api/v1/employees/retirements/'


class AssetFactory(factory.django.DjangoModelFactory):
    """貸与資産（共通の conftest に無いので、このテスト用に定義）"""
    class Meta:
        model = 'assets.Asset'

    asset_number = factory.Sequence(lambda n: f'PC-{n:04d}')
    name = 'ノートPC'
    status = 'in_use'


def today():
    return timezone.localdate()


def results(res):
    """ページネーション（複数ページに分ける仕組み）の有無に関わらず一覧を取り出す"""
    return res.data.get('results', res.data) if isinstance(res.data, dict) else res.data


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 人事異動
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestPersonnelChangeAPI:
    def test_create_effective_today_applies_immediately(self, hr_client):
        emp = EmployeeFactory(department='開発部', position='社員', grade=1)
        res = hr_client.post(CHG_BASE, {
            'employee': str(emp.id), 'change_type': 'transfer',
            'effective_date': str(today()),
            'after_department': '営業部', 'note': '定期異動',
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['status'] == 'applied'
        assert res.data['before_department'] == '開発部'   # 変更前は自動で控える
        assert res.data['after_department'] == '営業部'
        emp.refresh_from_db()
        assert emp.department == '営業部'
        assert emp.position == '社員'                       # 指定していない項目は変わらない

    def test_create_future_is_scheduled(self, hr_client):
        emp = EmployeeFactory(grade=2, position='社員')
        res = hr_client.post(CHG_BASE, {
            'employee': str(emp.id), 'change_type': 'promotion',
            'effective_date': str(today() + timedelta(days=10)),
            'after_grade': 3, 'after_position': '主任',
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['status'] == 'scheduled'
        emp.refresh_from_db()
        assert emp.grade == 2          # 発令日まではそのまま

    def test_apply_due_api_and_command(self, hr_client):
        emp = EmployeeFactory(grade=2, position='社員', employment_type='contract')
        change = PersonnelChange.objects.create(
            employee=emp, change_type='employment_change',
            effective_date=today() + timedelta(days=5), after_employment_type='full_time',
        )
        # まだ発令日ではないので何も起きない
        res = hr_client.post(CHG_BASE + 'apply-due/')
        assert res.data['applied'] == 0

        # 発令日を過ぎた日付で管理コマンドを実行すると反映される
        call_command('apply_personnel_changes', date=str(today() + timedelta(days=5)))
        emp.refresh_from_db()
        change.refresh_from_db()
        assert emp.employment_type == 'full_time'
        assert change.status == 'applied'
        assert change.before_employment_type == 'contract'
        assert change.applied_at is not None

        # 2 回実行しても二重には反映されない
        assert services.apply_due_personnel_changes(today=today() + timedelta(days=6)) == []

    def test_apply_due_api_applies(self, hr_client):
        emp = EmployeeFactory(department='開発部')
        PersonnelChange.objects.create(
            employee=emp, change_type='transfer',
            effective_date=today() - timedelta(days=1), after_department='総務部',
        )
        res = hr_client.post(CHG_BASE + 'apply-due/')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['applied'] == 1
        emp.refresh_from_db()
        assert emp.department == '総務部'

    def test_requires_some_change(self, hr_client):
        emp = EmployeeFactory(department='開発部')
        res = hr_client.post(CHG_BASE, {
            'employee': str(emp.id), 'change_type': 'transfer',
            'effective_date': str(today()), 'after_department': '開発部',   # 今と同じ
        }, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_retirement_type_is_rejected(self, hr_client):
        emp = EmployeeFactory()
        res = hr_client.post(CHG_BASE, {
            'employee': str(emp.id), 'change_type': 'retirement',
            'effective_date': str(today()), 'after_department': 'X',
        }, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_non_hr_cannot_create(self, manager_client):
        emp = EmployeeFactory()
        payload = {'employee': str(emp.id), 'change_type': 'transfer',
                   'effective_date': str(today()), 'after_department': '営業部'}
        assert manager_client.post(CHG_BASE, payload, format='json').status_code == status.HTTP_403_FORBIDDEN
        assert manager_client.post(CHG_BASE + 'apply-due/').status_code == status.HTTP_403_FORBIDDEN

    def test_cancel_scheduled_only(self, hr_client):
        emp = EmployeeFactory()
        scheduled = PersonnelChange.objects.create(
            employee=emp, change_type='transfer',
            effective_date=today() + timedelta(days=3), after_department='営業部')
        applied = PersonnelChange.objects.create(
            employee=emp, change_type='transfer', status='applied',
            effective_date=today() - timedelta(days=3), after_department='営業部')
        res = hr_client.delete(f'{CHG_BASE}{scheduled.id}/')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'cancelled'
        assert hr_client.delete(f'{CHG_BASE}{applied.id}/').status_code == status.HTTP_400_BAD_REQUEST
        # 取り消した予定は発令日が来ても反映されない
        assert services.apply_due_personnel_changes(today=today() + timedelta(days=10)) == []

    def test_visibility_self_manager_hr(self, api_client, hr_user):
        boss = ManagerEmployeeFactory()
        emp = EmployeeFactory()
        emp.managers.add(boss)
        other = EmployeeFactory()
        mine = PersonnelChange.objects.create(
            employee=emp, change_type='transfer', effective_date=today(), after_department='A')
        others = PersonnelChange.objects.create(
            employee=other, change_type='transfer', effective_date=today(), after_department='B')

        # 本人: 自分の分だけ
        api_client.force_authenticate(user=emp.user)
        assert {r['id'] for r in results(api_client.get(CHG_BASE))} == {str(mine.id)}
        # 上司: 部下の分が見える（無関係な社員の分は見えない）
        api_client.force_authenticate(user=boss.user)
        assert {r['id'] for r in results(api_client.get(CHG_BASE))} == {str(mine.id)}
        # 人事: 全員分。?employee= で絞り込める
        hr_client = api_client
        hr_client.force_authenticate(user=hr_user.user)
        assert {r['id'] for r in results(hr_client.get(CHG_BASE))} == {str(mine.id), str(others.id)}
        assert {r['id'] for r in results(hr_client.get(f'{CHG_BASE}?employee={other.id}'))} == {str(others.id)}

    def test_employees_router_still_works(self, hr_client):
        """urls の登録順の確認: 社員一覧・詳細が今まで通り動く"""
        emp = EmployeeFactory()
        assert hr_client.get('/api/v1/employees/').status_code == status.HTTP_200_OK
        assert hr_client.get(f'/api/v1/employees/{emp.id}/').status_code == status.HTTP_200_OK


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 退職手続き
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestRetirementAPI:
    def _start(self, client, emp, retire_date=None):
        return client.post(RET_BASE, {
            'employee': str(emp.id),
            'retire_date': str(retire_date or today() + timedelta(days=30)),
            'reason': '自己都合',
        }, format='json')

    def test_start_creates_checklist_and_scheduled_change(self, hr_client):
        emp = EmployeeFactory()
        res = self._start(hr_client, emp)
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['status'] == 'in_progress'
        assert len(res.data['items']) == len(services.DEFAULT_RETIREMENT_ITEMS)
        assert res.data['progress'] == {'done': 0, 'total': len(services.DEFAULT_RETIREMENT_ITEMS),
                                        'auto_pending': 0}
        assert res.data['can_finalize'] is False
        # 退職日はまだ社員情報に入らない（一覧で「退職」表示にならないように）
        emp.refresh_from_db()
        assert emp.retire_date is None
        # 異動履歴に「退職（予定）」が残る
        change = PersonnelChange.objects.get(employee=emp)
        assert (change.change_type, change.status) == ('retirement', 'scheduled')

    def test_non_hr_forbidden(self, manager_client):
        emp = EmployeeFactory()
        assert self._start(manager_client, emp).status_code == status.HTTP_403_FORBIDDEN
        assert manager_client.get(RET_BASE).status_code == status.HTTP_403_FORBIDDEN

    def test_duplicate_start_is_rejected(self, hr_client):
        emp = EmployeeFactory()
        assert self._start(hr_client, emp).status_code == status.HTTP_201_CREATED
        assert self._start(hr_client, emp).status_code == status.HTTP_400_BAD_REQUEST

    def test_auto_checks_collect_from_other_apps(self, hr_client):
        from apps.approval.models import ApprovalStep
        from apps.attendance.models import ProjectManager

        emp = ManagerEmployeeFactory()
        # ① 貸与資産
        asset = AssetFactory(assigned_to=emp)
        # ② 承認待ちの稟議（本人が承認者）
        req = ApprovalRequestFactory(status='pending')
        ApprovalStep.objects.create(request=req, approver=emp, order=1)
        # ③ 管理しているプロジェクト
        project = ProjectFactory()
        ProjectManager.objects.create(project=project, employee=emp, role='primary')
        # ④ 未精算の経費（申請中）。精算済は数えない
        ExpenseRequestFactory(applicant=emp, status='pending')
        ExpenseRequestFactory(applicant=emp, status='settled')
        # ⑤ 部下
        sub = EmployeeFactory()
        sub.managers.add(emp)

        res = self._start(hr_client, emp)
        checks = {c['key']: c for c in res.data['auto_checks']}
        assert set(checks) == {'assets', 'approvals', 'projects', 'expenses', 'subordinates'}
        assert all(c['count'] == 1 and c['ok'] is False for c in checks.values())
        assert asset.asset_number in checks['assets']['items'][0]
        assert project.code in checks['projects']['items'][0]
        assert res.data['progress']['auto_pending'] == 5

        # 読むだけで、他アプリのデータは変更しない
        asset.refresh_from_db()
        assert asset.assigned_to == emp

        # 資産を返却すると、次に開いたときには自動で消える
        asset.assigned_to = None
        asset.save()
        res = hr_client.get(f"{RET_BASE}{res.data['id']}/")
        checks = {c['key']: c for c in res.data['auto_checks']}
        assert checks['assets']['ok'] is True
        assert res.data['progress']['auto_pending'] == 4

    def test_checklist_toggle_add_delete(self, hr_client, hr_user):
        emp = EmployeeFactory()
        proc = self._start(hr_client, emp).data
        item = proc['items'][0]
        url = f"{RET_BASE}{proc['id']}/items/"

        # チェック ON → 誰がいつチェックしたかが残る
        res = hr_client.patch(f"{url}{item['id']}/", {'is_done': True}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['is_done'] is True
        assert res.data['done_by_name'] == hr_user.full_name
        # チェック OFF
        res = hr_client.patch(f"{url}{item['id']}/", {'is_done': False}, format='json')
        assert res.data['is_done'] is False and res.data['done_at'] is None

        # 項目の追加（空の項目名は不可）
        assert hr_client.post(url, {'title': ' '}, format='json').status_code == status.HTTP_400_BAD_REQUEST
        res = hr_client.post(url, {'title': '送別会の案内'}, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['is_default'] is False
        added_id = res.data['id']

        hr_client.patch(f"{url}{added_id}/", {'is_done': True}, format='json')
        detail = hr_client.get(f"{RET_BASE}{proc['id']}/").data
        assert detail['progress']['total'] == len(services.DEFAULT_RETIREMENT_ITEMS) + 1
        assert detail['progress']['done'] == 1

        # 項目の削除
        assert hr_client.delete(f"{url}{added_id}/").status_code == status.HTTP_204_NO_CONTENT
        detail = hr_client.get(f"{RET_BASE}{proc['id']}/").data
        assert detail['progress']['total'] == len(services.DEFAULT_RETIREMENT_ITEMS)

    def test_finalize_before_retire_date_is_rejected(self, hr_client):
        emp = EmployeeFactory()
        proc = self._start(hr_client, emp, retire_date=today()).data   # 退職日当日はまだ在職
        res = hr_client.post(f"{RET_BASE}{proc['id']}/finalize/")
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        emp.user.refresh_from_db()
        assert emp.user.is_active is True

    def test_finalize_and_revert(self, hr_client):
        emp = EmployeeFactory()
        retire_date = today() - timedelta(days=1)
        proc = self._start(hr_client, emp, retire_date=retire_date).data
        assert proc['can_finalize'] is True

        res = hr_client.post(f"{RET_BASE}{proc['id']}/finalize/")
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'retired'
        assert res.data['account_active'] is False
        emp.refresh_from_db()
        emp.user.refresh_from_db()
        assert emp.retire_date == retire_date
        assert emp.user.is_active is False
        assert PersonnelChange.objects.get(employee=emp).status == 'applied'

        # 取り消し（誤操作対策）: 退職日もアカウントも元に戻る
        res = hr_client.post(f"{RET_BASE}{proc['id']}/revert/")
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'in_progress'
        assert res.data['account_active'] is True
        emp.refresh_from_db()
        emp.user.refresh_from_db()
        assert emp.retire_date is None
        assert emp.user.is_active is True
        assert PersonnelChange.objects.get(employee=emp).status == 'scheduled'
        # 手続き中のものは revert できない
        assert hr_client.post(f"{RET_BASE}{proc['id']}/revert/").status_code == status.HTTP_400_BAD_REQUEST

    def test_revert_keeps_account_disabled_if_it_was_already_disabled(self, hr_client):
        """退職処理の前から無効だったアカウントは、取り消しても勝手に有効化しない"""
        emp = EmployeeFactory()
        emp.user.is_active = False
        emp.user.save()
        proc = self._start(hr_client, emp, retire_date=today() - timedelta(days=1)).data
        hr_client.post(f"{RET_BASE}{proc['id']}/finalize/")
        hr_client.post(f"{RET_BASE}{proc['id']}/revert/")
        emp.user.refresh_from_db()
        assert emp.user.is_active is False

    def test_process_due_command_and_api(self, hr_client):
        due = EmployeeFactory()
        not_due = EmployeeFactory()
        self._start(hr_client, due, retire_date=today() + timedelta(days=3))
        self._start(hr_client, not_due, retire_date=today() + timedelta(days=30))

        # まだ誰も退職日を過ぎていない
        assert hr_client.post(RET_BASE + 'process-due/').data['processed'] == 0

        # 退職日の翌日として管理コマンドを実行
        call_command('process_retirements', date=str(today() + timedelta(days=4)))
        due.refresh_from_db(); due.user.refresh_from_db()
        not_due.refresh_from_db(); not_due.user.refresh_from_db()
        assert due.retire_date == today() + timedelta(days=3)
        assert due.user.is_active is False
        assert not_due.retire_date is None
        assert not_due.user.is_active is True

    def test_process_due_api(self, hr_client):
        emp = EmployeeFactory()
        self._start(hr_client, emp, retire_date=today() - timedelta(days=2))
        res = hr_client.post(RET_BASE + 'process-due/')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['processed'] == 1
        emp.user.refresh_from_db()
        assert emp.user.is_active is False

    def test_cancel_procedure(self, hr_client):
        emp = EmployeeFactory()
        proc = self._start(hr_client, emp).data
        res = hr_client.delete(f"{RET_BASE}{proc['id']}/")
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'cancelled'
        assert PersonnelChange.objects.get(employee=emp).status == 'cancelled'
        # 取りやめた後は、もう一度開始できる
        assert self._start(hr_client, emp).status_code == status.HTTP_201_CREATED
        # 取りやめた手続きは、退職日を過ぎても処理されない
        assert RetirementProcedure.objects.filter(employee=emp, status='in_progress').count() == 1

    def test_patch_retire_date_syncs_change(self, hr_client):
        emp = EmployeeFactory()
        proc = self._start(hr_client, emp).data
        new_date = today() + timedelta(days=60)
        res = hr_client.patch(f"{RET_BASE}{proc['id']}/", {'retire_date': str(new_date)}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert PersonnelChange.objects.get(employee=emp).effective_date == new_date

    def test_personnel_change_api_cannot_cancel_retirement(self, hr_client):
        emp = EmployeeFactory()
        self._start(hr_client, emp)
        change = PersonnelChange.objects.get(employee=emp)
        res = hr_client.delete(f'{CHG_BASE}{change.id}/')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
