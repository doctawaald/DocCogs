import asyncio
from io import BytesIO

import discord

from .reports import PERIODS
from .constants import THEMES

ALLOWED_MENTIONS = discord.AllowedMentions.none()


def safe_text(value, size=1850):
    return discord.utils.escape_mentions(discord.utils.escape_markdown(value))[:size]


async def presentation(renderer, page, theme, avatar, limit, t):
    try:
        png = await renderer.page(page, theme, avatar)
        if len(png) <= limit:
            file = discord.File(BytesIO(png), filename="wrapped.png",
                                description=page.text()[:1000])
            return f"{page.emoji + ' ' if page.emoji else ''}**{safe_text(page.title, 190)}**", file
    except (OSError, ValueError, RuntimeError):
        pass
    return safe_text(f"{page.text()}\n\n{t('Report image unavailable.')}"), None


class ReportView(discord.ui.View):
    def __init__(self, owner, guild, renderer, report, period, factory, valid, limit, t):
        super().__init__(timeout=300)
        self.owner = owner
        self.guild = guild
        self.renderer = renderer
        self.report = report
        self.period = period
        self.factory = factory
        self.valid = valid
        self.limit = limit
        self.t = t
        self.index = 0
        self.message = None
        self.lock = asyncio.Lock()
        for button, label, emoji in ((self.first, "First", "⏮️"), (self.previous, "Previous", "◀️"),
                                      (self.next, "Next", "▶️"), (self.last, "Last", "⏭️"),
                                      (self.export, "Summary PNG", "🎁"), (self.close, "Close", "✖️")):
            button.label = t(label)
            button.emoji = emoji
        periods = discord.ui.Select(placeholder="📅 " + t("Change period"), row=2, options=[
            discord.SelectOption(label=t(label), value=key) for key, label in PERIODS.items()
        ])
        theme_emoji = {"midnight": "🌙", "neon": "💖", "retro": "🕹️",
                       "minimal": "🫧", "ocean": "🌊", "chaos": "⚡"}
        themes = discord.ui.Select(placeholder="🎨 " + t("Change theme"), row=3, options=[
            discord.SelectOption(label=key.title(), value=key, emoji=theme_emoji[key]) for key in THEMES
        ])
        periods.callback = self.change_period
        themes.callback = self.change_theme
        self.add_item(periods)
        self.add_item(themes)
        self.update_controls()

    def update_controls(self):
        self.counter.label = f"{self.index + 1} / {len(self.report.pages)}"
        self.first.disabled = self.previous.disabled = self.index == 0
        self.last.disabled = self.next.disabled = self.index == len(self.report.pages) - 1

    async def interaction_check(self, interaction):
        if interaction.user.id != self.owner:
            await interaction.response.send_message(
                self.t("Only the person who requested this report can use these controls."),
                ephemeral=True,
            )
            return False
        if not self.valid():
            await interaction.response.send_message(
                self.t("This report expired. Run the command again for a fresh report."),
                ephemeral=True,
            )
            await self.on_timeout()
            self.stop()
            return False
        return True

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await asyncio.wait_for(self.message.edit(view=self), timeout=5)
            except (discord.HTTPException, TimeoutError):
                pass

    async def on_error(self, interaction, error, item):
        message = self.t("Wrapped could not complete this operation. Try again later.")
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
        await super().on_error(interaction, error, item)

    async def payload(self, page=None):
        return await presentation(self.renderer, page or self.report.pages[self.index],
                                  self.report.theme, self.report.avatar, self.limit, self.t)

    async def display(self, interaction):
        self.update_controls()
        text, file = await self.payload()
        if not self.valid():
            await self.on_timeout()
            return
        try:
            await interaction.edit_original_response(content=text, attachments=[file] if file else [],
                                                     view=self, allowed_mentions=ALLOWED_MENTIONS)
        except discord.HTTPException:
            if file is None:
                raise
            page = self.report.pages[self.index]
            await interaction.edit_original_response(content=safe_text(page.text()), attachments=[],
                                                     view=self, allowed_mentions=ALLOWED_MENTIONS)

    async def move(self, interaction, offset, absolute=False):
        await interaction.response.defer()
        async with self.lock:
            index = offset if absolute else self.index + offset
            self.index = max(0, min(len(self.report.pages) - 1, index))
            await self.display(interaction)

    async def change_period(self, interaction):
        await interaction.response.defer()
        async with self.lock:
            selected = interaction.data["values"][0]
            self.report = await self.factory(selected, self.report.theme)
            self.period = selected
            self.index = 0
            await self.display(interaction)

    async def change_theme(self, interaction):
        await interaction.response.defer()
        async with self.lock:
            self.report.theme = interaction.data["values"][0]
            await self.display(interaction)

    @discord.ui.button(label="First", row=0)
    async def first(self, interaction, button):
        await self.move(interaction, 0, absolute=True)

    @discord.ui.button(label="Previous", row=0)
    async def previous(self, interaction, button):
        await self.move(interaction, -1)

    @discord.ui.button(label="1 / 1", disabled=True, row=0)
    async def counter(self, interaction, button):
        return

    @discord.ui.button(label="Next", row=0)
    async def next(self, interaction, button):
        await self.move(interaction, 1)

    @discord.ui.button(label="Last", row=0)
    async def last(self, interaction, button):
        await self.move(interaction, len(self.report.pages) - 1, absolute=True)

    @discord.ui.button(label="Summary PNG", style=discord.ButtonStyle.primary, row=1)
    async def export(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        text, file = await self.payload(self.report.summary)
        if not self.valid():
            return
        kwargs = {"file": file} if file else {}
        try:
            await interaction.followup.send(text, ephemeral=True, allowed_mentions=ALLOWED_MENTIONS,
                                            **kwargs)
        except discord.HTTPException:
            if file is None:
                raise
            await interaction.followup.send(safe_text(self.report.summary.text()), ephemeral=True,
                                            allowed_mentions=ALLOWED_MENTIONS)

    @discord.ui.button(label="Close", style=discord.ButtonStyle.danger, row=1)
    async def close(self, interaction, button):
        await interaction.response.defer()
        async with self.lock:
            try:
                await interaction.delete_original_response()
            finally:
                self.stop()
