"""
attendance/tests_worktime.py
============================
深夜労働・休日労働・勤務間インターバルの集計のテスト。

2026 年 4 月のカレンダー（テストで使う日）:
    4/11(土) 4/12(日) … 週末      4/13(月)〜4/17(金) … 平日      4/29(水) … 昭和の日（祝日）
"""
import datetime

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.attendance.models import AttendanceRecord
from apps.attendance.worktime import (
    japan_holidays, monthly_worktime_stats, night_minutes, rest_interval_minutes,
)
from conftest import AttendanceRecordFactory, EmployeeFactory, ManagerEmployeeFactory

BASE = '/api/v1/attendance/'


def client_for(employee):
    client = APIClient()
    client.force_authenticate(user=employee.user)
    return client


def rec(day, clock_in, clock_out, break_minutes=60, month=4, **kwargs):
    """DB に保存しない勤怠レコードを作る（計算ロジックだけを試すとき用）"""
    def to_time(value):
        return datetime.time(*map(int, value.split(':'))) if value else None
    return AttendanceRecord(
        date=datetime.date(2026, month, day),
        clock_in=to_time(clock_in), clock_out=to_time(clock_out),
        break_minutes=break_minutes, **kwargs,
    )


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 計算ロジック単体
# ─────────────────────────────────────────────────────────────────────────────

class TestNightMinutes:
    def test_daytime_only_is_zero(self):
        assert night_minutes(rec(13, '09:00', '18:00')) == 0

    def test_late_evening(self):
        # 22:00〜23:30 の 90 分が深夜
        assert night_minutes(rec(13, '09:00', '23:30')) == 90

    def test_early_morning(self):
        # 4:00〜5:00 の 60 分が深夜
        assert night_minutes(rec(13, '04:00', '13:00')) == 60

    def test_both_ends(self):
        # 4:30〜5:00（30 分）＋ 22:00〜23:00（60 分）
        assert night_minutes(rec(13, '04:30', '23:00')) == 90

    def test_capped_by_work_minutes(self):
        # 22:00〜23:59 で休憩 60 分 → 実労働 59 分を超えない
        assert night_minutes(rec(13, '22:00', '23:59')) == 59

    def test_overnight_record_is_zero(self):
        # 終業 ≦ 始業（日またぎ）は現在のデータ構造では表現できないため 0 分
        assert night_minutes(rec(13, '22:00', '06:00')) == 0

    def test_missing_clock_out(self):
        assert night_minutes(rec(13, '09:00', None)) == 0


class TestRestInterval:
    def test_normal_interval(self):
        # 18:00 退勤 → 翌 9:00 出勤 = 15 時間
        assert rest_interval_minutes(rec(13, '09:00', '18:00'), rec(14, '09:00', '18:00')) == 15 * 60

    def test_short_interval(self):
        # 23:30 退勤 → 翌 8:00 出勤 = 8.5 時間
        assert rest_interval_minutes(rec(13, '09:00', '23:30'), rec(14, '08:00', '17:00')) == 510

    def test_none_when_previous_missing(self):
        assert rest_interval_minutes(None, rec(14, '08:00', '17:00')) is None
        assert rest_interval_minutes(rec(13, '09:00', None), rec(14, '08:00', '17:00')) is None


class TestMonthlyStats:
    def test_holiday_work_counts_weekend_and_national_holiday(self):
        records = [
            rec(10, '09:00', '18:00'),   # 金（平日）
            rec(11, '09:00', '13:00', break_minutes=0),   # 土 → 240 分
            rec(29, '09:00', '18:00'),   # 昭和の日 → 480 分
        ]
        stats = monthly_worktime_stats(records, 2026, 4)
        assert stats['holiday_work_minutes'] == 240 + 480
        assert stats['night_minutes'] == 0

    def test_interval_shortage_detected(self):
        records = [
            rec(13, '09:00', '23:30'),
            rec(14, '08:00', '17:00'),   # 8.5h → 不足
            rec(15, '09:00', '18:00'),   # 16h → OK
        ]
        stats = monthly_worktime_stats(records, 2026, 4)
        assert stats['interval_shortage_count'] == 1
        shortage = stats['interval_shortages'][0]
        assert shortage['date'] == '2026-04-14'
        assert shortage['rest_minutes'] == 510
        assert shortage['shortage_minutes'] == 150
        assert shortage['prev_clock_out'] == '23:30'
        assert shortage['clock_in'] == '08:00'

    def test_exactly_eleven_hours_is_not_shortage(self):
        records = [rec(13, '09:00', '22:00'), rec(14, '09:00', '18:00')]
        assert monthly_worktime_stats(records, 2026, 4)['interval_shortage_count'] == 0

    def test_previous_month_last_day_is_used_for_first_day(self):
        records = [
            rec(31, '09:00', '23:50', month=3),   # 3/31 の終業
            rec(1, '07:00', '16:00'),             # 4/1 の始業 → 7h10m
        ]
        stats = monthly_worktime_stats(records, 2026, 4)
        assert stats['interval_shortage_count'] == 1
        # 3/31 の深夜労働（110 分）は 4 月分には含めない
        assert stats['night_minutes'] == 0

    def test_non_consecutive_days_are_never_shortage(self):
        records = [rec(13, '09:00', '23:59'), rec(15, '00:30', '09:00')]
        assert monthly_worktime_stats(records, 2026, 4)['interval_shortage_count'] == 0

    def test_japan_holidays_contains_showa_day(self):
        assert datetime.date(2026, 4, 29) in japan_holidays(2026)


