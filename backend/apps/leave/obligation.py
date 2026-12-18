"""
leave/obligation.py
===================
有給休暇の「年5日取得義務」の判定ロジック（サービス層＝画面やコマンドから共通で呼ぶ処理）。

労働基準法 第39条第7項:
    年10日以上の有給休暇が付与された労働者には、付与日（基準日）から 1 年以内に
    5 日を取得させる義務が会社にある。

このシステムでの扱い
--------------------
- 有給は年度（4月1日〜翌年3月31日）ごとに LeaveBalance へ付与する設計のため、
  基準日＝年度の開始日（4月1日）、期限＝年度末（翌年3月31日）とみなす。
- 取得済み日数は LeaveBalance.used_days を使う。
  （休暇申請の承認で加算・取消で減算される。半休は 0.5 日として数える）
- 判定の対象は「その年度の付与日数（繰越を除く）が 10 日以上」の社員。
"""
import datetime
from decimal import Decimal

from django.db.models import Q

from apps.notifications.models import Notification
from .models import LeaveBalance, LeaveObligationNotice

# ===== 判定の基準値（変更したいときはここだけ直す） =====
OBLIGATION_MIN_GRANTED = Decimal('10')   # この日数以上付与された人が対象
OBLIGATION_REQUIRED    = Decimal('5')    # 取得させる義務がある日数
FISCAL_START_MONTH     = 4               # 年度の開始月（4月）

# 状態（status）の表示名。並び順は「緊急な順」
STATUS_LABELS = {
    'danger':   '危険',
    'warning':  '要注意',
    'on_track': '順調',
    'achieved': '達成',
}
STATUS_ORDER = ['danger', 'warning', 'on_track', 'achieved']


def fiscal_year_of(day: datetime.date) -> int:
    """日付から年度を求める（例: 2027-02-10 → 2026 年度）"""
    return day.year if day.month >= FISCAL_START_MONTH else day.year - 1


def obligation_period(fiscal_year: int) -> tuple[datetime.date, datetime.date]:
    """年度から（基準日, 取得期限）を返す。例: 2026 → (2026-04-01, 2027-03-31)"""
    base     = datetime.date(fiscal_year, FISCAL_START_MONTH, 1)
    deadline = datetime.date(fiscal_year + 1, FISCAL_START_MONTH, 1) - datetime.timedelta(days=1)
    return base, deadline


def judge_status(shortage: Decimal, days_left: int) -> str:
    """
    不足日数と、期限までの残り日数から状態を決める。

    - achieved（達成）  : 不足なし（5日以上取得済み）
    - danger（危険）    : 残り30日以内（期限超過を含む）、または 残り90日以内で不足3日以上
    - warning（要注意） : 残り90日以内、または 残り180日以内で不足3日以上
    - on_track（順調）  : 上記以外（まだ期限まで余裕がある）
    """
    if shortage <= 0:
        return 'achieved'
    if days_left <= 30 or (days_left <= 90 and shortage >= 3):
        return 'danger'
    if days_left <= 90 or (days_left <= 180 and shortage >= 3):
        return 'warning'
    return 'on_track'


def build_row(balance: LeaveBalance, today: datetime.date | None = None) -> dict:
    """LeaveBalance 1 件から、年5日取得の判定結果（辞書）を作る"""
    today = today or datetime.date.today()
    base, deadline = obligation_period(balance.fiscal_year)
    taken     = balance.used_days
    shortage  = max(OBLIGATION_REQUIRED - taken, Decimal('0'))
    days_left = (deadline - today).days          # マイナスなら期限を過ぎている
    status    = judge_status(shortage, days_left)
    emp       = balance.employee
    return {
        'employee_id':     str(emp.id),
        'employee_number': emp.employee_number,
        'employee_name':   emp.full_name,
        'department':      emp.department,
        'fiscal_year':     balance.fiscal_year,
        'granted_days':    float(balance.granted_days),
        'taken_days':      float(taken),
        'required_days':   float(OBLIGATION_REQUIRED),
        'shortage_days':   float(shortage),
        'base_date':       base.isoformat(),
        'deadline':        deadline.isoformat(),
        'days_left':       days_left,
        'is_overdue':      shortage > 0 and days_left < 0,
        'status':          status,
        'status_label':    STATUS_LABELS[status],
    }


def target_balances(fiscal_year: int, today: datetime.date | None = None):
    """
    年5日取得義務の対象となる LeaveBalance の QuerySet を返す。
    付与 10 日以上、かつ（今日時点で）退職済みでない社員が対象。
    """
    today = today or datetime.date.today()
    return (
        LeaveBalance.objects
        .filter(fiscal_year=fiscal_year, granted_days__gte=OBLIGATION_MIN_GRANTED,
                employee__is_deleted=False)
        .filter(Q(employee__retire_date__isnull=True) | Q(employee__retire_date__gte=today))
        .select_related('employee', 'employee__user')
        .order_by('employee__employee_number')
    )


