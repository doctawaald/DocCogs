# DiscordWrapped administration

BoozyBoi's Red admin role, guild members with Manage Server, and the bot owner can configure the guild. Global integrity checks and SQLite backup are owner-only. Configuration uses Red Config, and the active database is `wrapped.sqlite3` in Red's `cog_data_path` for `DiscordWrapped`, usually `<Red data>/cogs/DiscordWrapped/`. Mount Red's data directory on persistent storage in Docker.

## Discord setup

1. Open the Discord Developer Portal, select BoozyBoi's application, and open **Bot** → **Privileged Gateway Intents**.
2. Enable **Server Members Intent** and **Message Content Intent**. Enable **Presence Intent** for gaming, if Discord has granted access for the application.
3. Restart Red if changing intents. Match the intent switches to Red's startup flags. For a deployment without Presence Intent, disable that intent in Red as well. Text and voice tracking continue.
4. Give BoozyBoi View Channel where it should observe activity, and Send Messages and Attach Files where it should publish. It uses raw reaction events and does not fetch prior messages or need Read Message History for counting.
5. Announce collection and privacy options. Reply to the notice from `!wrappedset enable` using `!wrappedset enable CONFIRM`.

## Commands

In the table, `[p]` is the prefix configured in Red. For example, `[p]wrappedset tracking gaming false` becomes `!wrappedset tracking gaming false`.

| Command after `[p]wrappedset` | Behavior |
|---|---|
| `enable [CONFIRM]` / `disable` | Show the disclosure, enable collection after confirmation, or stop collection and scheduled sends. |
| `status` / `diagnostics` | Show state, intents, active sessions, queue depth, schema version, last checkpoint and recent failure. The bot owner also sees the global database size. |
| `textcheck` | Check whether your current channel and account are eligible, and see aggregate message-event counters since the cog loaded. |
| `gamecheck` | See which of your own games Discord is showing to BoozyBoi and which it is currently counting. |
| `coverage [period]` | Show technical measurement coverage. These durations represent availability rather than member activity. |
| `timezone [Europe/Brussels]` | Show or set the guild's IANA timezone. Dates, publication times, clock charts and night classifications use it. |
| `language en\|nl` | Set report and command feedback language. Red help and command names are English. |
| `tracking <voice\|gaming\|text\|reactions> <true\|false>` | Toggle a category. Measuring gaming time in voice requires both voice and gaming tracking. |
| `consent optin\|optout` | Require explicit member consent, or allow tracking by default with the option to decline. Explicit preferences are preserved. |
| `visibility public\|private` | Choose default personal profile visibility. Members can override it. |
| `night <start_hour> <end_hour>` | Set the local night window. The start is inclusive and the end exclusive. Use `22 6` for a window across midnight. |
| `ignorechannel <channel or category>` / `unignorechannel <ID or mention>` / `ignoredchannels` | Manage exclusions. Categories cover descendant channels and threads. |
| `ignorerole <role>` / `unignorerole <ID or mention>` / `ignoredroles` | Manage role exclusions for collection and public rankings. |
| `ignoregame <name or app ID>` / `unignoregame <name or app ID>` | Filter Discord Playing entries by normalized name or application ID. |
| `gamealias "Original name" Display name` | Rewrite future activity names. The original can also be an application ID. Use `-` as the display name to clear an alias. |
| `games` / `games list [page] [filter]` | Browse the games BoozyBoi has seen or that you configured. |
| `games info <game>` | Show a registered game's current display name, mode, description and tracked history. |
| `games mode <mp\|sp> <game>` | Set a game to multiplayer or single-player. New and unclassified games default to multiplayer. `gamemode` also accepts these modes. |
| `games name "Registered game name" New display name` | Change the title shown in Wrapped, including reports on existing history. Use `-` to restore the registered name. |
| `games description "Registered game name" Description` | Set or clear the short text on a game's highlight cards. Use `-` to clear it. |
| `theme [theme]` | List or choose Midnight, Neon, Retro, Minimal, Ocean or Chaos. |
| `humor <true\|false>` | Toggle optional jokes. |
| `awards [ID on\|off\|name\|description [value]]` | List award IDs, enable or disable one, or customize a personal award’s name or criteria text. Use `-` to clear custom text. |
| `thresholds [ID threshold [minimum]]` | Inspect or change the thresholds and sample floors for personal awards. The list shows the threshold's unit and the sample metric. |
| `retention <days> [PRUNE]` | Keep all history with `0`, or prune older aggregate buckets with explicit confirmation. |
| `checkpoint <10–600 seconds>` | Set how often active facts are flushed. |
| `schedule enable\|disable` | Start or stop automatic sends. Configure a channel first. |
| `schedule channel <text channel>` | Set the announcement destination. |
| `schedule time <week\|month\|year> <HH:MM or off>` | Set local publication time or disable an individual cadence. |
| `schedule role [ordinary role]` | Allow one optional role mention. Omit the role to clear the setting. Discord's own mentionability rules apply. |
| `schedule personal <true\|false>` | Include instructions to open personal Wrapped cards. |
| `schedule status` | Show timing and the most recent delivery claims. |
| `schedule test [week\|month\|year]` | Post a preview to the invoking channel with no mention and no publication claim. |
| `database` | Run SQLite's quick integrity check. Owner only. |
| `backup` | Create a consistent local SQLite snapshot and return the filename. Owner only. |
| `reset RESET` | Delete this guild's activity. Consent and publication IDs survive the reset. |

## Defaults and publication

