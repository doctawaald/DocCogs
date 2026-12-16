import time
from collections import OrderedDict

import discord
from redbot.core import commands

from .models import Voice
from .privacy import ignored


def game_names(member, settings):
    games = set()
    for activity in member.activities:
        # Discord identifies Playing explicitly; Spotify, custom, watching and streaming
        # are different activity types. Discord provides no verified game taxonomy.
        if not isinstance(activity, (discord.Game, discord.Activity)):
            continue
        if activity.type != discord.ActivityType.playing:
            continue
        name = " ".join((activity.name or "").split())[:160]
        key = name.casefold()
        application = str(getattr(activity, "application_id", None) or "")
        if not name or key in settings["ignored_games"] or application in settings["ignored_games"]:
            continue
        name = settings["aliases"].get(application, settings["aliases"].get(key, name))
        if name.casefold() not in settings["ignored_games"]:
            games.add(name)
    return frozenset(games)


def voice_snapshot(member, state, settings):
    if state is None or ignored(state.channel, settings):
        return None
    me = member.guild.me
    if me is None or not state.channel.permissions_for(me).view_channel:
        return None
    return Voice(state.channel.id, bool(getattr(state, "afk", False) or
                                       state.channel == member.guild.afk_channel),
                 state.self_mute, state.mute, state.self_deaf, state.deaf,
                 bool(state.self_stream), state.self_video)


def reply_recipient(message):
    if message.type != discord.MessageType.reply or message.reference is None:
        return None
    referenced = message.reference.resolved
    if not isinstance(referenced, discord.Message):
        referenced = message.reference.cached_message
    if (referenced is not None and referenced.channel.id == message.channel.id
            and referenced.webhook_id is None and isinstance(referenced.author, discord.Member)
            and referenced.author.id != message.author.id):
        return referenced.author
    return None


class EventListeners(commands.Cog):
    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot:
            return
        state = self.states.get(member.guild.id)
        if state is None:
            return
        async with state.lock:
            stamp = state.clock()
            if state.live and state.settings["categories"]["voice"] and state.allowed(member):
                state.tracker.voice(member.id, voice_snapshot(member, after, state.settings), stamp,
                                    observed=True)

    @commands.Cog.listener()
    async def on_presence_update(self, before, after):
        if after.bot or before.activities == after.activities:
            return
        state = self.states.get(after.guild.id)
        if state is None:
            return
        async with state.lock:
            if state.live and state.settings["categories"]["gaming"] and state.allowed(after):
                state.tracker.gaming(after.id, game_names(after, state.settings), state.clock())

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild is None or message.webhook_id or message.author.bot:
            return
        state = self.states.get(message.guild.id)
        if state is None:
            return
        async with state.lock:
            state.chat_events["seen"] += 1
            if not state.live or not state.settings["categories"]["text"]:
                state.chat_events["paused"] += 1
                return
            if ignored(message.channel, state.settings):
                state.chat_events["ignored"] += 1
                return
            author = message.author
            if not isinstance(author, discord.Member):
                author = message.guild.get_member(author.id) or author
            if not state.allowed(author):
                state.chat_events["ineligible"] += 1
                return
            if not self.accept_message(state, message.id):
                return
            stamp = state.clock()
            if not state.tracker.fact(author.id, message.channel.id, "messages", stamp):
                state.chat_events["queue_full"] += 1
                return
            state.chat_events["recorded"] += 1
            recipient = reply_recipient(message)
            if recipient and state.allowed(recipient):
                state.tracker.fact(author.id, message.channel.id, "reply_to", stamp,
                                   label=str(recipient.id))

    @staticmethod
    def accept_message(state, message_id):
        """Suppress duplicate dispatches without retaining messages or author information."""
        seen: OrderedDict = state.message_ids
        if message_id in seen:
            return False
        seen[message_id] = None
        if len(seen) > 4096:
            seen.popitem(last=False)
        return True

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        if payload.guild_id is None or payload.member is None:
            return
        state = self.states.get(payload.guild_id)
        if state is None:
            return
        guild = payload.member.guild
        channel = guild.get_channel_or_thread(payload.channel_id)
        async with state.lock:
            if (not state.live or not state.settings["categories"]["reactions"]
                    or not state.allowed(payload.member) or ignored(channel, state.settings)):
                return
            stamp = state.clock()
            state.tracker.fact(payload.user_id, payload.channel_id, "reaction_add", stamp)
            emoji = payload.emoji
            if emoji.name:
                label = f"{emoji.id}:{emoji.name}" if emoji.id else emoji.name
                state.tracker.fact(payload.user_id, payload.channel_id, "reaction_emoji", stamp,
                                   label=label)
            author_id = getattr(payload, "message_author_id", None)
            author = guild.get_member(author_id) if author_id and author_id != payload.user_id else None
            if author and state.allowed(author):
                state.tracker.fact(author.id, payload.channel_id, "reaction_receive", stamp)

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.roles == after.roles:
            return
        state = self.states.get(after.guild.id)
        if state:
            async with state.lock:
                self.reconcile_member(state, after, state.clock())
                state.generation += 1

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        state = self.states.get(member.guild.id)
        if state:
            async with state.lock:
                stamp = state.clock()
                state.tracker.voice(member.id, None, stamp, observed=True)
                state.tracker.gaming(member.id, frozenset(), stamp)
                state.generation += 1

    @commands.Cog.listener()
    async def on_guild_update(self, before, after):
        if before.afk_channel == after.afk_channel:
            return
        await self.refresh_members(after)

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        if (before.overwrites != after.overwrites or
                getattr(before, "category_id", None) != getattr(after, "category_id", None)):
            await self.refresh_members(after.guild)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.refresh_members(channel.guild)

    @commands.Cog.listener()
    async def on_thread_update(self, before, after):
        if before.archived != after.archived or before.locked != after.locked:
            await self.refresh_members(after.guild)

    @commands.Cog.listener()
    async def on_guild_role_update(self, before, after):
        if before.permissions != after.permissions:
            await self.refresh_members(after.guild)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self.refresh_members(role.guild)

    @commands.Cog.listener()
    async def on_guild_unavailable(self, guild):
        await self.suspend((guild.id,))

    @commands.Cog.listener()
    async def on_guild_available(self, guild):
        await self.activate(guild)

    @commands.Cog.listener()
    async def on_guild_join(self, guild):
        await self.activate(guild)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        state = self.states.get(guild.id)
        if state:
            async with state.lock:
                state.live = False
                state.generation += 1
                state.tracker.voices.clear()
                state.tracker.games.clear()
                state.tracker.presence_groups.clear()
                state.tracker.groups.clear()
                state.tracker.group_since.clear()
                state.tracker.game_group_since.clear()
                state.tracker.observed_categories = frozenset()
                await self.flush(guild.id, state, time.time())
                self.states.pop(guild.id, None)

    @commands.Cog.listener()
    async def on_disconnect(self):
        if not isinstance(self.bot, discord.AutoShardedClient):
            await self.suspend(tuple(self.states))

    @commands.Cog.listener()
    async def on_shard_disconnect(self, shard_id):
        await self.suspend(tuple(g.id for g in self.bot.guilds if g.shard_id == shard_id))

    @commands.Cog.listener()
    async def on_shard_resumed(self, shard_id):
        for guild in self.bot.guilds:
            if guild.shard_id == shard_id:
                await self.activate(guild)

    @commands.Cog.listener()
    async def on_resumed(self):
        if not isinstance(self.bot, discord.AutoShardedClient):
            for guild in self.bot.guilds:
                await self.activate(guild)

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            await self.activate(guild)
