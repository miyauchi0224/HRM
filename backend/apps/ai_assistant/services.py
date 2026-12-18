"""
ai_assistant/services.py
========================
AI（Claude）を「JSON を返す部品」として安全に呼び出すための共通ヘルパー。

経費の領収書読み取り（apps/expense/receipt_ai.py）と
日報からの月報下書き（apps/mbo/report_draft_ai.py）の両方から使う。

設計のポイント（初心者向けメモ）:
  * API キーは「ログイン中のユーザーが設定画面で登録した自分のキー」だけを使う。
    サーバー共通キーには切り替えない（領収書や日報という個人・業務情報を、
    本人の同意＝本人のキー以外で外部に送らないため）。
  * AI の応答は「構造化出力（Structured Outputs: 決めた JSON の形で必ず返させる機能）」で
    受け取り、さらに呼び出し側で値を検証する。AI の出力をそのまま信用しない。
  * エラー時は、API キー・画像データ・本文がログや画面に出ないよう、
    例外の中身（str(e)）は返さず、あらかじめ用意した日本語メッセージだけを返す。
"""
import json
import logging

import anthropic
from django.conf import settings
from rest_framework import status

logger = logging.getLogger(__name__)

# 使用モデル。settings.py に AI_DOCUMENT_MODEL を定義すれば差し替えられる
# （例: 費用を抑えたい場合は 'claude-haiku-5-5'）。
DEFAULT_DOCUMENT_MODEL = 'claude-opus-5-5'

# 1 回の呼び出しの待ち時間の上限（秒）。画面を長時間待たせないための値。
REQUEST_TIMEOUT_SECONDS = 90.0


def get_document_model() -> str:
    """領収書読み取り・月報下書きで使うモデル ID を返す"""
    return getattr(settings, 'AI_DOCUMENT_MODEL', '') or DEFAULT_DOCUMENT_MODEL


class AIServiceError(Exception):
    """
    AI 呼び出しの失敗を表す例外。

    code        : フロントが分岐に使える短い識別子（例: 'api_key_missing'）
    message     : そのまま画面に出してよい日本語メッセージ
    http_status : API が返す HTTP ステータス
                  ※ 401 は使わない。フロントの共通処理が 401 を「ログイン切れ」と
                    みなしてログアウトさせてしまうため。
    """

    def __init__(self, code: str, message: str, http_status: int = status.HTTP_502_BAD_GATEWAY):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status

    def as_response_data(self) -> dict:
        """DRF の Response にそのまま渡せる dict を返す"""
        return {'error': self.message, 'code': self.code}


def get_user_anthropic_client(user):
    """
    ログインユーザー本人の Anthropic API キーでクライアントを作る。

    * キー未登録            → 「設定画面で API キーを登録してください」
    * OpenAI を選択している → この機能は Anthropic（Claude）のみ対応、と案内
    """
    provider = getattr(user, 'ai_provider', 'anthropic') or 'anthropic'
    if provider != 'anthropic':
        raise AIServiceError(
            'provider_not_supported',
            'この機能は Anthropic（Claude）のみ対応しています。'
            '設定画面で AI プロバイダーを Anthropic に切り替え、API キーを登録してください。',
            status.HTTP_400_BAD_REQUEST,
        )

    api_key = (getattr(user, 'anthropic_api_key', '') or '').strip()
    if not api_key:
        raise AIServiceError(
            'api_key_missing',
            'AI 機能を使うには、設定画面で API キーを登録してください。',
            status.HTTP_400_BAD_REQUEST,
        )
    return anthropic.Anthropic(api_key=api_key)


def _extract_text(message) -> str:
    """
    応答の content から text ブロックだけを取り出して連結する。
    （モデルによっては先頭に thinking＝思考ブロックが入るため、content[0] 決め打ちにしない）
    """
    parts = []
    for block in getattr(message, 'content', None) or []:
        if getattr(block, 'type', None) == 'text':
            parts.append(getattr(block, 'text', '') or '')
    return ''.join(parts).strip()


