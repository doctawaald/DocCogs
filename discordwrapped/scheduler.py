from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .utils import report_period


def due(now, settings):
    """Previous completed periods with a publication time in the last 48 hours."""
    zone = ZoneInfo(settings["timezone"])
    today = datetime.fromtimestamp(now, zone).date()
    for kind, clock in settings["schedule"]["times"].items():
        if not clock:
            continue
        period = report_period(f"previous-{kind}", now, settings["timezone"])
        date = period.local(period.end).date()
        stamp = datetime.combine(date, time.fromisoformat(clock), zone).timestamp()
        if date <= today and 0 <= now - stamp < timedelta(hours=48).total_seconds():
            yield kind, period


async def publish_once(database, guild, kind, period, send):
    if not await database.claim(guild, kind, period.start):
        return False
    await send()
    await database.published(guild, kind, period.start)
    return True
