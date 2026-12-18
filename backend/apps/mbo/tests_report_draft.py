"""
mbo/tests_report_draft.py
=========================
「日報から月報の下書き作成」API（POST /api/v1/mbo/report-draft/）のテスト。

実際の AI API は呼ばない。anthropic.Anthropic をモック（偽物）に差し替える。
"""
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import anthropic
import factory
import httpx
import pytest
from rest_framework import status

from apps.ai_assistant import services
from apps.attendance.models import AttendanceProjectRecord
from apps.mbo.models import MBOReport
from apps.mbo.report_draft_ai import MAX_CONTENT_CHARS
from conftest import (
    AttendanceRecordFactory, CustomerUserFactory, EmployeeFactory,
    MBOGoalFactory, ProjectFactory, TodoItemFactory,
)

URL = '/api/v1/mbo/report-draft/'
MONTH = '2026-11'


class TodoDailyReportFactory(factory.django.DjangoModelFactory):
    """日報（todo アプリ）のファクトリー。共通の conftest に無いのでここで定義する"""
    class Meta:
        model = 'todo.DailyReport'

    employee    = factory.SubFactory(EmployeeFactory)
    report_date = date(2026, 11, 2)
    content     = '顧客向け提案資料の作成'
    status      = 'submitted'


def ai_payload(**overrides):
    payload = {
        'action_content':   '提案資料の作成とレビュー対応に取り組みました。',
        'result':           '資料の初版が完成しました。',
        'next_month_issue': '顧客レビューの指摘事項に対応します。',
        'notes':            ['成果の数値が日報に無いため追記してください'],
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def fake_anthropic():
    """anthropic.Anthropic を偽物に差し替える。set(...) で応答、fail(...) で例外を設定"""
    with patch.object(services.anthropic, 'Anthropic') as fake_class:
        client = MagicMock()
        fake_class.return_value = client

        def set_response(payload, stop_reason='end_turn'):
            text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
            client.messages.create.return_value = SimpleNamespace(
                content=[SimpleNamespace(type='text', text=text)], stop_reason=stop_reason,
            )

        client.set = set_response
        client.fail = lambda exc: setattr(client.messages.create, 'side_effect', exc)
        yield client


@pytest.fixture
def ai_user_client(auth_client, employee_user):
    """Anthropic の API キーを登録済みの社員としてログインしたクライアント"""
    user = employee_user.user
    user.anthropic_api_key = 'sk-ant-test-key'
    user.save()
    return auth_client


def sent_prompt(fake_client) -> str:
    """偽クライアントに渡された user メッセージ本文を取り出す"""
    return fake_client.messages.create.call_args.kwargs['messages'][0]['content']


@pytest.mark.django_db
class TestMonthlyReportDraftAPI:
    def test_success_returns_draft_matching_report_fields(self, ai_user_client, employee_user, fake_anthropic):
        TodoDailyReportFactory(employee=employee_user, report_date=date(2026, 11, 2))
        TodoDailyReportFactory(employee=employee_user, report_date=date(2026, 11, 3), content='レビュー対応')
        fake_anthropic.set(ai_payload())

        res = ai_user_client.post(URL, {'month': MONTH}, format='json')

        assert res.status_code == status.HTTP_200_OK
        assert res.data['is_ai_generated'] is True
        # 下書きのキーは MBOReport の入力欄と同じ
        assert set(res.data['draft']) == {'action_content', 'result', 'next_month_issue'}
        assert res.data['draft']['result'] == '資料の初版が完成しました。'
        assert res.data['notes'] == ['成果の数値が日報に無いため追記してください']
        assert res.data['source']['daily_report_count'] == 2
        assert res.data['source']['truncated'] is False

    def test_does_not_save_report(self, ai_user_client, employee_user, fake_anthropic):
        """下書き作成だけでは月報が保存されない"""
        TodoDailyReportFactory(employee=employee_user)
        fake_anthropic.set(ai_payload())
        ai_user_client.post(URL, {'month': MONTH}, format='json')
        assert MBOReport.objects.count() == 0

    def test_only_own_reports_of_target_month_are_sent(self, ai_user_client, employee_user, fake_anthropic):
        """他人の日報・別の月の日報は AI に渡さない"""
        TodoDailyReportFactory(employee=employee_user, report_date=date(2026, 11, 10), content='自分の11月の作業')
        TodoDailyReportFactory(employee=employee_user, report_date=date(2026, 10, 31), content='自分の10月の作業')
        TodoDailyReportFactory(employee=employee_user, report_date=date(2026, 12, 1), content='自分の12月の作業')
        other = EmployeeFactory()
        TodoDailyReportFactory(employee=other, report_date=date(2026, 11, 10), content='他人の機密作業')
        fake_anthropic.set(ai_payload())

        res = ai_user_client.post(URL, {'month': MONTH}, format='json')

        prompt = sent_prompt(fake_anthropic)
        assert '自分の11月の作業' in prompt
        assert '自分の10月の作業' not in prompt
        assert '自分の12月の作業' not in prompt
        assert '他人の機密作業' not in prompt
        assert res.data['source']['daily_report_count'] == 1

    def test_no_daily_reports_returns_error_without_calling_ai(self, ai_user_client, fake_anthropic):
        other = EmployeeFactory()
        TodoDailyReportFactory(employee=other)  # 他人の日報しか無い
        res = ai_user_client.post(URL, {'month': MONTH}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['code'] == 'no_daily_reports'
        fake_anthropic.messages.create.assert_not_called()

    def test_materials_include_goal_project_hours_and_todos(self, ai_user_client, employee_user, fake_anthropic):
        TodoDailyReportFactory(employee=employee_user)
        goal = MBOGoalFactory(employee=employee_user, title='提案力の強化', target_level='月2件の提案')
        project = ProjectFactory(code='PJ-TEST', name='基幹刷新')
        attendance = AttendanceRecordFactory(employee=employee_user, date=date(2026, 11, 4))
        AttendanceProjectRecord.objects.create(attendance=attendance, project=project, minutes=90)
        # 他人の作業時間は集計に入らない
        other_att = AttendanceRecordFactory(employee=EmployeeFactory(), date=date(2026, 11, 4))
        AttendanceProjectRecord.objects.create(attendance=other_att, project=project, minutes=600)
        TodoItemFactory(employee=employee_user, title='未完了のタスク', status='in_progress')
        fake_anthropic.set(ai_payload())

        res = ai_user_client.post(URL, {'month': MONTH, 'goal_id': str(goal.id)}, format='json')

        assert res.status_code == status.HTTP_200_OK
        prompt = sent_prompt(fake_anthropic)
        assert '提案力の強化' in prompt
        assert 'PJ-TEST' in prompt and '1.5時間' in prompt
        assert '未完了のタスク' in prompt
        assert res.data['source']['project_hours'] == [{'code': 'PJ-TEST', 'name': '基幹刷新', 'hours': 1.5}]
        assert res.data['source']['goal_title'] == '提案力の強化'

    def test_long_reports_are_truncated_and_notified(self, ai_user_client, employee_user, fake_anthropic):
        long_text = 'あ' * (MAX_CONTENT_CHARS + 500)
        TodoDailyReportFactory(employee=employee_user, content=long_text)
        fake_anthropic.set(ai_payload())

        res = ai_user_client.post(URL, {'month': MONTH}, format='json')

        assert res.data['source']['truncated'] is True
        assert '省略' in res.data['source']['truncated_notice']
        assert long_text not in sent_prompt(fake_anthropic)

    def test_other_persons_goal_is_not_found(self, ai_user_client, employee_user, fake_anthropic):
        TodoDailyReportFactory(employee=employee_user)
        others_goal = MBOGoalFactory()
        res = ai_user_client.post(URL, {'month': MONTH, 'goal_id': str(others_goal.id)}, format='json')
        assert res.status_code == status.HTTP_404_NOT_FOUND
        fake_anthropic.messages.create.assert_not_called()

    def test_malformed_goal_id_is_not_found(self, ai_user_client, employee_user, fake_anthropic):
        TodoDailyReportFactory(employee=employee_user)
        res = ai_user_client.post(URL, {'month': MONTH, 'goal_id': 'not-a-uuid'}, format='json')
        assert res.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.parametrize('month', ['', '2026/11', '2026-13', '202611', None])
    def test_invalid_month(self, ai_user_client, fake_anthropic, month):
        res = ai_user_client.post(URL, {'month': month}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['code'] == 'invalid_month'

    def test_broken_json_returns_error(self, ai_user_client, employee_user, fake_anthropic):
        TodoDailyReportFactory(employee=employee_user)
        fake_anthropic.set('月報の下書きは以下のとおりです: {')
        res = ai_user_client.post(URL, {'month': MONTH}, format='json')
        assert res.status_code == status.HTTP_502_BAD_GATEWAY
        assert res.data['code'] == 'invalid_response'

    def test_wrong_types_in_response_are_rejected(self, ai_user_client, employee_user, fake_anthropic):
        """3 欄とも文字列でない応答は下書きとして使わない"""
        TodoDailyReportFactory(employee=employee_user)
        fake_anthropic.set({'action_content': None, 'result': 123, 'next_month_issue': [], 'notes': 'x'})
        res = ai_user_client.post(URL, {'month': MONTH}, format='json')
        assert res.status_code == status.HTTP_502_BAD_GATEWAY
        assert res.data['code'] == 'invalid_response'

    def test_api_error_returns_safe_message(self, ai_user_client, employee_user, fake_anthropic):
        TodoDailyReportFactory(employee=employee_user, content='社外秘の作業内容')
        request = httpx.Request('POST', 'https://api.anthropic.com/v1/messages')
        fake_anthropic.fail(anthropic.RateLimitError(
            message='rate limit: 社外秘の作業内容', response=httpx.Response(429, request=request), body=None,
        ))
        res = ai_user_client.post(URL, {'month': MONTH}, format='json')
        assert res.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert res.data['code'] == 'rate_limited'
        assert '社外秘' not in res.data['error']

    def test_missing_api_key(self, auth_client, employee_user, fake_anthropic):
        TodoDailyReportFactory(employee=employee_user)
        res = auth_client.post(URL, {'month': MONTH}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['code'] == 'api_key_missing'
        assert '設定画面で API キーを登録してください' in res.data['error']
        fake_anthropic.messages.create.assert_not_called()


@pytest.mark.django_db
class TestMonthlyReportDraftPermission:
    def test_unauthenticated_returns_401(self, api_client):
        res = api_client.post(URL, {'month': MONTH}, format='json')
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    def test_customer_forbidden(self, api_client):
        api_client.force_authenticate(user=CustomerUserFactory())
        res = api_client.post(URL, {'month': MONTH}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN
