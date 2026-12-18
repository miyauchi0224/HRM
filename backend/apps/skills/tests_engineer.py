"""
skills/tests_engineer.py
========================
資格の期限切れ通知（管理コマンド・API）と、技術者検索のテスト。
"""
import datetime
from datetime import timedelta

import pytest
from django.core.management import call_command
from rest_framework import status

from conftest import EmployeeFactory, ManagerEmployeeFactory, SkillFactory
from apps.notifications.models import Notification
from apps.skills import services
from apps.skills.models import SkillExpiryNotice

SKILL_BASE = '/api/v1/skills/'
SEARCH_URL = f'{SKILL_BASE}engineer-search/'
TODAY = datetime.date.today()


@pytest.mark.django_db
class TestExpiryStatus:
    @pytest.mark.parametrize('delta, expected', [
        (None, 'none'), (200, 'valid'), (90, 'expiring'), (0, 'expiring'), (-1, 'expired'),
    ])
    def test_expiry_status(self, delta, expected):
        expiry = None if delta is None else TODAY + timedelta(days=delta)
        skill = SkillFactory(expiry_date=expiry)
        assert skill.expiry_status == expected

    def test_serializer_returns_status(self, auth_client, employee_user):
        SkillFactory(employee=employee_user, expiry_date=TODAY - timedelta(days=3))
        res = auth_client.get(SKILL_BASE)
        row = res.data.get('results', res.data)[0]
        assert row['expiry_status'] == 'expired'
        assert row['days_until_expiry'] == -3

    def test_expiry_alert_get_does_not_send_notification(self, auth_client, employee_user):
        """一覧を見るだけでは通知を作らない（重複通知の防止）"""
        SkillFactory(employee=employee_user, expiry_date=TODAY + timedelta(days=10))
        auth_client.get(f'{SKILL_BASE}expiry-alert/')
        assert Notification.objects.count() == 0