# ─────────────────────────────────────────────────────────────────────────────
# ▌ API（月次サマリー・36協定ダッシュボード・CSV）
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestWorktimeAPI:
    def _seed(self, emp):
        AttendanceRecordFactory(employee=emp, date=datetime.date(2026, 4, 13),
                                clock_in='09:00', clock_out='23:30')     # 深夜 90 分
        AttendanceRecordFactory(employee=emp, date=datetime.date(2026, 4, 14),
                                clock_in='08:00', clock_out='17:00')     # インターバル 8.5h
        AttendanceRecordFactory(employee=emp, date=datetime.date(2026, 4, 11),
                                clock_in='10:00', clock_out='15:00')     # 土曜 240 分

    def test_summary_includes_worktime_stats(self):
        emp = EmployeeFactory()
        self._seed(emp)
        res = client_for(emp).get(BASE + 'summary/?year_month=2026-04')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['night_minutes'] == 90
        assert res.data['holiday_work_minutes'] == 240
        assert res.data['interval_shortage_count'] == 1
        assert res.data['interval_shortages'][0]['date'] == '2026-04-14'
        assert res.data['interval_threshold_minutes'] == 660
        assert res.data['closing_status'] == 'draft'
        # 既存の項目もそのまま返る
        assert res.data['total_work_days'] == 3

    def test_overtime_dashboard_includes_worktime_columns(self):
        emp = EmployeeFactory()
        self._seed(emp)
        manager = ManagerEmployeeFactory()
        res = client_for(manager).get(BASE + 'overtime-dashboard/?year_month=2026-04')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['interval_threshold_hours'] == 11
        row = next(e for e in res.data['employees'] if e['employee_id'] == str(emp.id))
        assert row['night_hours'] == 1.5
        assert row['holiday_work_hours'] == 4.0
        assert row['interval_shortage_count'] == 1
        # 4/13 は 13.5h 労働 → 残業 5.5h
        assert row['monthly_overtime_hours'] == 5.5
        assert row['annual_overtime_hours'] == 5.5

    def test_overtime_dashboard_csv(self):
        emp = EmployeeFactory()
        self._seed(emp)
        manager = ManagerEmployeeFactory()
        res = client_for(manager).get(BASE + 'overtime-dashboard-csv/?year_month=2026-04')
        assert res.status_code == status.HTTP_200_OK
        text = res.content.decode('utf-8-sig')
        assert '深夜労働(h)' in text and 'インターバル不足(回)' in text
        line = next(l for l in text.splitlines() if l.startswith(emp.employee_number + ','))
        assert line.endswith('1.5,4.0,1')

    def test_overtime_dashboard_csv_forbidden_for_employee(self):
        res = client_for(EmployeeFactory()).get(BASE + 'overtime-dashboard-csv/?year_month=2026-04')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_personal_csv_export_includes_worktime_columns(self):
        emp = EmployeeFactory()
        self._seed(emp)
        res = client_for(emp).get(BASE + 'csv-export/?year_month=2026-04')
        assert res.status_code == status.HTTP_200_OK
        lines = res.content.decode('utf-8-sig').splitlines()
        assert any('深夜労働(h)' in l and '勤務間インターバル(h)' in l for l in lines)
        line_13 = next(l for l in lines if l.startswith('2026/04/13'))
        line_14 = next(l for l in lines if l.startswith('2026/04/14'))
        assert line_13.split(',')[8] == '1.5'          # 深夜労働(h)
        assert line_14.split(',')[10:] == ['8.5', '不足']
        assert any(l.startswith('深夜労働合計,1:30,休日労働合計,4:00,インターバル不足,1回') for l in lines)

    def test_csv_has_single_bom(self):
        """BOM（Excel 用の目印）が二重に付いていないこと"""
        emp = EmployeeFactory()
        res = client_for(emp).get(BASE + 'csv-export/?year_month=2026-04')
        assert res.content.startswith(b'\xef\xbb\xbf')
        assert not res.content.startswith(b'\xef\xbb\xbf\xef\xbb\xbf')
        assert res.content.decode('utf-8-sig').startswith('氏名,')
