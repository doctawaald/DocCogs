import math
from datetime import datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from redbot.core import commands

from . import reports
from .constants import CATEGORIES, THEMES
from .events import game_names
from .games import game_details, game_key, game_mode, game_title
from .personalities import AWARDS, SERVER_AWARDS
from .privacy import ignored
from .utils import hour_duration
from .views import ALLOWED_MENTIONS, safe_text

DISCLOSURE = {
    "en": "Wrapped collects message, reply and reaction counts, reaction emoji, channel IDs, voice states and shared voice "
          "time, as well as shared Discord gaming presence. Members can use {prefix}wrapped privacy "
          "to control tracking, visibility and rankings, export their data or erase it. Publish "
          "these controls in your server before enabling tracking. Repeat with CONFIRM to enable it.",
    "nl": "Wrapped verzamelt aantallen berichten, antwoorden en reacties, reactie-emoji’s, kanaal-ID’s, spraakstatussen, "
          "gedeelde spraaktijd en gedeelde Discord-gameactiviteit. Leden kunnen met "
          "{prefix}wrapped privacy tracking, zichtbaarheid en ranglijsten beheren, hun gegevens "
          "exporteren of wissen. Maak deze opties bekend op je server. Herhaal met CONFIRM om te starten.",
}


class AdminCommands(commands.Cog):
    @commands.group(name="wrappedset", invoke_without_command=True)
    @commands.guild_only()
    async def wrappedset(self, ctx):
        """Configure DiscordWrapped for this server."""
        await ctx.send_help()

    async def apply_setting(self, ctx, change):
        await self.update_settings(ctx.guild, change)
        _, t = await self.get_context(ctx)
        await ctx.send(t("Wrapped settings saved."))

    @wrappedset.command(name="enable")
    async def wrapped_enable(self, ctx, confirmation: str = ""):
        """Review the collection notice and enable tracking with CONFIRM."""
        state, t = await self.get_context(ctx)
        if confirmation != "CONFIRM":
            return await ctx.send(DISCLOSURE[state.settings["language"]].format(prefix=ctx.clean_prefix),
                                  allowed_mentions=ALLOWED_MENTIONS)
        await self.update_settings(ctx.guild, lambda settings: settings.__setitem__("enabled", True))
        await ctx.send(t("🎉 Wrapped is rolling! I’ll start keeping score from here."))

    @wrappedset.command(name="disable")
    async def wrapped_disable(self, ctx):
        """Disable tracking and scheduled reports, retaining recorded statistics."""
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("enabled", False))

    @wrappedset.command(name="status", aliases=["diagnostics"])
    async def wrapped_status(self, ctx):
        """Show guild tracking, gateway intents, database and scheduler diagnostics."""
        state, t = await self.get_context(ctx)
        s, tracker = state.settings, state.tracker
        zone = ZoneInfo(s["timezone"])

        def date(stamp):
            return datetime.fromtimestamp(stamp, zone).isoformat(timespec="seconds") if stamp else "—"

        def switch(value):
            return t("on" if value else "off")

        version, size = await self.database.metadata()
        database_status = f"SQLite · v{version}"
        if await self.bot.is_owner(ctx.author):
            database_status += f" · {size:,} bytes"
        intents = ", ".join(f"{key}={switch(getattr(self.bot.intents, key))}" for key in
                            ("guilds", "members", "voice_states", "presences", "guild_messages",
                             "guild_reactions", "message_content"))
        categories = ", ".join(f"{key}={switch(s['categories'][key])}" for key in CATEGORIES)
        text = "\n".join((
            f"{t('Tracking')} · {switch(state.live)} · {zone.key} · {s['language']}",
            f"{t('Categories')} · {categories}",
            f"{t('Tracking started')} · {date(tracker.started)}",
            f"{t('Last checkpoint')} · {date(state.checkpoint)} ({s['checkpoint']} s)",
            f"{t('Live sessions')} · {t('Voice')} {len(tracker.voices)} / "
            f"{t('Gaming time')} {len(tracker.games)}",
            f"{t('Pending writes')} · {tracker.pending}",
            database_status,
            f"{t('Scheduler')} · {switch(s['schedule']['enabled'])} · {s['schedule']['times']}",
            f"Discord intents · {intents}",
            f"{t('Last operational error')} · {state.last_error or '—'}",
        ))
        await ctx.send(safe_text(text), allowed_mentions=ALLOWED_MENTIONS)

    @wrappedset.command(name="textcheck")
    async def wrapped_text_check(self, ctx):
        """Check message collection in this server, with no message content or member data."""
        state, t = await self.get_context(ctx)
        async with state.lock:
            events = state.chat_events.copy()
            ready = state.live and state.settings["categories"]["text"]
            excluded = ignored(ctx.channel, state.settings)
            eligible = state.allowed(ctx.author)
        lines = [t("💬 Chat check"),
                 t("New messages can count in this channel.") if ready and not excluded and eligible
                 and self.bot.intents.guild_messages else t("Something is keeping your messages out of Wrapped.")]
        if not ready:
            lines.append(t("⏸️ Message collection is paused."))
        if excluded:
            lines.append(t("🚪 This channel or its category is on the Wrapped ignore list."))
        if not eligible:
            lines.append(t("🔒 Your consent settings or roles exclude you from tracking."))
        if not self.bot.intents.guild_messages:
            lines.append(t("🔌 BoozyBoi isn’t receiving guild message events. Check the Guild Messages intent."))
        lines.append(t("Since I loaded: {seen} seen · {recorded} counted · {ignored} from ignored channels · "
                       "{paused} while paused · {ineligible} ineligible · {queue_full} dropped.").format_map(events))
        await ctx.send("\n".join(lines), allowed_mentions=ALLOWED_MENTIONS)

    @wrappedset.command(name="gamecheck")
    async def wrapped_game_check(self, ctx):
        """Check which game BoozyBoi can currently see for your own Discord account."""
        state, t = await self.get_context(ctx)
        async with state.lock:
            active = state.live and state.settings["categories"]["gaming"]
            eligible = state.allowed(ctx.author)
            member = ctx.guild.get_member(ctx.author.id) or ctx.author
            visible = game_names(member, state.settings) if eligible else frozenset()
            tracked = state.tracker.games.get(ctx.author.id)
            counting = tracked[0] if tracked else frozenset()
        if not active:
            hint = t("⏸️ Game tracking is paused.")
        elif not eligible:
            hint = t("🔒 Your consent settings or roles exclude you from tracking.")
        elif not self.bot.intents.presences:
            hint = t("🔌 The Presence intent is off.")
        elif not visible:
            hint = t("👀 I can’t see a game right now. Check whether Discord shows it on your profile.")
        else:
            hint = f"👀 {t('Visible now')} · {', '.join(sorted(visible))}"
        lines = [t("🎮 Game check"), hint, f"🎯 {t('Now counting')} · {', '.join(sorted(counting)) or '—'}"]
        await ctx.send(safe_text("\n".join(lines)), allowed_mentions=ALLOWED_MENTIONS)

    @wrappedset.command(name="coverage")
    async def wrapped_coverage(self, ctx, *, period: str = "year"):
        """Show technical measurement availability for a selected period, in server time."""
        state, t = await self.get_context(ctx)
        try:
            window, _, started = await self.snapshot(ctx.guild, state, period)
        except (ValueError, OverflowError):
            return await ctx.send_help()
        observed = await self.statistics.measurement_coverage(ctx.guild.id, window)
        lines = [t("🛠️ Measurement coverage"), reports.coverage(window, started, t)]
        for key, label in (("gaming", "Gaming time"), ("voice", "Voice"),
                           ("text", "Messages"), ("reactions", "Reactions")):
            lines.append(f"{t(label)} · {hour_duration(observed[key]) if key in observed else '—'}")
        await ctx.send(safe_text("\n".join(lines)), allowed_mentions=ALLOWED_MENTIONS)

    @wrappedset.command(name="timezone")
    async def wrapped_timezone(self, ctx, name: str = ""):
        """Show or set an IANA timezone, e.g. Europe/Brussels."""
        if not name:
            state, _ = await self.get_context(ctx)
            return await ctx.send(state.settings["timezone"])
        try:
            requested = ZoneInfo(name)
        except (ValueError, ZoneInfoNotFoundError):
            return await ctx.send_help()
        # This schema uses quarter-hour UTC slots. Modern zones are aligned to those slots.
        year = datetime.now(requested).year
        if any(int(datetime(year, month, 1, tzinfo=requested).utcoffset().total_seconds()) % 900
               for month in range(1, 13)):
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("timezone", name))

    @wrappedset.command(name="tracking")
    async def wrapped_tracking(self, ctx, category: str, enabled: bool):
        """Toggle voice, gaming, text or reactions independently."""
        if category not in CATEGORIES:
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings["categories"].__setitem__(category, enabled))

    @wrappedset.command(name="consent")
    async def wrapped_consent(self, ctx, mode: str):
        """Choose optin (explicit consent) or optout (members can decline)."""
        if mode not in ("optin", "optout"):
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("consent", mode))

    @wrappedset.command(name="visibility")
    async def wrapped_default_visibility(self, ctx, value: str):
        """Set the default personal profile visibility to public or private."""
        if value not in ("public", "private"):
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("visibility", value))

    @wrappedset.command(name="night")
    async def wrapped_night(self, ctx, start_hour: int, end_hour: int):
        """Set the local nighttime window using two different hours (0 to 23)."""
        if not (0 <= start_hour < 24 and 0 <= end_hour < 24 and start_hour != end_hour):
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("night", [start_hour, end_hour]))

    @wrappedset.command(name="humor")
    async def wrapped_humor(self, ctx, enabled: bool):
        """Toggle playful commentary in report cards."""
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("humor", enabled))

    async def change_ignore(self, ctx, key, value, add):
        def change(settings):
            current = set(settings[key])
            if add:
                current.add(value)
            else:
                current.discard(value)
            settings[key] = sorted(current)

        await self.apply_setting(ctx, change)

    @wrappedset.command(name="ignorechannel")
    async def wrapped_ignore_channel(self, ctx, channel: discord.abc.GuildChannel | discord.Thread):
        """Ignore this channel or category and its descendants."""
        await self.change_ignore(ctx, "ignored_channels", channel.id, True)

    @wrappedset.command(name="unignorechannel")
    async def wrapped_unignore_channel(self, ctx, channel_id: str):
        """Remove a channel, thread or category from the ignore list by ID or mention."""
        value = channel_id.removeprefix("<#").removesuffix(">")
        if not value.isascii() or not value.isdecimal() or len(value) > 20:
            return await ctx.send_help()
        await self.change_ignore(ctx, "ignored_channels", int(value), False)

    @wrappedset.command(name="ignoredchannels")
    async def wrapped_ignored_channels(self, ctx):
        """List the channel/category IDs ignored for Wrapped."""
        state, _ = await self.get_context(ctx)
        await ctx.send(safe_text(", ".join(map(str, state.settings["ignored_channels"])) or "—"))

    @wrappedset.command(name="ignorerole")
    async def wrapped_ignore_role(self, ctx, role: discord.Role):
        """Stop collection for members with this role."""
        await self.change_ignore(ctx, "ignored_roles", role.id, True)

    @wrappedset.command(name="unignorerole")
    async def wrapped_unignore_role(self, ctx, role_id: str):
        """Remove an ignored role by ID or mention."""
        value = role_id.removeprefix("<@&").removesuffix(">")
        if not value.isascii() or not value.isdecimal() or len(value) > 20:
            return await ctx.send_help()
        await self.change_ignore(ctx, "ignored_roles", int(value), False)

    @wrappedset.command(name="ignoredroles")
    async def wrapped_ignored_roles(self, ctx):
        """List the role IDs ignored for Wrapped."""
        state, _ = await self.get_context(ctx)
        await ctx.send(safe_text(", ".join(map(str, state.settings["ignored_roles"])) or "—"))

    @wrappedset.command(name="ignoregame")
    async def wrapped_ignore_game(self, ctx, *, game: str):
        """Ignore a Playing activity by name or application ID."""
        await self.change_ignore(ctx, "ignored_games", " ".join(game.split()).casefold()[:160], True)

    @wrappedset.command(name="unignoregame")
    async def wrapped_unignore_game(self, ctx, *, game: str):
        """Stop ignoring a game name or application ID."""
        await self.change_ignore(ctx, "ignored_games", " ".join(game.split()).casefold()[:160], False)

    @wrappedset.command(name="gamealias")
    async def wrapped_game_alias(self, ctx, game: str, *, alias: str):
        """Set a game alias. Quote multiword game names, and use - to remove."""
        key = " ".join(game.split()).casefold()[:160]
        name = " ".join(alias.split())[:160]
        if not key or not name:
            return await ctx.send_help()

        def change(settings):
            if name == "-":
                settings["aliases"].pop(key, None)
            else:
                settings["aliases"][key] = name

        await self.apply_setting(ctx, change)

    @wrappedset.command(name="gamemode")
    async def wrapped_game_mode(self, ctx, mode: str = "", *, game: str = ""):
        """Set a registered game's mode to mp or sp. Use wrappedset games to view the catalog."""
        if not mode:
            return await self.show_game_catalog(ctx, 1, "")
        await self.change_game_mode(ctx, mode, game)

    async def change_game_mode(self, ctx, mode, game):
        key = game_key(game)
        mapped = {"mp": "mp", "multi": "mp", "auto": "mp", "sp": "sp", "solo": "sp"}
        new_mode = mapped.get(mode.lower())
        if not new_mode or not key:
            return await ctx.send_help()

        def change(settings):
            if new_mode == "mp":
                settings["game_modes"].pop(key, None)
            else:
                settings["game_modes"][key] = new_mode

        await self.apply_setting(ctx, change)

    @wrappedset.group(name="games", invoke_without_command=True)
    async def wrapped_games(self, ctx):
        """List registered games or manage game information displayed in Wrapped."""
        await self.show_game_catalog(ctx, 1, "")

    @wrapped_games.command(name="list")
    async def wrapped_games_list(self, ctx, page: int = 1, *, query: str = ""):
        """Show tracked games. Optionally add a page number and a name filter."""
        await self.show_game_catalog(ctx, page, query)

    async def show_game_catalog(self, ctx, page, query):
        state, t = await self.get_context(ctx)
        records = await self.database.game_catalog(ctx.guild.id)
        names = {game_key(name): name for name, *_ in reversed(records)}
        for key in state.settings["game_modes"].keys() | state.settings["game_details"].keys():
            names.setdefault(key, key)
        query = game_key(query)
        items = [name for key, name in sorted(names.items())
                 if query in key or query in game_title(state.settings, name).casefold()]
        if not items:
            return await ctx.send(t("No registered games found."))
        count = (len(items) + 7) // 8
        if not 1 <= page <= count:
            return await ctx.send_help()
        lines = [f"{t('Registered games')} · {page}/{count}"]
        for name in items[(page - 1) * 8:page * 8]:
            title = game_title(state.settings, name)
            display = f"{title[:75]} ({name[:85]})" if title != name else name[:140]
            lines.append(f"{game_mode(state.settings, name).upper()} · {display}")
        await ctx.send(safe_text("\n".join(lines)), allowed_mentions=ALLOWED_MENTIONS)

    @wrapped_games.command(name="info")
    async def wrapped_games_info(self, ctx, *, game: str):
        """Show a game's mode, name, description and tracked history."""
        state, t = await self.get_context(ctx)
        settings = state.settings
        key = game_key(game)
        records = [row for row in await self.database.game_catalog(ctx.guild.id)
                   if game_key(row[0]) == key]
        if not records and key not in (settings["game_modes"].keys() | settings["game_details"].keys()):
            return await ctx.send(t("No registered games found."))
        name = records[0][0] if records else game
        lines = [f"{game_title(settings, name)} · {game_mode(settings, name).upper()}",
                 f"{t('Registered name')} · {name}"]
        description = game_details(settings, name).get("description")
        if description:
            lines.append(description)
        if records:
            zone = ZoneInfo(settings["timezone"])
            first = datetime.fromtimestamp(min(row[2] for row in records), zone)
            last = datetime.fromtimestamp(max(row[3] for row in records), zone)
            lines.extend((f"{t('Gaming time (member-hours)')} · {hour_duration(sum(row[1] for row in records))}",
                          f"{t('First / last observed')} · {first:%Y-%m-%d} / {last:%Y-%m-%d}"))
        await ctx.send(safe_text("\n".join(lines)), allowed_mentions=ALLOWED_MENTIONS)

    @wrapped_games.command(name="mode")
    async def wrapped_games_mode(self, ctx, mode: str, *, game: str):
        """Set a title to mp (multiplayer, the default) or sp (solo)."""
        await self.change_game_mode(ctx, mode, game)

    @wrapped_games.command(name="name")
    async def wrapped_games_name(self, ctx, game: str, *, title: str):
        """Change the display name for existing and future reports. Use - to reset it."""
        await self.edit_game_info(ctx, game, "name", title)

    @wrapped_games.command(name="description")
    async def wrapped_games_description(self, ctx, game: str, *, description: str):
        """Set playful text for a game's highlight cards. Use - to clear it."""
        await self.edit_game_info(ctx, game, "description", description)

    async def edit_game_info(self, ctx, game, field, value):
        key, value = game_key(game), " ".join(value.split())
        if not key or not 1 <= len(value) <= 140:
            return await ctx.send_help()

        def change(settings):
            entries = settings["game_details"]
            if value != "-":
                entries.setdefault(key, {})[field] = value
            elif key in entries:
                entries[key].pop(field, None)
                if not entries[key]:
                    del entries[key]

        await self.apply_setting(ctx, change)

    @wrappedset.command(name="theme")
    async def wrapped_admin_theme(self, ctx, theme: str = ""):
        """Show the available themes or set the guild default."""
        if not theme:
            return await ctx.send(", ".join(THEMES))
        if theme not in THEMES:
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("theme", theme))

    @wrappedset.command(name="language")
    async def wrapped_language(self, ctx, language: str):
        """Set report and bot feedback language to en or nl."""
        if language not in {"en", "nl"}:
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("language", language))

    @wrappedset.command(name="awards")
    async def wrapped_admin_awards(self, ctx, award: str = "", action: str = "", *, value: str = ""):
        """List award IDs or set an award's on/off, name or description."""
        identifiers = {a.key for a in AWARDS} | {f"server-{key}" for key in (*SERVER_AWARDS, "duo")}
        if not award:
            return await ctx.send(", ".join(sorted(identifiers)))
        if award not in identifiers:
            return await ctx.send_help()
        if action in ("on", "off"):
            def change(settings):
                settings["awards"].setdefault(award, {})["disabled"] = action == "off"
        elif not award.startswith("server-") and action in ("name", "description") and value:
            def change(settings):
                options = settings["awards"].setdefault(award, {})
                if value == "-":
                    options.pop(action, None)
                else:
                    options[action] = value[:140]
        else:
            return await ctx.send_help()
        await self.apply_setting(ctx, change)

    @wrappedset.command(name="thresholds")
    async def wrapped_thresholds(self, ctx, award: str = "", threshold: float = 0, minimum: float | None = None):
        """List personal award thresholds or change a threshold and optional sample floor."""
        state, _ = await self.get_context(ctx)
        if not award:
            return await ctx.send(safe_text("\n".join(
                f"{item.key} · {state.settings['awards'].get(item.key, {}).get('threshold', item.threshold)} "
                f"{item.unit} · {item.requirement} ≥ "
                f"{state.settings['awards'].get(item.key, {}).get('minimum', item.minimum)}"
                for item in AWARDS
            )))
        if (award not in {item.key for item in AWARDS} or not math.isfinite(threshold)
                or threshold <= 0 or (minimum is not None and (not math.isfinite(minimum) or minimum < 0))):
            return await ctx.send_help()

        def change(settings):
            options = settings["awards"].setdefault(award, {})
            options["threshold"] = threshold
            if minimum is not None:
                options["minimum"] = minimum

        await self.apply_setting(ctx, change)

    @wrappedset.command(name="retention")
    async def wrapped_retention(self, ctx, days: int, confirmation: str = ""):
        """Set retention (0 keeps everything). Positive values require PRUNE."""
        if not 0 <= days <= 36500 or (days and confirmation != "PRUNE"):
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("retention", days))
        state, _ = await self.get_context(ctx)
        state.last_retention = 0

    @wrappedset.command(name="checkpoint")
    async def wrapped_checkpoint(self, ctx, seconds: int):
        """Change the guild checkpoint interval, from 10 to 600 seconds."""
        if not 10 <= seconds <= 600:
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings.__setitem__("checkpoint", seconds))

    @wrappedset.group(name="schedule", invoke_without_command=True)
    async def wrapped_schedule(self, ctx):
        """Configure weekly, monthly and annual reports."""
        await ctx.send_help()

    @wrapped_schedule.command(name="enable")
    async def wrapped_schedule_enable(self, ctx):
        """Enable scheduled reports after setting an announcement channel."""
        state, t = await self.get_context(ctx)
        channel = ctx.guild.get_channel(state.settings["schedule"]["channel"])
        if not self.can_publish(channel, ctx.guild):
            return await ctx.send(t("The selected channel does not allow me to send messages."))
        await self.apply_setting(ctx, lambda settings: settings["schedule"].__setitem__("enabled", True))

    @wrapped_schedule.command(name="disable")
    async def wrapped_schedule_disable(self, ctx):
        """Disable scheduled reports."""
        await self.apply_setting(ctx, lambda settings: settings["schedule"].__setitem__("enabled", False))

    @wrapped_schedule.command(name="channel")
    async def wrapped_schedule_channel(self, ctx, channel: discord.TextChannel):
        """Set the text channel for scheduled reports."""
        _, t = await self.get_context(ctx)
        if not self.can_publish(channel, ctx.guild):
            return await ctx.send(t("The selected channel does not allow me to send messages."))
        await self.apply_setting(ctx, lambda settings: settings["schedule"].__setitem__("channel", channel.id))

    @wrapped_schedule.command(name="time")
    async def wrapped_schedule_time(self, ctx, kind: str, clock: str):
        """Set a local HH:MM for week, month or year. Use off to disable one cadence."""
        if kind not in {"week", "month", "year"}:
            return await ctx.send_help()
        if clock != "off":
            try:
                if len(clock) != 5 or clock[2] != ":":
                    raise ValueError(clock)
                time.fromisoformat(clock)
            except ValueError:
                return await ctx.send_help()

        def change(settings):
            settings["schedule"]["times"][kind] = None if clock == "off" else clock

        await self.apply_setting(ctx, change)

    @wrapped_schedule.command(name="role")
    async def wrapped_schedule_role(self, ctx, role: discord.Role | None = None):
        """Set an optional ordinary role mention. Omit the role to clear it."""
        if role and role.is_default():
            return await ctx.send_help()
        await self.apply_setting(ctx, lambda settings: settings["schedule"].__setitem__(
            "role", role.id if role else 0
        ))

    @wrapped_schedule.command(name="personal")
    async def wrapped_schedule_personal(self, ctx, enabled: bool):
        """Include a reminder about the personal Wrapped command."""
        await self.apply_setting(ctx, lambda settings: settings["schedule"].__setitem__("personal", enabled))

    @wrapped_schedule.command(name="status")
    async def wrapped_schedule_status(self, ctx):
        """Show configured publication times and the last guild delivery records."""
        state, t = await self.get_context(ctx)
        s = state.settings["schedule"]
        zone = ZoneInfo(state.settings["timezone"])
        logs = await self.database.publication_status(ctx.guild.id)
        text = "\n".join([f"{t('Scheduler')} · {t('on' if s['enabled'] else 'off')} · {zone.key}",
                           f"{t('Channel')} · {s['channel'] or '—'}",
                           *(f"{kind} · {clock or t('off')}" for kind, clock in s["times"].items()),
                           *(f"{kind} · {datetime.fromtimestamp(stamp, zone):%Y-%m-%d} · {t(status)}"
                             for kind, stamp, status in logs)])
        await ctx.send(safe_text(text))

    @wrapped_schedule.command(name="test")
    async def wrapped_schedule_test(self, ctx, kind: str = "month"):
        """Preview a scheduled report here without a mention or publication claim."""
        if kind not in {"week", "month", "year"}:
            return await ctx.send_help()
        state, t = await self.get_context(ctx)
        generation = state.generation
        report = await self.make_report(ctx.guild, ctx.author, state, f"previous-{kind}", public=True)
        if generation != state.generation:
            return await ctx.send(t("Please try again in a moment."))
        await self.post_schedule(ctx.channel, ctx.guild, report, state, preview=True)

    @wrappedset.command(name="database")
    @commands.is_owner()
    async def wrapped_database(self, ctx):
        """Run the global SQLite integrity check (bot owner only)."""
        result = await self.database.integrity()
        await ctx.send(safe_text(f"SQLite quick_check · {result}"))

    @wrappedset.command(name="backup")
    @commands.is_owner()
    async def wrapped_backup(self, ctx):
        """Create a local database snapshot in the cog data directory (bot owner only)."""
        state, t = await self.get_context(ctx)
        now = datetime.now(ZoneInfo(state.settings["timezone"]))
        filename = f"wrapped-backup-{now:%Y%m%d-%H%M%S-%f}.sqlite3"
        await self.database.backup(self.path / filename)
        await ctx.send(safe_text(f"{t('Local backup created')} · {filename}"),
                       allowed_mentions=ALLOWED_MENTIONS)

    @wrappedset.command(name="reset")
    async def wrapped_reset(self, ctx, confirmation: str = ""):
        """Delete this guild's activity history while preserving consent and publication IDs."""
        state, t = await self.get_context(ctx)
        if confirmation != "RESET":
            return await ctx.send(t("Repeat with RESET to delete all activity history for this server."))
        from .tracker import Tracker
        async with state.lock:
            await self.database.reset(ctx.guild.id)
            stamp = state.clock()
            state.tracker = Tracker(int(stamp) if state.live else 0)
            state.checkpoint = 0
            state.generation += 1
            self.reconcile(ctx.guild, state, stamp)
            if state.live:
                await self.flush(ctx.guild.id, state, stamp)
        await ctx.send(t("Activity history for this server was reset."))
