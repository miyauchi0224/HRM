#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Y列（就業時間）とD-S列の比較"""
import sys
sys.path.insert(0, "scripts")
from calc_salary import OC_SKIP_SHEETS, OC_PROJECT_COL_START, OC_PROJECT_COL_END, get_payroll_period
from datetime import date, datetime as _dt

import openpyxl

WDAYS = ["月", "火", "水", "木", "金", "土", "日"]

for ym, label in [((2025, 11), "Nov"), ((2025, 12), "Dec"), ((2026, 2), "Feb"), ((2026, 4), "Apr")]:
    start, end = get_payroll_period(*ym)
    print(f"\n=== {ym[0]}/{ym[1]:02} 期間 {start} - {end} ===")
    print(f"{'日付':>10} {'曜':>2} {'D-S':>6} {'Y列':>6} {'深夜':>5}")

    for path in ["template/OC作業表（宮内）2025年度.xlsx", "template/OC作業表（宮内）2026年度.xlsx"]:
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
                if not (start <= d <= end):
                    continue
                proj = sum(
                    float(v) for v in row[OC_PROJECT_COL_START:OC_PROJECT_COL_END]
                    if isinstance(v, (int, float)) and 0 < v <= 24
                )
                y_col = row[24] if len(row) > 24 else None
                night = row[26] if len(row) > 26 else None
                if proj > 0 or (isinstance(y_col, (int, float)) and y_col > 0):
                    y_str = f"{float(y_col):.2f}" if isinstance(y_col, (int, float)) else "  -  "
                    n_str = f"{float(night):.2f}" if isinstance(night, (int, float)) and night > 0 else "    -"
                    wd = WDAYS[d.weekday()]
                    print(f"{d} {wd:>2} {proj:>6.2f} {y_str:>6} {n_str:>5}")
