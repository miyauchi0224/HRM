#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""給料.xlsx の時間外手当逆算分析"""
import sys
sys.path.insert(0, "scripts")
from calc_salary import (
    load_oc_daily, get_payroll_period, get_tech_allowance,
    BASE_SALARY, DAILY_STANDARD_HOURS, OC_SKIP_SHEETS,
    OC_PROJECT_COL_START, OC_PROJECT_COL_END,
)
from datetime import date, datetime as _dt, timedelta
import openpyxl

OC_NIGHT_COL = 26


def load_oc_full(paths):
    merged, night = {}, {}
    for path in paths:
        try:
            wb = openpyxl.load_workbook(path, data_only=True)
        except Exception:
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
                proj = sum(
                    float(v)
                    for v in row[OC_PROJECT_COL_START:OC_PROJECT_COL_END]
                    if isinstance(v, (int, float)) and 0 < v <= 24
                )
                if proj > 0 and d not in merged:
                    merged[d] = proj
                n = row[OC_NIGHT_COL] if len(row) > OC_NIGHT_COL else None
                if isinstance(n, (int, float)) and 0 < n <= 10 and d not in night:
                    night[d] = float(n)
    return merged, night


daily, night = load_oc_full([
    "template/OC作業表（宮内）2025年度.xlsx",
    "template/OC作業表（宮内）2026年度.xlsx",
])

wb2 = openpyxl.load_workbook("template/給料.xlsx", data_only=True)
ws2 = wb2.worksheets[2]

print(f"{'月':>7} | {'所定日':>3} {'所定h':>6} | {'平日h':>6} {'土日h':>5} | {'OT_h':>5} {'夜h':>5} | {'計算OT':>8} {'実績OT':>8} | {'差異':>9}")
print("-" * 92)

for row in ws2.iter_rows(min_row=2, values_only=True):
    y, m = row[0], row[1]
    if not isinstance(y, int) or not isinstance(m, int):
        continue
    ot_xlsx = row[3]
    if not isinstance(ot_xlsx, (int, float)):
        continue

    start, end = get_payroll_period(y, m)
    tech = get_tech_allowance(y, m)

    sched = sum(
        1 for i in range((end - start).days + 1)
        if (start + timedelta(i)).weekday() < 5
    )
    sched_h = sched * DAILY_STANDARD_HOURS

    wd_h = sum(h for d, h in daily.items() if start <= d <= end and d.weekday() < 5)
    we_h = sum(h for d, h in daily.items() if start <= d <= end and d.weekday() >= 5)
    ni_h = sum(h for d, h in night.items() if start <= d <= end)

    ot_h = max(0.0, wd_h - sched_h)
    hourly = (BASE_SALARY + tech) / sched_h if sched_h > 0 else 0

    # 通常残業 + 深夜割増(0.25) + 休日割増(1.35)
    ot_calc = round(hourly * ot_h + hourly * ni_h * 0.25 + hourly * we_h * 1.35, -3)
    diff = int(ot_xlsx) - int(ot_calc)

    print(
        f"{y}/{m:02} | {sched:3} {sched_h:6.2f} | {wd_h:6.2f} {we_h:5.2f} | "
        f"{ot_h:5.2f} {ni_h:5.2f} | {int(ot_calc):8,} {int(ot_xlsx):8,} | {diff:+10,}"
    )
