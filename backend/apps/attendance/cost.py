"""
attendance/cost.py
==================
プロジェクト原価（人件費）の集計ロジック。

考え方:
    人件費 = 作業時間（AttendanceProjectRecord.minutes）× その社員の時間単価

時間単価の決め方（上から順に探す）:
    1. 単価テーブル（EmployeeHourlyRate）… 作業日の時点で有効な、いちばん新しい単価
    2. 給与等級の基本給から換算 … 基本給 ÷ 160 時間（給与計算の残業単価と同じ割り方）。あくまで概算。
    3. どちらも無い … 「単価未設定」。人件費は 0 円として集計し、画面で警告を出す。

端数の扱い:
    1 件ごとに四捨五入すると合計がずれるので、集計中は「円×分」（単価 × 分）の整数で持ち、
    表示する単位（プロジェクト合計・月別・社員別）ごとに最後に 60 で割って四捨五入する。
"""
from collections import defaultdict
from datetime import date

from .models import AttendanceProjectRecord, EmployeeHourlyRate
from .worktime import month_range

MONTHLY_STANDARD_HOURS = 160   # 月の所定労働時間（基本給 → 時間単価の換算に使う）

RATE_SOURCE_TABLE = 'table'    # 単価テーブルの単価
RATE_SOURCE_GRADE = 'grade'    # 等級の基本給から換算した概算
RATE_SOURCE_NONE  = 'none'     # 単価未設定


class RateResolver:
    """
    社員 × 日付 → 時間単価 を引くためのクラス。

    単価テーブルと等級マスタを最初にまとめて読み込んでおき、
    何千件もの作業記録を処理しても DB への問い合わせが増えないようにしている。
    """

    def __init__(self):
        # 社員ID → [(適用開始日, 単価), ...]（適用開始日の新しい順）
        self._rates = defaultdict(list)
        for r in EmployeeHourlyRate.objects.order_by('-valid_from'):
            self._rates[r.employee_id].append((r.valid_from, r.hourly_rate))

        # 等級 → [SalaryGrade, ...]（適用開始日の新しい順）
        # salary アプリは attendance アプリを import しているため、循環 import を避けて関数内で読み込む
        from apps.salary.models import SalaryGrade
        self._grades = defaultdict(list)
        for g in SalaryGrade.objects.order_by('-valid_from'):
            self._grades[g.grade].append(g)

    def _grade_rate(self, grade, on_date):
        """等級の基本給から時間単価を換算する。該当する等級が無ければ None。"""
        candidates = self._grades.get(grade, [])
        if not candidates:
            return None
        # その日に有効な等級データを優先し、無ければいちばん新しいものを使う
        for g in candidates:
            if g.valid_from <= on_date and (g.valid_to is None or g.valid_to >= on_date):
                return round(g.base_salary / MONTHLY_STANDARD_HOURS)
        return round(candidates[0].base_salary / MONTHLY_STANDARD_HOURS)

    def rate_for(self, employee, on_date):
        """(時間単価, 単価の出どころ) を返す。未設定なら (0, 'none')。"""
        for valid_from, rate in self._rates.get(employee.id, []):
            if valid_from <= on_date:
                return rate, RATE_SOURCE_TABLE
        grade_rate = self._grade_rate(employee.grade, on_date)
        if grade_rate:
            return grade_rate, RATE_SOURCE_GRADE
        return 0, RATE_SOURCE_NONE


def parse_period(from_ym, to_ym):
    """
    'YYYY-MM' 形式の開始月・終了月を (開始日, 終了日) に変換する。
    空の側は None（＝制限なし）。形式が不正・前後が逆なら ValueError。
    """
    from .closing import parse_year_month
    date_from = date_to = None
    if from_ym:
        y, m = parse_year_month(from_ym)
        date_from = date(y, m, 1)
    if to_ym:
        y, m = parse_year_month(to_ym)
        date_to = month_range(y, m)[1]
    if date_from and date_to and date_from > date_to:
        raise ValueError('期間の開始月が終了月より後になっています')
    return date_from, date_to


