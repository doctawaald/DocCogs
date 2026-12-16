"""Regenerate the documentation image from fixed synthetic values."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from discordwrapped.constants import DEFAULTS
from discordwrapped.models import Summary
from discordwrapped.renderer import render
from discordwrapped.reports import personal
from discordwrapped.utils import report_period


def main():
    zone = ZoneInfo("Europe/Brussels")
    tracked = int(datetime(2026, 1, 1, tzinfo=zone).timestamp())
    now = int(datetime(2027, 1, 2, 12, tzinfo=zone).timestamp())
    period = report_period("2026", now, zone.key)
    stats = Summary()
    stats.members.add(1)
    stats.counts.update({"voice": 1103280, "voice_sessions": 142, "voice_longest": 10800,
                         "alone": 37120, "together": 1066160, "gaming": 561930,
                         "gaming_sessions": 98, "messages": 1894, "message_days": 121,
                         "games": 2, "companions": 19, "night_voice": 103000})
    stats.games.update({"Orbital Courier": 310820, "Signal Ridge": 251110})
    stats.game_dates.update({game: (tracked, now - 86400 * 12) for game in stats.games})
    settings = deepcopy(DEFAULTS)
    settings["language"] = "nl"
    settings["humor"] = False
    report = personal("Alex", stats, period, settings, tracked, {}, {}, True)
    path = Path(__file__).parents[1] / "assets" / "examples" / "personal-summary.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(render(report[-1], "midnight"))


if __name__ == "__main__":
    main()
