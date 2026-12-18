#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
時間外手当の逆算分析スクリプト
給料.xlsxの時間外手当実績値とOC作業表の稼働データを突合して差異を分析する。
"""
import sys
sys.path.insert(0, 'scripts')

from calc_salary import (
    get_payroll_period, get_tech_allowance,
    BASE_SALARY, DAILY_STANDARD_HOURS, OC_SKIP_SHEETS,
    OC_PROJECT_COL_START, OC_PROJECT_COL_END
)
from datetime import date, datetime as _dt, timedelta
import openpyxl


def load_oc_detail(paths):
    """OC作業表を読み込み、日付ごとの詳細データを返す。"""
    merged = {}
    for path in paths:
        try:
            wb = openpyxl.load_workbook(path, data_only=True)
        except Exception as e:
            print(f"  [警告] {path} を開けません: {e}")
            continue
        for sname in wb.sheetnames:
            if sname in OC_SKIP_SHEETS:
                continue
            ws = wb[sname]
            for row in ws.iter_rows(min_row=6, values_only=True):
                dv = row[1] if len(row) > 1 else None
                if not isinstance(dv, (_dt, date)):
                    continue
                d = date(dv.year, dv.month, dv.day)
                if d in merged:
                    continue
                proj = sum(
                    float(v) for v in row[OC_PROJECT_COL_START:OC_PROJECT_COL_END]
                    if isinstance(v, (int, float)) and 0 < v <= 24
                )
                if proj <= 0:
                    continue
                # Y列(24): 就業時間, AA列(26): 深夜残業
                work_h  = row[24] if len(row) > 24 else None
                night_h = row[26] if len(row) > 26 else None
                merged[d] = {
                    'proj':    proj,
                    'work_h':  float(work_h)  if isinstance(work_h,  (int, float)) else None,
                    'night_h': float(night_h) if isinstance(night_h, (int, float)) and night_h > 0 else 0.0,
                    'weekday': d.weekday() < 5,
                    'weekend': d.weekday() >= 5,
                }
    return merged


# ============================================================
# メイン処理
# ============================================================
detail = load_oc_detail([
    'template/OC作業表（宮内）2025年度.xlsx',
    'template/OC作業表（宮内）2026年度.xlsx',
])

# 給料.xlsx から時間外手当実績を読み込む
wb2 = openpyxl.load_workbook('template/給料.xlsx', data_only=True)
ws2 = wb2.worksheets[2]  # 3番目のシートが明細

# ============================================================
# Part 1: 月次サマリー（差異一覧）
# ============================================================
print("=" * 90)
print("  Part 1: 月次サマリー（計算値 vs 給料.xlsx実績）")
print("=" * 90)
hdr = f"{'月':>8} | {'所定日':>4} | {'平日計h':>7} | {'休日計h':>7} | {'深夜h':>6} | {'OT_calc':>8} | {'OT_xlsx':>8} | {'差異':>9}"
print(hdr)
print('-' * 90)

rows_data = []
for row in ws2.iter_rows(min_row=2, values_only=True):
    y, m = row[0], row[1]
    if not isinstance(y, int) or not isinstance(m, int):
        continue
    start, end = get_payroll_period(y, m)
    tech = get_tech_allowance(y, m)

    # 期間内データ抽出
    wd_days, wd_hours, we_days, we_hours, night_total = 0, 0.0, 0, 0.0, 0.0
    d = start
    while d <= end:
        if d in detail:
            rec = detail[d]
            h = rec['proj']
            if d.weekday() < 5:
                wd_days += 1
                wd_hours += h
            else:
                we_days += 1
                we_hours += h
            night_total += rec['night_h']
        d += timedelta(days=1)

    # 所定日数・所定時間（月〜金のみ）
    sched_days = sum(
        1 for i in range((end - start).days + 1)
        if (start + timedelta(i)).weekday() < 5
    )
    sched_h = sched_days * DAILY_STANDARD_HOURS

    # 通常残業（平日のうち所定超過分）
    ot_h = max(0.0, wd_hours - sched_h)

    # 時間外手当（通常計算）
    hourly = (BASE_SALARY + tech) / sched_h if sched_h > 0 else 0
    ot_calc = round(hourly * ot_h, -3)

    # 給料.xlsx実績
    ot_xlsx = row[3]
    if not isinstance(ot_xlsx, (int, float)):
        continue

    diff = int(ot_xlsx) - int(ot_calc)
    print(f"{y}/{m:02} | {sched_days:4} | {wd_hours:7.2f} | {we_hours:7.2f} | {night_total:6.2f} | {int(ot_calc):8,} | {int(ot_xlsx):8,} | {diff:+10,}")

    rows_data.append({
        'y': y, 'm': m, 'start': start, 'end': end,
        'sched_days': sched_days, 'sched_h': sched_h,
        'wd_hours': wd_hours, 'we_hours': we_hours,
        'night_total': night_total, 'ot_h': ot_h,
        'hourly': hourly, 'ot_calc': ot_calc, 'ot_xlsx': ot_xlsx,
        'diff': diff, 'tech': tech,
    })


# ============================================================
# Part 2: 差異パターン分析
# ============================================================
print()
print("=" * 90)
print("  Part 2: 差異パターン分析")
print("=" * 90)

for r in rows_data:
    if r['diff'] == 0:
        continue
    y, m = r['y'], r['m']
    hourly = r['hourly']

    # 逆算: 給料.xlsxの時間外手当を再現するのに必要な残業時間
    needed_ot_h = r['ot_xlsx'] / hourly if hourly > 0 else 0
    # 深夜・休日を足した場合のOT時間
    total_all_h = r['wd_hours'] + r['we_hours']
    ot_all_h = max(0.0, total_all_h - r['sched_h'])

    # 各試算
    # a) 通常OT + 深夜割増(+25%)
    night_extra  = hourly * 0.25 * r['night_total']
    ot_with_night = round(hourly * r['ot_h'] + night_extra, -3)
    # b) 通常OT + 休日出勤(×1.35)
    holiday_pay  = hourly * 1.35 * r['we_hours']
    ot_with_holi = round(hourly * r['ot_h'] + holiday_pay, -3)
    # c) 通常OT + 深夜割増 + 休日出勤
    ot_with_all  = round(hourly * r['ot_h'] + night_extra + holiday_pay, -3)
    # d) 休日込みOT（休日分も所定超過とみなす）+ 深夜割増
    ot_holi_night = round(hourly * ot_all_h + night_extra, -3)

    print(f"\n--- {y}/{m:02} (差異: {r['diff']:+,}円) ---")
    print(f"  時間給単価: ({BASE_SALARY:,}+{r['tech']:,}) / {r['sched_h']:.2f}h = {hourly:.4f}円/h")
    print(f"  OC稼働: 平日{r['wd_hours']:.2f}h, 休日{r['we_hours']:.2f}h, 深夜{r['night_total']:.2f}h")
    print(f"  通常OT時間: {r['wd_hours']:.2f} - {r['sched_h']:.2f} = {r['ot_h']:.2f}h")
    print(f"  逆算必要OT時間: {r['ot_xlsx']:,} / {hourly:.4f} = {needed_ot_h:.2f}h")
    print(f"  試算a) 通常OT + 深夜割増(+25%):        {int(ot_with_night):>10,}円  (diff: {int(r['ot_xlsx'])-int(ot_with_night):+,})")
    print(f"  試算b) 通常OT + 休日出勤(×1.35):       {int(ot_with_holi):>10,}円  (diff: {int(r['ot_xlsx'])-int(ot_with_holi):+,})")
    print(f"  試算c) 通常OT + 深夜割増 + 休日出勤:   {int(ot_with_all):>10,}円  (diff: {int(r['ot_xlsx'])-int(ot_with_all):+,})")
    print(f"  試算d) 休日込みOT + 深夜割増:          {int(ot_holi_night):>10,}円  (diff: {int(r['ot_xlsx'])-int(ot_holi_night):+,})")


# ============================================================
# Part 3: 2026/01 異常値の詳細調査
# ============================================================
print()
print("=" * 90)
print("  Part 3: 2026/01 異常値の詳細調査")
print("=" * 90)

y0, m0 = 2026, 1
start0, end0 = get_payroll_period(y0, m0)
tech0 = get_tech_allowance(y0, m0)
sched_days0 = sum(
    1 for i in range((end0 - start0).days + 1)
    if (start0 + timedelta(i)).weekday() < 5
)
sched_h0 = sched_days0 * DAILY_STANDARD_HOURS
hourly0 = (BASE_SALARY + tech0) / sched_h0

print(f"期間: {start0} 〜 {end0}")
print(f"基本給: {BASE_SALARY:,}円, 技術手当: {tech0:,}円")
print(f"所定日数: {sched_days0}日, 所定時間: {sched_h0:.2f}h")
print(f"時間給単価: {hourly0:.4f}円/h")
print()
print(f"{'日付':>12} | {'曜日':>3} | {'proj_h':>6} | {'work_h':>6} | {'night_h':>7}")
print('-' * 55)

d = start0
wd_h0, we_h0, night_h0 = 0.0, 0.0, 0.0
while d <= end0:
    if d in detail:
        rec = detail[d]
        wday = ['月', '火', '水', '木', '金', '土', '日'][d.weekday()]
        work_str = f"{rec['work_h']:.2f}" if rec['work_h'] is not None else "  N/A"
        print(f"{d} | {wday:>3} | {rec['proj']:6.2f} | {work_str:>6} | {rec['night_h']:7.2f}")
        if d.weekday() < 5:
            wd_h0 += rec['proj']
        else:
            we_h0 += rec['proj']
        night_h0 += rec['night_h']
    d += timedelta(days=1)

ot_h0 = max(0.0, wd_h0 - sched_h0)
print('-' * 55)
print(f"合計: 平日{wd_h0:.2f}h, 休日{we_h0:.2f}h, 深夜{night_h0:.2f}h")
print(f"通常OT: {wd_h0:.2f} - {sched_h0:.2f} = {ot_h0:.2f}h")

# 給料.xlsx実績取得
ot_xlsx0 = None
for row in ws2.iter_rows(min_row=2, values_only=True):
    if row[0] == 2026 and row[1] == 1:
        ot_xlsx0 = row[3]
        break

if ot_xlsx0:
    print()
    print(f"給料.xlsx 時間外手当: {int(ot_xlsx0):,}円")
    needed_h0 = ot_xlsx0 / hourly0
    print(f"逆算必要OT時間: {ot_xlsx0:,} / {hourly0:.4f} = {needed_h0:.2f}h")
    print(f"実際のOT時間(平日超過): {ot_h0:.2f}h")
    print(f"差異時間: {needed_h0 - ot_h0:.2f}h")
    print()
    print("各種試算:")
    # 深夜割増なし、休日込み
    total_all0 = wd_h0 + we_h0
    ot_all0 = max(0.0, total_all0 - sched_h0)
    p_a = round(hourly0 * (ot_h0 + we_h0), -3)
    p_b = round(hourly0 * ot_h0 + hourly0 * 0.25 * night_h0, -3)
    p_c = round(hourly0 * ot_h0 + hourly0 * 1.35 * we_h0, -3)
    p_d = round(hourly0 * ot_h0 + hourly0 * 0.25 * night_h0 + hourly0 * 1.35 * we_h0, -3)
    p_e = round(hourly0 * ot_all0 + hourly0 * 0.25 * night_h0, -3)
    p_f = round(hourly0 * ot_all0 + hourly0 * 0.25 * night_h0 + hourly0 * 0.35 * we_h0, -3)
    print(f"  a) 通常OT + 休日時間(×1.0):              {int(p_a):>10,}円  diff={int(ot_xlsx0)-int(p_a):+,}")
    print(f"  b) 通常OT + 深夜割増(+25%):              {int(p_b):>10,}円  diff={int(ot_xlsx0)-int(p_b):+,}")
    print(f"  c) 通常OT + 休日(×1.35):                {int(p_c):>10,}円  diff={int(ot_xlsx0)-int(p_c):+,}")
    print(f"  d) 通常OT + 深夜割増 + 休日(×1.35):     {int(p_d):>10,}円  diff={int(ot_xlsx0)-int(p_d):+,}")
    print(f"  e) 休日込みOT + 深夜割増(+25%):          {int(p_e):>10,}円  diff={int(ot_xlsx0)-int(p_e):+,}")
    print(f"  f) 休日込みOT + 深夜割増 + 休日割増(+35%): {int(p_f):>10,}円  diff={int(ot_xlsx0)-int(p_f):+,}")

    # 繰越/先払いの可能性
    print()
    print("=== 209,838円の逆算 ===")
    print(f"  純粋な残業時間: {needed_h0:.2f}h が必要")
    print(f"  深夜込み逆算: もし深夜({night_h0:.2f}h × +25%)を含む場合:")
    # OT_base * 1.0 + night * 0.25 = 209838 / hourly0  ... night = night_h0
    # OT_base = (209838/hourly0 - 0.25*night_h0)
    ot_base_implied = (ot_xlsx0 / hourly0) - 0.25 * night_h0
    print(f"    implied OT_base = {needed_h0:.2f} - 0.25×{night_h0:.2f} = {ot_base_implied:.2f}h")
    # 下月繰越など
    prev_month_diff = needed_h0 - ot_h0
    print(f"  OC通常OT({ot_h0:.2f}h)との差: {prev_month_diff:.2f}h")
    print(f"  → 12月繰越だとすると12月の説明できない額への振替の可能性")
