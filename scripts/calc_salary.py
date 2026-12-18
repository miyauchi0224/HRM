#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OC作業表から給料.xlsx を算出するスクリプト

【使い方】
    cd c:/Users/MiyauchiHitoshi/HRM
    py -3.12 scripts/calc_salary.py

【入力ファイル】
    template/OC作業表（宮内）2026年度.xlsx  ... 稼働データ
    template/給料.xlsx                        ... 給料テンプレート

【出力ファイル】
    output/給料_計算済み.xlsx                 ... 計算結果

【締め日・計算期間】
    締め日: 毎月15日
    計算期間: 前月16日 〜 当月15日
    例) 2026年5月給料 = 2026/4/16 〜 2026/5/15 の稼働時間

【時間外手当の計算式】
    時間外手当 = (基本給 + 技術手当) ÷ 月所定労働時間 × 残業時間
    ※1,000円単位で四捨五入
    月所定労働時間 = 期間内稼働日数 × 7.25h
    残業時間       = 期間内合計稼働時間 - 月所定労働時間

【所得税の計算方法】
    令和8年分 給与所得の源泉徴収税額表（月額表 甲欄）を使用
    出典: https://www.nta.go.jp/publication/pamph/gensen/zeigakuhyo2026/01.htm
    課税基準額 = 課税合計（非課税通勤費除く）- 社会保険料合計
    扶養親族等の数: NUM_DEPENDENTS で設定（デフォルト0人）
    ※ 税額表の値には復興特別所得税(2.1%)が含まれている
