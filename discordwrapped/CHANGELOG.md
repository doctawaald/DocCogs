# Changelog

## 1.4.2

- Moved measurement availability to an admin command. Wrapped shows observed playtime and voice time, plus message and reaction counts with explicit zeros.
- Added an admin command to check if BoozyBoi can see and count your current game.

## 1.4.1

- Made chat totals visible even when the count is zero. Added direct chat-card and message diagnostics commands.
- Counted eligible guild messages with uncached authors while preserving privacy and ignored-role checks.
- Added illustrated cards, emoji controls and friendlier Dutch bot replies.

## 1.4.0

- Made multiplayer the default and added separate solo and multiplayer favorite cards with friendlier game copy.
- Added a server-admin game catalog with editable report names, descriptions and game modes.

## 1.3.0

- Added the personal crew, percentile, year comparison, favorite game journey, gaming streak and emoji top-five cards.
- Added private and anonymous server-wide gaming moments based on overlapping Discord Presence, optional game classification and shared voice.

## 1.2.0

- Added personal highlight cards for chat replies, reaction emoji, favorite game, busiest month, top voice companion and busiest hour.

## 1.1.1

- Server totals include activity in restricted channels unless an admin excludes them. Public channel breakdowns and named rankings keep their visibility checks.

## 1.1.0

- Added per-category measurement availability, elapsed voice occupancy and peak tracked occupancy.
- Added first retained activity and new versus returning participation.
- Tightened channel filtering for public reports and migrated historical data without estimating missing occupancy.

## 1.0.0

- Added local activity collection, guild-scoped SQLite aggregates and restart-safe checkpointing.
- Added voice sessions, shared channel time, observed games, messages and reactions.
- Added themed personal and server reports, comparisons, awards and opt-in rankings.
- Added privacy controls, member export and deletion, maintenance commands and scheduled reports.
- Set Europe/Brussels as the report and publication timezone and included English and Dutch presentation text.
- Added offline tests for period boundaries, tracking, statistics, privacy, scheduling, rendering and the cog lifecycle.
