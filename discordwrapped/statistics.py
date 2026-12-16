"""Guild-scoped aggregate service. Callers must enforce report authorization."""
import asyncio
import heapq
import json
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from math import ceil

from .models import Summary
from .utils import bucket, is_night

COMPARISON_METRICS = {"voice": "voice", "gaming": "gaming", "messages": "text"}


def previous_year_day(day):
    try:
        return day.replace(year=day.year - 1)
    except ValueError:
        return day.replace(year=day.year - 1, day=28)


def streaks(days, last_date):
    longest = current = 0
    yesterday = None
    for day in sorted(days):
        current = current + 1 if yesterday and day - yesterday == timedelta(days=1) else 1
        longest = max(longest, current)
        yesterday = day
    if yesterday not in {last_date, last_date - timedelta(days=1)}:
        current = 0
    return current, longest


def public_pair_summary(cohorts, limit=32):
    """Keep the top duos and exact public companion counts without a guild-wide pair matrix."""
    memberships = defaultdict(list)
    for group, seconds in cohorts:
        for user in group:
            memberships[user].append((group, seconds))
    top = []
    counts = {}
    for user, groups in memberships.items():
        companions = Counter()
        for group, seconds in groups:
            companions.update({other: seconds for other in group if other != user})
        counts[user] = len(companions)
        for other, seconds in companions.items():
            if user < other:
                candidate = (seconds, -user, -other)
                if len(top) < limit:
                    heapq.heappush(top, candidate)
                elif candidate > top[0]:
                    heapq.heapreplace(top, candidate)
    return {(-a, -b): seconds for seconds, a, b in top}, counts


