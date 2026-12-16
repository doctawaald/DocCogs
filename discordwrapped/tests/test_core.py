import asyncio
import unittest
from copy import deepcopy
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from PIL import Image

from discordwrapped.constants import DEFAULTS
from discordwrapped.database import Database, SCHEMA_VERSION
from discordwrapped.models import Summary, Voice
from discordwrapped.personalities import classify
from discordwrapped.privacy import allowed, can_rank, ignored
from discordwrapped.renderer import Page, render
from discordwrapped.scheduler import due, publish_once
from discordwrapped.statistics import Statistics, public_pair_summary
from discordwrapped.tracker import Tracker
from discordwrapped.utils import report_period

ZONE = ZoneInfo("Europe/Brussels")


def stamp(year=2026, month=12, day=16, hour=20, minute=0, fold=0):
    return int(datetime(year, month, day, hour, minute, tzinfo=ZONE, fold=fold).timestamp())


class CoreTests(unittest.TestCase):
    def test_calendar_periods(self):
        at = stamp(day=16)
        p = report_period("week", at, ZONE.key)
        self.assertEqual(p.local(p.start).isoformat(), "2026-12-14T00:00:00+01:00")
        self.assertTrue(p.incomplete)
        p = report_period("previous-month", at, ZONE.key)
        self.assertEqual((p.local(p.start).month, p.local(p.end).month), (11, 12))
        p = report_period("2024-02-29..2024-02-29", at, ZONE.key)
        self.assertEqual(p.end - p.start, 86400)
        p = report_period("previous-year", stamp(2027, 1, 1), ZONE.key)
        self.assertEqual(p.local(p.start).year, 2026)
        self.assertEqual(p.local(p.end).hour, 0)
        with self.assertRaises(ValueError):
            report_period("2026-02-30..2026-03-01", at, ZONE.key)

    def test_dst_spring_and_fall(self):
        march = report_period("2026-03-29..2026-03-29", stamp(), ZONE.key)
        october = report_period("2026-10-25..2026-10-25", stamp(), ZONE.key)
        self.assertEqual(march.end - march.start, 23 * 3600)
        self.assertEqual(october.end - october.start, 25 * 3600)
        self.assertEqual(stamp(2026, 10, 25, 2, fold=1) - stamp(2026, 10, 25, 2), 3600)

    def test_privacy_and_ignore_rules(self):
        cfg = deepcopy(DEFAULTS)
        member = SimpleNamespace(bot=False, roles=[SimpleNamespace(id=12)])
        self.assertTrue(allowed(member, cfg, None))
        cfg["consent"] = "optin"
        self.assertFalse(allowed(member, cfg, None))
        self.assertFalse(allowed(member, cfg, (0, "public", 1)))
        self.assertTrue(allowed(member, cfg, (1, "private", 0)))
        self.assertTrue(can_rank(cfg, (1, "public", 1)))
        self.assertFalse(can_rank(cfg, (1, "private", 1)))
        cfg["ignored_roles"] = [12]
        self.assertFalse(allowed(member, cfg, (1, "public", 1)))
        cfg["ignored_channels"] = [99]
        thread = SimpleNamespace(id=20, parent_id=19, parent=SimpleNamespace(category_id=99))
        self.assertTrue(ignored(thread, cfg))

    def test_awards_are_deterministic(self):
        summary = Summary()
        self.assertEqual(classify(summary, {}, "en"), [])
        summary.counts.update({"voice": 80 * 3600, "messages": 1000, "message_days": 10})
        awards = classify(summary, {}, "en")
        self.assertEqual(awards, classify(summary, {}, "en"))
        self.assertEqual(awards[0][0], "The Keyboard Warrior")
        result = classify(summary, {"keyboard": {"disabled": True}}, "nl")
        self.assertEqual(result[0][0], "Het Meubilair")

    def test_render_supports_long_names_and_image_dimensions(self):
        page = Page("Europe/Brussels", "Gecombineerde spraakactiviteit",
                    hero="Lid é ĳ Ω 世界 " * 22, bars=[("Speelnaam " * 40, 43, "12 h")])
        with Image.open(BytesIO(render(page, "ocean", b"unreadable image"))) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.size, (1200, 900))

    def test_public_duos_are_bounded_but_companion_counts_stay_exact(self):
        pairs, counts = public_pair_summary([(tuple(range(100)), 10), ((22, 38), 500)])
        self.assertEqual(len(pairs), 32)
        self.assertEqual(pairs[22, 38], 510)
        self.assertEqual(set(counts.values()), {99})


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "wrapped.sqlite3"
        self.db = Database(self.path)
        await self.db.open()
        self.addAsyncCleanup(self.db.close)
        self.stats = Statistics(self.db)
        self.at = stamp()

    async def save(self, tracker, until, guild=1):
        tracker.checkpoint(until)
        await self.db.save(guild, tracker.started or self.at, until, tracker.facts, tracker.cohorts,
                           tracker.observation, tracker.game_cohorts)
        tracker.facts.clear()
        tracker.cohorts.clear()
        tracker.observation.clear()
        tracker.game_cohorts.clear()

    async def get(self, user=1, guild=1, spec="year", **kwargs):
        p = report_period(spec, self.at + 2 * 86400, ZONE.key, self.at)
        return (await self.stats.report(guild, p, user=user, **kwargs))[0]

    async def test_group_join_move_leave_and_no_duplicates(self):
        a = self.at
        tracker = Tracker()
        tracker.voice(1, Voice(10), a, observed=True)
        tracker.voice(1, Voice(10), a + 15, observed=True)
        tracker.voice(2, Voice(10), a + 900, observed=True)
        tracker.voice(3, Voice(10), a + 1800, observed=True)
        tracker.voice(2, None, a + 3600, observed=True)
        tracker.voice(1, Voice(11), a + 4500, observed=True)
        tracker.voice(1, None, a + 5400, observed=True)
        tracker.voice(3, None, a + 5400, observed=True)
        await self.save(tracker, a + 5400)
        first = await self.get()
        second = await self.get(2)
        self.assertEqual(first.companions, {2: 2700, 3: 2700})
        self.assertEqual(second.companions, {1: 2700, 3: 1800})
        self.assertEqual(first.counts["voice_sessions"], 1)
        self.assertEqual(first.counts["voice_longest"], 5400)
        self.assertEqual(first.counts["voice"], 5400)
        self.assertEqual(first.counts["alone"], 1800)
        self.assertEqual(first.counts["visits"], 2)
        self.assertEqual(tuple(first.counts[k] for k in ("joins", "moves", "leaves")), (1, 1, 1))

    async def test_afk_and_overlapping_states(self):
        a = self.at
        tracker = Tracker()
        tracker.voice(1, Voice(10), a)
        tracker.voice(2, Voice(10), a)
        tracker.voice(1, Voice(10, self_mute=True, mute=True, self_deaf=True, deaf=True,
                               stream=True, video=True), a + 60)
        tracker.voice(1, Voice(20, afk=True), a + 120)
        tracker.voice(1, None, a + 180)
        await self.save(tracker, a + 180)
        c = (await self.get()).counts
        self.assertEqual(c["voice"], 180)
        for key in ("active", "afk", "alone", "self_mute", "mute", "self_deaf", "deaf", "stream", "camera"):
            self.assertEqual(c[key], 60, key)

    async def test_simultaneous_games_and_voice_intersection(self):
        a = self.at
        tracker = Tracker()
        tracker.gaming(1, frozenset({"A", "B"}), a)
        tracker.voice(1, Voice(10), a + 20)
        tracker.gaming(1, frozenset({"B", "C"}), a + 30)
        tracker.gaming(1, frozenset(), a + 60)
        await self.save(tracker, a + 90)
        s = await self.get()
        self.assertEqual(s.games, {"A": 30, "B": 60, "C": 30})
        self.assertEqual(s.counts["gaming"], 60)
        self.assertEqual(s.counts["gaming_voice"], 40)
        self.assertEqual(s.counts["gaming_sessions"], 1)
        self.assertEqual(s.counts["game_sessions:B"], 1)

    async def test_midnight_month_and_year_split(self):
        start = stamp(2025, 12, 31, 23, 55)
        end = stamp(2026, 1, 1, 0, 5)
        tracker = Tracker()
        tracker.voice(1, Voice(10), start)
        tracker.fact(1, 10, "messages", start)
        tracker.fact(1, 10, "messages", end)
        await self.save(tracker, end)
        for spec in ("2025", "2026", "2025-12", "2026-01"):
            s = await self.get(spec=spec)
            self.assertEqual(s.counts["voice"], 300, spec)
            self.assertEqual(s.counts["messages"], 1, spec)

    async def test_dst_report_bucket_distributions(self):
        tracker = Tracker()
        start = stamp(2026, 10, 25, 2)
        end = stamp(2026, 10, 25, 3)
        tracker.voice(1, Voice(10), start)
        await self.save(tracker, end)
        s = await self.get(spec="2026-10-25..2026-10-25")
        self.assertEqual(s.hours["voice", 2], 7200)

    async def test_database_guild_isolation_migration_and_restart(self):
        a = self.at
        first = Tracker()
        first.voice(1, Voice(10), a)
        await self.save(first, a + 60)
        await self.db.close()
        await self.db.open()
        self.assertEqual(await self.db.info(1), (a, a + 60))
        self.assertEqual((await self.db.metadata())[0], SCHEMA_VERSION)
        self.assertEqual(await self.db.integrity(), "ok")
        restart = Tracker(a)
        restart.voice(1, Voice(10), a + 600)
        await self.save(restart, a + 660)
        self.assertEqual((await self.get()).counts["voice"], 120)
        self.assertEqual((await self.get(guild=2)).counts["voice"], 0)
        await self.db.backup(Path(self.temp.name) / "backup.sqlite3")

    async def test_delete_scrubs_companionship_and_preserves_surviving_pair(self):
        a = self.at
        tracker = Tracker()
        for user in (1, 2, 3):
            tracker.voice(user, Voice(10), a)
        await self.save(tracker, a + 60)
        tracker.fact(1, 10, "messages", a + 60)
        await self.save(tracker, a + 60, guild=2)
        await self.db.erase(1, guild=1, preserve_optout=True)
        self.assertEqual((await self.get()).counts["voice"], 0)
        self.assertEqual((await self.get(2)).companions, {3: 60})
        self.assertEqual((await self.get(guild=2)).counts["messages"], 1)
        self.assertEqual((await self.db.preferences(1))[1], (0, "private", 0))
        await self.db.erase(1)
        self.assertEqual((await self.get(guild=2)).counts["messages"], 0)

    async def test_public_rank_scope_filters_members_pairs_and_channels(self):
        a = self.at
        tracker = Tracker()
        for user in (1, 2, 3):
            tracker.voice(user, Voice(10), a)
        tracker.fact(1, 123, "messages", a)
        await self.save(tracker, a + 60)
        period = report_period("year", a + 70, ZONE.key)
        totals, ranked, pairs = await self.stats.report(
            1, period, public_members=(1, 2), collect_members=True, channels={10}
        )
        self.assertEqual(set(ranked), {1, 2})
        self.assertEqual(pairs, {(1, 2): 60})
        self.assertEqual(totals.counts["voice"], 180)
        self.assertEqual(totals.counts["messages"], 0)

    async def test_restricted_activity_counts_only_in_server_aggregates(self):
        from discordwrapped import reports

        a = self.at
        tracker = Tracker()
        tracker.voice(1, Voice(10), a)
        tracker.voice(1, Voice(20), a + 60)
        tracker.voice(2, Voice(20), a + 60)
        tracker.fact(1, 10, "messages", a)
        tracker.fact(1, 20, "messages", a + 60)
        tracker.fact(1, 30, "messages", a + 60)
        await self.save(tracker, a + 180)
        window = report_period("year", a + 200, ZONE.key)
        data, ranked, pairs = await self.stats.report(
            1, window, channels={10, 20}, ranking_channels={10},
            public_members=(1, 2), collect_members=True, insights=True,
        )
        self.assertEqual(data.counts["messages"], 2)
        self.assertEqual(data.counts["voice"], 300)
        self.assertEqual(data.channel_elapsed, {10: 60, 20: 120})
        self.assertEqual(set(ranked), {1})
        self.assertEqual(ranked[1].counts["messages"], 1)
        self.assertEqual(ranked[1].counts["voice_longest"], 60)
        self.assertFalse(pairs)
        pages = reports.server("Boozy", data, ranked, pairs, {1: "Alex", 2: "Sam"},
                               {10: "Public"}, window, DEFAULTS, a, None)
        elapsed = next(page for page in pages if page.title == "Occupied voice time")
        self.assertEqual(elapsed.hero, "3 min")
        self.assertEqual(elapsed.bars, [("Public", 60, "1 min")])
        self.assertFalse(any("Sam" in page.text() for page in pages))

    async def test_schedule_cross_restart_and_concurrent_claim(self):
        cfg = deepcopy(DEFAULTS)
        now = stamp(2026, 12, 14, 9)
        matches = list(due(now, cfg))
        self.assertEqual(len(matches), 1)
        kind, period = matches[0]
        self.assertEqual(kind, "week")
        send = AsyncMock()
        outcomes = await asyncio.gather(*(publish_once(self.db, 1, kind, period, send) for _ in range(2)))
        self.assertEqual(sorted(outcomes), [False, True])
        await self.db.close()
        await self.db.open()
        self.assertFalse(await publish_once(self.db, 1, kind, period, send))
        send.assert_awaited_once()

    async def test_uncertain_scheduled_send_is_never_retried(self):
        kind, period = next(due(stamp(2026, 12, 14, 9), deepcopy(DEFAULTS)))
        send = AsyncMock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            await publish_once(self.db, 1, kind, period, send)
        self.assertFalse(await publish_once(self.db, 1, kind, period, send))
        self.assertEqual(await self.db.publication_status(1), [(kind, period.start, "claimed")])

    async def test_empty_and_reset(self):
        self.assertFalse((await self.get()).members)
        tracker = Tracker()
        tracker.fact(1, 10, "messages", self.at)
        await self.save(tracker, self.at)
        await self.db.preference(1, 1, (0, None, 0))
        await self.db.reset(1)
        self.assertFalse((await self.get()).members)
        self.assertEqual((await self.db.preferences(1))[1][0], 0)

    async def test_streak_checks_current_and_longest(self):
        tracker = Tracker()
        for day in (14, 15, 17, 18):
            tracker.fact(1, 10, "messages", stamp(day=day))
        await self.save(tracker, stamp(day=18))
        s = await self.get(spec="2026-12-14..2026-12-18")
        self.assertEqual((s.counts["current_streak"], s.counts["longest_streak"]), (2, 2))

    async def test_measurement_availability_and_voice_occupancy(self):
        tracker = Tracker()
        a = stamp(2026, 12, 16, 23, 55)
        tracker.observe({"voice", "gaming"}, a)
        tracker.voice(1, Voice(10), a)
        tracker.voice(2, Voice(10), a + 120)
        tracker.observe({"voice"}, a + 240)
        tracker.voice(2, Voice(20), a + 420)
        tracker.observe(set(), a + 600)
        await self.save(tracker, a + 900)
        for day, expected_coverage, seconds, peak in (
            (16, {"voice": 300, "gaming": 240}, {10: 300}, {10: 2}),
            (17, {"voice": 300}, {10: 600, 20: 480}, {10: 2, 20: 1}),
        ):
            start = f"2026-12-{day}"
            p = report_period(f"{start}..{start}", a + 900, ZONE.key)
            result, _, _ = await self.stats.report(1, p, insights=True)
            self.assertEqual(result.observation, expected_coverage)
            self.assertEqual(result.channel_elapsed, seconds)
            self.assertEqual(result.channel_peak, peak)
        await self.db.erase(2, guild=1)
        result, _, _ = await self.stats.report(1, p, insights=True)
        self.assertEqual(result.channel_peak, {10: 1})
        self.assertNotIn(20, result.channel_elapsed)

    async def test_first_activity_uses_visible_retained_history(self):
        tracker = Tracker()
        a = self.at
        tracker.fact(1, 10, "messages", a - 86400)
        tracker.fact(1, 10, "messages", a)
        tracker.fact(2, 20, "messages", a - 86400)
        tracker.fact(2, 10, "messages", a)
        tracker.fact(3, 10, "messages", a - 86400)
        tracker.fact(3, 10, "reaction_receive", a)
        await self.save(tracker, a)
        period = report_period("2026-12-16..2026-12-16", a + 360, ZONE.key)
        reports = await self.stats.report(1, period, channels={10}, insights=True)
        self.assertEqual((reports[0].new_members, reports[0].returning_members), (1, 1))
        mine = await self.stats.report(1, period, user=2, channels={10, 20}, insights=True)
        self.assertEqual(mine[0].first_activity, a - 86400)
        public = await self.stats.report(1, period, user=2, channels={10}, insights=True)
        self.assertEqual(public[0].first_activity, a)

    async def test_personal_highlights_and_reply_recipient_deletion(self):
        from discordwrapped import reports

        tracker = Tracker()
        a = self.at
        tracker.fact(1, 10, "messages", a)
        tracker.fact(1, 10, "reply_to", a, value=8, label="2")
        tracker.fact(1, 10, "reaction_emoji", a, value=9, label="❤")
        tracker.fact(1, 10, "reaction_emoji", a, value=2, label="123:party")
        tracker.fact(1, 10, "messages", stamp(day=17), value=5)
        tracker.fact(1, 10, "messages", stamp(month=11), value=200)
        tracker.gaming(1, frozenset({"Signal Ridge"}), a)
        await self.save(tracker, stamp(day=17))
        window = report_period("year", stamp(day=18), ZONE.key)
        summary, _, _ = await self.stats.report(1, window, user=1, channels={10})
        settings = deepcopy(DEFAULTS)
        settings["language"] = "nl"
        pages = reports.personal("Alex", summary, window, settings, a, {2: "Sam"}, {}, True)
        heroes = {page.title: page.hero for page in pages}
        self.assertEqual(heroes["Jouw chatmaatje"], "Sam")
        self.assertEqual(heroes["Je emoji-handtekening"], "❤")
        self.assertEqual(heroes["Nog één potje"], "Signal Ridge")
        self.assertEqual(heroes["Jouw topmaand"], "December 2026")
        private_pages = reports.personal("Alex", summary, window, settings, a, {}, {}, True)
        self.assertFalse(any(page.title == "Jouw chatmaatje" for page in private_pages))
        tracker.fact(1, 10, "reply_to", stamp(day=17), label="2")
        tracker.discard(2)
        self.assertFalse(tracker.facts)
        await self.db.erase(2, guild=1)
        result = await self.get()
        self.assertFalse(result.replies)
        self.assertEqual(result.counts["messages"], 206)

    async def test_v1_cohorts_migrate_without_guessing_occupancy(self):
        import aiosqlite
        from discordwrapped.database import SCHEMA
        from discordwrapped.utils import bucket

        old_path = Path(self.temp.name) / "old.sqlite3"
        async with aiosqlite.connect(old_path) as db:
            for statement in SCHEMA:
                await db.execute(statement)
            await db.execute("INSERT INTO guilds VALUES (1, ?, ?)", (self.at, self.at))
            await db.execute("INSERT INTO cohorts VALUES (1, ?, 10, '[1,2]', 240)",
                             (bucket(self.at),))
            await db.execute("PRAGMA user_version=1")
            await db.commit()
        old = Database(old_path)
        await old.open()
        self.addAsyncCleanup(old.close)
        stats = Statistics(old)
        period = report_period("year", self.at + 300, ZONE.key)
        item, _, _ = await stats.report(1, period, user=1, insights=True)
        self.assertEqual(item.companions, {2: 240})
        server, _, _ = await stats.report(1, period, insights=True)
        self.assertFalse(server.channel_elapsed)
        self.assertFalse(server.observation)

    async def test_multiplayer_overlap_matures_across_checkpoints_without_voice(self):
        from discordwrapped import reports
        from discordwrapped.localization import translator

        tracker = Tracker()
        a = self.at
        tracker.gaming(1, frozenset({"Raid", "Solo"}), a)
        tracker.gaming(2, frozenset({"Raid", "Solo"}), a + 30)
        await self.save(tracker, a + 240)
        period = report_period("year", a + 500, ZONE.key)
        early, _, _ = await self.stats.report(1, period, user=1, insights=True)
        self.assertFalse(early.multiplayer_overlap)
        tracker.gaming(2, frozenset(), a + 390)
        await self.save(tracker, a + 480)
        result, _, _ = await self.stats.report(1, period, user=1, insights=True)
        self.assertEqual(result.multiplayer_overlap, {"Raid": 360, "Solo": 360})
        self.assertFalse(result.game_hangouts)
        cfg = deepcopy(DEFAULTS)
        cfg["game_modes"] = {"solo": "sp"}
        cfg["game_details"] = {"raid": {"name": "Raid Night", "description": "De vrijdagploeg."}}
        t = translator("en")
        pages = reports.game_moment_pages(result, lambda title, **kwargs: Page("", title, **kwargs),
                                          t, period, cfg)
        self.assertEqual(pages[0].title, "The gang’s favorite games")
        self.assertEqual([name for name, *_ in pages[0].bars], ["Raid Night"])
        self.assertEqual(pages[1].hero, "Raid Night")
        self.assertEqual(pages[1].subtitle, "De vrijdagploeg.")
        highlights = reports.highlights(result, {}, lambda title, **kwargs: Page("", title, **kwargs),
                                        t, period, cfg)
        lists = {page.title: page.bars for page in highlights if page.bars}
        self.assertEqual([name for name, *_ in lists["Solo adventures"]], ["Solo"])
        self.assertEqual([name for name, *_ in lists["Multiplayer favorite"]], ["Raid Night"])
        await self.db.erase(2, guild=1)
        deleted, _, _ = await self.stats.report(1, period, user=1, insights=True)
        self.assertFalse(deleted.multiplayer_overlap)

    async def test_solo_games_keep_personal_time_without_group_observations(self):
        tracker = Tracker()
        a = self.at
        tracker.set_solo_games({"solo"}, a)
        for user in (1, 2):
            tracker.gaming(user, frozenset({"Raid", "Solo"}), a)
            tracker.voice(user, Voice(10), a)
        await self.save(tracker, a + 400)
        window = report_period("year", a + 420, ZONE.key)
        item, _, _ = await self.stats.report(1, window, user=1, insights=True)
        self.assertEqual(item.games, {"Raid": 400, "Solo": 400})
        self.assertEqual(item.multiplayer_overlap, {"Raid": 400})
        self.assertEqual(item.game_hangouts, {"Raid": 400})
        self.assertEqual({name: total for name, total, *_ in await self.db.game_catalog(1)},
                         {"Raid": 800, "Solo": 800})

    async def test_same_voice_game_overlap_excludes_afk_and_private_public_scope(self):
        tracker = Tracker()
        a = self.at
        for user in (1, 2):
            tracker.voice(user, Voice(12), a)
            tracker.gaming(user, frozenset({"Raid"}), a + 10)
        tracker.voice(2, Voice(12, afk=True), a + 150)
        await self.save(tracker, a + 240)
        period = report_period("year", a + 240, ZONE.key)
        personal, _, _ = await self.stats.report(1, period, user=1, channels={12}, insights=True)
        self.assertEqual(personal.game_hangouts, {"Raid": 140})
        public, _, _ = await self.stats.report(1, period, channels={12}, ranking_channels={10},
                                               insights=True)
        self.assertFalse(public.game_hangouts)

    async def test_percentiles_use_active_opted_in_comparison_and_matching_channel_scope(self):
        tracker = Tracker()
        for user in range(1, 11):
            tracker.fact(user, 10, "messages", self.at, value=20 - user)
        tracker.fact(2, 20, "messages", self.at, value=2000)
        await self.save(tracker, self.at)
        period = report_period("year", self.at + 300, ZONE.key)
        top = await self.stats.percentiles(1, period, 1, set(range(2, 11)), {10})
        self.assertEqual(top, {"messages": (10, 10)})
        self.assertFalse(await self.stats.percentiles(1, period, 1, set(range(2, 10)), {10}))

    async def test_year_comparison_requires_coverage_for_both_periods(self):
        start = stamp(2025, 12, 16, 0)
        tracker = Tracker()
        tracker.observe({"text", "gaming"}, start)
        tracker.fact(1, 10, "messages", start, value=10)
        tracker.observe(set(), stamp(2025, 12, 17, 0))
        current = stamp(2026, 12, 16, 0)
        tracker.observe({"text"}, current)
        tracker.fact(1, 10, "messages", current, value=20)
        tracker.gaming(1, frozenset({"Raid"}), current)
        tracker.gaming(1, frozenset(), current + 300)
        end = stamp(2026, 12, 17, 0)
        await self.save(tracker, end)
        window = report_period("2026-12-16..2026-12-16", end, ZONE.key)
        self.assertEqual(await self.stats.year_comparison(1, window, 1, {10}), {"messages": (20, 10)})

    async def test_full_personal_server_and_comparison_rendering(self):
        from discordwrapped import reports

        a = self.at
        tracker = Tracker()
        for user in (1, 2):
            tracker.voice(user, Voice(10), a)
            tracker.gaming(user, frozenset({"Signal Ridge"}), a)
            tracker.fact(user, 12, "messages", a)
        await self.save(tracker, a + 300)
        window = report_period("year", a + 600, ZONE.key)
        settings = deepcopy(DEFAULTS)
        settings["language"] = "nl"
        channels = {10: "Spraak", 12: "Algemeen"}
        names = {1: "Alex", 2: "Sam"}
        totals, members, pairs = await self.stats.report(1, window, public_members=names,
                                                         collect_members=True, channels=channels)
        left, right = await self.get(1), await self.get(2)
        pages = reports.personal("Alex", left, window, settings, a, names, channels, True)
        self.assertTrue(any(page.heat for page in pages))
        pages += reports.server("Boozy", totals, members, pairs, names, channels,
                                window, settings, a, None)
        roster = [SimpleNamespace(id=key, display_name=name) for key, name in names.items()]
        pages += reports.comparison(roster, (left, right), window, settings, a)
        for page in pages:
            self.assertTrue(render(page, "midnight").startswith(b"\x89PNG"), page.title)

    async def test_newer_schema_is_rejected_without_writing(self):
        async with self.db.write() as db:
            await db.execute("PRAGMA user_version=9")
        await self.db.close()
        with self.assertRaises(RuntimeError):
            await self.db.open()
        self.assertIsNone(self.db.writer)