@pytest.mark.django_db
class TestExpiryNotification:
    def _setup(self, days):
        manager = ManagerEmployeeFactory()
        emp = EmployeeFactory()
        emp.managers.add(manager)
        skill = SkillFactory(employee=emp, skill_name='技術士（建設部門）',
                             expiry_date=TODAY + timedelta(days=days))
        return manager, emp, skill

    def test_far_future_not_notified(self):
        self._setup(120)
        assert services.send_expiry_notifications()['notified_count'] == 0

    def test_stages_and_no_duplicates(self):
        manager, emp, skill = self._setup(80)
        # 90日前の段階
        result = services.send_expiry_notifications()
        assert result['notified_count'] == 1 and result['manager_count'] == 1
        assert Notification.objects.filter(user=emp.user, type='skill_expiry').count() == 1
        assert Notification.objects.filter(user=manager.user, type='skill_expiry').count() == 1
        # 同じ段階では再送しない
        services.send_expiry_notifications(today=TODAY + timedelta(days=1))
        assert Notification.objects.count() == 2
        # 30日前の段階
        services.send_expiry_notifications(today=TODAY + timedelta(days=55))
        assert Notification.objects.filter(user=emp.user).count() == 2
        # 期限切れ
        services.send_expiry_notifications(today=TODAY + timedelta(days=81))
        assert Notification.objects.filter(user=emp.user).count() == 3
        assert Notification.objects.filter(user=emp.user, title__contains='期限が切れました').exists()
        assert set(SkillExpiryNotice.objects.values_list('stage', flat=True)) == {'d90', 'd30', 'expired'}

    def test_renewed_expiry_is_notified_again(self):
        """資格を更新して有効期限が変わったら、新しい期限でまた通知する"""
        _m, emp, skill = self._setup(20)
        services.send_expiry_notifications()
        skill.expiry_date = TODAY + timedelta(days=25)
        skill.save()
        services.send_expiry_notifications()
        assert Notification.objects.filter(user=emp.user).count() == 2

    def test_retired_employee_not_notified(self):
        emp = EmployeeFactory(retire_date=TODAY - timedelta(days=1))
        SkillFactory(employee=emp, expiry_date=TODAY + timedelta(days=5))
        assert services.send_expiry_notifications()['notified_count'] == 0

    def test_management_command(self):
        _m, emp, _s = self._setup(10)
        call_command('notify_skill_expiry', '--dry-run')
        assert Notification.objects.count() == 0
        call_command('notify_skill_expiry')
        call_command('notify_skill_expiry')      # 2回実行しても重複しない
        assert Notification.objects.filter(user=emp.user).count() == 1

    def test_notify_api_hr_only(self, api_client, hr_client):
        self._setup(10)
        res = hr_client.post(f'{SKILL_BASE}notify-expiry/', {'dry_run': True}, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['notified_count'] == 1
        assert Notification.objects.count() == 0
        res = hr_client.post(f'{SKILL_BASE}notify-expiry/', {}, format='json')
        assert res.data['notified_count'] == 1
        assert Notification.objects.count() == 2     # 本人＋上司

        api_client.force_authenticate(user=ManagerEmployeeFactory().user)
        res = api_client.post(f'{SKILL_BASE}notify-expiry/', {}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestEngineerSearch:
    @pytest.fixture
    def data(self):
        """A: 技術士＋RCCM / B: 技術士のみ / C: RCCM（期限切れ）＋技術士補"""
        a = EmployeeFactory(last_name='青木', department='道路設計部')
        b = EmployeeFactory(last_name='馬場', department='河川部')
        c = EmployeeFactory(last_name='千葉', department='道路設計部')
        SkillFactory(employee=a, skill_name='技術士（建設部門）', category='certificate', level='総合技術監理')
        SkillFactory(employee=a, skill_name='RCCM（道路）', category='certificate', level='',
                     expiry_date=TODAY + timedelta(days=400))
        SkillFactory(employee=b, skill_name='技術士（上下水道部門）', category='certificate', level='')
        SkillFactory(employee=c, skill_name='RCCM（河川）', category='certificate', level='',
                     expiry_date=TODAY - timedelta(days=10))
        SkillFactory(employee=c, skill_name='技術士補', category='certificate', level='')
        SkillFactory(employee=c, skill_name='Python', category='language', level='上級')
        return a, b, c

    def _names(self, res):
        return sorted(r['employee_name'].split()[0] for r in res.data['results'])

    def test_requires_manager(self, auth_client):
        assert auth_client.get(SEARCH_URL).status_code == status.HTTP_403_FORBIDDEN
        assert auth_client.get(f'{SEARCH_URL}export/').status_code == status.HTTP_403_FORBIDDEN

    def test_partial_match(self, manager_client, data):
        res = manager_client.get(SEARCH_URL, {'skill_name': '技術士'})
        assert res.status_code == status.HTTP_200_OK
        assert self._names(res) == ['千葉', '青木', '馬場']

    def test_and_search(self, manager_client, data):
        """「技術士」かつ「RCCM」: カンマ区切りでも、パラメータの繰り返しでも同じ結果"""
        res = manager_client.get(SEARCH_URL, {'skill_name': '技術士,RCCM'})
        assert self._names(res) == ['千葉', '青木']
        res = manager_client.get(SEARCH_URL, {'skill_name': ['技術士', 'RCCM']})
        assert self._names(res) == ['千葉', '青木']
        res = manager_client.get(SEARCH_URL, {'skill_name': '技術士　rccm'})   # 全角空白・小文字
        assert self._names(res) == ['千葉', '青木']

    def test_valid_only_excludes_expired(self, manager_client, data):
        res = manager_client.get(SEARCH_URL, {'skill_name': '技術士,RCCM', 'valid_only': 'true'})
        assert self._names(res) == ['青木']

    def test_department_category_level(self, manager_client, data):
        res = manager_client.get(SEARCH_URL, {'skill_name': '技術士', 'department': '道路'})
        assert self._names(res) == ['千葉', '青木']
        res = manager_client.get(SEARCH_URL, {'category': 'language'})
        assert self._names(res) == ['千葉']
        res = manager_client.get(SEARCH_URL, {'skill_name': '技術士', 'level': '総合'})
        assert self._names(res) == ['青木']

    def test_result_groups_all_skills_per_employee(self, manager_client, data):
        res = manager_client.get(SEARCH_URL, {'skill_name': 'RCCM'})
        chiba = next(r for r in res.data['results'] if r['employee_name'].startswith('千葉'))
        assert len(chiba['skills']) == 3                 # 保有資格をすべて返す
        assert chiba['matched_count'] == 1
        assert chiba['skills'][0]['matched'] is True     # 一致した資格が先頭
        assert chiba['skills'][0]['expiry_status'] == 'expired'

    def test_retired_excluded(self, manager_client, data):
        a, _b, _c = data
        a.retire_date = TODAY - timedelta(days=1)
        a.save()
        res = manager_client.get(SEARCH_URL, {'skill_name': '技術士'})
        assert '青木' not in self._names(res)

    def test_export_csv_with_bom(self, manager_client, data):
        res = manager_client.get(f'{SEARCH_URL}export/', {'skill_name': '技術士,RCCM'})
        assert res.status_code == status.HTTP_200_OK
        assert res.content.startswith(b'\xef\xbb\xbf')     # BOM（Excel の文字化け防止）
        text = res.content.decode('utf-8-sig')
        assert '資格名' in text and '青木' in text and '馬場' not in text
