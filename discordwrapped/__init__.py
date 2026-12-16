async def setup(bot):
    from .discordwrapped import DiscordWrapped

    await bot.add_cog(DiscordWrapped(bot))
