#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OC作業表から給与計算の「途中計算」が分かる詳細レポートを xlsx で出力する。

【使い方】
    cd c:/Users/MiyauchiHitoshi/HRM
    $env:PYTHONUTF8=1; py -3.12 scripts/salary_detail.py

【入力ファイル】
    template/OC作業表（宮内）2025年度.xlsx  … FY2025稼働データ
    template/OC作業表（宮内）2026年度.xlsx  … FY2026稼働データ
    template/給料.xlsx                       … 対象月・住民税の参照用

【出力ファイル】
    output/給料_詳細計算.xlsx
        Sheet1 計算明細  : 月ごとに全ステップの途中計算を縦展開
        Sheet2 月次サマリー: 主要項目を月別横一覧

【途中計算の構成（各月ブロック）】
    1. 稼働集計       所定日数・所定時間・平日/休日稼働時間
    2. 残業時間計算   集計ベースOT と 日次OT（AA列）の比較・採用
    3. 時間単価計算   (基本給 + 技術手当) ÷ 所定時間
    4. 時間外手当計算 時間外手当 + 休日手当 → 1,000円丸め
    5. 支給項目       各種手当・課税支給合計・課税額
    6. 社会保険料     健保・年金・雇用保険（料率表示付き）
    7. 控除・手取     差引支給額・所得税（甲欄）・住民税・手取
