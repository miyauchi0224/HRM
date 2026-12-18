#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
給料.xlsx の全行に対して OC作業表（両年度）の計算値と比較し、
差異のある月を黄色ハイライト + 稼働明細列 + 差異まとめシートを追記する。

【使い方】
    $env:PYTHONUTF8=1; py -3.12 scripts/check_salary.py

【入力ファイル】
    template/給料.xlsx                       比較元：既存の給与データ
    template/OC作業表（宮内）2025年度.xlsx    FY2025稼働データ（2025/4〜2026/3）
    template/OC作業表（宮内）2026年度.xlsx    FY2026稼働データ（2026/4〜）

【出力ファイル】
    output/給料_チェック.xlsx
      明細シート:
        Z列  : チェック（差異あり/○/OC未記録）
        AA列 : 計算期間_開始
        AB列 : 計算期間_終了
        AC列 : 所定日数（平日）
        AD列 : 平日稼働日数
        AE列 : 休日稼働日数
        AF列 : 稼働時間(h)
        AG列 : 所定時間(h)
        AH列 : 残業時間(h)
        AI列 : 深夜残業(h)  ← OC作業表AA列
        AJ列 : OC計算_時間外手当
        AK列 : 差異_時間外手当（給料.xlsx − OC計算）
      差異まとめシート:
        月別差異一覧 / 稼働サマリー / 項目別差異合計

【OC列定義】
    B列 (1): 日付
    D〜S列 (3〜18): プロジェクト別稼働時間
    AA列 (26): 深夜残業時間（22:00以降）