def _new_bucket():
    return {
        'minutes': 0,            # 作業時間（分）
        'yen_minutes': 0,        # 単価 × 分 の合計（60 で割ると円になる）
        'unpriced_minutes': 0,   # 単価未設定だった作業時間（分）
        'grade_minutes': 0,      # 等級からの概算単価を使った作業時間（分）
    }


def _add(bucket, minutes, rate, source):
    bucket['minutes'] += minutes
    bucket['yen_minutes'] += minutes * rate
    if source == RATE_SOURCE_NONE:
        bucket['unpriced_minutes'] += minutes
    elif source == RATE_SOURCE_GRADE:
        bucket['grade_minutes'] += minutes


def to_yen(yen_minutes):
    """「円×分」を円に直す（四捨五入）"""
    return int(round(yen_minutes / 60))


def aggregate_costs(date_from=None, date_to=None, project_ids=None):
    """
    作業記録を集計する。

    戻り値（どれも _new_bucket() の形の辞書を値に持つ）:
        {
          'by_project':  {project_id: bucket},
          'by_month':    {(project_id, 'YYYY-MM'): bucket},
          'by_employee': {(project_id, employee_id): bucket},
          'employees':   {employee_id: Employee},
        }
    """
    qs = (
        AttendanceProjectRecord.objects
        .filter(attendance__is_deleted=False, project__is_deleted=False)
        .select_related('attendance__employee')
    )
    if date_from:
        qs = qs.filter(attendance__date__gte=date_from)
    if date_to:
        qs = qs.filter(attendance__date__lte=date_to)
    if project_ids is not None:
        qs = qs.filter(project_id__in=project_ids)

    resolver    = RateResolver()
    by_project  = defaultdict(_new_bucket)
    by_month    = defaultdict(_new_bucket)
    by_employee = defaultdict(_new_bucket)
    employees   = {}

    for pr in qs:
        att      = pr.attendance
        employee = att.employee
        employees[employee.id] = employee
        rate, source = resolver.rate_for(employee, att.date)
        ym = att.date.strftime('%Y-%m')

        _add(by_project[pr.project_id], pr.minutes, rate, source)
        _add(by_month[(pr.project_id, ym)], pr.minutes, rate, source)
        _add(by_employee[(pr.project_id, employee.id)], pr.minutes, rate, source)

    return {
        'by_project': by_project,
        'by_month': by_month,
        'by_employee': by_employee,
        'employees': employees,
    }


def project_summary_row(project, bucket, with_amount):
    """
    プロジェクト 1 件分のサマリー行を作る。
    with_amount=False（金額を見る権限が無い人）のときは、金額の項目をすべて None にする。
    """
    minutes = bucket['minutes'] if bucket else 0
    row = {
        'project_id': str(project.id),
        'code':       project.code,
        'name':       project.name,
        'is_active':  project.is_active,
        'minutes':    minutes,
        'hours':      round(minutes / 60, 2),
        # 以下は金額。権限が無ければ None のまま
        'labor_cost': None, 'budget_amount': None, 'contract_amount': None,
        'consumption_rate': None, 'remaining': None, 'over_budget': None,
        'gross_profit': None, 'gross_margin': None,
        'unpriced_minutes': None, 'estimated_minutes': None,
    }
    if not with_amount:
        return row

    cost     = to_yen(bucket['yen_minutes']) if bucket else 0
    budget   = project.budget_amount
    contract = project.contract_amount
    row.update({
        'labor_cost':        cost,
        'budget_amount':     budget,
        'contract_amount':   contract,
        # 消化率 = 人件費 ÷ 予算（%）。予算が未設定・0 円なら計算できないので None
        'consumption_rate':  round(cost / budget * 100, 1) if budget else None,
        'remaining':         (budget - cost) if budget is not None else None,
        'over_budget':       (cost > budget) if budget is not None else False,
        # 粗利 = 受注額 − 人件費（外注費・経費は含めていない簡易版）
        'gross_profit':      (contract - cost) if contract is not None else None,
        'gross_margin':      round((contract - cost) / contract * 100, 1) if contract else None,
        'unpriced_minutes':  bucket['unpriced_minutes'] if bucket else 0,
        'estimated_minutes': bucket['grade_minutes'] if bucket else 0,
    })
    return row