Collection and automatic publication are off initially. Collection uses opt-out consent, private profiles, no public leaderboard participation, all categories enabled, Midnight, English, a 60-second checkpoint and unlimited aggregate retention. Channel and role ignore lists are empty. The default game exclusions include common media and editor names, such as Spotify and Visual Studio Code. Nighttime is 00:00–06:00. Brussels time is the default.

Scheduled reports summarize the last completed week, month or year. Weekly delivery is Monday at 09:00, monthly delivery is the first at 09:00 and annual delivery is January 1 at 12:00. The scheduler processes up to 48 hours after the configured local time. If a custom time skips forward at the spring change, the wall-clock shift delays it by the size of the gap. A fall-back time is considered at its first occurrence. Persistent claims identify each guild, cadence and reported period. `claimed` indicates an in-flight or uncertain delivery. Check the destination before doing a manual preview. `sent` indicates the bot received confirmation.

Example

```text
!wrappedset timezone Europe/Brussels
!wrappedset language nl
!wrappedset consent optin
!wrappedset ignorechannel #staff
!wrappedset schedule channel #announcements
!wrappedset schedule time month 09:30
!wrappedset schedule test month
!wrappedset schedule enable
```

## Backup, restore and upgrades

1. Use `[p]wrappedset backup`. The SQLite snapshot is in the cog data directory. Back up Red Config separately with the instance's normal backup workflow. Keep database snapshots secure because they contain guild and member IDs.
2. To restore, stop Red cleanly and preserve its current database. Replace `wrapped.sqlite3` with the snapshot while Red is stopped. Move any old `-wal` and `-shm` sidecars together with the old database so they cannot be applied to the snapshot. Restore matching Red Config if needed.
3. Start Red and run `[p]wrappedset database` plus `[p]wrappedset status`. Older backups may contain since-deleted data or lack recent publication IDs. Reconcile deletions and check publication history before re-enabling restored schedules.
4. Before upgrading the cog, take a snapshot, unload it, replace the package and load it with the existing Red/Python versions. It reads `PRAGMA user_version` and migrates in a transaction. It rejects a schema newer than it supports.

## Storage, performance and troubleshooting

The database keeps guild-scoped 15-minute aggregate buckets in universal time. Reports and schedules map those buckets to local dates and hours. Modern quarter-hour-aligned zones, including Brussels, preserve week, month, year and DST boundaries. Historical offsets that were not quarter-hour-aligned are outside this schema's precision. UTC exists only in storage and conversions.

Rows contain counts or durations and compact session identifiers. Cohort rows store tracked channel membership so reports can calculate shared time, occupied time and peak occupancy. Older cohort rows still contribute shared time after migration and are marked as lacking occupancy measurements. Server-wide totals and trends include tracked activity from non-ignored channels that BoozyBoi can resolve, including private channels. Public channel breakdowns, named rankings, awards and comparisons only use accessible channels without an explicit View Channel denial. Threads are omitted from named public breakdowns. Access is evaluated at report time.

Use `!wrappedset ignorechannel #channel` to stop collecting activity in a channel and remove its existing activity from reports. You can ignore a whole category to include all its descendants in the exclusion. Use `!wrappedset ignoredchannels` to inspect the list and `!wrappedset unignorechannel #channel` to resume collection. Ignoring a channel keeps its stored history subject to the existing deletion and retention policies. A custom Owner role can manage these settings when it has Manage Server or is configured as a Red admin role.

Measurement availability tracks how long a guild was connected while each category and its gateway intent were enabled. It records no members or channels and is grouped in the same time buckets. It excludes disconnect gaps and uses the next checkpoint to persist progress. First observed participation is derived from the earliest retained activity in the report's channel scope. Deletion or retention can change that date.

Shared gaming uses Discord Presence. BoozyBoi assumes a game is multiplayer until an admin sets it to single-player. It counts at least five minutes of continuous overlap with the same tracked group as likely shared play, including across voice channels or without a voice connection. Guild-wide Presence is independent of ignored voice channels. Single-player games keep personal playtime, stop producing group observations and disappear from group cards even for older reports. The shown peak time is approximate and uses the guild's timezone. Discord Presence does not identify a shared match.

Pruning removes both eligible activity rows and cohort buckets for that guild. There is no separate raw-event log. Positive retention applies on the next maintenance pass and roughly daily thereafter. Application deletion removes attributable live database records, and future reports reflect the change. Operator backup files and Discord messages must be governed separately. Keep the bot on a single active Red instance per database.

Open sessions flush in batches. A reconnect initializes fresh sessions from Discord's cache at the first trustworthy observation. This keeps gaps out of observed totals at the expense of uncheckpointed time. For high-volume guilds, shorten the checkpoint and monitor queue exhaustion. SQLite serializes writes, uses WAL when supported, and checks file integrity on startup. The database wrapper's busy timeout defaults to 5000 ms.

If reports are empty, check when tracking started, the selected period, consent mode, ignore lists, permissions and gateway intents. If attachments fail, check Attach Files in the destination and member DM delivery. If gaming is empty with presence available, check that the member actually shares a Playing activity. A live acceptance run should exercise gateway delivery, real DMs and button interactions, permission changes and a scheduled post in a test guild.

### Internal aggregate access

Authorized cogs can call the loaded cog's `statistics.report(guild_id, Period, ...)` service after verifying guild membership, permissions and the relevant consent. Pass the caller's permitted channel IDs and eligible public members. The returned `Summary` version 1 includes seconds and event counts, game dates, voice channels, local time distributions, members and companion counts. The service returns a tuple of the total, eligible member summaries and up to 32 leading public shared-time pairs. A personal summary contains the full set of its voice companions. The service is in-process with no public endpoint. Hourly charts prioritize voice, then gaming, then text. Each metric remains separately available in the service, and long trend charts display up to twelve observed intervals.
