from dataclasses import dataclass, field
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Period:
    start: int
    end: int
    now: int
    zone: ZoneInfo

    @property
    def incomplete(self):
        return self.now < self.end

    def local(self, stamp):
        return datetime.fromtimestamp(stamp, self.zone)


@dataclass(frozen=True)
class Voice:
    channel: int
    afk: bool = False
    self_mute: bool = False
    mute: bool = False
    self_deaf: bool = False
    deaf: bool = False
    stream: bool = False
    video: bool = False


@dataclass
class Summary:
    """Version 1 aggregate. Durations are seconds, counters are observed adds."""
    version = 1
    counts: Counter = field(default_factory=Counter)
    games: Counter = field(default_factory=Counter)
    game_dates: dict = field(default_factory=dict)
    game_months: Counter = field(default_factory=Counter)
    first_favorite_game: float | None = None
    game_hangouts: Counter = field(default_factory=Counter)
    game_hangout_peaks: Counter = field(default_factory=Counter)
    game_hangout_peak_slots: dict = field(default_factory=dict)
    multiplayer_overlap: Counter = field(default_factory=Counter)
    multiplayer_peaks: Counter = field(default_factory=Counter)
    multiplayer_peak_slots: dict = field(default_factory=dict)
    percentiles: dict = field(default_factory=dict)
    previous_year: dict = field(default_factory=dict)
    channels: dict = field(default_factory=lambda: {"voice": Counter(), "messages": Counter(),
                                                     "visits": Counter()})
    hours: Counter = field(default_factory=Counter)
    weekdays: Counter = field(default_factory=Counter)
    heat: Counter = field(default_factory=Counter)
    days: Counter = field(default_factory=Counter)
    weeks: Counter = field(default_factory=Counter)
    months: Counter = field(default_factory=Counter)
    messaging_days: set = field(default_factory=set)
    companions: Counter = field(default_factory=Counter)
    replies: Counter = field(default_factory=Counter)
    emojis: Counter = field(default_factory=Counter)
    members: set = field(default_factory=set)
    observation: Counter = field(default_factory=Counter)
    channel_elapsed: Counter = field(default_factory=Counter)
    channel_peak: Counter = field(default_factory=Counter)
    first_activity: float | None = None
    new_members: int = 0
    returning_members: int = 0
