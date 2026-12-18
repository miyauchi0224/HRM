"""
attendance/closing.py
=====================
勤怠の月締め（MonthlyClosing）に関する共通ロジック。

ここに置くもの:
  - 「この月はロック中か？」の判定（勤怠の編集 API から呼ぶ）
  - 「誰が承認できるか？」の判定
  - 給与計算・締め状況一覧で使う「対象社員 × 締め状態」の取得

views.py / views_closing.py / salary アプリの給与計算の 3 か所から使うので、
同じ判定を何度も書かないよう 1 ファイルにまとめている。
"""
import calendar
from datetime import date

from rest_framework.exceptions import APIException

from apps.employees.models import Employee
from .models import MonthlyClosing


class MonthLockedError(APIException):
    """
    締め申請中・承認済の月の勤怠を変更しようとしたときのエラー。

    HTTP 409 Conflict = 「リクエストの形は正しいが、今の状態では受け付けられない」という意味。
    DRF（Django REST Framework）の APIException を継承すると、raise するだけで
    {"detail": "メッセージ"} という JSON のエラー応答になる（各 View で Response を組み立てなくてよい）。
    """
    status_code    = 409
    default_detail = 'この月の勤怠は締め申請中または承認済のため変更できません。'
    default_code   = 'month_locked'


def parse_year_month(value, default_today=True):
    """
    '2026-04' 形式の文字列を (2026, 4) に変換する。形式が不正なら ValueError。
    value が空で default_today=True のときは今月を返す。
    """
    if not value:
        if default_today:
            today = date.today()
            return today.year, today.month
        raise ValueError('year_month は必須です')
    try:
        year_s, month_s = str(value).split('-')
        year, month = int(year_s), int(month_s)
    except (ValueError, TypeError):
        raise ValueError('year_month は YYYY-MM 形式で指定してください')
    if not (1 <= month <= 12) or not (2000 <= year <= 2100):
        raise ValueError('year_month は YYYY-MM 形式で指定してください')
    return year, month


def get_closing(employee, year, month):
    """社員 × 年月の締めレコード（無ければ None = 未提出）"""
    return MonthlyClosing.objects.filter(employee=employee, year=year, month=month).first()


def closing_status(employee, year, month):
    """社員 × 年月の締め状態（レコードが無ければ「未提出」）"""
    closing = get_closing(employee, year, month)
    return closing.status if closing else MonthlyClosing.Status.DRAFT


def locked_months(employee):
    """
    その社員のロック中（申請中・承認済）の年月を {(年, 月), ...} の集合で返す。
    一括取り込みのように何十日分もチェックするとき、DB 問い合わせを 1 回で済ませるために使う。
    """
    return set(
        MonthlyClosing.objects
        .filter(employee=employee, status__in=MonthlyClosing.LOCKED_STATUSES)
        .values_list('year', 'month')
    )


def is_month_locked(employee, target_date):
    """target_date（date 型）が属する月がロック中かどうか"""
    return MonthlyClosing.objects.filter(
        employee=employee, year=target_date.year, month=target_date.month,
        status__in=MonthlyClosing.LOCKED_STATUSES,
    ).exists()


def locked_message(year, month):
    """ロック中の月を変更しようとしたときに画面へ出すメッセージ"""
    return (f'{year}年{month}月の勤怠は締め申請中または承認済のため変更できません。'
            '修正が必要な場合は、上司に差戻しを依頼するか、人事に承認取消を依頼してください。')


def ensure_month_editable(employee, target_date):
    """ロック中の月なら MonthLockedError を投げる（勤怠を書き換える API の先頭で呼ぶ）"""
    if is_month_locked(employee, target_date):
        raise MonthLockedError(locked_message(target_date.year, target_date.month))


# ── 承認できる人の判定 ──────────────────────────────────────────────────────

def can_decide(user, closing):
    """
    user がこの締め申請を承認・差戻しできるか。

    承認できるのは次のどちらか（ただし自分自身の申請は不可）:
      - 申請者の上司（Employee.managers に登録されている社員）
      - 管理職以上のロール（is_manager）のユーザー
    """
    approver = getattr(user, 'employee', None)
    if approver is not None and approver.id == closing.employee_id:
        return False  # 自分の勤怠を自分で承認することはできない（内部統制のため）
    if user.is_manager:
        return True
    if approver is None:
        return False
    # 代理承認: 自分自身に加えて「いま自分が代理している上司」の部下の申請も承認できる。
    # （関数内 import = アプリ同士が互いに読み込み合う「循環 import」を避けるための書き方）
    from apps.approval.delegation import acting_approver_ids
    return closing.employee.managers.filter(id__in=acting_approver_ids(user)).exists()


def approver_users(employee):
    """
    締め申請の通知を送る相手（User のリスト）。
    直属の上司が登録されていれば上司へ、いなければ管理職ロールの全員へ送る。
    """
    managers = list(employee.managers.select_related('user').all())
    users = [m.user for m in managers]
    if users:
        # 上司が代理人を立てている期間は、代理人にも通知する（申請者本人と重複は除く）
        from apps.approval.delegation import get_active_delegates
        seen = {u.id for u in users}
        for manager in managers:
            for delegate in get_active_delegates(manager).select_related('user'):
                if delegate.user_id not in seen and delegate.id != employee.id:
                    seen.add(delegate.user_id)
                    users.append(delegate.user)
        return users
    from apps.accounts.models import User
    # roles は JSON の配列。DB の種類に依存しないよう、絞り込みは Python 側で行う
    return [
        u for u in User.objects.filter(is_active=True)
        if u.is_manager and u.id != employee.user_id
    ]


# ── 対象社員と締め状況（給与計算・締め状況一覧で使用） ──────────────────────

def closing_target_employees(year, month):
    """
    その月の月締め（＝給与計算）の対象になる社員のリスト。

    対象外にするもの:
      - 顧客ロールのユーザーに紐づく社員データ（勤怠を付けないため）
      - その月の初日より前に退職した社員
      - その月の末日より後に入社する社員
    """
    first_day = date(year, month, 1)
    last_day  = date(year, month, calendar.monthrange(year, month)[1])
    result = []
    for emp in Employee.objects.select_related('user').all():
        if emp.user.is_customer:
            continue
        if emp.retire_date and emp.retire_date < first_day:
            continue
        if emp.hire_date and emp.hire_date > last_day:
            continue
        result.append(emp)
    return result


def closing_overview(year, month, employees=None):
    """
    対象社員それぞれの締め状態を一覧にする。

    戻り値: [{'employee': Employee, 'status': 'approved', 'status_label': '承認済', 'closing': MonthlyClosing|None}, ...]
    """
    if employees is None:
        employees = closing_target_employees(year, month)
    closings = {
        c.employee_id: c
        for c in MonthlyClosing.objects.filter(year=year, month=month, employee__in=employees)
    }
    labels = dict(MonthlyClosing.Status.choices)
    rows = []
    for emp in employees:
        closing = closings.get(emp.id)
        st = closing.status if closing else MonthlyClosing.Status.DRAFT
        rows.append({
            'employee': emp,
            'status': st,
            'status_label': labels[st],
            'closing': closing,
        })
    return rows