"""

import math
import sys
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# scripts/ ディレクトリを sys.path に追加（calc_salary をインポートするため）
sys.path.insert(0, str(Path(__file__).parent))
from calc_salary import (
    BASE_SALARY,
    COL_MONTH,
    COL_RESIDENCE_TAX,
    COL_YEAR,
    DAILY_STANDARD_HOURS,
    HOLIDAY_PREMIUM,
    KYURYO_TEMPLATE,
    NUM_DEPENDENTS,
    OUTPUT_DIR,
    PENSION_FIXED,
    QUAL_ALLOWANCE,
    TRAVEL_ALLOWANCE,
    calc_period_oc,
    get_commuting,
    get_employment_insurance_rate,
    get_health_insurance,
    get_payroll_period,
    get_tech_allowance,
    load_daily_ot,
    load_oc_daily,
    lookup_income_tax,
)

# ==========================================================================
# 設定
# ==========================================================================

# 両年度の OC作業表を読み込む（日次データをマージ）
OC_FILES = [
    "template/OC作業表（宮内）2025年度.xlsx",
    "template/OC作業表（宮内）2026年度.xlsx",
]
OUTPUT_FILE = f"{OUTPUT_DIR}/給料_詳細計算.xlsx"

# ==========================================================================
# スタイル定義
# ==========================================================================

# ── 背景色 ──────────────────────────────────────────────────────────────
_FILL_MONTH     = PatternFill("solid", fgColor="1F4E79")   # 月ヘッダー（濃い青）
_FILL_SECTION   = PatternFill("solid", fgColor="BDD7EE")   # セクション見出し（薄い青）
_FILL_RESULT    = PatternFill("solid", fgColor="FFF2CC")   # 結果行（薄い黄）
_FILL_TOTAL     = PatternFill("solid", fgColor="E2EFDA")   # 合計行（薄い緑）

# ── フォント ─────────────────────────────────────────────────────────────
_FONT_MONTH    = Font(bold=True, color="FFFFFF",  size=12)
_FONT_SECTION  = Font(bold=True, color="1F4E79",  size=10)
_FONT_NORMAL   = Font(color="000000", size=10)
_FONT_FORMULA  = Font(color="595959", size=9, italic=True)
_FONT_RESULT   = Font(bold=True, color="000000", size=10)

# ── 罫線 ─────────────────────────────────────────────────────────────────
def _thin(color="CCCCCC"):
    s = Side(border_style="thin", color=color)
    return Border(left=s, right=s, top=s, bottom=s)

def _bottom_only(color="AAAAAA"):
    s = Side(border_style="thin", color=color)
    return Border(bottom=s)

# ── 配置 ─────────────────────────────────────────────────────────────────
_AL  = Alignment(horizontal="left",  vertical="center", wrap_text=False)
_AR  = Alignment(horizontal="right", vertical="center")
_AC  = Alignment(horizontal="center",vertical="center")

# ── 数値フォーマット ──────────────────────────────────────────────────────
FMT_INT   = "#,##0"
FMT_FLOAT = "#,##0.00"
FMT_YEN   = '¥#,##0'
FMT_PCT   = "0.00%"


# ==========================================================================
# ユーティリティ
# ==========================================================================

def _load_all_oc(oc_files: list[str]) -> tuple[dict, dict]:
    """複数の OC作業表ファイルを読み込んでマージする。
    同日が複数ファイルに存在する場合は先読みファイルを優先する（first-wins）。
    """
    daily: dict[date, float] = {}
    daily_ot: dict[date, float] = {}
    for f in oc_files:
        if not Path(f).exists():
            print(f"  [スキップ] ファイルが見つかりません: {f}")
            continue
        d = load_oc_daily(f)
        ot = load_daily_ot(f)
        # first-wins でマージ
        for k, v in d.items():
            daily.setdefault(k, v)
        for k, v in ot.items():
            daily_ot.setdefault(k, v)
    return daily, daily_ot


def _load_kyuryo_months(ky_file: str) -> list[tuple[int, int, int | None]]:
    """給料.xlsx の明細シートから (年, 月, 住民税 or None) のリストを取得する。"""
    wb = openpyxl.load_workbook(ky_file, data_only=True)
    ws = wb.worksheets[2]  # 3番目のシートが明細
    rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        y, m = row[COL_YEAR], row[COL_MONTH]
        if not (isinstance(y, int) and isinstance(m, int)):
            continue
        res_tax_val = row[COL_RESIDENCE_TAX]
        res_tax = int(res_tax_val) if isinstance(res_tax_val, (int, float)) else None
        rows.append((y, m, res_tax))
    return rows


# ==========================================================================
# 中間計算データ構造の組み立て
# ==========================================================================

def _build_month_data(
    year: int,
    month: int,
    daily: dict,
    daily_ot: dict,
    residence_tax: int | None,
) -> dict | None:
    """1か月分の給与計算の全中間値を辞書にまとめて返す。
    OC データがない月は None を返す。
    """
    start, end = get_payroll_period(year, month)
    oc = calc_period_oc(daily, start, end, daily_ot)

    if oc["total_hours"] == 0 and oc["missing_dates"]:
        return None  # データなしはスキップ

    base     = BASE_SALARY
    tech     = get_tech_allowance(year, month)
    travel   = TRAVEL_ALLOWANCE
    qual     = QUAL_ALLOWANCE
    comm     = get_commuting(year, month)
    health   = get_health_insurance(year, month)
    pension  = PENSION_FIXED
    ei_rate  = get_employment_insurance_rate(year, month)

    # ── 残業時間 ──
    sched_h    = oc["scheduled_hours"]
    agg_ot     = round(max(0.0, oc["weekday_hours"] - sched_h), 2)
    daily_ot_h = oc["daily_ot_hours"]
    ot_hours   = oc["overtime_hours"]  # = max(agg_ot, daily_ot_h)
    ot_adopted = "集計ベース" if agg_ot >= daily_ot_h else "日次OT（AA列）"

    # ── 時間単価 ──
    hourly = (base + tech) / sched_h if sched_h > 0 else 0.0

    # ── 時間外手当 ──
    ot_raw      = hourly * ot_hours
    holiday_raw = hourly * oc["weekend_hours"] * HOLIDAY_PREMIUM
    total_raw   = ot_raw + holiday_raw
    overtime    = int(round(total_raw, -3))

    # ── 支給 ──
    taxable_total = base + overtime + tech + travel + qual + comm
    non_tax_com   = comm
    taxable       = taxable_total - non_tax_com

    # ── 社保 ──
    employment = math.floor(taxable_total * ei_rate)
    soc_total  = health + pension + employment

    # ── 控除・手取 ──
    net_before = taxable - soc_total
    income_tax = lookup_income_tax(net_before, NUM_DEPENDENTS)
    takehome   = (net_before - income_tax - residence_tax
                  if residence_tax is not None else None)

    return {
        # 期間
        "year": year, "month": month,
        "start": start, "end": end,
        # 稼働集計
        "oc": oc,
        "sched_h": sched_h,
        "agg_ot": agg_ot,
        "daily_ot_h": daily_ot_h,
        "ot_hours": ot_hours,
        "ot_adopted": ot_adopted,
        # 単価
        "hourly": round(hourly, 4),
        # 時間外手当
        "ot_raw": round(ot_raw, 2),
        "holiday_raw": round(holiday_raw, 2),
        "total_raw": round(total_raw, 2),
        "overtime": overtime,
        # 支給項目
        "base": base, "tech": tech, "travel": travel,
        "qual": qual, "comm": comm,
        "taxable_total": taxable_total,
        "non_tax_com": non_tax_com,
        "taxable": taxable,
        # 社保
        "health": health, "pension": pension,
        "ei_rate": ei_rate, "employment": employment,
        "soc_total": soc_total,
        # 控除・手取
        "net_before": net_before,
        "income_tax": income_tax,
        "residence_tax": residence_tax,
        "takehome": takehome,
    }


# ==========================================================================
# Sheet 1: 計算明細（月ごとの縦展開ブロック）
# ==========================================================================

def _write_detail_sheet(ws, months: list[dict]) -> None:
    """計算明細シートを生成する。

    列構成:
        A (大区分)  B (項目ラベル)  C (計算式・補足)  D (数値)  E (単位)
    """
    ws.title = "計算明細"
    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 50
    ws.column_dimensions["D"].width = 16
    ws.column_dimensions["E"].width = 7
    ws.sheet_properties.tabColor = "1F4E79"
    ws.freeze_panes = None

    row = [1]  # ミュータブルなカウンタ（内部関数から更新するため）

    # ─── 書き込みヘルパー ────────────────────────────────────────────────

    def _month_hdr(label: str):
        """月ヘッダー行（A:E を結合して濃い青）"""
        ws.merge_cells(
            start_row=row[0], start_column=1,
            end_row=row[0],   end_column=5,
        )
        c = ws.cell(row[0], 1, f"  {label}")
        c.fill, c.font, c.alignment = _FILL_MONTH, _FONT_MONTH, _AL
        ws.row_dimensions[row[0]].height = 22
        row[0] += 1

    def _section(label: str):
        """セクション見出し行（A:E を薄い青）"""
        for col in range(1, 6):
            ws.cell(row[0], col).fill = _FILL_SECTION
        c = ws.cell(row[0], 1, f"  {label}")
        c.font, c.alignment = _FONT_SECTION, _AL
        ws.row_dimensions[row[0]].height = 18
        row[0] += 1

    def _data(
        category: str, label: str, formula: str,
        value, unit: str = "",
        highlight: bool = False,
        is_total: bool = False,
    ):
        """データ行を1行書き込む。"""
        fill = _FILL_TOTAL if is_total else (_FILL_RESULT if highlight else None)
        font_v = _FONT_RESULT if (highlight or is_total) else _FONT_NORMAL

        def _cell(col, val, fmt=None, align=_AL, fnt=None):
            c = ws.cell(row[0], col, val)
            c.alignment = align
            c.font = fnt or _FONT_NORMAL
            if fill:
                c.fill = fill
            if fmt:
                c.number_format = fmt
            c.border = _thin()

        _cell(1, f"  {category}")
        _cell(2, label)
        _cell(3, formula, fnt=_FONT_FORMULA)

        # 数値列
        if isinstance(value, (int, float)):
            fmt_v = FMT_FLOAT if isinstance(value, float) else FMT_INT
            _cell(4, value, fmt=fmt_v, align=_AR, fnt=font_v)
        else:
            _cell(4, value, align=_AR, fnt=font_v)

        _cell(5, unit, align=_AC)
        row[0] += 1

    def _blank():
        row[0] += 1

    # ─── 各月のブロックを出力 ────────────────────────────────────────────

    for md in months:
        oc = md["oc"]

        # ── 月ヘッダー ──
        _month_hdr(f"{md['year']}年{md['month']:02d}月 給与明細  "
                   f"（計算期間: {md['start']} 〜 {md['end']}）")

        # ── 1. 稼働集計 ──
        _section("① 稼働集計")
        _data("稼働集計", "所定労働日数", "月〜金かつ祝日・年末年始でない日",
              oc["scheduled_days"], "日")
        _data("稼働集計", "所定労働時間",
              f"{oc['scheduled_days']}日 × {DAILY_STANDARD_HOURS}h/日",
              oc["scheduled_hours"], "h")
        _data("稼働集計", "平日稼働日数", "OC作業表に記録あり（月〜金）",
              oc["weekday_days"], "日")
        _data("稼働集計", "平日稼働時間", "D〜S列合計（平日分）",
              oc["weekday_hours"], "h")
        _data("稼働集計", "休日稼働日数", "土日・祝日・年末年始に稼働した日数",
              oc["weekend_days"], "日")
        _data("稼働集計", "休日稼働時間", "D〜S列合計（休日分）",
              oc["weekend_hours"], "h")
        _data("稼働集計", "合計稼働時間", "平日稼働 + 休日稼働",
              oc["total_hours"], "h", is_total=True)

        # ── 2. 残業時間の計算 ──
        _section("② 残業時間の計算")
        _data("残業計算", "集計ベースOT",
              f"max(0,  平日稼働 {oc['weekday_hours']:.2f}h − 所定 {oc['scheduled_hours']:.2f}h)",
              md["agg_ot"], "h")
        _data("残業計算", "日次OT（AA列合計）",
              "OC作業表 AA列（深夜残業欄）= 各日の残業h の合計",
              md["daily_ot_h"], "h")
        _data("残業計算", "採用残業時間",
              f"max({md['agg_ot']:.2f}, {md['daily_ot_h']:.2f})  →  {md['ot_adopted']}を採用",
              md["ot_hours"], "h", highlight=True)

        # ── 3. 時間単価の計算 ──
        _section("③ 時間単価の計算")
        _data("時間単価", "基本給",   "", md["base"],   "円")
        _data("時間単価", "技術手当", "", md["tech"],   "円")
        _data("時間単価", "月所定時間", "", oc["scheduled_hours"], "h")
        hourly_fmt = f"({md['base']:,} + {md['tech']:,}) ÷ {oc['scheduled_hours']:.2f}h"
        _data("時間単価", "時間単価", hourly_fmt,
              md["hourly"], "円/h", highlight=True)

        # ── 4. 時間外手当の計算 ──
        _section("④ 時間外手当の計算")
        _data("時間外手当", "時間外手当（端数前）",
              f"{md['hourly']:.4f} × {md['ot_hours']:.2f}h",
              md["ot_raw"], "円")
        _data("時間外手当", "休日手当（端数前）",
              f"{md['hourly']:.4f} × {oc['weekend_hours']:.2f}h × {HOLIDAY_PREMIUM}倍",
              md["holiday_raw"], "円")
        _data("時間外手当", "時間外計（端数前）",
              f"{md['ot_raw']:.2f} + {md['holiday_raw']:.2f}",
              md["total_raw"], "円")
        _data("時間外手当", "時間外手当（1,000円四捨五入）",
              "round(上記合計, -3)",
              md["overtime"], "円", highlight=True)

        # ── 5. 支給項目 ──
        _section("⑤ 支給項目")
        _data("支給", "基本給",   "", md["base"],    "円")
        _data("支給", "時間外手当", "", md["overtime"], "円")
        _data("支給", "技術手当",  "", md["tech"],    "円")
        _data("支給", "出向手当",  "", md["travel"],  "円")
        _data("支給", "資格手当",  "", md["qual"],    "円")
        _data("支給", "交通費",    "", md["comm"],    "円")
        _data("支給", "課税支給合計",
              "上記 6 項目の合計",
              md["taxable_total"], "円", is_total=True)
        _data("支給", "（非課税通勤費）",
              "交通費を全額非課税扱い",
              md["non_tax_com"], "円")
        _data("支給", "課税額",
              f"{md['taxable_total']:,} − {md['non_tax_com']:,}（通勤費）",
              md["taxable"], "円", highlight=True)

        # ── 6. 社会保険料 ──
        _section("⑥ 社会保険料")
        _data("社保", "健康保険料",
              "標準報酬月額等級に基づく折半額（月改定あり）",
              md["health"], "円")
        _data("社保", "厚生年金",
              "標準報酬月額等級に基づく折半額",
              md["pension"], "円")
        _data("社保", "雇用保険料",
              f"課税支給合計 {md['taxable_total']:,}円 × {md['ei_rate']*100:.2f}%（切り捨て）",
              md["employment"], "円")
        _data("社保", "社会保険料合計",
              f"{md['health']:,} + {md['pension']:,} + {md['employment']:,}",
              md["soc_total"], "円", is_total=True)

        # ── 7. 控除・手取 ──
        _section("⑦ 控除・手取の計算")
        _data("控除", "差引支給額",
              f"課税額 {md['taxable']:,} − 社保 {md['soc_total']:,}",
              md["net_before"], "円")
        _data("控除", "所得税課税基準額",
              "= 差引支給額（課税給与所得に相当）",
              md["net_before"], "円")
        _data("控除", f"所得税（令和8年甲欄, 扶養{NUM_DEPENDENTS}人）",
              "月額表ルックアップ（復興特別所得税 2.1% 含む）",
              md["income_tax"], "円", highlight=True)
        if md["residence_tax"] is not None:
            _data("控除", "住民税",
                  "市区町村通知額",
                  md["residence_tax"], "円")
            if md["takehome"] is not None:
                _data("控除", "手取額",
                      f"差引支給額 {md['net_before']:,} − 所得税 {md['income_tax']:,}"
                      f" − 住民税 {md['residence_tax']:,}",
                      md["takehome"], "円", is_total=True)
        else:
            _data("控除", "住民税", "手動入力（市区町村通知による）", "未設定", "円")
            _data("控除", "手取額", "住民税が確定次第、再実行してください", "—", "円")

        _blank()

    # 列ヘッダー行（最上部）は付けない（ブロック形式のため不要）


# ==========================================================================
# Sheet 2: 月次サマリー（横展開比較表）
# ==========================================================================

def _write_summary_sheet(ws, months: list[dict]) -> None:
    """主要給与項目を月別横展開する比較表シートを生成する。"""
    ws.title = "月次サマリー"
    ws.sheet_properties.tabColor = "375623"

    ITEMS = [
        # (表示ラベル, dictキー, 数値フォーマット)
        ("計算期間",           None,            "@"),
        ("",                   None,            "@"),  # 区切り
        ("【稼働集計】",        None,            "@"),
        ("所定日数",           "scheduled_days", FMT_INT),
        ("所定時間 (h)",       "scheduled_hours", FMT_FLOAT),
        ("平日稼働日数",       "weekday_days",   FMT_INT),
        ("平日稼働時間 (h)",   "weekday_hours",  FMT_FLOAT),
        ("休日稼働日数",       "weekend_days",   FMT_INT),
        ("休日稼働時間 (h)",   "weekend_hours",  FMT_FLOAT),
        ("合計稼働時間 (h)",   "total_hours",    FMT_FLOAT),
        ("集計ベースOT (h)",   "agg_ot",         FMT_FLOAT),
        ("日次OT/AA列 (h)",    "daily_ot_h",     FMT_FLOAT),
        ("採用残業時間 (h)",   "ot_hours",       FMT_FLOAT),
        ("",                   None,             "@"),
        ("【単価・手当計算】",  None,             "@"),
        ("時間単価 (円/h)",    "hourly",         FMT_FLOAT),
        ("時間外手当（端数前）", "total_raw",     FMT_FLOAT),
        ("時間外手当（丸め後）","overtime",       FMT_YEN),
        ("",                   None,             "@"),
        ("【支給項目】",        None,             "@"),
        ("基本給",             "base",           FMT_YEN),
        ("技術手当",           "tech",           FMT_YEN),
        ("出向手当",           "travel",         FMT_YEN),
        ("資格手当",           "qual",           FMT_YEN),
        ("交通費",             "comm",           FMT_YEN),
        ("課税支給合計",       "taxable_total",  FMT_YEN),
        ("課税額",             "taxable",        FMT_YEN),
        ("",                   None,             "@"),
        ("【社会保険料】",      None,             "@"),
        ("健康保険料",         "health",         FMT_YEN),
        ("厚生年金",           "pension",        FMT_YEN),
        ("雇用保険料",         "employment",     FMT_YEN),
        ("社保合計",           "soc_total",      FMT_YEN),
        ("",                   None,             "@"),
        ("【控除・手取】",      None,             "@"),
        ("差引支給額",         "net_before",     FMT_YEN),
        ("所得税",             "income_tax",     FMT_YEN),
        ("住民税",             "residence_tax",  FMT_YEN),
        ("手取額",             "takehome",       FMT_YEN),
    ]

    # 列幅
    ws.column_dimensions["A"].width = 22
    for i, md in enumerate(months):
        col_letter = get_column_letter(i + 2)
        ws.column_dimensions[col_letter].width = 14

    # ヘッダー行（1行目: 年月）
    ws.cell(1, 1, "項目").fill = _FILL_MONTH
    ws.cell(1, 1).font = _FONT_MONTH
    ws.cell(1, 1).alignment = _AC
    for i, md in enumerate(months):
        c = ws.cell(1, i + 2, f"{md['year']}/{md['month']:02d}")
        c.fill = _FILL_MONTH
        c.font = _FONT_MONTH
        c.alignment = _AC
    ws.freeze_panes = "B2"

    # データ行
    for r_idx, (label, key, fmt) in enumerate(ITEMS, start=2):
        # ラベル列
        lc = ws.cell(r_idx, 1, label)
        lc.alignment = _AL
        lc.border = _thin()

        # 区切り行・セクションヘッダー
        if label == "" or label.startswith("【"):
            is_sec = label.startswith("【")
            for col in range(1, len(months) + 2):
                c = ws.cell(r_idx, col)
                if is_sec:
                    c.fill = _FILL_SECTION
                    c.font = _FONT_SECTION
            if is_sec:
                lc.value = f"  {label}"
            continue

        # 各月の値
        for i, md in enumerate(months):
            col = i + 2
            dc = ws.cell(r_idx, col)
            dc.alignment = _AR
            dc.border = _thin()

            # ocサブディクショナリかトップレベルかを判定
            if key in md:
                val = md[key]
            elif key in md.get("oc", {}):
                val = md["oc"][key]
            else:
                val = None

            # 計算期間行は特別処理
            if label == "計算期間":
                dc.value = f"{md['start']} 〜 {md['end']}"
                dc.alignment = _AC
                continue

            if val is None:
                dc.value = "—"
                continue

            dc.value = val
            dc.number_format = fmt

            # 合計系・強調
            if label in ("合計稼働時間 (h)", "採用残業時間 (h)",
                         "課税支給合計", "社保合計", "手取額"):
                dc.fill = _FILL_TOTAL
                dc.font = _FONT_RESULT
            elif label in ("時間外手当（丸め後）", "課税額", "差引支給額"):
                dc.fill = _FILL_RESULT
                dc.font = _FONT_RESULT


# ==========================================================================
# メイン処理
# ==========================================================================

def main() -> None:
    print("=" * 68)
    print("  給与計算 詳細レポート生成")
    print("=" * 68)

    # ── Step 1: OC作業表の読み込み ──
    print("\n[1] OC作業表を読み込み中...")
    daily, daily_ot = _load_all_oc(OC_FILES)
    if not daily:
        print("  [エラー] OC データが空です。ファイルパスを確認してください。")
        return
    oc_min = min(daily)
    oc_max = max(daily)
    print(f"  日次データ: {len(daily)} 件  ({oc_min} 〜 {oc_max})")
    print(f"  日次OTデータ: {len(daily_ot)} 件")

    # ── Step 2: 対象月リストの取得 ──
    print(f"\n[2] 給料.xlsx から対象月を取得中: {KYURYO_TEMPLATE}")
    ky_months = _load_kyuryo_months(KYURYO_TEMPLATE)

    # ── Step 3: 各月の中間計算データを組み立て ──
    print("\n[3] 中間計算データを生成中...")
    months_data = []
    for year, month, res_tax in ky_months:
        start, end = get_payroll_period(year, month)
        # OC範囲外はスキップ
        if end < oc_min or start > oc_max:
            continue
        md = _build_month_data(year, month, daily, daily_ot, res_tax)
        if md is None:
            print(f"  {year}年{month:02d}月: OC データなし → スキップ")
            continue
        warn = "  ⚠ 期間の一部が OC 未記録" if md["oc"]["missing_dates"] else ""
        print(f"  {year}年{month:02d}月  [{start} 〜 {end}]"
              f"  所定:{md['oc']['scheduled_days']}日"
              f"  稼働:{md['oc']['total_hours']:.2f}h"
              f"  残業:{md['ot_hours']:.2f}h"
              f"  時外手当:{md['overtime']:,}円"
              f"{warn}")
        months_data.append(md)

    if not months_data:
        print("\n  [警告] 出力対象の月がありませんでした。")
        return

    # ── Step 4: xlsx の生成 ──
    print(f"\n[4] xlsx を生成中: {OUTPUT_FILE}")
    Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()

    # Sheet1: 計算明細
    ws1 = wb.active
    _write_detail_sheet(ws1, months_data)

    # Sheet2: 月次サマリー
    ws2 = wb.create_sheet()
    _write_summary_sheet(ws2, months_data)

    wb.save(OUTPUT_FILE)
    print(f"  完了: {OUTPUT_FILE}")
    print(f"\n  Sheet1「計算明細」 : {len(months_data)} か月分の途中計算を縦展開")
    print(f"  Sheet2「月次サマリー」: {len(months_data)} か月 × {38} 項目の横展開比較表")
    print("\n" + "=" * 68)


if __name__ == "__main__":
    main()