def parse_json_object(text: str) -> dict:
    """
    AI が返した文字列を JSON オブジェクト（dict）として読む。
    ```json ... ``` のようなコードフェンスで包まれていた場合は外して読む。
    読めなければ AIServiceError('invalid_response')。
    """
    cleaned = (text or '').strip()
    if cleaned.startswith('```'):
        # 先頭行（``` または ```json）と末尾の ``` を取り除く
        cleaned = cleaned.split('\n', 1)[1] if '\n' in cleaned else ''
        if cleaned.rstrip().endswith('```'):
            cleaned = cleaned.rstrip()[:-3]
    try:
        data = json.loads(cleaned)
    except (json.JSONDecodeError, TypeError):
        data = None
    if not isinstance(data, dict):
        raise AIServiceError(
            'invalid_response',
            'AI の応答を読み取れませんでした。もう一度お試しください。',
        )
    return data


def call_claude_json(client, *, system: str, content, schema: dict, max_tokens: int = 4096) -> dict:
    """
    Claude を 1 回呼び出し、schema（JSON Schema）に沿った dict を返す。

    content : user メッセージの content（文字列、または画像・文書ブロックのリスト）
    schema  : 返してほしい JSON の形。additionalProperties: false と required が必須。

    例外はすべて AIServiceError に変換する（画面向けの安全なメッセージ付き）。
    """
    try:
        message = client.messages.create(
            model=get_document_model(),
            max_tokens=max_tokens,
            system=system,
            messages=[{'role': 'user', 'content': content}],
            timeout=REQUEST_TIMEOUT_SECONDS,
            # output_config は新しい API 機能。requirements.txt の anthropic==0.40.0 には
            # 専用の引数がまだ無いため、extra_body（リクエスト本文に項目を足す SDK の機能）で送る。
            #   format : 構造化出力。指定した JSON Schema に合う JSON を必ず返させる
            #   effort : 推論の深さ。抽出・要約なので low（速く・安く）で十分
            extra_body={
                'output_config': {
                    'effort': 'low',
                    'format': {'type': 'json_schema', 'schema': schema},
                },
            },
        )
    # ── 具体的な例外から順に捕まえる（どの種類の失敗かを区別するため）──
    except anthropic.AuthenticationError:
        raise AIServiceError(
            'api_key_invalid',
            '登録されている API キーが無効です。設定画面で API キーを確認してください。',
            status.HTTP_400_BAD_REQUEST,
        )
    except anthropic.PermissionDeniedError:
        raise AIServiceError(
            'api_key_forbidden',
            'この API キーでは AI を利用できません。API キーの権限・契約状況を確認してください。',
            status.HTTP_400_BAD_REQUEST,
        )
    except anthropic.RateLimitError:
        raise AIServiceError(
            'rate_limited',
            'AI の利用が混み合っています（利用上限に達しました）。しばらく待ってからお試しください。',
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    except anthropic.BadRequestError as e:
        _log_api_error('bad_request', e)
        raise AIServiceError(
            'bad_request',
            'AI がこの内容を処理できませんでした。ファイルの形式・サイズを確認してください。',
            status.HTTP_400_BAD_REQUEST,
        )
    except anthropic.APITimeoutError:
        raise AIServiceError(
            'timeout',
            'AI の応答に時間がかかりすぎました。もう一度お試しください。',
            status.HTTP_504_GATEWAY_TIMEOUT,
        )
    except anthropic.APIConnectionError:
        raise AIServiceError(
            'connection_error',
            'AI サービスに接続できませんでした。ネットワークを確認してもう一度お試しください。',
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    except anthropic.APIStatusError as e:
        _log_api_error('api_error', e)
        raise AIServiceError(
            'api_error',
            'AI サービスでエラーが発生しました。時間をおいてもう一度お試しください。',
        )

    # ── 応答の終わり方を確認する ──
    stop_reason = getattr(message, 'stop_reason', None)
    if stop_reason == 'refusal':
        # refusal: AI が安全上の理由で応答を断ったとき
        raise AIServiceError(
            'refused',
            'AI がこの内容の処理を行いませんでした。手入力で作成してください。',
            status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    if stop_reason == 'max_tokens':
        # 出力が上限で途中切れ → JSON が壊れているので使わない
        raise AIServiceError(
            'truncated_response',
            'AI の応答が長すぎて途中で切れました。もう一度お試しください。',
        )

    return parse_json_object(_extract_text(message))


def _log_api_error(kind: str, exc) -> None:
    """
    調査用の最小限のログ。
    例外メッセージ本文は出さない（送信内容の一部が含まれる可能性があるため）。
    ステータスコードと request_id（Anthropic 側の問い合わせ番号）だけ残す。
    """
    logger.warning(
        'Claude API error kind=%s status=%s request_id=%s',
        kind, getattr(exc, 'status_code', None), getattr(exc, 'request_id', None),
    )
