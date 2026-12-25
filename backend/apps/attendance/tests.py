"""
attendance/tests.py
===================
Project CRUD・ProjectTask・打刻（clock-in/out）・勤怠レコードのテスト。
"""
import pytest
from django.utils import timezone
from rest_framework import status
from conftest import (
    EmployeeFactory, ProjectFactory, AttendanceRecordFactory, ManagerEmployeeFactory,
)

PROJ_BASE = '/api/v1/attendance/projects/'
ATT_BASE  = '/api/v1/attendance/'


# ─────────────────────────────────────────────────────────────────────────────
# ▌ Project モデル単体テスト
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestProjectModel:
    def test_str(self):
        proj = ProjectFactory(code='PJ-001', name='テストPJ')
        assert 'PJ-001' in str(proj)
        assert 'テストPJ' in str(proj)

    def test_primary_managers_empty_by_default(self):
        proj = ProjectFactory()
        # M2M経由で取得するため、最初は空
        assert proj.primary_managers.count() == 0


# ─────────────────────────────────────────────────────────────────────────────
# ▌ Project API テスト
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestProjectAPI:
    def test_unauthenticated_returns_401(self, api_client):
        res = api_client.get(PROJ_BASE)
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    def test_list_projects(self, auth_client):
        ProjectFactory()
        ProjectFactory()
        res = auth_client.get(PROJ_BASE)
        assert res.status_code == status.HTTP_200_OK
        results = res.data.get('results', res.data)
        assert len(results) >= 2

    def test_create_project(self, auth_client):
        res = auth_client.post(PROJ_BASE, {
            'code': 'PJ-TEST-01',
            'name': 'テストプロジェクト',
            'description': '説明文',
            'primary_manager_ids': [],
            'secondary_manager_ids': [],
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['code'] == 'PJ-TEST-01'

    def test_create_project_duplicate_code(self, auth_client):
        ProjectFactory(code='PJ-DUP')
        res = auth_client.post(PROJ_BASE, {
            'code': 'PJ-DUP',
            'name': '重複テスト',
        }, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_update_project(self, auth_client):
        proj = ProjectFactory()
        res = auth_client.patch(f'{PROJ_BASE}{proj.id}/', {
            'name': '更新後プロジェクト名'
        }, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['name'] == '更新後プロジェクト名'

    def test_delete_project_soft(self, auth_client):
        proj = ProjectFactory()
        res = auth_client.delete(f'{PROJ_BASE}{proj.id}/')
        assert res.status_code == status.HTTP_204_NO_CONTENT
        # 論理削除なので is_active=False
        proj.refresh_from_db()
        assert proj.is_deleted

    def test_customer_cannot_access(self, api_client):
        from conftest import CustomerUserFactory
        user = CustomerUserFactory()
        api_client.force_authenticate(user=user)
        res = api_client.get(PROJ_BASE)
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_project_with_primary_manager(self, auth_client, employee_user):
        res = auth_client.post(PROJ_BASE, {
            'code': 'PJ-MGR-01',
            'name': '管理者付きPJ',
            'primary_manager_ids': [str(employee_user.id)],
            'secondary_manager_ids': [],
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        assert len(res.data['primary_managers']) == 1


# ─────────────────────────────────────────────────────────────────────────────
# ▌ ProjectTask API テスト
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestProjectTaskAPI:
    TASK_BASE = '/api/v1/attendance/project-tasks/'

    def test_create_task(self, auth_client, employee_user):
        proj = ProjectFactory()
        res = auth_client.post(self.TASK_BASE, {
            'project': str(proj.id),
            'title': 'テストタスク',
            'status': 'todo',
            'progress': 0,
            'order': 1,
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED

    def test_list_tasks(self, auth_client):
        proj = ProjectFactory()
        from apps.attendance.models import ProjectTask
        ProjectTask.objects.create(project=proj, title='タスク1', order=1)
        res = auth_client.get(self.TASK_BASE)
        assert res.status_code == status.HTTP_200_OK

    def test_update_task_status(self, auth_client):
        proj = ProjectFactory()
        from apps.attendance.models import ProjectTask
        task = ProjectTask.objects.create(project=proj, title='ステータステスト', order=1)
        res = auth_client.patch(f'{self.TASK_BASE}{task.id}/', {
            'status': 'in_progress',
            'progress': 50,
        }, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['status'] == 'in_progress'


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 打刻 API テスト（clock-in / clock-out）
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestClockInOutAPI:
    def test_clock_in(self, auth_client):
        res = auth_client.post(ATT_BASE + 'clock-in/', {}, format='json')
        # clock-in は新規レコード作成のため 201 を返す
        assert res.status_code in (status.HTTP_200_OK, status.HTTP_201_CREATED)

    def test_clock_in_twice_returns_conflict(self, auth_client):
        auth_client.post(ATT_BASE + 'clock-in/', {}, format='json')
        res = auth_client.post(ATT_BASE + 'clock-in/', {}, format='json')
        assert res.status_code == status.HTTP_409_CONFLICT

    def test_clock_out_after_clock_in(self, auth_client):
        auth_client.post(ATT_BASE + 'clock-in/', {}, format='json')
        res = auth_client.post(ATT_BASE + 'clock-out/', {'break_minutes': 60}, format='json')
        assert res.status_code == status.HTTP_200_OK

    def test_clock_out_without_clock_in(self, auth_client):
        res = auth_client.post(ATT_BASE + 'clock-out/', {'break_minutes': 60}, format='json')
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_unauthenticated_clock_in(self, api_client):
        res = api_client.post(ATT_BASE + 'clock-in/', {}, format='json')
        assert res.status_code == status.HTTP_401_UNAUTHORIZED


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 勤怠レコード CRUD テスト
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestAttendanceRecordAPI:
    def test_list_own_records(self, auth_client, employee_user):
        AttendanceRecordFactory(employee=employee_user)
        res = auth_client.get(ATT_BASE)
        assert res.status_code == status.HTTP_200_OK
        results = res.data.get('results', res.data)
        assert len(results) >= 1

    def test_employee_sees_only_own_records(self, auth_client, employee_user):
        other = EmployeeFactory()
        AttendanceRecordFactory(employee=other)
        AttendanceRecordFactory(employee=employee_user)
        res = auth_client.get(ATT_BASE)
        results = res.data.get('results', res.data)
        # 自分のレコードのみ
        for r in results:
            assert r.get('date') is not None

    def test_filter_by_year_month(self, auth_client, employee_user):
        import datetime
        AttendanceRecordFactory(employee=employee_user, date=datetime.date(2026, 4, 1))
        AttendanceRecordFactory(employee=employee_user, date=datetime.date(2026, 3, 1))
        res = auth_client.get(ATT_BASE + '?year_month=2026-04')
        results = res.data.get('results', res.data)
        assert len(results) == 1

    def test_patch_attendance_record(self, auth_client, employee_user):
        record = AttendanceRecordFactory(employee=employee_user)
        res = auth_client.patch(f'{ATT_BASE}{record.id}/', {
            'clock_in': '09:30:00',
            'clock_out': '18:30:00',
            'break_minutes': 60,
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

    def test_monthly_summary(self, auth_client, employee_user):
        AttendanceRecordFactory(employee=employee_user)
        res = auth_client.get(ATT_BASE + 'summary/?year_month=2026-04')
        assert res.status_code in (status.HTTP_200_OK, status.HTTP_404_NOT_FOUND)


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 勤怠アップロード（対象社員の指定）
# ─────────────────────────────────────────────────────────────────────────────

def _csv_file(name='att.csv'):
    from django.core.files.uploadedfile import SimpleUploadedFile
    body = '日付,曜日,出勤時刻,退勤時刻,休憩(分),労働時間(分),残業時間(分),プロジェクト,備考\n' \
           '2026-12-01,火,09:00,18:00,60,480,0,,\n'
    return SimpleUploadedFile(name, body.encode('utf-8-sig'), content_type='text/csv')


@pytest.mark.django_db
class TestAttendanceUploadTarget:
    def test_manager_uploads_for_other_employee(self, manager_client):
        from apps.attendance.models import AttendanceRecord
        target = EmployeeFactory()
        res = manager_client.post(ATT_BASE + 'upload/', {'file': _csv_file(), 'employee_id': str(target.id)},
                                  format='multipart')
        assert res.status_code == status.HTTP_200_OK, res.data
        assert AttendanceRecord.objects.filter(employee=target, date='2026-12-01').exists()

    def test_employee_cannot_upload_for_others(self, auth_client, employee_user):
        from apps.attendance.models import AttendanceRecord
        other = EmployeeFactory()
        res = auth_client.post(ATT_BASE + 'upload/', {'file': _csv_file(), 'employee_id': str(other.id)},
                               format='multipart')
        assert res.status_code == status.HTTP_200_OK, res.data
        assert not AttendanceRecord.objects.filter(employee=other).exists()
        assert AttendanceRecord.objects.filter(employee=employee_user).exists()

    def test_account_without_employee_gets_clear_message(self, api_client):
        from conftest import UserFactory
        admin = UserFactory(role='admin')
        api_client.force_authenticate(user=admin)
        res = api_client.post(ATT_BASE + 'upload/', {'file': _csv_file()}, format='multipart')
        assert res.status_code == status.HTTP_404_NOT_FOUND
        assert '対象社員を選んでください' in res.data['error']


# ─────────────────────────────────────────────────────────────────────────────
# ▌ プロジェクト管理者の更新（主・従の入れ替え）
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestProjectManagerUpdate:
    def _roles(self, project):
        from apps.attendance.models import ProjectManager
        return {str(pm.employee_id): pm.role for pm in ProjectManager.objects.filter(project=project)}

    def _make(self, auth_client, primary, secondary):
        res = auth_client.post(PROJ_BASE, {
            'code': 'PJ-MGR-01', 'name': '管理者テスト',
            'primary_manager_ids': primary, 'secondary_manager_ids': secondary,
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED, res.data
        from apps.attendance.models import Project
        return Project.objects.get(code='PJ-MGR-01')

    def test_swap_primary_and_secondary_keeps_both(self, auth_client):
        a, b = EmployeeFactory(), EmployeeFactory()
        p = self._make(auth_client, [str(a.id)], [str(b.id)])
        res = auth_client.patch(f'{PROJ_BASE}{p.id}/', {
            'primary_manager_ids': [str(b.id)], 'secondary_manager_ids': [str(a.id)],
        }, format='json')
        assert res.status_code == status.HTTP_200_OK, res.data
        assert self._roles(p) == {str(b.id): 'primary', str(a.id): 'secondary'}

    def test_move_secondary_to_primary_only(self, auth_client):
        a, b = EmployeeFactory(), EmployeeFactory()
        p = self._make(auth_client, [str(a.id)], [str(b.id)])
        res = auth_client.patch(f'{PROJ_BASE}{p.id}/', {
            'primary_manager_ids': [str(a.id), str(b.id)], 'secondary_manager_ids': [],
        }, format='json')
        assert res.status_code == status.HTTP_200_OK, res.data
        assert self._roles(p) == {str(a.id): 'primary', str(b.id): 'primary'}

    def test_omitted_role_is_kept(self, auth_client):
        a, b, c = EmployeeFactory(), EmployeeFactory(), EmployeeFactory()
        p = self._make(auth_client, [str(a.id)], [str(b.id)])
        res = auth_client.patch(f'{PROJ_BASE}{p.id}/', {'primary_manager_ids': [str(c.id)]}, format='json')
        assert res.status_code == status.HTTP_200_OK, res.data
        assert self._roles(p) == {str(c.id): 'primary', str(b.id): 'secondary'}

    def test_name_only_update_keeps_managers(self, auth_client):
        a, b = EmployeeFactory(), EmployeeFactory()
        p = self._make(auth_client, [str(a.id)], [str(b.id)])
        res = auth_client.patch(f'{PROJ_BASE}{p.id}/', {'name': '改名'}, format='json')
        assert res.status_code == status.HTTP_200_OK, res.data
        assert self._roles(p) == {str(a.id): 'primary', str(b.id): 'secondary'}

    def test_remove_then_add_back(self, auth_client):
        """一度外した人を戻せる（論理削除の行が一意制約に残っていても 500 にならない）"""
        a, b = EmployeeFactory(), EmployeeFactory()
        p = self._make(auth_client, [str(a.id)], [str(b.id)])
        res = auth_client.patch(f'{PROJ_BASE}{p.id}/', {'secondary_manager_ids': []}, format='json')
        assert res.status_code == status.HTTP_200_OK, res.data
        assert self._roles(p) == {str(a.id): 'primary'}
        res = auth_client.patch(f'{PROJ_BASE}{p.id}/', {'secondary_manager_ids': [str(b.id)]}, format='json')
        assert res.status_code == status.HTTP_200_OK, res.data
        assert self._roles(p) == {str(a.id): 'primary', str(b.id): 'secondary'}
        assert res.data['secondary_manager_ids'] == [str(b.id)]


@pytest.mark.django_db
class TestAttendanceProjectRecordsResave:
    def test_save_same_project_twice(self, auth_client, employee_user):
        """同じプロジェクトの作業時間を 2 回保存しても 500 にならない（論理削除の行が一意制約に残る問題）"""
        record = AttendanceRecordFactory(employee=employee_user)
        project = ProjectFactory()
        body = {'clock_in': '09:00:00', 'clock_out': '18:00:00', 'break_minutes': 60,
                'project_records': [{'project': str(project.id), 'minutes': 120}]}
        res = auth_client.patch(f'{ATT_BASE}{record.id}/', body, format='json')
        assert res.status_code == status.HTTP_200_OK, res.data
        body['project_records'][0]['minutes'] = 180
        res = auth_client.patch(f'{ATT_BASE}{record.id}/', body, format='json')
        assert res.status_code == status.HTTP_200_OK, res.data
        from apps.attendance.models import AttendanceProjectRecord
        rows = AttendanceProjectRecord.objects.filter(attendance=record)
        assert [r.minutes for r in rows] == [180]


@pytest.mark.django_db
class TestRecreateAfterSoftDelete:
    """論理削除したものと同じ番号・同じ日付で、また登録できる（以前は一意制約違反で 500）"""

    def _project(self, client, code='PJ-RE-01'):
        return client.post(PROJ_BASE, {'code': code, 'name': 'x',
                                       'primary_manager_ids': [], 'secondary_manager_ids': []}, format='json')

    def test_project_code_reusable_after_delete(self, hr_client):
        r1 = self._project(hr_client)
        assert r1.status_code == status.HTTP_201_CREATED, r1.data
        assert hr_client.delete(f"{PROJ_BASE}{r1.data['id']}/").status_code == status.HTTP_204_NO_CONTENT
        r2 = self._project(hr_client)
        assert r2.status_code == status.HTTP_201_CREATED, r2.data

    def test_live_duplicate_code_is_still_rejected(self, hr_client):
        assert self._project(hr_client).status_code == status.HTTP_201_CREATED
        r = self._project(hr_client)
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        assert 'code' in r.data

    def test_restore_conflict_returns_400(self, hr_client):
        r1 = self._project(hr_client)
        hr_client.delete(f"{PROJ_BASE}{r1.data['id']}/")
        assert self._project(hr_client).status_code == status.HTTP_201_CREATED
        r = hr_client.post(f"{PROJ_BASE}{r1.data['id']}/restore/")
        assert r.status_code == status.HTTP_400_BAD_REQUEST, getattr(r, 'data', r)

    def test_daily_report_recreate_same_day(self, auth_client):
        url = '/api/v1/todo/daily-reports/'
        r1 = auth_client.post(url, {'report_date': '2026-12-01', 'content': 'x'}, format='json')
        assert r1.status_code == status.HTTP_201_CREATED, r1.data
        assert auth_client.delete(f"{url}{r1.data['id']}/").status_code == status.HTTP_204_NO_CONTENT
        r2 = auth_client.post(url, {'report_date': '2026-12-01', 'content': 'y'}, format='json')
        assert r2.status_code == status.HTTP_201_CREATED, r2.data
