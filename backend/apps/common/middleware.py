"""
common/middleware.py
====================
RequestLogMiddleware — すべての API リクエストを横断的に扱うミドルウェア。

ミドルウェア（middleware）= すべてのリクエストが必ず通る「関所」。
ここに書いた処理は、個々の画面（ビュー）を書き換えなくても全機能に効く。

このミドルウェアの役割は 2 つ:

  1. 処理中のリクエストを覚えておく
     → signals.py が「いま誰が操作しているか」を知って AuditLog に記録できるようにする。
     （contextvars = リクエストごとに独立した値を持てる入れ物。同時アクセスでも混ざらない）

  2. API リクエストを AccessLog に 1 件ずつ記録する
     → 「誰が・いつ・どの機能に・何をしたか」を管理者が後から確認できるようにする。
"""
import logging
import time
from contextvars import ContextVar

logger = logging.getLogger(__name__)

# 処理中のリクエストを入れておく変数（リクエストが終わったら空に戻す）
_current_request = ContextVar('current_request', default=None)


def get_current_request():
    """処理中の HttpRequest を返す。リクエストの外（バッチ処理・シェルなど）では None。"""
    return _current_request.get()


def get_current_user():
    """
    処理中のリクエストのログインユーザーを返す。未ログイン・リクエスト外では None。

    このアプリは JWT 認証（DRF がビューの中で認証する方式）なので、ミドルウェアの時点では
    まだユーザーが決まっていない。DRF は認証が済むと元の HttpRequest にも user をセットするため、
    「必要になった時点で request.user を読む」ことで正しいユーザーが取れる。
    """
    request = _current_request.get()
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        return user
    return None


# ── AccessLog に記録しないリクエスト ──
# 人の操作ではないもの・高頻度で自動的に飛ぶものを除外して、ログが埋もれないようにする
SKIP_PREFIXES = (
    '/api/v1/health/',        # 死活監視
    '/api/schema/',           # API 仕様書
    '/api/docs/',
    '/api/v1/auth/refresh/',  # トークンの自動更新
    '/api/v1/auth/login/',    # ログインは LoginLog に記録する
    '/api/v1/auth/logout/',
)
# 画面が数秒おきに自動で再取得する API（閲覧のみ除外。投稿などの操作は記録する）
SKIP_GET_PREFIXES = (
    '/api/v1/chat/',
    '/api/v1/system-logs/',   # 管理者がログ画面を見る操作でログが増え続けるのを防ぐ
)


def should_log(method, path):
    """このリクエストを AccessLog に記録するか。"""
    if not path.startswith('/api/'):
        return False          # 管理サイト・静的ファイルなどは対象外
    if method in ('OPTIONS', 'HEAD'):
        return False          # ブラウザが自動で送る確認用リクエスト
    if path.startswith(SKIP_PREFIXES):
        return False
    if method == 'GET' and path.startswith(SKIP_GET_PREFIXES):
        return False
    return True


def resource_of(path):
    """'/api/v1/attendance/clock-in/' → 'attendance'（どの機能への操作かを表す）"""
    parts = path.strip('/').split('/')
    return parts[2][:50] if len(parts) > 2 else ''


class RequestLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _current_request.set(request)
        started = time.monotonic()
        try:
            response = self.get_response(request)
            self._write_log(request, response.status_code, started)
            return response
        finally:
            # 例外が起きても必ず空に戻す（次のリクエストに前のユーザーが残らないように）
            _current_request.reset(token)

    def _write_log(self, request, status_code, started):
        if not should_log(request.method, request.path):
            return
        # ログの記録に失敗しても、本来の処理結果はそのまま返す
        try:
            from .models import AccessLog, _client_ip
            AccessLog.objects.create(
                user=get_current_user(),
                method=request.method,
                path=request.path[:500],   # クエリ文字列（?以降）は個人情報を含みうるので保存しない
                resource=resource_of(request.path),
                status_code=status_code,
                duration_ms=int((time.monotonic() - started) * 1000),
                ip_address=_client_ip(request),
            )
        except Exception:
            logger.exception('AccessLog の記録に失敗しました: %s %s', request.method, request.path)
