import json
from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

import discord
from redbot.core import commands

from . import reports
from .constants import THEMES
from .localization import translator
from .personalities import classify
from .privacy import can_rank, visibility
from .utils import bucket, hour_duration, report_period
from .views import ALLOWED_MENTIONS, safe_text


class UserCommands(commands.Cog):
    @commands.group(name="wrapped", invoke_without_command=True)
    @commands.guild_only()
    async def wrapped(self, ctx, *, period: str = "year"):
        """Open your personal Discord Wrapped in a DM."""
        await self.open_personal(ctx, period)

    async def get_context(self, ctx):
        state = await self.state(ctx.guild)
        return state, translator(state.settings["language"])

    async def open_personal(self, ctx, spec, *, target=None, theme=None, export=False):
        if not await self.command_slot(ctx):
            return
        state, t = await self.get_context(ctx)
        target = target or ctx.author
        own = target.id == ctx.author.id
        if not state.settings["enabled"]:
            return await ctx.send(t("Tracking is disabled in this server."))
        if not own and (not state.allowed(target) or visibility(
                state.settings, state.preferences.get(target.id)) != "public"):
            return await ctx.send(t("The member has not enabled public reports."))
        if theme and theme not in THEMES:
            return await ctx.send(t("No matching award, theme or setting."))
        guild, viewer = ctx.guild, ctx.author

        async def factory(period, selection):
            return await self.make_report(guild, viewer, state, period, selection or theme,
                                          target=target, public=not own)

        await self.send_report(ctx, state, spec, factory, private=True, export=export)

    async def command_slot(self, ctx):
        # Shared cooldown prevents cycling aliases or report types to bypass rate limits.
        rate = getattr(self, "_report_rate", None)
        if rate is None:
            rate = self._report_rate = commands.CooldownMapping.from_cooldown(
                3, 25, commands.BucketType.user
            )
        retry = rate.update_rate_limit(ctx.message)
        if retry:
            _, t = await self.get_context(ctx)
            await ctx.send(t("Please try again in a moment."))
        return not retry

    @wrapped.command(name="week")
    async def wrapped_week(self, ctx):
        """Open this week's personal report."""
        await self.open_personal(ctx, "week")

    @wrapped.command(name="month")
    async def wrapped_month(self, ctx, month: str = "month"):
        """Open this month or a specific month (YYYY-MM)."""
        await self.open_personal(ctx, month)

    @wrapped.command(name="year")
    async def wrapped_year(self, ctx, year: str = "year"):
        """Open this year or a specific year (YYYY)."""
        await self.open_personal(ctx, year)

    @wrapped.command(name="alltime")
    async def wrapped_alltime(self, ctx):
        """Open the report covering all retained activity."""
        await self.open_personal(ctx, "alltime")

    @wrapped.command(name="chat")
    async def wrapped_chat(self, ctx, *, period: str = "year"):
        """Get just your chat and reaction card in a DM, including when the count is zero."""
        if not await self.command_slot(ctx):
            return
        state, t = await self.get_context(ctx)
        if not state.settings["enabled"]:
            return await ctx.send(t("Tracking is disabled in this server."))
        guild, viewer = ctx.guild, ctx.author

        async def factory(spec, theme):
            return await self.make_report(guild, viewer, state, spec, theme, target=viewer, chat_only=True)

        await self.send_report(ctx, state, period, factory, private=True, export=True)

    @wrapped.command(name="previous")
    async def wrapped_previous(self, ctx, kind: str = "year"):
        """Open the previous week, month or year."""
        await self.open_personal(ctx, f"previous-{kind.lower()}")

    @wrapped.command(name="user")
    async def wrapped_user(self, ctx, member: discord.Member, *, period: str = "year"):
        """Request a member's public Wrapped in a DM."""
        await self.open_personal(ctx, period, target=member)

    @wrapped.command(name="server")
    async def wrapped_server(self, ctx, *, period: str = "year"):
        """Open the server's aggregate report in this channel."""
        if not await self.command_slot(ctx):
            return
        state, t = await self.get_context(ctx)
        if not state.settings["enabled"]:
            return await ctx.send(t("Tracking is disabled in this server."))
        guild, viewer = ctx.guild, ctx.author

        async def factory(spec, theme):
            return await self.make_report(guild, viewer, state, spec, theme, public=True)

        await self.send_report(ctx, state, period, factory, private=False)

    @wrapped.command(name="compare")
    async def wrapped_compare(self, ctx, member: discord.Member, *, period: str = "year"):
        """Privately compare your activity to a member who allows public profiles."""
        if not await self.command_slot(ctx):
            return
        state, t = await self.get_context(ctx)
        if not state.settings["enabled"]:
            return await ctx.send(t("Tracking is disabled in this server."))
        if member.id == ctx.author.id or not all(
            state.allowed(who) and visibility(state.settings, state.preferences.get(who.id)) == "public"
            for who in (ctx.author, member)
        ):
            return await ctx.send(t("Both members must allow public reports and participate in tracking to compare."))
        guild, viewer = ctx.guild, ctx.author

        async def factory(spec, theme):
            return await self.make_report(guild, viewer, state, spec, theme, compare=member,
                                          public=True)

        await self.send_report(ctx, state, period, factory, private=True)

    @wrapped.command(name="leaderboard", aliases=["top"])
    async def wrapped_leaderboard(self, ctx, category: str = "voice", *, period: str = "year"):
        """Rank participating public profiles by voice, gaming, messages, stream or duos."""
        if not await self.command_slot(ctx):
            return
        state, t = await self.get_context(ctx)
        if not state.settings["enabled"]:
            return await ctx.send(t("Tracking is disabled in this server."))
        if category not in {"voice", "gaming", "messages", "stream", "duos"}:
            return await ctx.send_help()
        try:
            window, settings, started = await self.snapshot(ctx.guild, state, period)
        except (ValueError, OverflowError):
            return await ctx.send_help()
        generation = state.generation
        names = self.public_members(ctx.guild, state)
        _, members, pairs = await self.statistics.report(
            ctx.guild.id, window, public_members=names, collect_members=True,
            channels=self.channel_names(ctx.guild, settings, ctx.author, public=True),
            night=settings["night"],
        )
        if generation != state.generation:
            return await ctx.send(t("Please try again in a moment."))
        if category == "duos":
            leaders = [(f"{names[a]} + {names[b]}", value) for (a, b), value in
                       sorted(pairs.items(), key=lambda item: (-item[1], item[0]))[:10]]
        else:
            leaders = [(names[user], value) for user, value in reports.rank(members, category)[:10]]
        if not leaders:
            return await ctx.send(t("No eligible participants for this ranking."))
        fmt = reports.number if category == "messages" else hour_duration
        text = "\n".join(f"{i}. {name} · {fmt(value)}"
                         for i, (name, value) in enumerate(leaders, start=1))
        await ctx.send(safe_text(f"{reports.coverage(window, started, t)}\n{text}"),
                       allowed_mentions=ALLOWED_MENTIONS)

    async def send_private_statistics(self, ctx, period, *, awards_only=False):
        if not await self.command_slot(ctx):
            return
        state, t = await self.get_context(ctx)
        if not state.settings["enabled"]:
            return await ctx.send(t("Tracking is disabled in this server."))
        try:
            window, settings, started = await self.snapshot(ctx.guild, state, period)
        except (ValueError, OverflowError):
            return await ctx.send_help()
        generation = state.generation
        channels = self.channel_names(ctx.guild, settings, ctx.author)
        data, _, _ = await self.statistics.report(ctx.guild.id, window, user=ctx.author.id,
                                                  channels=channels, night=settings["night"])
        if generation != state.generation:
            return await ctx.send(t("Please try again in a moment."))
        if not data.members:
            content = t("No activity was observed for this period.")
        elif awards_only:
            items = classify(data, settings["awards"], settings["language"],
                             text_available=settings["categories"]["text"])
            content = "\n".join(f"{title} · {reason}" for title, reason in items) or (
                t("More activity is needed for an award.")
            )
        else:
            pages = reports.personal(ctx.author.display_name, data, window, settings, started,
                                     self.public_members(ctx.guild, state), channels, self.bot.intents.presences)
            content = "\n".join(pages[-1].text().splitlines()[1:])
        if await self.send_private(ctx, safe_text(f"{reports.coverage(window, started, t)}\n{content}")):
            await ctx.send(t("I sent you a private message."))

    @wrapped.command(name="stats")
    async def wrapped_stats(self, ctx, *, period: str = "year"):
        """Receive a private text summary."""
        await self.send_private_statistics(ctx, period)

    @wrapped.command(name="awards")
    async def wrapped_awards(self, ctx, *, period: str = "year"):
        """Receive your personal awards and their criteria by DM."""
        await self.send_private_statistics(ctx, period, awards_only=True)

    @wrapped.command(name="theme")
    async def wrapped_theme(self, ctx, theme: str = "", *, period: str = "year"):
        """List themes or open your report in the chosen theme."""
        if not theme:
            return await ctx.send(", ".join(THEMES))
        await self.open_personal(ctx, period, theme=theme.lower())

    @wrapped.command(name="export")
    async def wrapped_export(self, ctx, *, period: str = "year"):
        """Export your shareable summary PNG to a DM."""
        await self.open_personal(ctx, period, export=True)

    @wrapped.group(name="privacy", invoke_without_command=True)
    async def wrapped_privacy(self, ctx):
        """Inspect or change how your activity is tracked and shared."""
        await self.show_privacy(ctx)

    async def show_privacy(self, ctx):
        state, t = await self.get_context(ctx)
        pref = state.preferences.get(ctx.author.id, (None, None, 0))
        consent = ("configured default" if pref[0] is None else "Allowed" if pref[0] else "Declined")
        text = "\n".join((t("Your Wrapped privacy settings"), f"{t('Consent')} · {t(consent)}",
                          f"{t('Visibility')} · {t(visibility(state.settings, pref))}",
                          f"{t('Public rankings')} · {t('on' if can_rank(state.settings, pref) else 'off')}"))
        await self.send_private(ctx, text)

    @wrapped_privacy.command(name="status")
    async def wrapped_privacy_status(self, ctx):
        """Show your privacy options by DM."""
        await self.show_privacy(ctx)

    async def set_preference(self, ctx, change):
        state, t = await self.get_context(ctx)
        async with state.lock:
            values = list(state.preferences.get(ctx.author.id, (None, None, 0)))
            change(values)
            await self.database.preference(ctx.guild.id, ctx.author.id, values)
            state.preferences[ctx.author.id] = tuple(values)
            state.generation += 1
            self.reconcile_member(state, ctx.author, state.clock())
        return state, t

    @wrapped_privacy.command(name="optout")
    async def wrapped_optout(self, ctx):
        """Stop tracking. Existing statistics are retained."""
        _, t = await self.set_preference(ctx, lambda values: values.__setitem__(0, 0))
        await ctx.send(t("Tracking stopped. Your historical statistics are still stored."))

    @wrapped_privacy.command(name="optin")
    async def wrapped_optin(self, ctx):
        """Allow tracking in this guild."""
        _, t = await self.set_preference(ctx, lambda values: values.__setitem__(0, 1))
        await ctx.send(t("Tracking consent saved."))

    @wrapped_privacy.command(name="visibility")
    async def wrapped_visibility(self, ctx, value: str):
        """Choose public or private for your personal report."""
        _, t = await self.get_context(ctx)
        value = value.lower()
        if value not in ("private", "public"):
            return await ctx.send(t("Use public or private."))
        await self.set_preference(ctx, lambda values: values.__setitem__(1, value))
        await ctx.send(t("Privacy changes saved."))

    @wrapped_privacy.command(name="rankings")
    async def wrapped_rankings(self, ctx, enabled: bool):
        """Choose whether your public profile can be ranked (true/false)."""
        _, t = await self.set_preference(ctx, lambda values: values.__setitem__(2, int(enabled)))
        await ctx.send(t("Privacy changes saved."))

    @wrapped_privacy.command(name="delete")
    async def wrapped_delete(self, ctx, confirmation: str = ""):
        """Delete your statistics in this guild and opt out. Confirm with DELETE."""
        state, t = await self.get_context(ctx)
        if confirmation != "DELETE":
            return await ctx.send(t("Repeat with the exact word DELETE to delete your statistics in this server and opt out."))
        async with state.lock:
            stamp = state.clock()
            state.tracker.voice(ctx.author.id, None, stamp)
            state.tracker.gaming(ctx.author.id, frozenset(), stamp)
            state.tracker.discard(ctx.author.id)
            await self.flush(ctx.guild.id, state, stamp, allow_empty=False)
            await self.database.erase(ctx.author.id, ctx.guild.id, preserve_optout=True)
            state.preferences[ctx.author.id] = (0, "private", 0)
            state.generation += 1
        await ctx.send(t("Your guild statistics and identifiable voice group records were deleted. Tracking is off for you."))

    @wrapped_privacy.command(name="export")
    @commands.cooldown(1, 60, commands.BucketType.user)
    async def wrapped_privacy_export(self, ctx, *, period: str = "alltime"):
        """Download retained guild activity and privacy settings as JSON, optionally by period."""
        state, t = await self.get_context(ctx)
        async with state.lock:
            stamp = state.clock()
            try:
                window = report_period(period, stamp, state.settings["timezone"], state.tracker.started)
            except (ValueError, OverflowError):
                return await ctx.send_help()
            if state.live:
                state.tracker.checkpoint(stamp)
                await self.flush(ctx.guild.id, state, stamp)
            preference = state.preferences.get(ctx.author.id, (None, None, 0))
            zone = ZoneInfo(state.settings["timezone"])
            generation = state.generation
        output = BytesIO()
        metadata = {"version": 1, "guild": ctx.guild.id, "user": ctx.author.id,
                    "timezone": zone.key, "consent": preference[0],
                    "period": period,
                    "visibility": preference[1], "rankings": bool(preference[2])}
        output.write(json.dumps(metadata, ensure_ascii=False).encode()[:-1] + b', "activity": [')
        first_row = True
        async with self.database.read() as db:
            queries = (
                ("SELECT slot, channel, kind, CASE WHEN kind='reply_to' THEN '' ELSE label END, "
                 "session, value, first, last "
                 "FROM facts WHERE guild=? AND slot>=? AND slot<? AND user=? ORDER BY slot", False),
                ("SELECT slot, channel, 'companionship', '', '', seconds, slot, slot "
                 "FROM cohorts WHERE guild=? AND slot>=? AND slot<? AND json_array_length(members)>1 AND EXISTS "
                 "(SELECT 1 FROM json_each(cohorts.members) WHERE value=?) ORDER BY slot", True),
                ("SELECT slot, channel, CASE WHEN channel=0 THEN 'same_game_presence' ELSE 'same_game_voice' END, "
                 "game, '', seconds, slot, slot "
                 "FROM game_cohorts WHERE guild=? AND slot>=? AND slot<? AND EXISTS "
                 "(SELECT 1 FROM json_each(game_cohorts.members) WHERE value=?) ORDER BY slot", True),
            )
            for query, group in queries:
                args = (ctx.guild.id, bucket(window.start), min(window.end, window.now + 1), ctx.author.id)
                async with db.execute(query, args) as cursor:
                    async for slot, channel, kind, label, session, value, start, end in cursor:
                        row = {"bucket": datetime.fromtimestamp(slot, zone).isoformat(),
                               "channel_id": channel or None, "metric": kind, "label": label or None,
                               "session": session or None, "value": value}
                        if not group:
                            row.update(first=datetime.fromtimestamp(start, zone).isoformat(),
                                       last=datetime.fromtimestamp(end, zone).isoformat())
                        if not first_row:
                            output.write(b",")
                        output.write(json.dumps(row, ensure_ascii=False).encode())
                        first_row = False
                        if output.tell() > 7_900_000:
                            return await ctx.send(t("Your export exceeds the Discord attachment limit."))
        if state.generation != generation:
            return await ctx.send(t("Please try again in a moment."))
        output.write(b"]}")
        output.seek(0)
        try:
            message = await self.send_private(ctx, t("See the attached member data export."),
                                              file=discord.File(output, filename="wrapped-data.json"))
        except discord.HTTPException:
            return await ctx.send(t("I could not deliver your private report. Allow DMs from this server and try again."))
        if message:
            await ctx.send(t("I sent you a private message."))
