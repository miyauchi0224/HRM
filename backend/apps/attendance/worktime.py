"""
attendance/worktime.py
======================
深夜労働・休日労働・勤務間インターバルの集計ロジック。

用語:
  - 深夜労働           … 22:00〜翌 5:00 の労働（割増賃金の対象になる時間帯）
  - 休日労働           … 土曜・日曜・祝日の労働
  - 勤務間インターバル … 前日の終業から当日の始業までの休息時間。11 時間以上が目安（努力義務）

データ構造上の制約（重要）:
  AttendanceRecord の clock_in / clock_out は「時刻」だけを持つ TimeField なので、
  1 レコード = その日の 0:00〜24:00 の中の勤務としてしか表現できない（日またぎ不可）。
  そのため、ここでは次の範囲で計算する。
    - 深夜労働: 同じ日の 0:00〜5:00 と 22:00〜24:00 に重なる時間
    - 終業 ≦ 始業（例: 22:00 → 06:00）のレコードは労働時間 0 分として扱う（既存の work_minutes と同じ）
    - 休憩がどの時間帯に取られたかは記録が無いので、深夜時間帯からは休憩を引かない
      （ただし深夜労働が実労働時間を超えないよう上限をかける）
"""
import calendar
from datetime import date, timedelta

import holidays as holidays_lib  # 日本の祝日を判定するライブラリ（カレンダー機能と同じもの）

MIN_REST_INTERVAL_MINUTES = 11 * 60   # 勤務間インターバルの基準（11 時間）
NIGHT_END_MINUTE   = 5 * 60           # 深夜時間帯の終わり（5:00）
NIGHT_START_MINUTE = 22 * 60          # 深夜時間帯の始まり（22:00）
DAY_MINUTES        = 24 * 60


def _to_minutes(t):
    """time 型を「0:00 からの経過分」に変換する（例: 9:30 → 570）"""
    return t.hour * 60 + t.minute


def _overlap(start, end, span_start, span_end):
    """区間 [start, end] と [span_start, span_end] が重なる長さ（分）"""
    return max(0, min(end, span_end) - max(start, span_start))


def night_minutes(record):
    """1 日分の深夜労働時間（分）"""
    if not record.clock_in or not record.clock_out:
        return 0
    start, end = _to_minutes(record.clock_in), _to_minutes(record.clock_out)
    if end <= start:
        return 0  # 日またぎは表現できないため 0 分扱い
    night = (_overlap(start, end, 0, NIGHT_END_MINUTE)
             + _overlap(start, end, NIGHT_START_MINUTE, DAY_MINUTES))
    return min(night, record.work_minutes)


def japan_holidays(*years):
    """指定した年の日本の祝日（date → 祝日名 の辞書のように使える）"""
    return holidays_lib.Japan(years=list(years))


def is_holiday(d, jp_holidays):
    """土曜・日曜・祝日なら True"""
    return d.weekday() >= 5 or d in jp_holidays


def holiday_work_minutes(record, jp_holidays):
    """1 日分の休日労働時間（分）。平日なら 0。"""
    return record.work_minutes if is_holiday(record.date, jp_holidays) else 0


def rest_interval_minutes(prev_record, record):
    """
    前日のレコードと当日のレコードから勤務間インターバル（分）を求める。
    前日の終業 または 当日の始業 が無ければ None（判定できない）。
    """
    if prev_record is None or not prev_record.clock_out or not record.clock_in:
        return None
    days = (record.date - prev_record.date).days
    return days * DAY_MINUTES - _to_minutes(prev_record.clock_out) + _to_minutes(record.clock_in)


def month_range(year, month):
    """その月の初日と末日"""
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def monthly_worktime_stats(records, year, month, jp_holidays=None,
                           threshold=MIN_REST_INTERVAL_MINUTES):
    """
    1 人分の勤怠レコードから、その月の深夜・休日労働とインターバル不足を集計する。

    records: その社員の勤怠レコード（対象月の分 ＋ 月初の前日の分を含めて渡す。
             前日の分は 1 日のインターバル判定にだけ使う）

    インターバルは「前の暦日のレコード」とだけ比べればよい。
    2 日以上あいていれば、時刻に関係なく必ず 24 時間以上の休息があるため。
    """
    if jp_holidays is None:
        jp_holidays = japan_holidays(year)
    by_date = {r.date: r for r in records}

    night = holiday = 0
    per_day = {}       # 日付 → その日の深夜・休日・インターバル（CSV 出力用）
    shortages = []     # インターバル不足の日
    for r in sorted(records, key=lambda x: x.date):
        if r.date.year != year or r.date.month != month:
            continue
        n = night_minutes(r)
        h = holiday_work_minutes(r, jp_holidays)
        night   += n
        holiday += h

        prev = by_date.get(r.date - timedelta(days=1))
        rest = rest_interval_minutes(prev, r)
        per_day[r.date] = {'night_minutes': n, 'holiday_minutes': h, 'rest_minutes': rest}
        if rest is not None and rest < threshold:
            shortages.append({
                'date':           r.date.isoformat(),
                'prev_clock_out': prev.clock_out.strftime('%H:%M'),
                'clock_in':       r.clock_in.strftime('%H:%M'),
                'rest_minutes':   rest,
                'shortage_minutes': threshold - rest,
            })

    return {
        'night_minutes':            night,
        'holiday_work_minutes':     holiday,
        'interval_shortage_count':  len(shortages),
        'interval_shortages':       shortages,
        'interval_threshold_minutes': threshold,
        'per_day':                  per_day,
    }