class DiscordTests(unittest.IsolatedAsyncioTestCase):
    async def test_guild_message_listener_counts_uncached_humans_without_content(self):
        import discord
        from discordwrapped.discordwrapped import GuildState
        from discordwrapped.events import EventListeners

        zone = ZoneInfo("Europe/Brussels")
        author = SimpleNamespace(id=12, bot=False)
        guild = SimpleNamespace(id=1, get_member=lambda _: None)
        tracked = SimpleNamespace(id=10, parent_id=None, category_id=None)
        state = GuildState(deepcopy(DEFAULTS), {}, Tracker(), 0, live=True)
        state.clock = lambda: int(datetime(2026, 12, 16, 20, tzinfo=zone).timestamp())
        listener = EventListeners()
        listener.states = {1: state}
        message = SimpleNamespace(id=100, author=author, guild=guild, channel=tracked,
                                  webhook_id=None, type=discord.MessageType.default)
        await listener.on_message(message)
        await listener.on_message(message)
        self.assertEqual(state.chat_events["recorded"], 1)
        self.assertEqual(sum(row[0] for row in state.tracker.facts.values()), 1)
        state.settings["ignored_roles"] = [42]
        message.id += 1
        await listener.on_message(message)
        self.assertEqual(state.chat_events["ineligible"], 1)
        state.settings["ignored_roles"] = []
        state.preferences[author.id] = (0, "private", 0)
        message.id += 1
        await listener.on_message(message)
        self.assertEqual(state.chat_events["ineligible"], 2)

    def test_chat_card_is_visible_when_only_games_were_counted(self):
        from discordwrapped import reports

        stats = Summary()
        settings = deepcopy(DEFAULTS)
        settings["language"] = "nl"
        now = stamp()
        period = report_period("year", now, "Europe/Brussels")
        stats.members.add(1)
        stats.counts["gaming"] = 100
        stats.games["Raid"] = 100
        stats.game_dates["Raid"] = (now - 100, now)
        stats.observation.update({"gaming": 12840, "voice": 12840, "text": 12840, "reactions": 12840})
        pages = reports.personal("Alex", stats, period, settings, now, {}, {}, True)
        totals = dict(pages[0].rows)
        self.assertEqual(totals["Gamestijd"], "2 min")
        self.assertEqual(totals["Spraak"], "0 min")
        self.assertEqual(totals["Berichten verstuurd"], "0")
        self.assertEqual(totals["Reacties geplaatst"], "0")
        self.assertFalse(any("3 h 34 min" in page.text() for page in pages))
        self.assertEqual((pages[1].title, pages[1].hero), ("Nog stil in de chat", "0"))
        with Image.open(BytesIO(render(pages[1]))) as image:
            self.assertEqual(image.size, (1200, 900))
        stats.counts["messages"] = 12
        page = reports.chat_page(stats, period, now, settings)
        self.assertEqual((page.title, page.hero, page.emoji), ("De chat ging los", "12", "💬"))

    def test_empty_personal_and_server_reports_show_zero_activity_without_coverage(self):
        from discordwrapped import reports

        stats = Summary()
        stats.observation.update({"text": 12840, "reactions": 12840})
        now = stamp()
        period = report_period("year", now, "Europe/Brussels")
        personal = reports.personal("Alex", stats, period, DEFAULTS, now, {}, {}, True)
        server = reports.server("Boozy", stats, {}, {}, {}, {}, period, DEFAULTS, now, None)
        for pages in (personal, server):
            self.assertEqual(len(pages), 1)
            self.assertEqual(dict(pages[0].rows)["Messages sent"], "0")
            self.assertEqual(dict(pages[0].rows)["Reactions added"], "0")
            self.assertNotIn("3 h 34 min", pages[0].text())

    def test_public_scope_excludes_hidden_and_partially_restricted_channels(self):
        from discordwrapped.discordwrapped import DiscordWrapped

        default, viewer = object(), object()

        def channel(cid, public, *, denial=False):
            return SimpleNamespace(
                id=cid, name=f"channel-{cid}",
                permissions_for=lambda who: SimpleNamespace(view_channel=public or who is viewer),
                overwrites={1: SimpleNamespace(view_channel=False)} if denial else {},
            )

        guild = SimpleNamespace(default_role=default, threads=[],
                                channels=[channel(1, public=True), channel(2, public=False),
                                          channel(3, public=True, denial=True)])
        self.assertEqual(DiscordWrapped.channel_names(guild, DEFAULTS, viewer, public=True),
                         {1: "channel-1"})
        self.assertEqual(set(DiscordWrapped.channel_names(guild, DEFAULTS, viewer)), {1, 2, 3})

    def test_games_use_discord_playing_metadata(self):
        import discord
        from discordwrapped.events import game_names

        cfg = deepcopy(DEFAULTS)
        cfg["aliases"] = {"arena": "Arena Remastered"}
        cfg["ignored_games"] = ["media player", "42"]
        member = SimpleNamespace(activities=[
            discord.Game("Arena"), discord.Game("Media Player"),
            discord.CustomActivity("Arena"), discord.Activity(type=discord.ActivityType.watching.value, name="Arena"),
            discord.Activity(type=discord.ActivityType.playing.value, name="Editor", application_id="42"),
        ])
        self.assertEqual(game_names(member, cfg), frozenset({"Arena Remastered"}))
        self.assertFalse(game_names(SimpleNamespace(activities=[]), cfg))

    async def test_cog_load_unload_reload_registers_normal_commands(self):
        import discord
        from redbot.core import data_manager
        from redbot.core.bot import Red
        from discordwrapped import setup
        from discordwrapped.discordwrapped import DiscordWrapped

        with TemporaryDirectory() as tmp:
            basic = dict(data_manager.basic_config_default, DATA_PATH=tmp, STORAGE_TYPE="JSON",
                         STORAGE_DETAILS={})
            flags = SimpleNamespace(
                rpc=False, rpc_port=0, prefix=["!"], mentionable=False, owner=None, co_owner=[],
                message_cache_size=100, no_message_cache=False, use_team_features=False,
            )
            with patch.object(data_manager, "basic_config", basic):
                bot = Red(cli_flags=flags, bot_dir=Path(tmp), intents=discord.Intents.none())
                # Set up discord.py's asyncio state without logging in to Discord.
                await bot._async_setup_hook()
                await setup(bot)
                first = bot.get_cog("DiscordWrapped")
                self.assertIsInstance(first, DiscordWrapped)
                self.assertIsNotNone(bot.get_command("wrapped privacy delete"))
                self.assertIsNotNone(bot.get_command("wrapped chat"))
                self.assertIsNotNone(bot.get_command("wrappedset textcheck"))
                self.assertIsNotNone(bot.get_command("wrappedset gamecheck"))
                self.assertIsNotNone(bot.get_command("wrappedset coverage"))
                self.assertIsNotNone(bot.get_command("wrappedset schedule channel"))
                self.assertIn("on_voice_state_update", bot.extra_events)
                self.assertIn("on_message", bot.extra_events)
                self.assertIsNotNone(bot.get_command("wrappedset games description"))
                guild = SimpleNamespace(id=111, voice_channels=[], stage_channels=[],
                                        get_member=lambda _: None)
                config = first.config.guild_from_id(guild.id)
                self.assertEqual(await config.timezone(), "Europe/Brussels")
                self.assertFalse(await config.enabled())
                await config.language.set("nl")
                member = SimpleNamespace(id=1, bot=False, roles=[], voice=None,
                                         guild_permissions=discord.Permissions.none())
                state = await first.state(guild)
                state.tracker.voice(member.id, Voice(10), stamp())
                ctx = SimpleNamespace(guild=guild, author=member, send=AsyncMock(),
                                      command=bot.get_command("wrappedset schedule channel"))
                with patch.object(bot, "is_owner", AsyncMock(return_value=False)), patch.object(
                    bot, "is_admin", AsyncMock(return_value=False)
                ):
                    from redbot.core import commands
                    with self.assertRaises(commands.MissingPermissions):
                        await first.cog_check(ctx)
                    member.guild_permissions = discord.Permissions(manage_guild=True)
                    self.assertTrue(await first.cog_check(ctx))
                await first.wrapped_optout.callback(first, ctx)
                self.assertNotIn(member.id, state.tracker.voices)
                self.assertFalse(state.allowed(member))
                self.assertEqual((await first.database.preferences(guild.id))[member.id][0], 0)
                await first.wrapped_games_mode.callback(first, ctx, "sp", game="Outer Wilds")
                await first.wrapped_games_name.callback(first, ctx, "Outer Wilds", title="Ruimtereis")
                await first.wrapped_games_description.callback(first, ctx, "Outer Wilds",
                                                               description="Eén rondje door het heelal.")
                await first.wrapped_games_info.callback(first, ctx, game="Outer Wilds")
                self.assertIn("Ruimtereis", ctx.send.await_args.args[0])
                self.assertEqual(state.tracker.solo_games, {"outer wilds"})
                await bot.remove_cog("DiscordWrapped")
                self.assertTrue(all(task.done() for task in first.tasks))
                self.assertIsNone(first.database.writer)
                await setup(bot)
                second = bot.get_cog("DiscordWrapped")
                self.assertIsNot(second, first)
                self.assertEqual(await second.config.guild_from_id(guild.id).language(), "nl")
                settings = await second.config.guild_from_id(guild.id).all()
                self.assertEqual(settings["game_modes"]["outer wilds"], "sp")
                self.assertEqual(settings["game_details"]["outer wilds"]["name"], "Ruimtereis")
                await bot.remove_cog("DiscordWrapped")
                self.assertTrue(all(task.done() for task in second.tasks))
                await bot.close()


if __name__ == "__main__":
    unittest.main()
