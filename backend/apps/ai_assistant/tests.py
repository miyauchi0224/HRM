"""
ai_assistant/tests.py
=====================
AI 共通ヘルパー（services.py）のテスト。

実際の AI API は呼ばない。anthropic.Anthropic を unittest.mock で
偽物（モック）に差し替えて、成功・壊れた JSON・API エラー・キー未登録を確認する。
"""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import anthropic
import httpx
import pytest

from apps.ai_assistant import services
from apps.ai_assistant.services import (
    AIServiceError, call_claude_json, get_user_anthropic_client, parse_json_object,
)
from conftest import UserFactory

SCHEMA = {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': False}


def make_message(text, stop_reason='end_turn', with_thinking=False):
    """Claude の応答オブジェクトの偽物を作る"""
    content = []
    if with_thinking:
        # 新しいモデルは text の前に thinking（思考）ブロックを返すことがある
        content.append(SimpleNamespace(type='thinking', thinking=''))
    content.append(SimpleNamespace(type='text', text=text))
    return SimpleNamespace(content=content, stop_reason=stop_reason)


def make_client(text=None, stop_reason='end_turn', side_effect=None, with_thinking=False):
    """messages.create が決まった応答（または例外）を返す偽クライアント"""
    client = MagicMock()
    if side_effect is not None:
        client.messages.create.side_effect = side_effect
    else:
        client.messages.create.return_value = make_message(text, stop_reason, with_thinking)
    return client


def make_api_error(error_class, status_code):
    """anthropic の HTTP エラー例外を作る（本物と同じクラスを使う）"""
    request = httpx.Request('POST', 'https://api.anthropic.com/v1/messages')
    response = httpx.Response(status_code, request=request)
    return error_class(message='secret detail that must not leak', response=response, body=None)


class TestParseJsonObject:
    def test_plain_json(self):
        assert parse_json_object('{"a": 1}') == {'a': 1}

    def test_code_fence_is_removed(self):
        assert parse_json_object('```json\n{"a": 1}\n```') == {'a': 1}

    @pytest.mark.parametrize('text', ['', 'これはJSONではありません', '{"a": ', '[1, 2]', '"text"'])
    def test_broken_json_raises(self, text):
        with pytest.raises(AIServiceError) as exc:
            parse_json_object(text)
        assert exc.value.code == 'invalid_response'


@pytest.mark.django_db
class TestGetUserAnthropicClient:
    def test_missing_key_raises_with_settings_guidance(self):
        user = UserFactory(anthropic_api_key='')
        with pytest.raises(AIServiceError) as exc:
            get_user_anthropic_client(user)
        assert exc.value.code == 'api_key_missing'
        assert '設定画面で API キーを登録してください' in exc.value.message
        assert exc.value.http_status == 400

    def test_server_common_key_is_not_used(self, settings):
        """サーバー共通キーがあっても、本人のキーが無ければ使わない"""
        settings.ANTHROPIC_API_KEY = 'sk-ant-server-common'
        user = UserFactory(anthropic_api_key='')
        with pytest.raises(AIServiceError) as exc:
            get_user_anthropic_client(user)
        assert exc.value.code == 'api_key_missing'

    def test_openai_provider_is_not_supported(self):
        user = UserFactory(anthropic_api_key='sk-ant-x', openai_api_key='sk-x', ai_provider='openai')
        with pytest.raises(AIServiceError) as exc:
            get_user_anthropic_client(user)
        assert exc.value.code == 'provider_not_supported'
        assert 'Anthropic' in exc.value.message

    def test_uses_users_own_key(self):
        user = UserFactory(anthropic_api_key='sk-ant-user-key')
        with patch.object(services.anthropic, 'Anthropic') as fake_class:
            client = get_user_anthropic_client(user)
        fake_class.assert_called_once_with(api_key='sk-ant-user-key')
        assert client is fake_class.return_value


class TestCallClaudeJson:
    def test_success_returns_dict_and_sends_structured_output_config(self):
        client = make_client(json.dumps({'ok': True}), with_thinking=True)
        result = call_claude_json(client, system='sys', content='hello', schema=SCHEMA)
        assert result == {'ok': True}

        kwargs = client.messages.create.call_args.kwargs
        assert kwargs['model'] == services.DEFAULT_DOCUMENT_MODEL
        assert kwargs['system'] == 'sys'
        assert kwargs['messages'] == [{'role': 'user', 'content': 'hello'}]
        # 構造化出力の指定が extra_body で送られていること
        assert kwargs['extra_body']['output_config']['format'] == {'type': 'json_schema', 'schema': SCHEMA}

    def test_model_can_be_overridden_by_settings(self, settings):
        settings.AI_DOCUMENT_MODEL = 'claude-haiku-5-5'
        client = make_client('{}')
        call_claude_json(client, system='s', content='c', schema=SCHEMA)
        assert client.messages.create.call_args.kwargs['model'] == 'claude-haiku-5-5'

    def test_broken_json_raises_invalid_response(self):
        client = make_client('{"amount": 12')
        with pytest.raises(AIServiceError) as exc:
            call_claude_json(client, system='s', content='c', schema=SCHEMA)
        assert exc.value.code == 'invalid_response'

    def test_max_tokens_stop_raises(self):
        client = make_client('{"a": 1}', stop_reason='max_tokens')
        with pytest.raises(AIServiceError) as exc:
            call_claude_json(client, system='s', content='c', schema=SCHEMA)
        assert exc.value.code == 'truncated_response'

    def test_refusal_raises(self):
        client = make_client('', stop_reason='refusal')
        with pytest.raises(AIServiceError) as exc:
            call_claude_json(client, system='s', content='c', schema=SCHEMA)
        assert exc.value.code == 'refused'

    @pytest.mark.parametrize('error_class,status_code,expected_code,expected_http', [
        (anthropic.AuthenticationError,   401, 'api_key_invalid',   400),
        (anthropic.PermissionDeniedError, 403, 'api_key_forbidden', 400),
        (anthropic.RateLimitError,        429, 'rate_limited',      503),
        (anthropic.BadRequestError,       400, 'bad_request',       400),
        (anthropic.InternalServerError,   500, 'api_error',         502),
    ])
    def test_api_errors_are_mapped_without_leaking_details(
        self, error_class, status_code, expected_code, expected_http,
    ):
        client = make_client(side_effect=make_api_error(error_class, status_code))
        with pytest.raises(AIServiceError) as exc:
            call_claude_json(client, system='s', content='c', schema=SCHEMA)
        assert exc.value.code == expected_code
        assert exc.value.http_status == expected_http
        # 401 はフロントが「ログイン切れ」と解釈するので返さない
        assert exc.value.http_status != 401
        # API 側のエラー本文を画面向けメッセージに混ぜない
        assert 'secret detail' not in exc.value.message

    def test_connection_error_is_mapped(self):
        request = httpx.Request('POST', 'https://api.anthropic.com/v1/messages')
        client = make_client(side_effect=anthropic.APIConnectionError(request=request))
        with pytest.raises(AIServiceError) as exc:
            call_claude_json(client, system='s', content='c', schema=SCHEMA)
        assert exc.value.code == 'connection_error'

    def test_timeout_is_mapped(self):
        request = httpx.Request('POST', 'https://api.anthropic.com/v1/messages')
        client = make_client(side_effect=anthropic.APITimeoutError(request=request))
        with pytest.raises(AIServiceError) as exc:
            call_claude_json(client, system='s', content='c', schema=SCHEMA)
        assert exc.value.code == 'timeout'
