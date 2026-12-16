import asyncio
import logging
import time
from collections import Counter, OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

import discord
from redbot.core import Config, commands
from redbot.core.data_manager import cog_data_path

from . import reports
from .admin import AdminCommands
from .constants import DEFAULTS, MAX_PENDING
from .database import Database
from .events import EventListeners, game_names, voice_snapshot
from .games import game_mode
from .localization import translator
from .privacy import allowed, can_rank, ignored
from .renderer import Renderer
from .scheduler import due, publish_once
from .statistics import Statistics
from .tracker import Tracker
from .user import UserCommands
from .utils import bucket, report_period
from .views import ALLOWED_MENTIONS, ReportView, presentation, safe_text

log = logging.getLogger("red.discordwrapped")
MAX_VIEWS = 60


@dataclass
class GuildState:
    settings: dict
    preferences: dict
    tracker: Tracker
    checkpoint: int
    generation: int = 0
    live: bool = False
    online: bool = False
    last_clock: float = 0
    last_error: str = ""
    last_retention: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    message_ids: OrderedDict = field(default_factory=OrderedDict)
    chat_events: Counter = field(default_factory=Counter)

    def clock(self):
        self.last_clock = max(self.last_clock, time.time())
        return self.last_clock

    def allowed(self, member):
        return allowed(member, self.settings, self.preferences.get(member.id))