"""

import bisect
import json
import math
import shutil
from datetime import date, datetime as _dt, timedelta
from pathlib import Path

import jpholiday
import openpyxl


# ==========================================================================
# 設定（社員: 宮内さん）
# ==========================================================================

EMPLOYEE_NAME = "宮内"
OC_FILE = "template/OC作業表（宮内）2026年度.xlsx"
KYURYO_TEMPLATE = "template/給料.xlsx"
OUTPUT_DIR = "output"
OUTPUT_FILE = f"{OUTPUT_DIR}/給料_計算済み.xlsx"

# 締め日（毎月この日まで → この日で当月分の計算終了）
CUTOFF_DAY = 15  # 15日締め → 前月16日〜当月15日が1か月分

# ---- 固定給与項目 ----
BASE_SALARY = 197_000      # 基本給
TRAVEL_ALLOWANCE = 10_000  # 出向手当
QUAL_ALLOWANCE = 15_000    # 資格手当

# 所定労働時間（1日あたり）
DAILY_STANDARD_HOURS = 7.25  # h

# 技術手当（月によって変わる場合は下記で指定）
TECH_ALLOWANCE_OVERRIDES: dict[tuple[int, int], int] = {
    # 2026年3月以前は 38,000円
    (2025,  5): 38_000,
    (2025,  6): 38_000,
    (2025,  7): 38_000,
    (2025,  8): 38_000,
    (2025,  9): 38_000,
    (2025, 10): 38_000,
    (2025, 11): 38_000,
    (2025, 12): 38_000,
    (2026,  1): 38_000,
    (2026,  2): 38_000,
    (2026,  3): 38_000,
}
DEFAULT_TECH_ALLOWANCE = 40_000  # デフォルト技術手当（2026/4 以降）

# 交通費（月によって変わる場合は下記で指定）
COMMUTING_OVERRIDES: dict[tuple[int, int], int] = {
    # 2026年1月以前は 38,900円
    (2025,  5): 38_900,
    (2025,  6): 38_900,
    (2025,  7): 38_900,
    (2025,  8): 38_900,
    (2025,  9): 38_900,
    (2025, 10): 38_900,
    (2025, 11): 38_900,
    (2025, 12): 38_900,
    (2026,  1): 38_900,
}
DEFAULT_COMMUTING = 42_390  # デフォルト交通費

# ---- 健康保険料（折半後）----
# 標準報酬月額の定時決定は毎年9月（10月から新料率）。
# 等級変更があった場合はここに追加する。
HEALTH_INSURANCE_OVERRIDES: dict[tuple[int, int], int] = {
    # 2025/04〜09: 前等級の保険料（定時決定は10月から適用）
    # ※ 給料.xlsx実績値: 04〜08月=14,865、09月=14,867（端数処理差）
    (2025,  4): 14_865,
    (2025,  5): 14_865,
    (2025,  6): 14_865,
    (2025,  7): 14_865,
    (2025,  8): 14_865,
    (2025,  9): 14_867,  # 定時決定は10月適用のため9月は旧等級（給料.xlsx実績値）
    # 2026/04: 新年度の保険料（給料.xlsx実績値: 17,205）
    (2026,  4): 17_205,
}
HEALTH_INSURANCE_DEFAULT = 17_250   # 2025/10以降（定時決定後の新等級）

PENSION_FIXED = 27_450              # 厚生年金（折半後、要確認）

# ---- 雇用保険料率（被保険者負担分）----
# 日本の雇用保険料率は年度（4月）ごとに改定される。
# 給料.xlsxの実績値から逆算: 2025/05〜08は0.60%が使われていた。
EMPLOYMENT_INSURANCE_RATE_OVERRIDES: dict[tuple[int, int], float] = {
    # 2025/04〜08: 旧料率 0.60%（FY2024レート）
    (2025,  4): 0.006,
    (2025,  5): 0.006,
    (2025,  6): 0.006,
    (2025,  7): 0.006,
    (2025,  8): 0.006,
}
EMPLOYMENT_INSURANCE_RATE_DEFAULT = 0.0055  # 2025/09以降（要確認）

# ---- 所得税（源泉徴収税額） ----
NUM_DEPENDENTS = 0  # 扶養親族等の数（甲欄 扶養0人 = 宮内さんの想定）
TAX_TABLE_FILE = "scripts/_tax_table_r8.json"  # 令和8年分 月額表甲欄ルックアップ

# 740,000円超の高額給与用: (以上, 未満, 扶養0〜7人の基準税額リスト, 超過税率)
# 出典: 令和8年分 給与所得の源泉徴収税額表（月額表）国税庁
# https://www.nta.go.jp/publication/pamph/gensen/zeigakuhyo2026/data/01-07.xls
HIGH_SALARY_ANCHORS = [
    (  740_000,   790_000, [71680, 65210, 58750, 52290, 45810, 39350, 32890, 26410], 0.20420),
    (  790_000,   960_000, [81890, 75420, 68960, 62500, 56020, 49560, 43100, 36620], 0.23483),
    (  960_000, 1_710_000, [121820, 115340, 108880, 102420, 95940, 89480, 83020, 76540], 0.33693),
    (1_710_000, 2_130_000, [374520, 368040, 361580, 355120, 348640, 342180, 335720, 329240], 0.40840),
    (2_130_000, 2_170_000, [549440, 542970, 536500, 530040, 523570, 517110, 510640, 504170], 0.40840),
    (2_170_000, 2_210_000, [571220, 564750, 558280, 551820, 545350, 538880, 532420, 525950], 0.40840),
    (2_210_000, 2_250_000, [593000, 586520, 580060, 573600, 567120, 560660, 554200, 547730], 0.40840),
    (2_250_000, 3_500_000, [614770, 608300, 601840, 595380, 588900, 582440, 575980, 569500], 0.40840),
    (3_500_000, 999_999_999, [1125270, 1118800, 1112340, 1105880, 1099400, 1092940, 1086480, 1080000], 0.45945),
]

# ---- 割増賃金率 ----
# 時間外割増(1.25)はOC契約単価に込みのため等倍。法定割増はここで設定。
HOLIDAY_PREMIUM = 1.35  # 休日出勤割増率（土曜・日曜・法定休日）

# OC作業表のシート名（スキップするシート）
OC_SKIP_SHEETS = {"案件一覧"}

# OC作業表の日次データ列定義（0始まり）
# D列(3)〜S列(18): 各プロジェクトの稼働時間
# AA列(26): OC作業表の「深夜残業」欄 ＝ 実態は日次残業時間（daily_h − 7.25h）
OC_PROJECT_COL_START = 3   # D列
OC_PROJECT_COL_END   = 19  # S列の次（Pythonスライスのため +1）
OC_DAILY_OT_COL     = 26   # AA列（OC票では「深夜残業」と表記されているが実態は日次OT）


# ==========================================================================
# 給料.xlsx のカラム番号（0始まり）
# ==========================================================================
COL_YEAR          = 0   # 年
COL_MONTH         = 1   # 月
COL_BASE          = 2   # 基本給
COL_OVERTIME      = 3   # 時間外手当
COL_TECH          = 4   # 技術手当
COL_TRAVEL        = 5   # 出向手当
COL_QUAL          = 6   # 資格手当
COL_RESERVE1      = 7   # 予備（未使用）
COL_RESERVE2      = 8   # 予備（未使用）
COL_COMMUTING     = 9   # 交通費
COL_TAXABLE_TOTAL = 10  # 課税支給合計
COL_NON_TAX_COM   = 11  # 非課税通勤費
COL_TAXABLE       = 12  # 課税額（= 課税支給合計 - 非課税通勤費）
COL_HEALTH        = 13  # 健康保険料
COL_PENSION       = 14  # 厚生年金
COL_EMPLOYMENT    = 15  # 雇用保険料
COL_SOC_TOTAL     = 16  # 社会保険料合計
COL_NET_BEFORE    = 17  # 差引支給額（課税 - 社保）
COL_INCOME_TAX    = 18  # 所得税
COL_ABSENCE_DED   = 19  # 不就業控除額
COL_RESIDENCE_TAX = 23  # 住民税
COL_TAKEHOME      = 24  # 手取額


# ==========================================================================
# OC作業表の読み込み（日次データ）
# ==========================================================================

def load_oc_daily(oc_file: str) -> dict[date, float]:
    """
    OC作業表の全シートを読み込み、日付 → 当日合計稼働時間 の辞書を返す。

    各日の稼働時間 = D〜S列（各プロジェクトの時間）の合計
    ※ T列（=SUM(D:S)）はExcelで未計算の場合があるため使わない
    """
    wb = openpyxl.load_workbook(oc_file, data_only=True)
    daily: dict[date, float] = {}

    for sheet_name in wb.sheetnames:
        if sheet_name in OC_SKIP_SHEETS:
            continue

        ws = wb[sheet_name]

        for row in ws.iter_rows(min_row=6, values_only=True):
            # B列（index 1）が datetime/date の行だけ処理
            date_val = row[1] if len(row) > 1 else None
            if not isinstance(date_val, (_dt, date)):
                continue

            row_date = date(date_val.year, date_val.month, date_val.day)

            # D〜S列（index 3〜18）のプロジェクト稼働時間を合計
            # 1プロジェクトあたり最大24hを超える値はExcel課金行等の誤読なので除外
            proj_hours = sum(
                float(v)
                for v in row[OC_PROJECT_COL_START:OC_PROJECT_COL_END]
                if isinstance(v, (int, float)) and 0 < v <= 24
            )

            if proj_hours > 0:
                daily[row_date] = daily.get(row_date, 0.0) + proj_hours

    return daily


def load_daily_ot(oc_file: str) -> dict[date, float]:
    """
    OC作業表AA列（OC票では「深夜残業」と表記）を日次集計して返す。

    実態はその日の残業時間（= 当日稼働h − 7.25h）であり、
    7.25h以下の日はゼロ（空欄）になっている。
    first-wins方式: 同日が複数シートに出現した場合は最初のみ採用。
    """
    wb = openpyxl.load_workbook(oc_file, data_only=True)
    daily_ot: dict[date, float] = {}

    for sheet_name in wb.sheetnames:
        if sheet_name in OC_SKIP_SHEETS:
            continue
        ws = wb[sheet_name]
        for row in ws.iter_rows(min_row=6, values_only=True):
            if len(row) <= OC_DAILY_OT_COL:
                continue
            date_val = row[1]
            if not isinstance(date_val, (_dt, date)):
                continue
            row_date = date(date_val.year, date_val.month, date_val.day)
            if row_date in daily_ot:
                continue  # first-wins
            val = row[OC_DAILY_OT_COL]
            if isinstance(val, (int, float)) and 0 < val <= 24:
                daily_ot[row_date] = float(val)

    return daily_ot


# 会社独自の年末年始休暇（月/日）。1/1は jpholiday(元旦)で既にカバー済み
_COMPANY_YEAR_END = {(12, 28), (12, 29), (12, 30), (12, 31), (1, 2)}


def is_holiday(d: date) -> bool:
    """土日・祝日・会社年末年始休暇なら True（＝所定休日）"""
    return d.weekday() >= 5 or jpholiday.is_holiday(d) or (d.month, d.day) in _COMPANY_YEAR_END


def count_scheduled_days(start: date, end: date) -> int:
    """期間内の所定労働日数を返す（月〜金かつ祝日でない日のみ）。"""
    count = 0
    d = start
    while d <= end:
        if not is_holiday(d):
            count += 1
        d += timedelta(days=1)
    return count


def calc_period_oc(
    daily: dict[date, float],
    start: date,
    end: date,
    daily_ot_data: dict[date, float] | None = None,
) -> dict:
    """
    指定期間内の稼働集計を計算する。

    Args:
        daily:        日付→稼働時間（D-S列合計）
        start/end:    集計期間（締め日ベース）
        daily_ot_data: OC作業表AA列（日次OT時間）。渡すと overtime_hours に使用。

    所定労働日数は月〜金かつ祝日でない日のカウント。
    実稼働日数は OC作業表に記録のある日数。

    Returns dict keys:
        weekday_hours   平日（月〜金かつ祝日でない）稼働合計
        weekend_hours   休日（土・日・祝日）稼働合計
        total_hours     合計
        working_days    実稼働日数（OC記録あり）
        scheduled_days  所定労働日数（月〜金カウント）
        scheduled_hours 所定時間合計（scheduled_days × 7.25h）
        overtime_hours  残業時間（平日OT or AA列合計のうち大きい方）
        daily_ot_hours  AA列から集計した日次残業時間合計
        missing_dates   OC未記録期間があれば True
    """
    weekday_hours = 0.0
    weekend_hours = 0.0
    weekday_days  = 0   # 平日稼働日数（月〜金かつ祝日でない）
    weekend_days  = 0   # 休日稼働日数（土・日・祝日）
    has_any_data  = False

    scheduled_days = count_scheduled_days(start, end)

    # OC が欠損している暦月を検出（データ有無チェック用）
    oc_months = {(d.year, d.month) for d in daily}
    cur = date(start.year, start.month, 1)
    required_months: set[tuple[int, int]] = set()
    while cur <= end:
        required_months.add((cur.year, cur.month))
        cur = date(cur.year + (cur.month == 12), (cur.month % 12) + 1, 1)
    missing_dates = bool(required_months - oc_months)

    for d, hours in daily.items():
        if start <= d <= end:
            if is_holiday(d):
                weekend_hours += hours
                weekend_days  += 1
            else:
                weekday_hours += hours
                weekday_days  += 1
            has_any_data = True

    total_hours  = weekday_hours + weekend_hours
    working_days = weekday_days + weekend_days

    if not has_any_data:
        return {
            "total_hours":    0.0,
            "weekday_hours":  0.0,
            "weekend_hours":  0.0,
            "weekday_days":   0,
            "weekend_days":   0,
            "working_days":   0,
            "scheduled_days": scheduled_days,
            "scheduled_hours":0.0,
            "overtime_hours": 0.0,
            "daily_ot_hours": 0.0,
            "missing_dates":  missing_dates,
        }

    scheduled_hours = scheduled_days * DAILY_STANDARD_HOURS

    # AA列の日次OT合計（= Σmax(0, daily_h − 7.25h)）
    daily_ot_hours = 0.0
    if daily_ot_data:
        daily_ot_hours = round(
            sum(v for d, v in daily_ot_data.items() if start <= d <= end), 2
        )

    # 残業時間: 集計ベース（平日合計 − 所定）と日次ベース（AA列）の大きい方を採用
    # 日次ベースは欠勤・早退による過小計上を補正する
    aggregate_ot = max(0.0, weekday_hours - scheduled_hours)
    overtime_hours = max(aggregate_ot, daily_ot_hours)

    return {
        "total_hours":    round(total_hours, 2),
        "weekday_hours":  round(weekday_hours, 2),
        "weekend_hours":  round(weekend_hours, 2),
        "weekday_days":   weekday_days,
        "weekend_days":   weekend_days,
        "working_days":   working_days,
        "scheduled_days": scheduled_days,
        "scheduled_hours":round(scheduled_hours, 2),
        "overtime_hours": round(overtime_hours, 2),
        "daily_ot_hours": daily_ot_hours,
        "missing_dates":  missing_dates,
    }


def get_payroll_period(year: int, month: int) -> tuple[date, date]:
    """15日締め: (前月16日, 当月15日) を返す"""
    if month == 1:
        prev_year, prev_month = year - 1, 12
    else:
        prev_year, prev_month = year, month - 1

    start = date(prev_year, prev_month, CUTOFF_DAY + 1)
    end   = date(year, month, CUTOFF_DAY)
    return start, end


# ==========================================================================
# 所得税計算（令和8年分 月額表 甲欄）
# ==========================================================================

_tax_table_cache: list | None = None
_tax_table_lowers: list[int] | None = None


def _load_tax_table() -> tuple[list, list[int]]:
    """
    JSON税額表を遅延ロードし (table, lowers) を返す。
    table: [(lower, upper, [税額0〜7人]), ...]
    lowers: 各エントリの下限値リスト（bisect 用）
    """
    global _tax_table_cache, _tax_table_lowers
    if _tax_table_cache is None:
        with open(TAX_TABLE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        _tax_table_cache = data
        _tax_table_lowers = [entry[0] for entry in data]
    return _tax_table_cache, _tax_table_lowers  # type: ignore[return-value]


def lookup_income_tax(amount_after_insurance: int, dependents: int = 0) -> int:
    """
    令和8年分 源泉徴収税額表（月額表 甲欄）から所得税額を求める。

    Args:
        amount_after_insurance: 社会保険料等控除後の課税給与
                                = 課税合計（非課税通勤費除く）- 社保合計
        dependents: 扶養親族等の数（0〜7、それ以上は7人換算 + 超過人数分控除）

    Returns:
        源泉徴収税額（円、復興特別所得税込み）
    """
    A = amount_after_insurance
    dep = min(max(dependents, 0), 7)
    dep_extra = max(dependents - 7, 0)  # 7人超の人数

    if A < 0:
        return 0

    if A < 105_000:
        # 105,000円未満: 0円（甲欄）
        tax = 0

    elif A < 740_000:
        # ルックアップテーブルで検索（105,000〜739,999）
        table, lowers = _load_tax_table()
        idx = bisect.bisect_right(lowers, A) - 1
        idx = max(0, min(idx, len(table) - 1))
        tax = int(table[idx][2][dep])

    else:
        # 高額給与: 基準額 + 超過分 × 税率
        tax = 0
        for lower, upper, bases, rate in HIGH_SALARY_ANCHORS:
            if A < upper:
                tax = int(bases[dep] + (A - lower) * rate)
                break

    # 7人超の扶養控除（1人ごとに 1,610 円を控除）
    tax -= dep_extra * 1_610

    return max(0, tax)


# ==========================================================================
# 給与計算ロジック
# ==========================================================================

def get_tech_allowance(year: int, month: int) -> int:
    """技術手当を取得（月別設定があればそちらを優先）"""
    return TECH_ALLOWANCE_OVERRIDES.get((year, month), DEFAULT_TECH_ALLOWANCE)


def get_commuting(year: int, month: int) -> int:
    """交通費を取得（月別設定があればそちらを優先）"""
    return COMMUTING_OVERRIDES.get((year, month), DEFAULT_COMMUTING)


def get_health_insurance(year: int, month: int) -> int:
    """健康保険料を取得（期別設定あり: 定時決定10月改定）"""
    return HEALTH_INSURANCE_OVERRIDES.get((year, month), HEALTH_INSURANCE_DEFAULT)


def get_employment_insurance_rate(year: int, month: int) -> float:
    """雇用保険料率を取得（期別設定あり: 年度改定）"""
    return EMPLOYMENT_INSURANCE_RATE_OVERRIDES.get((year, month), EMPLOYMENT_INSURANCE_RATE_DEFAULT)


def calc_overtime_pay(
    base: int,
    tech: int,
    scheduled_hours: float,
    overtime_hours: float,
    weekend_hours: float = 0.0,
) -> int:
    """
    時間外手当（残業 + 休日出勤）を計算する。（1,000円単位四捨五入）

    時間外手当  = 時給 × overtime_hours
    休日出勤手当 = 時給 × weekend_hours × HOLIDAY_PREMIUM（1.35）
    時給        = (基本給 + 技術手当) ÷ 月所定時間

    法定割増率(×1.25)はOC契約単価に組み込み済みのため時間外は等倍。
    休日出勤（土日）は法定割増 1.35 を適用。
    """
    if scheduled_hours <= 0:
        return 0
    hourly = (base + tech) / scheduled_hours
    ot_pay      = hourly * overtime_hours
    holiday_pay = hourly * weekend_hours * HOLIDAY_PREMIUM
    return int(round(ot_pay + holiday_pay, -3))


def calc_employment_insurance(taxable_total: int, year: int, month: int) -> int:
    """雇用保険料を計算（円以下切り捨て）。料率は期別設定を参照。"""
    rate = get_employment_insurance_rate(year, month)
    return math.floor(taxable_total * rate)


def calc_salary(year: int, month: int, oc: dict, existing_residence_tax: int | None = None) -> dict:
    """
    OC稼働データから1か月分の給与全項目を計算する。

    Args:
        existing_residence_tax: Excelに既存の住民税（あれば手取額も計算する）

    Returns:
        給与項目の辞書（COL_* をキーとした整数値）
    """
    base      = BASE_SALARY
    tech      = get_tech_allowance(year, month)
    travel    = TRAVEL_ALLOWANCE
    qual      = QUAL_ALLOWANCE
    commuting = get_commuting(year, month)

    overtime = calc_overtime_pay(
        base, tech,
        oc["scheduled_hours"],
        oc["overtime_hours"],
        oc.get("weekend_hours", 0.0),
    )

    # 課税支給合計（基本給 + 諸手当 + 交通費）
    taxable_total = base + overtime + tech + travel + qual + commuting

    # 非課税通勤費（全額非課税扱い）
    non_tax_com = commuting

    # 課税額（= 課税支給合計 - 非課税通勤費 = 交通費以外の合計）
    taxable = taxable_total - non_tax_com

    # 社会保険料
    health     = get_health_insurance(year, month)
    pension    = PENSION_FIXED
    employment = calc_employment_insurance(taxable_total, year, month)
    soc_total  = health + pension + employment

    # 差引支給額（課税 - 社保）
    net_before_tax = taxable - soc_total

    # 所得税: 課税合計 - 社保合計 を税額表で引く
    # 非課税通勤費は「給与等の金額」に含めないため taxable を使う
    amount_for_tax = taxable - soc_total  # = net_before_tax
    income_tax = lookup_income_tax(amount_for_tax, NUM_DEPENDENTS)

    # 手取額: 住民税が既知の場合のみ計算
    if existing_residence_tax is not None:
        takehome = net_before_tax - income_tax - existing_residence_tax
    else:
        takehome = None

    return {
        COL_BASE:          base,
        COL_OVERTIME:      overtime,
        COL_TECH:          tech,
        COL_TRAVEL:        travel,
        COL_QUAL:          qual,
        COL_COMMUTING:     commuting,
        COL_TAXABLE_TOTAL: taxable_total,
        COL_NON_TAX_COM:   non_tax_com,
        COL_TAXABLE:       taxable,
        COL_HEALTH:        health,
        COL_PENSION:       pension,
        COL_EMPLOYMENT:    employment,
        COL_SOC_TOTAL:     soc_total,
        COL_NET_BEFORE:    net_before_tax,
        COL_INCOME_TAX:    income_tax,
        COL_RESIDENCE_TAX: None,   # 住民税は手動入力（市区町村が決定）
        COL_TAKEHOME:      takehome,
    }


# ==========================================================================
# 給料.xlsx の読み書き
# ==========================================================================

def find_row_index(ws, year: int, month: int) -> int | None:
    """明細シートで指定年月の行番号（1始まり）を返す"""
    for row in ws.iter_rows(min_row=2):
        if row[COL_YEAR].value == year and row[COL_MONTH].value == month:
            return row[0].row
    return None


def write_salary_to_ws(salary: dict, ws, row_idx: int) -> list[str]:
    """
    計算した給与データを明細シートの指定行に書き込む。
    None 値の項目はスキップして既存値を保持する。

    Returns:
        更新したカラムの説明リスト（ログ用）
    """
    col_names = {
        COL_BASE:          "基本給",
        COL_OVERTIME:      "時間外手当",
        COL_TECH:          "技術手当",
        COL_TRAVEL:        "出向手当",
        COL_QUAL:          "資格手当",
        COL_COMMUTING:     "交通費",
        COL_TAXABLE_TOTAL: "課税支給合計",
        COL_NON_TAX_COM:   "非課税通勤費",
        COL_TAXABLE:       "課税額",
        COL_HEALTH:        "健康保険料",
        COL_PENSION:       "厚生年金",
        COL_EMPLOYMENT:    "雇用保険料",
        COL_SOC_TOTAL:     "社保合計",
        COL_NET_BEFORE:    "差引支給額",
        COL_INCOME_TAX:    "所得税",
        COL_RESIDENCE_TAX: "住民税",
        COL_TAKEHOME:      "手取額",
    }
    updated = []
    for col_idx, value in salary.items():
        if value is None:
            continue
        cell = ws.cell(row=row_idx, column=col_idx + 1)  # openpyxl は 1始まり
        old_val = cell.value
        cell.value = value
        name = col_names.get(col_idx, f"Col{col_idx}")
        updated.append(f"{name}: {old_val} -> {value}")
    return updated


# ==========================================================================
# メイン処理
# ==========================================================================

def main() -> None:
    print("=" * 64)
    print(f"  給与計算スクリプト  [{EMPLOYEE_NAME}]")
    print(f"  締め日: 毎月{CUTOFF_DAY}日（前月{CUTOFF_DAY+1}日〜当月{CUTOFF_DAY}日）")
    print("=" * 64)

    # ---- Step 1: OC作業表の日次データを全ロード ----
    print(f"\n[1] OC作業表をロード中: {OC_FILE}")
    daily_data  = load_oc_daily(OC_FILE)
    daily_ot    = load_daily_ot(OC_FILE)   # AA列（日次OT）
    if not daily_data:
        print("  [エラー] OC作業表にデータがありませんでした")
        return

    oc_min_date = min(daily_data)
    oc_max_date = max(daily_data)
    print(f"  取得日数: {len(daily_data)} 日 ({oc_min_date} 〜 {oc_max_date})")

    # ---- Step 2: 給料テンプレートをコピー ----
    Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
    shutil.copy2(KYURYO_TEMPLATE, OUTPUT_FILE)
    print(f"\n[2] テンプレートをコピー: {KYURYO_TEMPLATE} -> {OUTPUT_FILE}")

    # ---- Step 3: 給料.xlsx を開く ----
    wb = openpyxl.load_workbook(OUTPUT_FILE)
    ws = wb.worksheets[2]  # 3番目のシートが明細

    # ---- Step 4: 計算対象月を特定 ----
    target_months: list[tuple[int, int]] = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        y, m = row[COL_YEAR], row[COL_MONTH]
        if not isinstance(y, int) or not isinstance(m, int):
            continue
        start, end = get_payroll_period(y, m)
        if end >= oc_min_date and start <= oc_max_date:
            target_months.append((y, m))

    if not target_months:
        print("\n  [警告] 計算対象の月が見つかりませんでした")
        return

    # ---- Step 5: 各月の給与計算 ----
    print(f"\n[3] 給与計算（対象: {len(target_months)} か月）")
    print("-" * 64)

    for (year, month) in target_months:
        start, end = get_payroll_period(year, month)
        oc = calc_period_oc(daily_data, start, end, daily_ot)

        # 稼働実績が全くない月はスキップ
        if oc["total_hours"] == 0 and oc["missing_dates"]:
            print(f"\n  {year}年{month:2}月  [{start} 〜 {end}]  データなし（スキップ）")
            continue

        row_idx = find_row_index(ws, year, month)
        if row_idx is None:
            print(f"\n  {year}年{month:2}月: 明細シートに対応行なし（スキップ）")
            continue

        # 既存の住民税を読む（設定済みなら手取額も計算する）
        existing_res_tax_cell = ws.cell(row=row_idx, column=COL_RESIDENCE_TAX + 1).value
        existing_res_tax = int(existing_res_tax_cell) if isinstance(existing_res_tax_cell, (int, float)) else None

        salary = calc_salary(year, month, oc, existing_res_tax)

        # ---- 結果表示 ----
        tech = get_tech_allowance(year, month)
        overtime = salary[COL_OVERTIME]
        income_tax = salary[COL_INCOME_TAX]
        warn = " [注意:期間データ一部欠損]" if oc["missing_dates"] else ""

        print(f"\n  {year}年{month:2}月  [{start} 〜 {end}]{warn}")
        print(
            f"    稼働日数: {oc['working_days']:2}日  "
            f"合計: {oc['total_hours']:6.2f}h  "
            f"所定: {oc['scheduled_hours']:6.2f}h  "
            f"残業: {oc['overtime_hours']:5.2f}h"
        )
        print(
            f"    時間外手当 = ({BASE_SALARY:,} + {tech:,}) / "
            f"{oc['scheduled_hours']:.2f}h * {oc['overtime_hours']:.2f}h"
            f" = {overtime:,} 円"
        )
        amount_for_tax = salary[COL_NET_BEFORE]  # 課税額 - 社保
        print(
            f"    所得税 (扶養{NUM_DEPENDENTS}人): "
            f"課税基準額 {amount_for_tax:,} 円  => {income_tax:,} 円"
        )

        updated = write_salary_to_ws(salary, ws, row_idx)
        for msg in updated:
            print(f"      {msg}")

    # ---- Step 6: 保存 ----
    wb.save(OUTPUT_FILE)
    print("\n" + "=" * 64)
    print(f"  完了: {OUTPUT_FILE}")
    print()
    print("  [注意] 住民税は市区町村通知に基づき手動入力が必要です。")
    print("         住民税を入力すると、次回実行時に手取額が自動計算されます。")
    print("=" * 64)


if __name__ == "__main__":
    main()