class Statistics:
    def __init__(self, database):
        self.database = database

    async def report(self, guild, period, *, user=None, channels=None, public_members=(),
                     night=(0, 6), collect_members=False, insights=False, ranking_channels=None):
        result = Summary()
        by_member = defaultdict(Summary)
        sessions = defaultdict(float)
        pairs = Counter()
        public_cohorts = []
        audience = set(public_members)
        end = min(period.end, period.now + 1)
        if end <= period.start:
            return result, by_member, pairs
        args = [guild, bucket(period.start), end]
        filter_user = ""
        if user is not None:
            filter_user = " AND user=?"
            args.append(user)
        async with self.database.read() as db:
            async with db.execute(
                """SELECT slot, user, channel, kind, label, session, value, first, last
                   FROM facts WHERE guild=? AND slot>=? AND slot<?""" + filter_user, args
            ) as rows:
                async for slot, member, channel, kind, label, session, value, first, last in rows:
                    if channel and channels is not None and channel not in channels:
                        continue
                    local = period.local(slot)
                    iso = local.isocalendar()
                    summaries = (result,)
                    if (collect_members and member in audience
                            and (not channel or ranking_channels is None or channel in ranking_channels)):
                        summaries += (by_member[member],)
                    for item in summaries:
                        if session:
                            sessions[(item is result, member, kind, label, session)] += value
                        self.add(item, member, kind, label, channel, value, first, last, local,
                                 iso, night)
            if user is not None or collect_members or insights:
                async with db.execute(
                    """SELECT channel, members, sum(seconds), sum(occupied) FROM cohorts
                       WHERE guild=? AND slot>=? AND slot<? GROUP BY channel, members""", args[:3]
                ) as rows:
                    async for channel, raw, value, occupied in rows:
                        if channels is not None and channel not in channels:
                            continue
                        group = json.loads(raw)
                        if insights and user is None and occupied:
                            result.channel_elapsed[channel] += occupied
                            result.channel_peak[channel] = max(result.channel_peak[channel], len(group))
                        if user is not None and user in group:
                            for other in group:
                                if other != user:
                                    result.companions[other] += value
                        elif collect_members and (ranking_channels is None or channel in ranking_channels):
                            visible = tuple(member for member in group if member in audience)
                            if len(visible) > 1:
                                public_cohorts.append((visible, value))
            if insights:
                result.observation.update(await self.observed_time(db, *args[:3]))
                await self.first_activity(db, result, guild, period, end, user, channels)
                scope = channels if user is not None or ranking_channels is None else ranking_channels
                await self.game_hangouts(db, result, args[:3], user, scope)
                if user is not None and result.games:
                    favorite = min(result.games, key=lambda game: (-result.games[game], game.casefold(), game))
                    rows = await db.execute_fetchall(
                        """SELECT min(first) FROM facts WHERE guild=? AND user=?
                           AND kind='game' AND label=? AND slot<?""", (guild, user, favorite, end),
                    )
                    result.first_favorite_game = rows[0][0]
        for (total, member, kind, label, _), seconds in sessions.items():
            item = result if total else by_member[member]
            item.counts[f"{kind}_sessions"] += 1
            item.counts[f"{kind}_longest"] = max(item.counts[f"{kind}_longest"], seconds)
            if label:
                item.counts[f"game_sessions:{label}"] += 1
                key = f"game_longest:{label}"
                item.counts[key] = max(item.counts[key], seconds)
        if public_cohorts:
            pairs, counts = await asyncio.to_thread(public_pair_summary, public_cohorts)
            for member, count in counts.items():
                by_member[member].counts["companions"] = count
        last_date = period.local(max(period.start, end - 1)).date()
        for item in (result, *by_member.values()):
            c = item.counts
            for metric in ("voice", "gaming"):
                c[f"{metric}_average"] = c[metric] / max(1, c[f"{metric}_sessions"])
            c["current_streak"], c["longest_streak"] = streaks(item.messaging_days, last_date)
            c["message_days"] = len(item.messaging_days)
            c["games"] = len(item.games)
            c["companions"] = max(c["companions"], len(item.companions))
        return result, by_member, pairs

    @staticmethod
    async def observed_time(db, guild, start, end):
        return dict(await db.execute_fetchall(
            """SELECT category, sum(seconds) FROM observation
               WHERE guild=? AND slot>=? AND slot<? GROUP BY category""", (guild, start, end)
        ))

    async def measurement_coverage(self, guild, period):
        async with self.database.read() as db:
            return await self.observed_time(db, guild, bucket(period.start), min(period.end, period.now + 1))

    @staticmethod
    async def game_hangouts(db, result, args, user, channels):
        scope = json.dumps(list(channels)) if channels is not None else None
        async with db.execute(
            """SELECT game, slot, channel=0 AS presence_only, sum(seconds), max(json_array_length(members))
               FROM game_cohorts
               WHERE guild=? AND slot>=? AND slot<?
                 AND (? IS NULL OR channel=0 OR channel IN (SELECT value FROM json_each(?)))
                 AND (? IS NULL OR EXISTS (SELECT 1 FROM json_each(game_cohorts.members) WHERE value=?))
               GROUP BY game, slot, presence_only ORDER BY slot""", (*args, scope, scope, user, user)
        ) as rows:
            async for game, slot, presence_only, seconds, peak in rows:
                if presence_only:
                    times, peaks, slots = (result.multiplayer_overlap, result.multiplayer_peaks,
                                           result.multiplayer_peak_slots)
                else:
                    times, peaks, slots = (result.game_hangouts, result.game_hangout_peaks,
                                           result.game_hangout_peak_slots)
                times[game] += seconds
                if peak > peaks[game]:
                    peaks[game] = peak
                    slots[game] = slot

    async def percentiles(self, guild, period, user, public_members, channels):
        others = set(public_members) - {user}
        if len(others) < 9:
            return {}
        end = min(period.end, period.now + 1)
        args = (guild, bucket(period.start), end, json.dumps([user, *others]), json.dumps(list(channels)))
        totals = defaultdict(dict)
        async with self.database.read() as db:
            async with db.execute(
                """SELECT kind, user, sum(value) FROM facts WHERE guild=? AND slot>=? AND slot<?
                   AND user IN (SELECT value FROM json_each(?))
                   AND (channel=0 OR channel IN (SELECT value FROM json_each(?)))
                   AND kind IN ('voice', 'gaming', 'messages') GROUP BY kind, user""", args
            ) as rows:
                async for metric, member, value in rows:
                    totals[metric][member] = value
        return {metric: (ceil(100 * sum(value >= scores[user] for value in scores.values()) / len(scores)),
                         len(scores))
                for metric, scores in totals.items() if user in scores and len(scores) >= 10}

    async def year_comparison(self, guild, period, user, channels):
        local_start = period.local(period.start).date()
        local_end = period.local(min(period.end, period.now)).date()
        old_start = previous_year_day(local_start)
        old_end = previous_year_day(local_end)
        if local_end <= local_start or old_end <= old_start:
            return {}
        windows = [(local_start, local_end), (old_start, old_end)]
        measured = []
        scope = json.dumps(list(channels))
        async with self.database.read() as db:
            for start, end in windows:
                left, right = (int(datetime.combine(day, time.min, period.zone).timestamp())
                               for day in (start, end))
                availability = await self.observed_time(db, guild, left, right)
                values = dict(await db.execute_fetchall(
                    """SELECT kind, sum(value) FROM facts WHERE guild=? AND slot>=? AND slot<? AND user=?
                       AND (channel=0 OR channel IN (SELECT value FROM json_each(?)))
                       AND kind IN ('voice', 'gaming', 'messages') GROUP BY kind""",
                    (guild, left, right, user, scope)
                ))
                measured.append({kind: values.get(kind, 0) for kind, category in COMPARISON_METRICS.items()
                                 if availability.get(category, 0) >= 0.8 * (right - left)})
        current, previous = measured
        return {kind: (current[kind], previous[kind]) for kind in COMPARISON_METRICS
                if kind in current and kind in previous and (current[kind] or previous[kind])}

    @staticmethod
    async def first_activity(db, result, guild, period, end, user, channels):
        people = [user] if user is not None else sorted(result.members)
        if not people:
            return
        scope = json.dumps(list(channels)) if channels is not None else None
        async with db.execute(
            """SELECT min(first), max(slot >= ?) FROM facts
               WHERE guild=? AND slot<? AND user IN (SELECT value FROM json_each(?))
                 AND kind IN ('voice', 'gaming', 'messages', 'reaction_add')
                 AND (? IS NULL OR channel=0 OR channel IN (SELECT value FROM json_each(?)))
               GROUP BY user""",
            (bucket(period.start), guild, end, json.dumps(people), scope, scope),
        ) as rows:
            async for first, active_in_period in rows:
                if user is not None:
                    result.first_activity = first
                elif active_in_period:
                    if first >= period.start:
                        result.new_members += 1
                    else:
                        result.returning_members += 1

    @staticmethod
    def add(item, member, kind, label, channel, value, first, last, local, iso, night):
        item.counts[kind] += value
        if kind == "reply_to":
            item.replies[int(label)] += value
        elif kind == "reaction_emoji":
            item.emojis[label] += value
        if kind in {"voice", "gaming", "messages", "reaction_add", "reaction_receive"}:
            item.members.add(member)
        if kind in item.channels:
            item.channels[kind][channel] += value
        if kind == "game":
            item.games[label] += value
            item.game_months[label, local.strftime("%Y-%m")] += value
            old_first, old_last = item.game_dates.get(label, (first, last))
            item.game_dates[label] = min(first, old_first), max(last, old_last)
        if kind == "messages":
            item.messaging_days.add(local.date())
        # Charts use voice time when available, with separate text and gaming series.
        if kind in {"voice", "gaming", "messages"}:
            item.hours[kind, local.hour] += value
            item.weekdays[kind, local.weekday()] += value
            item.heat[kind, local.weekday(), local.hour] += value
            item.days[kind, local.date().isoformat()] += value
            item.weeks[kind, f"{iso.year}-W{iso.week:02}"] += value
            item.months[kind, local.strftime("%Y-%m")] += value
            if is_night(local.hour, night):
                item.counts[f"night_{kind}"] += value
