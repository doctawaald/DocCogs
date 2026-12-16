from collections import defaultdict
from json import loads
from uuid import uuid4

from .constants import MAX_PENDING
from .database import encode_members
from .games import game_key
from .utils import bucket, segments


class Tracker:
    """A guild's synchronous state. Its caller owns the guild lock."""

    def __init__(self, started=0):
        self.started = started
        self.voices = {}
        self.groups = defaultdict(set)
        self.group_since = {}
        self.game_group_since = {}
        self.games = {}
        self.presence_groups = {}
        self.solo_games = frozenset()
        self.facts = {}
        self.cohorts = defaultdict(float)
        self.game_cohorts = defaultdict(float)
        self.observation = defaultdict(float)
        self.observed_categories = frozenset()
        self.observation_since = 0
        self.dropped = 0

    @property
    def pending(self):
        return len(self.facts) + len(self.cohorts) + len(self.observation) + len(self.game_cohorts)

    def fact(self, user, channel, kind, at, value=1, label="", session="", until=None):
        self.started = self.started or int(at)
        key = (bucket(at), user, channel, kind, label, session)
        last = at if until is None else until
        prior = self.facts.get(key)
        if prior is not None:
            self.facts[key] = (prior[0] + value, min(at, prior[1]), max(last, prior[2]))
        elif self.pending < MAX_PENDING:
            self.facts[key] = (value, at, last)
        else:
            self.dropped += 1
            return False
        return True

    def duration(self, user, channel, kind, start, end, label="", session=""):
        for _, left, right in segments(start, end):
            self.fact(user, channel, kind, left, right - left, label, session, right)

    def drain_voice(self, user, stamp):
        state, start, session = self.voices[user]
        stamp = max(start, stamp)
        flags = {
            "afk": state.afk,
            "self_mute": state.self_mute,
            "mute": state.mute,
            "self_deaf": state.self_deaf,
            "deaf": state.deaf,
            "stream": state.stream,
            "camera": state.video,
        }
        alone = len(self.groups[state.channel]) == 1
        flags["alone"] = alone
        flags["together"] = not alone
        flags["active"] = not any((state.afk, alone, state.self_mute, state.mute,
                                    state.self_deaf, state.deaf))
        self.duration(user, state.channel, "voice", start, stamp, session=session)
        for flag, enabled in flags.items():
            if enabled:
                self.duration(user, state.channel, flag, start, stamp)
        self.voices[user] = state, stamp, session

    def drain_group(self, channel, stamp):
        members = self.groups.get(channel)
        if not members:
            return
        start = self.group_since[channel]
        encoded = encode_members(members)
        for slot, left, right in segments(start, stamp):
            key = (slot, channel, encoded)
            if key in self.cohorts or self.pending < MAX_PENDING:
                self.cohorts[key] += right - left
            else:
                self.dropped += 1
        self.group_since[channel] = max(start, stamp)

    def drain_game_group(self, channel, stamp):
        start = self.game_group_since.get(channel, stamp)
        self.game_group_since[channel] = max(start, stamp)
        if stamp <= start:
            return
        by_game = defaultdict(list)
        for member in self.groups.get(channel, ()):
            if member in self.games and not self.voices[member][0].afk:
                for game in self.games[member][0]:
                    by_game[game].append(member)
        for game, members in by_game.items():
            if len(members) < 2:
                continue
            self.game_overlap(channel, game, members, start, stamp)

    def game_overlap(self, channel, game, members, start, stamp):
        if game_key(game) in self.solo_games:
            return
        encoded = encode_members(members)
        for slot, left, right in segments(start, stamp):
            key = (slot, channel, game, encoded)
            if key in self.game_cohorts or self.pending < MAX_PENDING:
                self.game_cohorts[key] += right - left
            else:
                self.dropped += 1

    def drain_presence_group(self, game, stamp):
        members, start, through = self.presence_groups[game]
        if len(members) >= 2 and stamp - start >= 300 and stamp > through:
            self.game_overlap(0, game, members, through, stamp)
            self.presence_groups[game] = members, start, stamp

    def set_solo_games(self, keys, stamp):
        keys = frozenset(keys)
        changed = self.solo_games ^ keys
        if changed:
            for game, (members, _, _) in self.presence_groups.items():
                if game_key(game) in changed:
                    self.presence_groups[game] = members, stamp, stamp
        self.solo_games = keys

    def voice(self, user, new, stamp, *, observed=False):
        old, _, session = self.voices.get(user, (None, stamp, ""))
        if old == new:
            return
        before = old.channel if old else 0
        after = new.channel if new else 0
        if before == after:
            if old.afk != new.afk:
                self.drain_game_group(before, stamp)
            self.drain_voice(user, stamp)
            self.voices[user] = new, self.voices[user][1], session
            return
        for channel in (before, after):
            if channel:
                self.drain_group(channel, stamp)
                self.drain_game_group(channel, stamp)
                # Other members' solo/active status changes only across the one/two boundary.
                size = len(self.groups.get(channel, ()))
                changes_company = size == (2 if channel == before else 1)
                for member in self.groups.get(channel, ()) if changes_company else ():
                    if member != user:
                        self.drain_voice(member, stamp)
        self.drain_game(user, stamp)
        if old:
            self.drain_voice(user, stamp)
            self.groups[before].remove(user)
            if not self.groups[before]:
                del self.groups[before]
                del self.group_since[before]
                del self.game_group_since[before]
            del self.voices[user]
        if new:
            self.started = self.started or int(stamp)
            self.groups[after].add(user)
            self.group_since[after] = stamp
            self.voices[user] = new, stamp, session or uuid4().hex
            self.fact(user, after, "visits", stamp)
        if observed:
            kind = "moves" if before and after else "joins" if after else "leaves"
            self.fact(user, after or before, kind, stamp)

    def drain_game(self, user, stamp):
        if user not in self.games:
            return
        games, start, session, ids = self.games[user]
        stamp = max(start, stamp)
        self.duration(user, 0, "gaming", start, stamp, session=session)
        if user in self.voices:
            self.duration(user, self.voices[user][0].channel, "gaming_voice", start, stamp)
        for game in games:
            self.duration(user, 0, "game", start, stamp, label=game, session=ids[game])
        self.games[user] = games, stamp, session, ids

    def gaming(self, user, new, stamp):
        old, _, session, ids = self.games.get(user, (frozenset(), stamp, "", {}))
        if old == new:
            return
        if user in self.voices:
            self.drain_game_group(self.voices[user][0].channel, stamp)
        for game in sorted(old ^ new):
            if game in self.presence_groups:
                self.drain_presence_group(game, stamp)
                members = self.presence_groups[game][0]
            else:
                members = set()
            if game in new:
                members.add(user)
            else:
                members.discard(user)
            if members:
                self.presence_groups[game] = members, stamp, stamp
            else:
                self.presence_groups.pop(game, None)
        self.drain_game(user, stamp)
        if new:
            self.started = self.started or int(stamp)
            matches = {game: ids.get(game) or uuid4().hex for game in sorted(new)}
            self.games[user] = new, stamp, session or uuid4().hex, matches
        else:
            self.games.pop(user, None)

    def checkpoint(self, stamp):
        self.observe(self.observed_categories, stamp)
        for user in self.voices:
            self.drain_voice(user, stamp)
        for channel in self.groups:
            self.drain_group(channel, stamp)
            self.drain_game_group(channel, stamp)
        for user in self.games:
            self.drain_game(user, stamp)
        for game in self.presence_groups:
            self.drain_presence_group(game, stamp)

    def observe(self, categories, stamp):
        stamp = max(self.observation_since, stamp)
        if self.observed_categories:
            for slot, left, right in segments(self.observation_since, stamp):
                for category in self.observed_categories:
                    key = (slot, category)
                    if key in self.observation or self.pending < MAX_PENDING:
                        self.observation[key] += right - left
                    else:
                        self.dropped += 1
        self.observed_categories = frozenset(categories)
        self.observation_since = stamp

    def discard(self, user):
        self.facts = {key: value for key, value in self.facts.items()
                      if key[1] != user and (key[3], key[4]) != ("reply_to", str(user))}
        # Pending co-membership is normally flushed before this operation.
        cohorts = defaultdict(float)
        for (slot, channel, raw), value in self.cohorts.items():
            remaining = [member for member in loads(raw) if member != user]
            if remaining:
                cohorts[slot, channel, encode_members(remaining)] += value
        self.cohorts = cohorts
        game_cohorts = defaultdict(float)
        for (slot, channel, game, raw), value in self.game_cohorts.items():
            remaining = [member for member in loads(raw) if member != user]
            if len(remaining) > 1:
                game_cohorts[slot, channel, game, encode_members(remaining)] += value
        self.game_cohorts = game_cohorts