def build_rows(balances, today: datetime.date | None = None) -> list[dict]:
    """複数件の判定結果を、緊急な順（危険→要注意→順調→達成）に並べて返す"""
    rows = [build_row(b, today) for b in balances]
    rows.sort(key=lambda r: (STATUS_ORDER.index(r['status']), r['days_left'], r['employee_number']))
    return rows


def summarize(rows: list[dict]) -> dict:
    """状態ごとの人数を数える（画面上部の集計カード用）"""
    summary = {key: 0 for key in STATUS_ORDER}
    for r in rows:
        summary[r['status']] += 1
    summary['total'] = len(rows)
    return summary


# ─────────────────────────────────────────────────────────────────────────────
# 通知
# ─────────────────────────────────────────────────────────────────────────────

def _stage_for(days_left: int) -> str | None:
    """期限までの残り日数から通知の段階を決める。90日より先なら通知しない（None）"""
    Stage = LeaveObligationNotice.Stage
    if days_left < 0:
        return Stage.OVERDUE
    if days_left <= 7:
        return Stage.D7
    if days_left <= 30:
        return Stage.D30
    if days_left <= 90:
        return Stage.D90
    return None


def send_obligation_notifications(fiscal_year: int | None = None,
                                  today: datetime.date | None = None,
                                  dry_run: bool = False) -> dict:
    """
    5日に届いていない本人と、その上司へ通知する。

    重複防止: LeaveObligationNotice に（社員・年度・段階）を記録し、
    同じ段階の通知は 1 回だけ送る。毎日実行しても、通知が届くのは
    「90日前・30日前・7日前・期限超過」の各段階に入った最初の 1 回だけ。

    dry_run=True のときは、通知も記録もせず対象者だけを返す（確認用）。
    """
    today = today or datetime.date.today()
    if fiscal_year is None:
        fiscal_year = fiscal_year_of(today)

    notified = []          # 今回通知した（する予定の）人
    per_manager = {}       # 上司ごとに部下の不足状況をまとめる {user: [文言, ...]}

    for balance in target_balances(fiscal_year, today):
        row = build_row(balance, today)
        if row['shortage_days'] <= 0:
            continue
        stage = _stage_for(row['days_left'])
        if stage is None:
            continue
        emp = balance.employee
        # すでに同じ段階で通知済みなら送らない
        if LeaveObligationNotice.objects.filter(
                employee=emp, fiscal_year=fiscal_year, stage=stage).exists():
            continue

        notified.append({**row, 'stage': stage})
        if dry_run:
            continue

        if row['is_overdue']:
            when = f'取得期限（{row["deadline"]}）を過ぎています'
        else:
            when = f'取得期限（{row["deadline"]}）まであと{row["days_left"]}日です'
        Notification.send(
            user=emp.user,
            type_=Notification.NotificationType.LEAVE_ALERT,
            title='有給休暇の年5日取得のお願い',
            message=(f'{fiscal_year}年度の有給取得は{row["taken_days"]:g}日で、'
                     f'あと{row["shortage_days"]:g}日の取得が必要です。{when}。'),
            related_url='/leave',
        )
        # 論理削除済みの記録が残っている場合も考え、all_objects で作成・更新する
        LeaveObligationNotice.all_objects.update_or_create(
            employee=emp, fiscal_year=fiscal_year, stage=stage,
            defaults={'shortage_days': Decimal(str(row['shortage_days'])), 'is_deleted': False},
        )
        for manager in emp.managers.select_related('user').all():
            per_manager.setdefault(manager.user, []).append(
                f'{emp.full_name}さん（不足{row["shortage_days"]:g}日）'
            )

    # 上司には、部下の分を 1 通にまとめて送る（通知が多くなりすぎないように）
    for user, lines in per_manager.items():
        Notification.send(
            user=user,
            type_=Notification.NotificationType.LEAVE_ALERT,
            title=f'部下の有給 年5日取得が不足しています（{len(lines)}名）',
            message=f'{fiscal_year}年度の年5日取得に届いていない部下: ' + '、'.join(lines),
            related_url='/leave',
        )

    return {
        'fiscal_year': fiscal_year,
        'dry_run': dry_run,
        'notified_count': len(notified),
        'manager_count': len(per_manager),
        'notified': [
            {'employee_name': n['employee_name'], 'shortage_days': n['shortage_days'],
             'days_left': n['days_left'], 'stage': n['stage']}
            for n in notified
        ],
    }