class DiscordWrapped(EventListeners, UserCommands, AdminCommands):
    """Activity statistics and graphical Wrapped reports for BoozyBoi."""

    def __init__(self, bot):
        self.bot = bot
        self.config = Config.get_conf(self, identifier=87126430423859, force_registration=True)
        self.config.register_guild(**DEFAULTS)
        self.path = cog_data_path(self)
        self.database = Database(self.path / "wrapped.sqlite3")
        self.statistics = Statistics(self.database)
        self.renderer = Renderer()
        self.states = {}
        self.initializing = asyncio.Lock()
        self.stopping = asyncio.Event()
        self.ready = asyncio.Event()
        self.tasks = []
        self.views = OrderedDict()
        self.report_limit = asyncio.Semaphore(4)

    async def cog_check(self, ctx):
        if ctx.guild is None:
            raise commands.NoPrivateMessage()
        root = ctx.command.root_parent or ctx.command
        if root.name == "wrappedset":
            if not (ctx.author.guild_permissions.manage_guild or await self.bot.is_owner(ctx.author)
                    or await self.bot.is_admin(ctx.author)):
                raise commands.MissingPermissions(["manage_guild"])
        return not self.stopping.is_set()

    async def cog_load(self):
        await self.database.open()
        self.tasks = [
            asyncio.create_task(self.checkpoint_loop(), name="wrapped-checkpoint"),
            asyncio.create_task(self.schedule_loop(), name="wrapped-scheduler"),
        ]

    async def cog_unload(self):
        self.stopping.set()
        for view in self.views.values():
            view.stop()
        self.views.clear()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
        try:
            for guild_id, state in tuple(self.states.items()):
                try:
                    async with state.lock:
                        if state.live:
                            state.tracker.checkpoint(state.clock())
                        state.live = state.online = False
                        await self.flush(guild_id, state, state.clock(), allow_empty=False)
                except Exception:
                    log.exception("Unable to flush guild %s while unloading DiscordWrapped", guild_id)
        finally:
            await self.database.close()
            self.states.clear()

    async def state(self, guild):
        known = self.states.get(guild.id)
        if known is not None:
            return known
        async with self.initializing:
            if guild.id not in self.states:
                settings = await self.config.guild(guild).all()
                start, checkpoint = await self.database.info(guild.id)
                prefs = await self.database.preferences(guild.id)
                self.states[guild.id] = GuildState(settings, prefs, Tracker(start), checkpoint)
            return self.states[guild.id]

    async def activate(self, guild):
        if self.stopping.is_set() or guild.unavailable:
            return
        state = await self.state(guild)
        async with state.lock:
            if state.online or self.stopping.is_set():
                return
            state.online = True
            if state.settings["enabled"]:
                stamp = state.clock()
                if not state.tracker.started:
                    state.tracker.started = int(stamp)
                state.live = True
                self.reconcile(guild, state, stamp)

    async def suspend(self, guild_ids):
        for guild_id in guild_ids:
            state = self.states.get(guild_id)
            if state is None:
                continue
            async with state.lock:
                if not state.online:
                    continue
                state.generation += 1
                state.live = state.online = False
                # Last flushed observation is the conservative boundary for open runs.
                state.tracker.voices.clear()
                state.tracker.games.clear()
                state.tracker.presence_groups.clear()
                state.tracker.groups.clear()
                state.tracker.group_since.clear()
                state.tracker.game_group_since.clear()
                state.tracker.observed_categories = frozenset()
                try:
                    await self.flush(guild_id, state, state.clock(), allow_empty=False)
                except Exception as error:
                    self.error(state, "disconnect flush", error)

    def reconcile_member(self, state, member, stamp):
        allowed_now = state.live and state.allowed(member)
        categories = state.settings["categories"]
        voice = voice_snapshot(member, member.voice, state.settings) if allowed_now and categories["voice"] else None
        games = game_names(member, state.settings) if (
            allowed_now and categories["gaming"] and self.bot.intents.presences
        ) else frozenset()
        state.tracker.voice(member.id, voice, stamp)
        state.tracker.gaming(member.id, games, stamp)

    def reconcile(self, guild, state, stamp):
        state.tracker.set_solo_games(
            (key for key in state.settings["game_modes"] if game_mode(state.settings, key) == "sp"),
            stamp,
        )
        intents = self.bot.intents
        available = {"voice": intents.voice_states, "gaming": intents.presences,
                     "text": intents.guild_messages, "reactions": intents.guild_reactions}
        state.tracker.observe(
            (key for key, enabled in available.items() if
             state.live and enabled and state.settings["categories"][key]), stamp,
        )
        active = state.tracker.voices.keys() | state.tracker.games.keys()
        connected = {member.id for channel in (*guild.voice_channels, *guild.stage_channels)
                     for member in channel.members}
        ids = active | connected
        if state.live and state.settings["categories"]["gaming"] and self.bot.intents.presences:
            ids.update(member.id for member in guild.members if member.activities)
        for user in sorted(ids):
            member = guild.get_member(user)
            if member:
                self.reconcile_member(state, member, stamp)
            else:
                state.tracker.voice(user, None, stamp)
                state.tracker.gaming(user, frozenset(), stamp)

    async def refresh_members(self, guild):
        state = self.states.get(guild.id)
        if state:
            async with state.lock:
                state.generation += 1
                self.reconcile(guild, state, state.clock())

    async def update_settings(self, guild, change):
        state = await self.state(guild)
        async with state.lock:
            stamp = state.clock()
            if state.live:
                state.tracker.checkpoint(stamp)
                await self.flush(guild.id, state, stamp)
            settings = deepcopy(state.settings)
            change(settings)
            await self.config.guild(guild).set(settings)
            state.settings = settings
            state.live = state.online and settings["enabled"]
            if state.live and not state.tracker.started:
                state.tracker.started = int(stamp)
            state.generation += 1
            self.reconcile(guild, state, stamp)
            if state.live:
                await self.flush(guild.id, state, stamp)

    async def flush(self, guild, state, stamp, *, allow_empty=True):
        tracker = state.tracker
        if not tracker.started or (not allow_empty and not tracker.pending):
            return
        await self.database.save(guild, tracker.started, int(stamp), tracker.facts,
                                 tracker.cohorts, tracker.observation, tracker.game_cohorts)
        tracker.facts.clear()
        tracker.cohorts.clear()
        tracker.game_cohorts.clear()
        tracker.observation.clear()
        state.checkpoint = int(stamp)
        if tracker.dropped:
            log.error("DiscordWrapped discarded %s new buckets under write pressure in guild %s",
                      tracker.dropped, guild)
            state.last_error = "write buffer exhausted"
            tracker.dropped = 0

    async def pause(self, seconds):
        try:
            await asyncio.wait_for(self.stopping.wait(), timeout=seconds)
        except TimeoutError:
            pass

    def error(self, state, section, error):
        state.last_error = f"{section}: {type(error).__name__}"
        log.error("DiscordWrapped %s failed", section, exc_info=error)

    async def checkpoint_loop(self):
        while not self.stopping.is_set() and not self.bot.is_ready():
            await self.pause(1)
        if self.stopping.is_set():
            return
        for guild in self.bot.guilds:
            try:
                await self.activate(guild)
            except Exception:
                log.exception("DiscordWrapped could not initialize guild %s", guild.id)
        self.ready.set()
        while not self.stopping.is_set():
            for guild_id, state in tuple(self.states.items()):
                try:
                    stamp = state.clock()
                    interval = state.settings["checkpoint"]
                    if stamp - state.checkpoint >= interval or state.tracker.pending >= MAX_PENDING // 2:
                        async with state.lock:
                            stamp = state.clock()
                            if state.live:
                                state.tracker.checkpoint(stamp)
                            await self.flush(guild_id, state, stamp, allow_empty=state.live)
                    keep = state.settings["retention"]
                    if keep and stamp - state.last_retention >= 86400:
                        async with state.lock:
                            cutoff = bucket(stamp - keep * 86400)
                            await self.database.prune(guild_id, cutoff)
                            if state.tracker.started:
                                state.tracker.started = max(state.tracker.started, cutoff)
                            state.last_retention = int(stamp)
                except Exception as error:
                    self.error(state, "checkpoint or retention", error)
            await self.pause(2)

    @staticmethod
    def report_channels(guild, settings):
        for channel in (*guild.channels, *guild.threads):
            if not ignored(channel, settings) and not isinstance(channel, discord.CategoryChannel):
                yield channel

    @classmethod
    def channel_names(cls, guild, settings, viewer=None, public=False):
        result = {}
        for channel in cls.report_channels(guild, settings):
            if public:
                if isinstance(channel, discord.Thread):
                    continue
                if not channel.permissions_for(guild.default_role).view_channel:
                    continue
                if any(overwrite.view_channel is False for overwrite in channel.overwrites.values()):
                    continue
            if viewer and not channel.permissions_for(viewer).view_channel:
                continue
            if isinstance(channel, discord.Thread) and channel.is_private():
                if viewer is None or (
                    channel.get_member(viewer.id) is None
                    and not channel.permissions_for(viewer).manage_threads
                ):
                    continue
            result[channel.id] = channel.name
        return result

    @staticmethod
    def public_members(guild, state):
        return {member.id: member.display_name for member in guild.members
                if state.allowed(member) and can_rank(state.settings, state.preferences.get(member.id))}

    async def snapshot(self, guild, state, spec):
        async with state.lock:
            stamp = state.clock()
            period = report_period(spec, stamp, state.settings["timezone"], state.tracker.started)
            if state.live:
                state.tracker.checkpoint(stamp)
                await self.flush(guild.id, state, stamp)
            return period, dict(state.settings), state.tracker.started

    async def avatar(self, target):
        asset = getattr(target, "icon", None) if isinstance(target, discord.Guild) else target.display_avatar
        if asset:
            try:
                return await asyncio.wait_for(asset.replace(size=128, format="png").read(), 5)
            except (discord.HTTPException, TimeoutError, ValueError):
                return None

    async def make_report(self, guild, viewer, state, spec, theme=None, *, target=None, compare=None,
                          public=False, image=True, chat_only=False):
        async with self.report_limit:
            return await self.build_report(guild, viewer, state, spec, theme, target=target,
                                           compare=compare, public=public, image=image, chat_only=chat_only)

    async def build_report(self, guild, viewer, state, spec, theme, *, target, compare, public, image,
                           chat_only=False):
        period, settings, started = await self.snapshot(guild, state, spec)
        t = translator(settings["language"])
        theme = theme or settings["theme"]
        channel_names = self.channel_names(guild, settings, viewer, public=public)
        options = {"channels": channel_names, "night": settings["night"]}
        names = self.public_members(guild, state)
        if target is not None:
            item, _, _ = await self.statistics.report(guild.id, period, user=target.id,
                                                     insights=not chat_only, **options)
            if chat_only:
                page = reports.chat_page(item, period, started, settings)
                return reports.Report([page], theme, await self.avatar(target) if image else None)
            if not public and item.members:
                public_channels = self.channel_names(guild, settings, viewer, public=True)
                item.percentiles = await self.statistics.percentiles(
                    guild.id, period, target.id, names, public_channels
                )
                if spec.strip().lower() != "alltime":
                    item.previous_year = await self.statistics.year_comparison(
                        guild.id, period, target.id, channel_names
                    )
            pages = reports.personal(target.display_name, item, period, settings, started, names,
                                     channel_names, self.bot.intents.presences)
        elif compare is not None:
            left, _, _ = await self.statistics.report(guild.id, period, user=viewer.id, **options)
            right, _, _ = await self.statistics.report(guild.id, period, user=compare.id, **options)
            if not (left.members and right.members):
                from .renderer import Page
                pages = [Page(reports.coverage(period, started, t), t("Member comparison"),
                              subtitle=t("No eligible comparison data."))]
            else:
                pages = reports.comparison((viewer, compare), (left, right), period, settings, started)
        else:
            options["channels"] = {channel.id for channel in self.report_channels(guild, settings)}
            item, members, pairs = await self.statistics.report(
                guild.id, period, public_members=names, collect_members=True, insights=True,
                ranking_channels=channel_names, **options
            )
            previous = None
            comparable = spec.strip().lower().removeprefix("previous-")
            if comparable.isdecimal() and len(comparable) == 4:
                comparable = "year"
            elif len(comparable) == 7 and comparable[4] == "-" and comparable.replace("-", "").isdecimal():
                comparable = "month"
            if comparable in ("week", "month", "year"):
                kind = comparable
                anchor = period.start - 1
                candidate = report_period(kind, anchor, settings["timezone"], started)
                if started and candidate.end > started and period.start >= started and not period.incomplete:
                    previous, _, _ = await self.statistics.report(guild.id, candidate, **options)
            pages = reports.server(guild.name, item, members, pairs, names, channel_names,
                                   period, settings, started, previous)
        avatar = await self.avatar(target or guild) if image else None
        return reports.Report(pages, theme, avatar)

    async def send_private(self, ctx, text, **kwargs):
        try:
            message = await ctx.author.send(text, allowed_mentions=ALLOWED_MENTIONS, **kwargs)
        except discord.HTTPException:
            if kwargs.get("file"):
                raise
            state = await self.state(ctx.guild)
            await ctx.send(translator(state.settings["language"])(
                "I could not deliver your private report. Allow DMs from this server and try again."
            ))
            return None
        return message

    async def send_report(self, ctx, state, spec, factory, *, private, export=False):
        t = translator(state.settings["language"])
        generation = state.generation
        valid = lambda: not self.stopping.is_set() and state.generation == generation
        try:
            report = await factory(spec, None)
        except (ValueError, OverflowError):
            return await ctx.send(t("Invalid period. Try week, month, year, previous-week, "
                                    "previous-month, previous-year, alltime, YYYY, YYYY-MM or "
                                    "YYYY-MM-DD..YYYY-MM-DD."))
        if not valid():
            return await ctx.send(t("Please try again in a moment."))
        limit = (8 * 1024 * 1024) if private else ctx.guild.filesize_limit
        view = ReportView(ctx.author.id, ctx.guild.id, self.renderer, report, spec,
                          factory, valid, limit, t) if not export else None
        page = report.summary if export else report.pages[0]
        text, file = await presentation(self.renderer, page, report.theme, report.avatar, limit, t)
        if not valid():
            if view:
                view.stop()
            return await ctx.send(t("Please try again in a moment."))
        send = (lambda content, **kwargs: self.send_private(ctx, content, **kwargs)) if private else (
            lambda content, **kwargs: ctx.send(content, allowed_mentions=ALLOWED_MENTIONS, **kwargs)
        )
        kwargs = {"view": view} if view else {}
        try:
            message = await send(text, file=file, **kwargs) if file else await send(text, **kwargs)
        except discord.HTTPException:
            if file is None:
                raise
            message = await send(safe_text(page.text()), **kwargs)
        if message is None:
            if view:
                view.stop()
            return
        if view:
            view.message = message
            self.views[message.id] = view
            while len(self.views) > MAX_VIEWS:
                _, oldest = self.views.popitem(last=False)
                oldest.stop()
                await oldest.on_timeout()
        if private:
            await ctx.send(t("I sent you a private message."))

    async def schedule_loop(self):
        last_tick = None
        while not self.stopping.is_set():
            now = int(time.time())
            minute = now // 60
            if self.ready.is_set() and self.bot.is_ready() and minute != last_tick:
                last_tick = minute
                for guild in self.bot.guilds:
                    state = self.states.get(guild.id)
                    if state and state.live and state.settings["schedule"]["enabled"]:
                        try:
                            await self.run_schedule(guild, state, now)
                        except Exception as error:
                            self.error(state, "scheduled report", error)
            for key, view in tuple(self.views.items()):
                if view.is_finished():
                    self.views.pop(key, None)
                elif not view.valid():
                    self.views.pop(key, None)
                    view.stop()
                    await view.on_timeout()
            await self.pause(5)

    async def run_schedule(self, guild, state, now):
        for kind, period in due(now, state.settings):
            if period.end <= state.tracker.started:
                continue
            if await self.database.has_publication(guild.id, kind, period.start):
                continue
            generation = state.generation
            schedule = state.settings["schedule"]
            channel = guild.get_channel(schedule["channel"])
            if not self.can_publish(channel, guild):
                state.last_error = "scheduled announcement channel unavailable"
                continue
            report = await self.make_report(guild, guild.me, state, f"previous-{kind}", public=True)
            if state.generation != generation or self.stopping.is_set():
                return
            t = translator(state.settings["language"])
            payload = await presentation(self.renderer, report.pages[0], report.theme, report.avatar,
                                         guild.filesize_limit, t)
            if state.generation != generation or self.stopping.is_set():
                return
            await publish_once(self.database, guild.id, kind, period, lambda: asyncio.wait_for(
                self.post_schedule(channel, guild, report, state, payload=payload), timeout=30
            ))

    @staticmethod
    def can_publish(channel, guild):
        return bool(isinstance(channel, discord.TextChannel) and guild.me
                    and channel.permissions_for(guild.me).send_messages)

    async def post_schedule(self, channel, guild, report, state, *, preview=False, payload=None):
        t = translator(state.settings["language"])
        schedule = state.settings["schedule"]
        # The scheduled card carries the topline totals. More pages are available via the command.
        text, file = payload or await presentation(self.renderer, report.pages[0], report.theme,
                                                   report.avatar, guild.filesize_limit, t)
        notice = ("\n" + t("Use the bot prefix to open your personal Wrapped report.") + " `wrapped`"
                  if schedule["personal"] else "")
        role = guild.get_role(schedule["role"]) if schedule["role"] and not preview else None
        prefix = f"{role.mention} " if role and not role.is_default() else ""
        mentions = discord.AllowedMentions(everyone=False, users=False, roles=[role] if prefix else False,
                                           replied_user=False)
        try:
            if file:
                return await channel.send(prefix + text + notice, file=file, allowed_mentions=mentions)
            return await channel.send(prefix + text + notice, allowed_mentions=mentions)
        except discord.HTTPException as error:
            if file is None or error.status not in {400, 403, 413}:
                raise
            return await channel.send(prefix + safe_text(report.pages[0].text(), 1650) + notice,
                                      allowed_mentions=mentions)

    async def red_delete_data_for_user(self, *, requester, user_id):
        # Initialization and all live guild locks prevent any pending rows from being restored.
        async with self.initializing:
            states = sorted(self.states.items())
            from contextlib import AsyncExitStack
            async with AsyncExitStack() as stack:
                for _, state in states:
                    await stack.enter_async_context(state.lock)
                for guild_id, state in states:
                    stamp = state.clock()
                    state.tracker.voice(user_id, None, stamp)
                    state.tracker.gaming(user_id, frozenset(), stamp)
                    state.tracker.discard(user_id)
                    await self.flush(guild_id, state, stamp, allow_empty=False)
                await self.database.erase(user_id)
                for _, state in states:
                    state.preferences.pop(user_id, None)
                    state.generation += 1
