# Using DiscordWrapped

Run commands in a guild where BoozyBoi is present. In the syntax below, `[p]` means its configured prefix. For example, `[p]wrapped month` becomes `!wrapped month` when the prefix is `!`.

## Reports and commands

| Command | What it does |
|---|---|
| `[p]wrapped [period]` | Sends your personal report by DM. The default is the current year. |
| `[p]wrapped week` | Opens the current ISO week, beginning on Monday. |
| `[p]wrapped month [YYYY-MM]` | Opens the current month or an explicit month. |
| `[p]wrapped year [YYYY]` | Opens the current year or an explicit year. |
| `[p]wrapped previous [week\|month\|year]` | Opens a completed period. With no argument, it opens last year. |
| `[p]wrapped alltime` | Opens all retained years. |
| `[p]wrapped user @member [period]` | Sends a public profile to your DMs. |
| `[p]wrapped server [period]` | Opens the server aggregate report in this channel. |
| `[p]wrapped compare @member [period]` | Sends your comparison by DM when both profiles permit it. |
| `[p]wrapped leaderboard [category] [period]` | Displays opt-in rankings for `voice`, `gaming`, `messages`, `stream` or `duos`. |
| `[p]wrapped stats [period]` | Sends a short text summary by DM. |
| `[p]wrapped chat [period]` | Sends your chat card directly, including an explicit zero if no messages were counted. |
| `[p]wrapped awards [period]` | Sends your primary personality, other eligible awards and criteria by DM. |
| `[p]wrapped theme [theme] [period]` | Lists themes or opens your report in the requested theme. |
| `[p]wrapped export [period]` | Sends a standalone summary PNG by DM. |

Use `week`, `month`, `year`, `previous-week`, `previous-month`, `previous-year`, `alltime`, `YYYY`, `YYYY-MM` or a custom range such as `2026-03-01..2026-03-31`. Both ends of a custom date range are inclusive. By default dates and hours are Brussels local time. Reports show the covered dates and whether the period is ongoing.

Examples

```text
!wrapped year 2026
!wrapped previous month
!wrapped 2026-03-01..2026-03-31
!wrapped theme ocean previous-month
!wrapped compare @Sam 2026
!wrapped leaderboard duos previous-month
```

Use the **First**, **Previous**, **Next** and **Last** buttons to navigate. The selectors can switch theme or period. **Summary PNG** exports the current report's final card, and **Close** removes the report message. Controls are bound to the person who ran the command and expire after five minutes of inactivity. If Discord blocks image delivery, BoozyBoi tries a text version. If DMs are closed, the server channel receives a delivery notice.

## Reading the numbers

- Voice time is elapsed time connected. Active voice means a tracked human companion is in the same channel, neither self- nor server-mute/deafen is on for you, and you are outside the configured AFK channel. Voice state timings overlap. A channel move starts a visit and preserves the continuous session.
- Shared voice time measures overlapping connections to the same channel. A companion's name appears only when their public ranking preference allows it. Server voice and gaming figures are summed member-hours.
- Gaming counts the time any eligible Playing activity is observed. Per-game durations can overlap. Common games in a comparison are game names both members had in the period.
- A messaging streak is consecutive local dates with at least one observed message. Reaction counts are observed additions, and reaction removal leaves those counts intact.
- Highlights include your most-used reaction emoji, most-played observed game, and the month with the most distinct active days. A chat sidekick is the eligible member you replied to most using Discord's Reply feature. BoozyBoi only counts identifiable recipients and only names them when they have enabled public visibility and rankings.
- The regular crew combines measured replies and shared voice time among members who opted in to ranking. Gaming highlights include your longest streak, first retained favorite-game activity, its peak month, and the top five reactions you used.
- The personal ranking card compares your public-channel activity with at least ten active participants, including yourself. The year comparison uses matching complete local dates and shows categories only when each period has at least 80% measured availability.
- **The gang’s favorite games** and **Everyone showed up** use overlapping Discord game activity. Games count as multiplayer by default. Titles marked solo stay in your personal Wrapped under **Solo adventures**. Personal Wrapped also shows your **Multiplayer favorite**, based on your own playtime.
- Personality and server awards describe observed activity. Awards use minimum samples, configurable thresholds and deterministic scores. If an award does not qualify, the report uses a neutral fallback.
- Server totals can include non-ranking members. Public rankings, names and awards use eligible members who turned on both public visibility and rankings.
- Server totals include tracked activity from restricted channels unless an admin excludes them. Public channel lists, named rankings and comparisons omit restricted channels. A personal report can include your own activity in a restricted channel you can currently see.
- The measurement availability card shows the time that BoozyBoi was connected with the category and Discord intent enabled. It does not measure activity or guarantee coverage in each channel. Historical periods can precede this measurement.
- Occupied voice time measures the elapsed time with at least one tracked person in each channel. Peak occupancy is the highest simultaneous tracked headcount per channel. Participation uses the earliest retained activity within the report's visible scope.

## Privacy controls

| Command | Effect |
|---|---|
| `[p]wrapped privacy` or `[p]wrapped privacy status` | DMs your current privacy settings. |
| `[p]wrapped privacy optout` | Stops future collection and removes you from public rankings. Existing statistics are retained. |
| `[p]wrapped privacy optin` | Allows collection while guild tracking is enabled. |
| `[p]wrapped privacy visibility private` | Restricts your profile to you. |
| `[p]wrapped privacy visibility public` | Lets others request your report and compare with you when they also use public visibility. |
| `[p]wrapped privacy rankings true` | Joins public rankings while your profile is public. Use `false` to leave. |
| `[p]wrapped privacy export [period]` | DMs your retained guild records and consent settings in JSON. For large exports, request one month at a time. |
| `[p]wrapped privacy delete DELETE` | Deletes your statistics and scrubs your identity from shared voice records for this guild. Also opts you out. |

For example, `!wrapped privacy optout` stops tracking, and `!wrapped privacy delete DELETE` also deletes the stored records. Deletion recalculates future totals and comparisons built from retained rows. Other members keep their own totals, including historical time spent with company. Cards already delivered by Discord, exported files and separately managed operator backups can persist.
