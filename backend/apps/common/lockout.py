"""
common/lockout.py
=================
ログイン連続失敗時のアカウントロック。

パスワードを総当たりで試す攻撃（ブルートフォース攻撃）への対策。
同じメールアドレスで短時間に何度もログインに失敗したら、しばらくログインを受け付けない。

ルール（回数や時間は settings.py の LOGIN_LOCK_* で変更できる）:
  - 15 分以内に 10 回連続で失敗 → 最後の失敗から 30 分間ロック
  - ロック中は、正しいパスワードでもログインできない
  - ログインに成功する、または管理者がロックを解除すると、失敗回数は 0 に戻る
  - 時間が経てばロックは自動で解ける

専用のテーブルは作らず、ログイン履歴（LoginLog）を数えて判定する。
「なぜロックされたか」がログイン履歴の画面でそのまま確認できる。

存在しないメールアドレスでも同じようにロックする。
「登録済みのアドレスだけロックされる」動きにすると、どのアドレスが登録済みかを
外部から調べる手がかりになってしまうため。
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import LoginLog

MAX_FAILURES   = getattr(settings, 'LOGIN_LOCK_MAX_FAILURES', 10)
WINDOW_MINUTES = getattr(settings, 'LOGIN_LOCK_WINDOW_MINUTES', 15)
LOCK_MINUTES   = getattr(settings, 'LOGIN_LOCK_MINUTES', 30)

# 失敗回数をリセットする出来事（成功・管理者による解除）
RESET_EVENTS = (LoginLog.Event.LOGIN, LoginLog.Event.UNLOCK)


def locked_until(email, now=None):
    """
    このメールアドレスがロック中なら、ロックが解ける日時を返す。ロックされていなければ None。
    """
    email = (email or '').strip()
    if not email:
        return None
    now = now or timezone.now()
    logs = LoginLog.objects.filter(email__iexact=email)

    # 最後に「成功」または「解除」した時刻より後の失敗だけを数える
    last_reset = (
        logs.filter(event__in=RESET_EVENTS).order_by('-timestamp')
        .values_list('timestamp', flat=True).first()
    )
    failures = logs.filter(event=LoginLog.Event.FAILED)
    if last_reset:
        failures = failures.filter(timestamp__gt=last_reset)

    # 新しい順に MAX_FAILURES 件だけ取り出す
    recent = list(failures.order_by('-timestamp').values_list('timestamp', flat=True)[:MAX_FAILURES])
    if len(recent) < MAX_FAILURES:
        return None                       # まだ規定の回数に達していない

    newest, oldest = recent[0], recent[-1]
    if newest - oldest > timedelta(minutes=WINDOW_MINUTES):
        return None                       # 失敗の間隔が空いている（連続失敗ではない）

    until = newest + timedelta(minutes=LOCK_MINUTES)
    return until if until > now else None  # 期限を過ぎていれば自動で解除済み


def remaining_minutes(until, now=None):
    """ロック解除までの残り時間（分。切り上げ）。利用者へのメッセージ用。"""
    seconds = (until - (now or timezone.now())).total_seconds()
    return max(1, int((seconds + 59) // 60))


def locked_accounts(now=None):
    """
    現在ロック中のアカウント一覧（管理者画面用）。

    直近に失敗があったメールアドレスだけを候補にして、1 件ずつ判定する。
    """
    now = now or timezone.now()
    since = now - timedelta(minutes=LOCK_MINUTES)
    candidates = (
        LoginLog.objects.filter(event=LoginLog.Event.FAILED, timestamp__gte=since)
        .values_list('email', flat=True).distinct()
    )
    result, seen = [], set()
    for email in candidates:
        key = email.lower()
        if key in seen:
            continue
        seen.add(key)
        until = locked_until(email, now)
        if until:
            result.append({'email': email, 'locked_until': until, 'remaining_minutes': remaining_minutes(until, now)})
    return sorted(result, key=lambda r: r['locked_until'], reverse=True)
