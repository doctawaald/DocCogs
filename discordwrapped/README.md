# DiscordWrapped for BoozyBoi

DiscordWrapped is a Red-DiscordBot cog that measures observed Discord activity and builds personal and server reports. BoozyBoi performs collection, award scoring, rendering and publication locally. The cog requires no AI service, external account, API key or second bot.

This release targets Python 3.11, Red 3.5 and discord.py 2.5.2. The offline test environment uses Red 3.5.20. The default report and publication timezone is **Europe/Brussels**, including daylight saving time.

## Features

- Activity tracking for voice, games, text and reactions, with shared voice time and a separate continuous voice session counter.
- Measurement availability per category, elapsed occupancy and peak tracked occupancy per voice channel, and first retained participation.
- Six graphical themes, personal Wrapped cards, server reports, opt-in leaderboards, comparisons and deterministic awards.
- Current and previous ISO weeks, months and years, historical months and years, inclusive custom date ranges and all time.
- Private personal delivery, per-guild consent, member data export and deletion, and automatic server reports.
- SQLite checkpoints and backups under Red's cog data folder. Reports are generated in memory.

![Synthetic DiscordWrapped overview in the Midnight theme](assets/examples/personal-summary.png)

## Install on BoozyBoi

1. Place the whole `discordwrapped` folder, including its assets and metadata, under a path readable inside the Red container or host. Keep Red’s normal data directory on a persistent volume.
2. Run the following in BoozyBoi's existing Python environment. For Docker, install these dependencies in the bot image so they survive a rebuild.

   ```sh
   python -m pip install 'aiosqlite>=0.20,<1' 'Pillow>=11,<13' 'tzdata>=2025.2'
   ```

3. As the bot owner, run `[p]addpath /path/to/BoozyWrapped` with the **parent directory** of the cog, followed by `[p]load discordwrapped`. If this directory is published as a Red-compatible repository, Downloader can install `discordwrapped` from that repository and reads the dependencies from `info.json`. [Red load command](https://docs.discord.red/en/stable/cog_guides/core.html#load) · [Downloader](https://docs.discord.red/en/stable/cog_guides/downloader.html#cog-install)
4. Use `!wrappedset status` to check availability. Run `!wrappedset enable` for the collection notice, communicate the member controls, then run `!wrappedset enable CONFIRM`. Use `!wrappedset language nl` for Dutch and `!wrappedset consent optin` to require members to explicitly join.
5. After activity occurs, run `!wrapped` to receive a private report, or `!wrapped server month` for server totals. Replace `!` with BoozyBoi's configured prefix.

Enable the Server Members and Message Content privileged intents for member and role awareness and prefix commands. Enable Presence Intent for gaming. Standard Guilds, Voice States, Guild Messages and Guild Message Reactions intents supply the corresponding events. Discord permissions are View Channel, Send Messages and Attach Files in report destinations, plus Send Messages in Threads when commands are used there. View Channel controls which activity the bot can observe. [discord.py gateway API](https://discordpy.readthedocs.io/en/v2.5.2/api.html)

## Manuals and testing

- [User manual](USER_MANUAL.md)
- [Administrator manual](ADMIN_MANUAL.md)
- [Changelog](CHANGELOG.md)

Run these commands from the parent directory in the target Red environment.

```sh
python -m compileall -q discordwrapped
python -m unittest discover -s discordwrapped/tests -v
```

The example image is based on synthetic data. Regenerate it with `python -m discordwrapped.tests.make_preview`. Font licensing is included in [assets/fonts/LICENSE-DejaVu.txt](assets/fonts/LICENSE-DejaVu.txt).

## Project files

```text
.gitignore
discordwrapped/
  __init__.py
  admin.py
  constants.py
  database.py
  discordwrapped.py
  events.py
  info.json
  localization.py
  models.py
  personalities.py
  privacy.py
  renderer.py
  reports.py
  scheduler.py
  statistics.py
  tracker.py
  user.py
  utils.py
  views.py
  ADMIN_MANUAL.md
  CHANGELOG.md
  README.md
  USER_MANUAL.md
  assets/examples/personal-summary.png
  assets/fonts/DejaVuSans-Bold.ttf
  assets/fonts/DejaVuSans.ttf
  assets/fonts/LICENSE-DejaVu.txt
  locales/nl.json
  tests/__init__.py
  tests/make_preview.py
  tests/test_core.py
```

## Measurement limits

- Monitoring starts when enabled. The cog uses observed gateway data and leaves downtime uncounted. An interrupted, uncheckpointed interval can be undercounted.
- Presence is observable only when the guild and member expose it to BoozyBoi. Discord's Playing activity can also come from a third-party application. Administrators can ignore names or application IDs and normalize aliases.
- Reaction additions require an eligible actor. Received reactions require a reliably identified, eligible author. Counts are lifetime observed additions within the chosen period, including additions later removed.
- Current reports can reflect historical gaps from disabled categories, permissions, consent, outages and retention. The coverage label shows the retained collection window, including any gaps.
- Server totals include tracked activity in restricted channels. Public channel names, member rankings and named awards only use public channels. Use the channel ignore list to exclude activity entirely. Private reports require working DMs. A scheduled delivery with an uncertain result remains reserved to prevent sending a duplicate.
- The bundled font covers many scripts. Emoji and some scripts can appear as missing glyphs. Text fallback uses Discord's client font.
