from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .constants import BUCKET
from .models import Period


def bucket(stamp):
    return int(stamp) // BUCKET * BUCKET


def segments(start, end):
    while start < end:
        slot = bucket(start)
        until = min(end, slot + BUCKET)
        yield slot, start, until
        start = until


def month_shift(day, offset):
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def report_period(spec, now, zone_name, tracked=0):
    zone = ZoneInfo(zone_name)
    today = datetime.fromtimestamp(now, zone).date()
    week = today - timedelta(days=today.weekday())
    month = today.replace(day=1)
    year = today.replace(month=1, day=1)
    ranges = {
        "week": (week, week + timedelta(days=7)),
        "previous-week": (week - timedelta(days=7), week),
        "month": (month, month_shift(month, 1)),
        "previous-month": (month_shift(month, -1), month),
        "year": (year, year.replace(year=year.year + 1)),
        "previous-year": (year.replace(year=year.year - 1), year),
    }
    spec = spec.strip().lower()
    if spec == "alltime":
        return Period(bucket(tracked or now), int(now) + 1, int(now), zone)
    if spec in ranges:
        start, end = ranges[spec]
    elif ".." in spec:
        left, right = spec.split("..", 1)
        start, end = date.fromisoformat(left), date.fromisoformat(right) + timedelta(days=1)
    elif len(spec) == 4 and spec.isdecimal():
        start, end = date(int(spec), 1, 1), date(int(spec) + 1, 1, 1)
    elif len(spec) == 7:
        start = date.fromisoformat(spec + "-01")
        end = month_shift(start, 1)
    else:
        raise ValueError(spec)
    if start >= end or start > today or start.year < 1970:
        raise ValueError(spec)
    return Period(int(datetime.combine(start, time.min, zone).timestamp()),
                  int(datetime.combine(end, time.min, zone).timestamp()), int(now), zone)


def is_night(hour, bounds):
    start, end = bounds
    return start <= hour < end if start <= end else hour >= start or hour < end


def hour_duration(seconds):
    minutes = round(seconds / 60)
    if seconds and not minutes:
        return "<1 min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours:,} h {minutes:02} min" if hours else f"{minutes} min"
