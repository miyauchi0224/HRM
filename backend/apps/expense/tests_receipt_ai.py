"""
expense/tests_receipt_ai.py
===========================
領収書読み取り API（POST /api/v1/expense/receipt-read/）のテスト。

実際の AI API は呼ばない。anthropic.Anthropic をモック（偽物）に差し替える。
"""
import io
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import anthropic
import httpx
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework import status

from apps.ai_assistant import services
from apps.expense.models import ExpenseRequest
from apps.expense.receipt_ai import MAX_RECEIPT_BYTES, normalize_receipt
from conftest import AccountItemFactory, CustomerUserFactory

URL = '/api/v1/expense/receipt-read/'


# ── テスト用の部品 ────────────────────────────────────────────────
def make_image_file(fmt='PNG', name='receipt.png', content_type='image/png'):
    """Pillow で小さな画像を作り、アップロードファイルとして返す"""
    buf = io.BytesIO()
    Image.new('RGB', (8, 8), color='white').save(buf, format=fmt)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=content_type)


def make_pdf_file():
    return SimpleUploadedFile('receipt.pdf', b'%PDF-1.4\n%dummy\n', content_type='application/pdf')


def ai_payload(**overrides):
    """AI が返す JSON（正常系）の雛形"""
    payload = {
        'is_receipt': True,
        'not_receipt_reason': None,
        'expense_date': date.today().isoformat(),
        'amount': 1320,
        'vendor': 'カフェ・テスト 新宿店',
        'summary': '打ち合わせ時の飲食代',
        'expense_type': 'general',
        'account_item_code': 'AC-MEET',
        'invoice_number': 'T1234567890123',
        'confidence': 'high',
        'notes': [],
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def fake_anthropic():
    """
    anthropic.Anthropic を偽物に差し替えるフィクスチャ。
    fake_anthropic.set(...) で AI の応答を、fake_anthropic.fail(...) で例外を設定する。
    """
    with patch.object(services.anthropic, 'Anthropic') as fake_class:
        client = MagicMock()
        fake_class.return_value = client

        def set_response(payload, stop_reason='end_turn'):
            text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
            client.messages.create.return_value = SimpleNamespace(
                content=[SimpleNamespace(type='text', text=text)], stop_reason=stop_reason,
            )

        def set_failure(exc):
            client.messages.create.side_effect = exc

        client.set = set_response
        client.fail = set_failure
        yield client


@pytest.fixture
def ai_user_client(auth_client, employee_user):
    """Anthropic の API キーを登録済みの社員としてログインしたクライアント"""
    user = employee_user.user
    user.anthropic_api_key = 'sk-ant-test-key'
    user.save()
    return auth_client


@pytest.fixture
def account_item(db):
    return AccountItemFactory(code='AC-MEET', name='会議費', category='entertainment')


# ── API のテスト ─────────────────────────────────────────────────
@pytest.mark.django_db
class TestReceiptReadAPI:
    def test_success_returns_validated_candidates(self, ai_user_client, fake_anthropic, account_item):
        fake_anthropic.set(ai_payload())
        res = ai_user_client.post(URL, {'file': make_image_file()}, format='multipart')

        assert res.status_code == status.HTTP_200_OK
        assert res.data['is_ai_generated'] is True
        fields = res.data['fields']
        assert fields['amount'] == 1320
        assert fields['expense_date'] == date.today().isoformat()
        assert fields['vendor'] == 'カフェ・テスト 新宿店'
        assert fields['expense_type'] == 'general'
        assert fields['account_item'] == {'id': str(account_item.id), 'code': 'AC-MEET', 'name': '会議費'}
        assert fields['invoice_number'] == 'T1234567890123'
        assert res.data['unreadable'] == []
        assert 'カフェ・テスト 新宿店' in res.data['description']
        assert 'T1234567890123' in res.data['description']

    def test_does_not_save_expense_request(self, ai_user_client, fake_anthropic, account_item):
        """読み取りだけでは経費申請が作られない（保存はユーザー確認後）"""
        fake_anthropic.set(ai_payload())
        ai_user_client.post(URL, {'file': make_image_file()}, format='multipart')
        assert ExpenseRequest.objects.count() == 0

    def test_image_is_sent_as_image_block_with_detected_media_type(
        self, ai_user_client, fake_anthropic, account_item,
    ):
        """申告された Content-Type ではなく、中身から判定した形式で送る"""
        fake_anthropic.set(ai_payload())
        # 中身は JPEG だが、ブラウザは image/png と申告しているケース
        upload = make_image_file(fmt='JPEG', name='r.png', content_type='image/png')
        ai_user_client.post(URL, {'file': upload}, format='multipart')

        content = fake_anthropic.messages.create.call_args.kwargs['messages'][0]['content']
        assert content[0]['type'] == 'image'
        assert content[0]['source']['media_type'] == 'image/jpeg'
        assert content[1]['type'] == 'text'
        # 勘定科目の選択肢がプロンプトに入っている
        assert 'AC-MEET' in fake_anthropic.messages.create.call_args.kwargs['system']

    def test_pdf_is_sent_as_document_block(self, ai_user_client, fake_anthropic, account_item):
        fake_anthropic.set(ai_payload())
        res = ai_user_client.post(URL, {'file': make_pdf_file()}, format='multipart')
        assert res.status_code == status.HTTP_200_OK
        content = fake_anthropic.messages.create.call_args.kwargs['messages'][0]['content']
        assert content[0]['type'] == 'document'
        assert content[0]['source']['media_type'] == 'application/pdf'

    def test_invalid_values_become_null(self, ai_user_client, fake_anthropic, account_item):
        """検証に通らない項目は null になり、unreadable に載る"""
        fake_anthropic.set(ai_payload(
            expense_date='令和8年12月1日',     # YYYY-MM-DD ではない
            amount=-500,                       # 正の整数ではない
            expense_type='entertainment',      # 選択肢に無い値
            account_item_code='NOT-EXIST',     # 実在しないコード
            invoice_number='T12345',           # 桁数不足
        ))
        res = ai_user_client.post(URL, {'file': make_image_file()}, format='multipart')

        assert res.status_code == status.HTTP_200_OK
        fields = res.data['fields']
        assert fields['expense_date'] is None
        assert fields['amount'] is None
        assert fields['expense_type'] is None
        assert fields['account_item'] is None
        assert fields['invoice_number'] is None
        unreadable = {item['field'] for item in res.data['unreadable']}
        assert unreadable == {'expense_date', 'amount', 'expense_type', 'account_item'}
        assert any('インボイス' in w for w in res.data['warnings'])

    def test_not_receipt_returns_422(self, ai_user_client, fake_anthropic):
        fake_anthropic.set(ai_payload(is_receipt=False, not_receipt_reason='風景写真'))
        res = ai_user_client.post(URL, {'file': make_image_file()}, format='multipart')
        assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        assert res.data['code'] == 'not_receipt'

    def test_broken_json_returns_error(self, ai_user_client, fake_anthropic):
        fake_anthropic.set('{"amount": 1320, "vendor": ')
        res = ai_user_client.post(URL, {'file': make_image_file()}, format='multipart')
        assert res.status_code == status.HTTP_502_BAD_GATEWAY
        assert res.data['code'] == 'invalid_response'

    def test_api_error_returns_safe_message(self, ai_user_client, fake_anthropic):
        request = httpx.Request('POST', 'https://api.anthropic.com/v1/messages')
        fake_anthropic.fail(anthropic.AuthenticationError(
            message='invalid x-api-key sk-ant-test-key',
            response=httpx.Response(401, request=request), body=None,
        ))
        res = ai_user_client.post(URL, {'file': make_image_file()}, format='multipart')
        assert res.status_code == status.HTTP_400_BAD_REQUEST   # 401 にはしない
        assert res.data['code'] == 'api_key_invalid'
        assert 'sk-ant' not in res.data['error']

    def test_missing_api_key(self, auth_client, fake_anthropic):
        """API キー未登録 → 設定画面への案内。AI は呼ばれない"""
        res = auth_client.post(URL, {'file': make_image_file()}, format='multipart')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['code'] == 'api_key_missing'
        assert '設定画面で API キーを登録してください' in res.data['error']
        fake_anthropic.messages.create.assert_not_called()

    def test_openai_provider_user_gets_guidance(self, auth_client, employee_user, fake_anthropic):
        user = employee_user.user
        user.ai_provider = 'openai'
        user.openai_api_key = 'sk-openai-test'
        user.save()
        res = auth_client.post(URL, {'file': make_image_file()}, format='multipart')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['code'] == 'provider_not_supported'
        fake_anthropic.messages.create.assert_not_called()


@pytest.mark.django_db
class TestReceiptFileValidation:
    def test_no_file(self, ai_user_client, fake_anthropic):
        res = ai_user_client.post(URL, {}, format='multipart')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['code'] == 'file_missing'

    def test_unsupported_type(self, ai_user_client, fake_anthropic):
        upload = SimpleUploadedFile('memo.txt', b'hello', content_type='text/plain')
        res = ai_user_client.post(URL, {'file': upload}, format='multipart')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['code'] == 'unsupported_file_type'
        fake_anthropic.messages.create.assert_not_called()

    def test_fake_image_extension_is_rejected(self, ai_user_client, fake_anthropic):
        """拡張子と Content-Type だけ画像で、中身が画像ではないファイル"""
        upload = SimpleUploadedFile('receipt.png', b'not an image at all', content_type='image/png')
        res = ai_user_client.post(URL, {'file': upload}, format='multipart')
        assert res.data['code'] == 'unsupported_file_type'

    def test_gif_is_rejected(self, ai_user_client, fake_anthropic):
        upload = make_image_file(fmt='GIF', name='r.gif', content_type='image/gif')
        res = ai_user_client.post(URL, {'file': upload}, format='multipart')
        assert res.data['code'] == 'unsupported_file_type'

    def test_too_large(self, ai_user_client, fake_anthropic):
        upload = SimpleUploadedFile('big.pdf', b'%PDF-' + b'0' * MAX_RECEIPT_BYTES,
                                    content_type='application/pdf')
        res = ai_user_client.post(URL, {'file': upload}, format='multipart')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data['code'] == 'file_too_large'
        fake_anthropic.messages.create.assert_not_called()


@pytest.mark.django_db
class TestReceiptReadPermission:
    def test_unauthenticated_returns_401(self, api_client):
        res = api_client.post(URL, {'file': make_image_file()}, format='multipart')
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    def test_customer_forbidden(self, api_client):
        api_client.force_authenticate(user=CustomerUserFactory())
        res = api_client.post(URL, {'file': make_image_file()}, format='multipart')
        assert res.status_code == status.HTTP_403_FORBIDDEN


# ── 検証ロジック単体のテスト（DB 不要）────────────────────────────
class TestNormalizeReceipt:
    TODAY = date(2026, 12, 18)

    def normalize(self, **overrides):
        return normalize_receipt(ai_payload(expense_date='2026-12-01', **overrides), [], today=self.TODAY)

    def test_future_date_is_kept_with_warning(self):
        result = normalize_receipt(ai_payload(expense_date='2027-01-05'), [], today=self.TODAY)
        assert result['fields']['expense_date'] == '2027-01-05'
        assert any('未来' in w for w in result['warnings'])

    @pytest.mark.parametrize('amount', [0, -1, 12.5, '1320', True, None, 3_000_000_000])
    def test_non_positive_integer_amount_is_null(self, amount):
        assert self.normalize(amount=amount)['fields']['amount'] is None

    def test_invoice_number_is_normalized(self):
        """全角・ハイフン入りでも T+13桁にそろえる"""
        result = self.normalize(invoice_number='Ｔ1234-5678-90123')
        assert result['fields']['invoice_number'] == 'T1234567890123'

    def test_missing_invoice_number_is_not_reported_unreadable(self):
        result = self.normalize(invoice_number=None)
        assert all(item['field'] != 'invoice_number' for item in result['unreadable'])

    def test_unknown_confidence_falls_back_to_low(self):
        assert self.normalize(confidence='very high')['confidence'] == 'low'

    def test_notes_are_limited_and_only_strings(self):
        result = self.normalize(notes=['金額が不鮮明', 123, '', 'a', 'b', 'c', 'd', 'e'])
        assert '金額が不鮮明' in result['warnings']
        assert 123 not in result['warnings']
        assert len(result['warnings']) <= 5