"""

import shutil
import sys
from datetime import date
from datetime import datetime as _dt
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

# scripts/ を Python パスに追加
sys.path.insert(0, str(Path(__file__).parent))
from calc_salary import (
    DAILY_STANDARD_HOURS,
    KYURYO_TEMPLATE,
    OC_SKIP_SHEETS,
    OUTPUT_DIR,
    COL_BASE,
    COL_COMMUTING,
    COL_EMPLOYMENT,
    COL_HEALTH,
    COL_INCOME_TAX,
    COL_MONTH,
    COL_NET_BEFORE,
    COL_NON_TAX_COM,
    COL_OVERTIME,
    COL_PENSION,
    COL_QUAL,
    COL_RESIDENCE_TAX,
    COL_SOC_TOTAL,
    COL_TAXABLE,
    COL_TAXABLE_TOTAL,
    COL_TECH,
    COL_TRAVEL,
    COL_YEAR,
    calc_period_oc,
    calc_salary,
    get_payroll_period,
    load_daily_ot,
    load_oc_daily,
)

# ---- OC作業表（両年度） ----
OC_FILES = [
    "template/OC作業表（宮内）2025年度.xlsx",
    "template/OC作業表（宮内）2026年度.xlsx",
]

# OC作業表の深夜残業列（0始まり）

# 出力ファイル
OUTPUT_CHECK_FILE = f"{OUTPUT_DIR}/給料_チェック.xlsx"

# ---- 出力Excel の追加列（0始まりインデックス） ----
COL_CHECK        = 25  # Z : チェック（既存）
COL_PERIOD_START = 26  # AA: 計算期間_開始
COL_PERIOD_END   = 27  # AB: 計算期間_終了
COL_SCHED_DAYS   = 28  # AC: 所定日数（平日のみ）
COL_WEEKDAY_DAYS = 29  # AD: 平日稼働日数
COL_WEEKEND_DAYS = 30  # AE: 休日稼働日数
COL_TOTAL_HOURS  = 31  # AF: 稼働時間(h)
COL_SCHED_HOURS  = 32  # AG: 所定時間(h)
COL_OT_HOURS     = 33  # AH: 残業時間(h)
COL_NIGHT_HOURS  = 34  # AI: 深夜残業(h)
COL_OC_OVERTIME  = 35  # AJ: OC計算_時間外手当
COL_DIFF_OVERTIME= 36  # AK: 差異_時間外手当

# 比較対象カラム（スクリプトで計算可能な項目）
CHECK_COLS: dict[int, str] = {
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
}

# スタイル
FILL_DIFF    = PatternFill(fill_type="solid", fgColor="FFFF00")  # 黄: 差異
FILL_HEADER  = PatternFill(fill_type="solid", fgColor="D9E1F2")  # 薄青: ヘッダー
FILL_SUMMARY = PatternFill(fill_type="solid", fgColor="E2EFDA")  # 薄緑: サマリー
FONT_DIFF    = Font(bold=True, color="CC0000")
FONT_OK      = Font(color="006100")
FONT_SKIP    = Font(color="808080")
FONT_HEADER  = Font(bold=True)


# ==========================================================================
# OC 読み込み
# ==========================================================================

def load_merged_oc(oc_files: list[str]) -> dict[date, float]:
    """
    両年度OC作業表を読み込んでマージした日次稼働辞書を返す。

    先勝ち（first-wins）方式: 同一日付が複数ファイルに存在する場合（例: FY2025の
    「2026年3月」シート と FY2026の「3月」シートの重複）は最初のファイルを優先する。
    これにより年度またぎの二重計上を防ぐ。
    """
    merged: dict[date, float] = {}
    for path in oc_files:
        if not Path(path).exists():
            print(f"  [警告] ファイルなし: {path}")
            continue
        daily = load_oc_daily(path)
        added = 0
        for d, h in daily.items():
            if d not in merged:  # 先勝ち: 既存日付は上書きしない
                merged[d] = h
                added += 1
        print(f"  {path}: {len(daily)} 日分 (新規追加: {added} 日)")
    return merged


def load_merged_daily_ot(oc_files: list[str]) -> dict[date, float]:
    """
    両年度OC作業表のAA列（日次OT時間）をマージして返す。先勝ち方式。

    OC票では「深夜残業時間」と表記されているが、実態は日次残業時間
    （当日稼働h − 7.25h）であり、休日出勤割増の計算基礎として使用する。
    """
    merged: dict[date, float] = {}
    for path in oc_files:
        if not Path(path).exists():
            continue
        daily_ot = load_daily_ot(path)
        for d, v in daily_ot.items():
            if d not in merged:
                merged[d] = v
    return merged



# ==========================================================================
# 比較ロジック
# ==========================================================================

def compare_row(ws_row: tuple, calculated: dict) -> list[str]:
    """差異のある項目の説明リスト（既存→計算値）を返す"""
    diffs = []
    for col_idx, col_name in CHECK_COLS.items():
        existing = ws_row[col_idx].value
        calc = calculated.get(col_idx)
        if existing is None or calc is None:
            continue
        try:
            if abs(int(existing) - int(calc)) >= 1:
                diffs.append(f"{col_name}({int(existing):,}→{int(calc):,})")
        except (TypeError, ValueError):
            continue
    return diffs


def build_check_note(diffs: list[str], max_items: int = 3) -> str:
    if not diffs:
        return "○"
    note = "差異: " + " / ".join(diffs[:max_items])
    if len(diffs) > max_items:
        note += f" 他{len(diffs) - max_items}件"
    return note


# ==========================================================================
# Excel 書き込みヘルパー
# ==========================================================================

def set_header(ws, col0: int, text: str, row: int = 1) -> None:
    """ヘッダー行に列タイトルを書き込む"""
    c = ws.cell(row=row, column=col0 + 1)
    c.value = text
    c.font = FONT_HEADER
    c.fill = FILL_HEADER
    c.alignment = Alignment(horizontal="center", wrap_text=True)


def write_detail(ws, row_idx: int, oc: dict, night_h: float, calc_ot: int, existing_ot) -> None:
    """稼働明細列（AA〜AK）を書き込む"""
    vals = {
        COL_SCHED_DAYS:   oc["scheduled_days"],   # 所定日数（平日）
        COL_WEEKDAY_DAYS: oc["weekday_days"],      # 平日稼働日数
        COL_WEEKEND_DAYS: oc["weekend_days"],      # 休日稼働日数
        COL_TOTAL_HOURS:  oc["total_hours"],
        COL_SCHED_HOURS:  oc["scheduled_hours"],
        COL_OT_HOURS:     oc["overtime_hours"],
        COL_NIGHT_HOURS:  night_h,
        COL_OC_OVERTIME:  calc_ot,
    }
    for col0, val in vals.items():
        ws.cell(row=row_idx, column=col0 + 1).value = val

    # 差異_時間外手当 = 給料.xlsx − OC計算
    if isinstance(existing_ot, (int, float)):
        ws.cell(row=row_idx, column=COL_DIFF_OVERTIME + 1).value = int(existing_ot) - calc_ot


def style_detail_cols(ws, row_idx: int, has_diff: bool) -> None:
    """明細列のセルスタイルを適用"""
    if has_diff:
        for col0 in range(COL_PERIOD_START, COL_DIFF_OVERTIME + 1):
            ws.cell(row=row_idx, column=col0 + 1).fill = FILL_DIFF


# ==========================================================================
# 差異まとめシート生成
# ==========================================================================

def build_summary_sheet(
    wb: openpyxl.Workbook,
    diff_months: list,
    ok_months: list,
    skip_months: list,
    col_sums: dict[str, dict],
    today: str,
) -> None:
    """
    '差異まとめ' シートを生成する。

    col_sums: {項目名: {'kyuryo': 合計, 'oc': 合計, 'diff': 合計}}
    """
    if "差異まとめ" in wb.sheetnames:
        del wb["差異まとめ"]
    ws = wb.create_sheet("差異まとめ")

    row = 1

    # ---- タイトル ----
    ws.cell(row=row, column=1).value = "■ 給与計算差異まとめ"
    ws.cell(row=row, column=1).font = Font(bold=True, size=14)
    row += 1
    ws.cell(row=row, column=1).value = f"作成日: {today}"
    ws.cell(row=row, column=1).font = Font(italic=True, color="808080")
    row += 2

    # ---- 集計サマリー ----
    ws.cell(row=row, column=1).value = "差異あり"
    ws.cell(row=row, column=2).value = len(diff_months)
    ws.cell(row=row, column=2).font = Font(bold=True, color="CC0000")
    row += 1
    ws.cell(row=row, column=1).value = "一致"
    ws.cell(row=row, column=2).value = len(ok_months)
    ws.cell(row=row, column=2).font = Font(color="006100")
    row += 1
    ws.cell(row=row, column=1).value = "OC未記録"
    ws.cell(row=row, column=2).value = len(skip_months)
    ws.cell(row=row, column=2).font = Font(color="808080")
    row += 2

    # ---- 月別差異一覧 ----
    ws.cell(row=row, column=1).value = "【月別差異一覧】"
    ws.cell(row=row, column=1).font = Font(bold=True)
    ws.cell(row=row, column=1).fill = FILL_HEADER
    row += 1

    headers = ["年月", "計算期間", "差異項目数", "主な差異（最大3項目）"]
    for i, h in enumerate(headers, 1):
        c = ws.cell(row=row, column=i)
        c.value = h
        c.font = FONT_HEADER
        c.fill = FILL_HEADER
    row += 1

    for entry in diff_months:
        y, m, diffs, period_s, period_e = entry[0], entry[1], entry[2], entry[3], entry[4]
        ws.cell(row=row, column=1).value = f"{y}年{m:02}月"
        ws.cell(row=row, column=2).value = f"{period_s} 〜 {period_e}"
        ws.cell(row=row, column=3).value = len(diffs)
        ws.cell(row=row, column=3).font = Font(bold=True, color="CC0000")
        ws.cell(row=row, column=4).value = " / ".join(diffs[:3])
        if len(diffs) > 3:
            ws.cell(row=row, column=4).value += f" 他{len(diffs)-3}件"
        row += 1
    row += 1

    # ---- 稼働サマリー ----
    ws.cell(row=row, column=1).value = "【稼働時間サマリー（差異月のみ）】"
    ws.cell(row=row, column=1).font = Font(bold=True)
    ws.cell(row=row, column=1).fill = FILL_SUMMARY
    row += 1

    hdrs2 = [
        "年月", "計算期間", "所定日数\n(平日)", "平日\n稼働日数", "休日\n稼働日数",
        "稼働時間(h)", "所定時間(h)", "残業時間(h)", "深夜残業(h)",
        "OC計算_時間外手当", "給料.xlsx_時間外手当", "差異額",
    ]
    for i, h in enumerate(hdrs2, 1):
        c = ws.cell(row=row, column=i)
        c.value = h
        c.font = FONT_HEADER
        c.fill = FILL_SUMMARY
    row += 1

    for entry in diff_months:
        y, m, diffs, period_s, period_e = entry[:5]
        oc_data  = entry[5] if len(entry) > 5 else {}
        night_h  = entry[6] if len(entry) > 6 else 0
        calc_ot  = entry[7] if len(entry) > 7 else None
        exist_ot = entry[8] if len(entry) > 8 else None

        ws.cell(row=row, column=1).value  = f"{y}年{m:02}月"
        ws.cell(row=row, column=2).value  = f"{period_s} 〜 {period_e}"
        ws.cell(row=row, column=3).value  = oc_data.get("scheduled_days", "")
        ws.cell(row=row, column=4).value  = oc_data.get("weekday_days", "")
        ws.cell(row=row, column=5).value  = oc_data.get("weekend_days", "")
        ws.cell(row=row, column=6).value  = oc_data.get("total_hours", "")
        ws.cell(row=row, column=7).value  = oc_data.get("scheduled_hours", "")
        ws.cell(row=row, column=8).value  = oc_data.get("overtime_hours", "")
        ws.cell(row=row, column=9).value  = night_h
        ws.cell(row=row, column=10).value = calc_ot
        ws.cell(row=row, column=11).value = exist_ot
        if isinstance(exist_ot, (int, float)) and calc_ot is not None:
            diff_ot = int(exist_ot) - int(calc_ot)
            c = ws.cell(row=row, column=12)
            c.value = diff_ot
            c.font = Font(color="CC0000" if diff_ot != 0 else "006100")
        row += 1
    row += 1

    # ---- 項目別差異合計 ----
    ws.cell(row=row, column=1).value = "【項目別差異合計（差異月の集計）】"
    ws.cell(row=row, column=1).font = Font(bold=True)
    ws.cell(row=row, column=1).fill = FILL_HEADER
    row += 1

    hdrs3 = ["項目名", "給料.xlsx 合計", "OC計算 合計", "差額合計"]
    for i, h in enumerate(hdrs3, 1):
        c = ws.cell(row=row, column=i)
        c.value = h
        c.font = FONT_HEADER
        c.fill = FILL_HEADER
    row += 1

    for col_name, sums in col_sums.items():
        if sums["diff"] == 0:
            continue
        ws.cell(row=row, column=1).value = col_name
        ws.cell(row=row, column=2).value = sums["kyuryo"]
        ws.cell(row=row, column=3).value = sums["oc"]
        c = ws.cell(row=row, column=4)
        c.value = sums["diff"]
        c.font = Font(bold=True, color="CC0000" if sums["diff"] != 0 else "006100")
        row += 1

    # 列幅調整
    ws.column_dimensions["A"].width = 12
    ws.column_dimensions["B"].width = 22
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 40


# ==========================================================================
# メイン処理
# ==========================================================================

def main() -> None:
    from datetime import date as date_cls

    today_str = str(date_cls.today())

    print("=" * 68)
    print("  給与差異チェック（両年度OC作業表）")
    print("  勤務日数・稼働時間・残業時間・深夜残業時間 + 差異まとめ")
    print("=" * 68)

    # Step 1: OC読み込み（両年度）
    print("\n[1] OC作業表ロード")
    daily_data   = load_merged_oc(OC_FILES)
    daily_ot_data = load_merged_daily_ot(OC_FILES)   # AA列（日次OT）
    if not daily_data:
        print("  [エラー] データなし")
        return
    oc_min = min(daily_data)
    oc_max = max(daily_data)
    print(f"  通常稼働: {len(daily_data)} 日  日次OTデータ: {len(daily_ot_data)} 日")
    print(f"  期間: {oc_min} 〜 {oc_max}")

    # Step 2: 給料.xlsx をコピー
    Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
    shutil.copy2(KYURYO_TEMPLATE, OUTPUT_CHECK_FILE)
    print(f"\n[2] コピー: {KYURYO_TEMPLATE} → {OUTPUT_CHECK_FILE}")

    wb = openpyxl.load_workbook(OUTPUT_CHECK_FILE)
    ws = wb.worksheets[2]  # 3枚目シートが明細

    # ---- ヘッダー行に追加列を追記 ----
    set_header(ws, COL_CHECK,         "チェック（計算差異）")
    set_header(ws, COL_PERIOD_START,  "計算期間_開始")
    set_header(ws, COL_PERIOD_END,    "計算期間_終了")
    set_header(ws, COL_SCHED_DAYS,    "所定日数\n(平日)")
    set_header(ws, COL_WEEKDAY_DAYS,  "平日\n稼働日数")
    set_header(ws, COL_WEEKEND_DAYS,  "休日\n稼働日数")
    set_header(ws, COL_TOTAL_HOURS,   "稼働時間(h)")
    set_header(ws, COL_SCHED_HOURS,   "所定時間(h)")
    set_header(ws, COL_OT_HOURS,      "残業時間(h)")
    set_header(ws, COL_NIGHT_HOURS,   "深夜残業(h)")
    set_header(ws, COL_OC_OVERTIME,   "OC計算\n時間外手当")
    set_header(ws, COL_DIFF_OVERTIME, "差異_時間外\n(給料-OC)")

    # 追加列の幅
    for col0 in range(COL_CHECK, COL_DIFF_OVERTIME + 1):
        letter = get_column_letter(col0 + 1)
        ws.column_dimensions[letter].width = 14

    # Step 3: 全行を比較
    print(f"\n[3] 月別差異チェック")
    print("-" * 68)

    diff_months: list = []   # (y, m, diffs, start, end, oc, night_h, calc_ot, exist_ot)
    ok_months:   list = []
    skip_months: list = []

    # 項目別差異累計 {col_name: {kyuryo, oc, diff}}
    col_sums: dict[str, dict] = {
        name: {"kyuryo": 0, "oc": 0, "diff": 0}
        for name in CHECK_COLS.values()
    }

    for row in ws.iter_rows(min_row=2):
        y = row[COL_YEAR].value
        m = row[COL_MONTH].value
        if not isinstance(y, int) or not isinstance(m, int):
            continue

        start, end = get_payroll_period(y, m)
        oc = calc_period_oc(daily_data, start, end, daily_ot_data)

        check_cell = ws.cell(row=row[0].row, column=COL_CHECK + 1)

        # 期間開始・終了を書き込む（常に）
        ws.cell(row=row[0].row, column=COL_PERIOD_START + 1).value = start
        ws.cell(row=row[0].row, column=COL_PERIOD_END   + 1).value = end

        # OC稼働なし
        if oc["total_hours"] == 0:
            check_cell.value = "－ OC未記録"
            check_cell.font = FONT_SKIP
            skip_months.append((y, m))
            print(f"  {y}年{m:2}月  ─ OC未記録")
            continue

        # 日次OT（AA列合計）= oc に含まれる
        night_h = oc["daily_ot_hours"]

        # 住民税（設定済みなら手取額も計算）
        res_tax_val = row[COL_RESIDENCE_TAX].value
        res_tax = int(res_tax_val) if isinstance(res_tax_val, (int, float)) else None

        # 期待値計算
        calculated = calc_salary(y, m, oc, res_tax)
        calc_ot = calculated[COL_OVERTIME]

        # 既存の時間外手当
        exist_ot = row[COL_OVERTIME].value

        # 比較
        diffs = compare_row(row, calculated)
        warn = " [期間データ欠損]" if oc["missing_dates"] else ""

        # 項目別集計
        for col_idx, col_name in CHECK_COLS.items():
            ev = row[col_idx].value
            cv = calculated.get(col_idx)
            if isinstance(ev, (int, float)) and cv is not None:
                col_sums[col_name]["kyuryo"] += int(ev)
                col_sums[col_name]["oc"]     += int(cv)
                col_sums[col_name]["diff"]   += int(ev) - int(cv)

        # チェック列・稼働明細列を書き込む
        check_cell.value = build_check_note(diffs)

        write_detail(ws, row[0].row, oc, night_h, calc_ot, exist_ot)

        if diffs:
            for cell in row:
                cell.fill = FILL_DIFF
            for col0 in range(COL_CHECK, COL_DIFF_OVERTIME + 1):
                ws.cell(row=row[0].row, column=col0 + 1).fill = FILL_DIFF
            check_cell.font = FONT_DIFF
            diff_months.append((y, m, diffs, start, end, oc, night_h, calc_ot, exist_ot))
            print(f"  {y}年{m:2}月  ★ 差異あり ({len(diffs)}項目){warn}")
            for d in diffs:
                print(f"      {d}")
        else:
            check_cell.font = FONT_OK
            ok_months.append((y, m))
            print(f"  {y}年{m:2}月  ○ 一致{warn}")

    # Step 4: 差異まとめシート
    build_summary_sheet(wb, diff_months, ok_months, skip_months, col_sums, today_str)

    # Step 5: 保存
    wb.save(OUTPUT_CHECK_FILE)

    # サマリー
    print("\n" + "=" * 68)
    print(f"  完了: {OUTPUT_CHECK_FILE}")
    print(
        f"  差異あり: {len(diff_months)} か月  "
        f"/ 一致: {len(ok_months)} か月  "
        f"/ OC未記録: {len(skip_months)} か月"
    )

    if diff_months:
        print("\n  ■ 差異月サマリー")
        for entry in diff_months:
            y, m, diffs, start, end, oc, night_h, calc_ot, exist_ot = entry
            print(
                f"    {y}年{m:02}月  "
                f"平日{oc['weekday_days']}日 休日{oc['weekend_days']}日 "
                f"稼働{oc['total_hours']:.2f}h "
                f"残業{oc['overtime_hours']:.2f}h "
                f"深夜{night_h:.2f}h "
                f"時間外手当({exist_ot}→{calc_ot})  差異{len(diffs)}項目"
            )

    print("=" * 68)


if __name__ == "__main__":
    main()
