import asyncio
import json
from contextlib import asynccontextmanager

import aiosqlite

SCHEMA_VERSION = 4
SCHEMA = (
    """CREATE TABLE guilds (
        guild INTEGER PRIMARY KEY, started INTEGER NOT NULL, checkpoint INTEGER NOT NULL
    )""",
    """CREATE TABLE facts (
        guild INTEGER NOT NULL REFERENCES guilds ON DELETE CASCADE,
        slot INTEGER NOT NULL, user INTEGER NOT NULL, channel INTEGER NOT NULL,
        kind TEXT NOT NULL, label TEXT NOT NULL, session TEXT NOT NULL,
        value REAL NOT NULL, first REAL NOT NULL, last REAL NOT NULL,
        PRIMARY KEY (guild, slot, user, channel, kind, label, session)
    ) WITHOUT ROWID""",
    "CREATE INDEX facts_person ON facts(guild, user, slot)",
    """CREATE TABLE cohorts (
        guild INTEGER NOT NULL REFERENCES guilds ON DELETE CASCADE,
        slot INTEGER NOT NULL, channel INTEGER NOT NULL, members TEXT NOT NULL,
        seconds REAL NOT NULL, PRIMARY KEY (guild, slot, channel, members)
    ) WITHOUT ROWID""",
    """CREATE TABLE preferences (
        guild INTEGER NOT NULL, user INTEGER NOT NULL, consent INTEGER,
        visibility TEXT, rankings INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (guild, user)
    ) WITHOUT ROWID""",
    "CREATE INDEX preferences_user ON preferences(user)",
    """CREATE TABLE publications (
        guild INTEGER NOT NULL, kind TEXT NOT NULL, period INTEGER NOT NULL,
        state TEXT NOT NULL DEFAULT 'claimed',
        PRIMARY KEY (guild, kind, period)
    ) WITHOUT ROWID""",
)
SCHEMA_V2 = (
    "ALTER TABLE cohorts ADD COLUMN occupied REAL NOT NULL DEFAULT 0",
    """CREATE TABLE observation (
        guild INTEGER NOT NULL REFERENCES guilds ON DELETE CASCADE,
        slot INTEGER NOT NULL, category TEXT NOT NULL, seconds REAL NOT NULL,
        PRIMARY KEY (guild, slot, category)
    ) WITHOUT ROWID""",
)
SCHEMA_V3 = ("CREATE INDEX facts_reply_target ON facts(label, guild) WHERE kind='reply_to'",)
SCHEMA_V4 = (
    """CREATE TABLE game_cohorts (
        guild INTEGER NOT NULL REFERENCES guilds ON DELETE CASCADE,
        slot INTEGER NOT NULL, channel INTEGER NOT NULL, game TEXT NOT NULL, members TEXT NOT NULL,
        seconds REAL NOT NULL, PRIMARY KEY (guild, slot, channel, game, members)
    ) WITHOUT ROWID""",
)
UPSERT_FACT = """INSERT INTO facts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT DO UPDATE SET value = value + excluded.value,
    first = min(first, excluded.first), last = max(last, excluded.last)"""
UPSERT_COHORT = """INSERT INTO cohorts VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT DO UPDATE SET seconds = seconds + excluded.seconds,
    occupied = occupied + excluded.occupied"""
UPSERT_OBSERVATION = """INSERT INTO observation VALUES (?, ?, ?, ?)
    ON CONFLICT DO UPDATE SET seconds = seconds + excluded.seconds"""
UPSERT_GAME_COHORT = """INSERT INTO game_cohorts VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT DO UPDATE SET seconds = seconds + excluded.seconds"""


class Database:
    def __init__(self, path, busy_ms=5000):
        self.path = path
        self.busy_ms = int(busy_ms)
        self.writer = None
        self.lock = asyncio.Lock()

    async def open(self):
        self.writer = await aiosqlite.connect(self.path, isolation_level=None)
        try:
            await self.writer.execute(f"PRAGMA busy_timeout={self.busy_ms}")
            await self.writer.execute("PRAGMA journal_mode=WAL")
            await self.writer.execute("PRAGMA foreign_keys=ON")
            await self.writer.execute("PRAGMA secure_delete=ON")
            async with self.write() as db:
                version = (await db.execute_fetchall("PRAGMA user_version"))[0][0]
                if version > SCHEMA_VERSION:
                    raise RuntimeError(f"Unsupported DiscordWrapped schema {version}")
                for target, migration in enumerate((SCHEMA, SCHEMA_V2, SCHEMA_V3, SCHEMA_V4), start=1):
                    if version >= target:
                        continue
                    for statement in migration:
                        await db.execute(statement)
                    await db.execute(f"PRAGMA user_version={target}")
            if await self.integrity() != "ok":
                raise RuntimeError("DiscordWrapped database integrity check failed")
        except BaseException:
            await self.close()
            raise

    async def close(self):
        async with self.lock:
            if self.writer is not None:
                await self.writer.close()
                self.writer = None

    @asynccontextmanager
    async def write(self):
        async with self.lock:
            await self.writer.execute("BEGIN IMMEDIATE")
            try:
                yield self.writer
                await self.writer.commit()
            except BaseException:
                await self.writer.rollback()
                raise

    @asynccontextmanager
    async def read(self):
        async with aiosqlite.connect(self.path, timeout=self.busy_ms / 1000) as db:
            await db.execute("PRAGMA query_only=ON")
            await db.execute("BEGIN")
            yield db

    async def integrity(self):
        async with self.read() as db:
            return "; ".join(row[0] for row in await db.execute_fetchall("PRAGMA quick_check"))

    async def metadata(self):
        async with self.read() as db:
            version = (await db.execute_fetchall("PRAGMA user_version"))[0][0]
            pages = (await db.execute_fetchall("PRAGMA page_count"))[0][0]
            size = (await db.execute_fetchall("PRAGMA page_size"))[0][0]
            return version, pages * size

    async def info(self, guild):
        async with self.read() as db:
            rows = await db.execute_fetchall(
                "SELECT started, checkpoint FROM guilds WHERE guild=?", (guild,)
            )
        return rows[0] if rows else (0, 0)

    async def game_catalog(self, guild):
        async with self.read() as db:
            return await db.execute_fetchall(
                """SELECT label, sum(value), min(first), max(last) FROM facts
                   WHERE guild=? AND kind='game' GROUP BY label ORDER BY sum(value) DESC, label""",
                (guild,),
            )

    async def preferences(self, guild):
        async with self.read() as db:
            rows = await db.execute_fetchall(
                "SELECT user, consent, visibility, rankings FROM preferences WHERE guild=?",
                (guild,),
            )
        return {user: (consent, visibility, rankings) for user, consent, visibility, rankings in rows}

    async def preference(self, guild, user, values):
        async with self.write() as db:
            await db.execute("INSERT OR REPLACE INTO preferences VALUES (?, ?, ?, ?, ?)",
                             (guild, user, *values))

    async def save(self, guild, started, stamp, facts, cohorts, observation=None, game_cohorts=None):
        async with self.write() as db:
            await db.execute(
                """INSERT INTO guilds VALUES (?, ?, ?)
                   ON CONFLICT DO UPDATE SET checkpoint=excluded.checkpoint,
                   started=min(started, excluded.started)""", (guild, started, stamp)
            )
            if facts:
                await db.executemany(UPSERT_FACT, ((guild, *key, *row) for key, row in facts.items()))
            if cohorts:
                await db.executemany(UPSERT_COHORT, ((guild, *key, v, v) for key, v in cohorts.items()))
            if observation:
                await db.executemany(UPSERT_OBSERVATION,
                                     ((guild, *key, v) for key, v in observation.items()))
            if game_cohorts:
                await db.executemany(UPSERT_GAME_COHORT,
                                     ((guild, *key, v) for key, v in game_cohorts.items()))

    async def erase(self, user, guild=None, preserve_optout=False):
        scope = "guild=? AND " if guild is not None else ""
        args = (guild, user) if guild is not None else (user,)
        async with self.write() as db:
            await db.execute(f"DELETE FROM facts WHERE {scope}user=?", args)
            target = (guild, str(user)) if guild is not None else (str(user),)
            await db.execute(f"DELETE FROM facts WHERE {scope}kind='reply_to' AND label=?", target)
            await db.execute(f"DELETE FROM preferences WHERE {scope}user=?", args)
            # Update surviving co-members without retaining the deleted identifier.
            await db.execute("CREATE TEMP TABLE IF NOT EXISTS erased_cohorts AS "
                             "SELECT * FROM cohorts WHERE 0")
            await db.execute("DELETE FROM erased_cohorts")
            await db.execute(
                f"""INSERT INTO erased_cohorts SELECT * FROM cohorts WHERE {scope} EXISTS
                    (SELECT 1 FROM json_each(cohorts.members) WHERE value=?)""", args
            )
            await db.execute(
                """DELETE FROM cohorts WHERE (guild, slot, channel, members)
                   IN (SELECT guild, slot, channel, members FROM erased_cohorts)"""
            )
            async with db.execute("SELECT * FROM erased_cohorts") as cursor:
                async for g, slot, channel, members, seconds, occupied in cursor:
                    remaining = [member for member in json.loads(members) if member != user]
                    if len(remaining) > 1 or (remaining and occupied):
                        await db.execute(UPSERT_COHORT,
                                         (g, slot, channel, encode_members(remaining), seconds, occupied))
            await db.execute("DELETE FROM erased_cohorts")
            await self.erase_game_cohorts(db, user, scope, args)
            if guild is not None and preserve_optout:
                await db.execute("INSERT INTO preferences VALUES (?, ?, 0, 'private', 0)",
                                 (guild, user))

    @staticmethod
    async def erase_game_cohorts(db, user, scope, args):
        await db.execute("CREATE TEMP TABLE IF NOT EXISTS erased_games AS SELECT * FROM game_cohorts WHERE 0")
        await db.execute(
            f"""INSERT INTO erased_games SELECT * FROM game_cohorts WHERE {scope} EXISTS
                (SELECT 1 FROM json_each(game_cohorts.members) WHERE value=?)""", args
        )
        await db.execute(
            """DELETE FROM game_cohorts WHERE (guild, slot, channel, game, members)
               IN (SELECT guild, slot, channel, game, members FROM erased_games)"""
        )
        async with db.execute("SELECT * FROM erased_games") as cursor:
            async for guild, slot, channel, game, members, seconds in cursor:
                remaining = [member for member in json.loads(members) if member != user]
                if len(remaining) > 1:
                    await db.execute(UPSERT_GAME_COHORT,
                                     (guild, slot, channel, game, encode_members(remaining), seconds))
        await db.execute("DELETE FROM erased_games")

    async def prune(self, guild, before):
        async with self.write() as db:
            for table in ("facts", "cohorts", "observation", "game_cohorts"):
                await db.execute(f"DELETE FROM {table} WHERE guild=? AND slot<?", (guild, before))
            await db.execute("UPDATE guilds SET started=max(started, ?) WHERE guild=?",
                             (before, guild))

    async def reset(self, guild):
        async with self.write() as db:
            await db.execute("DELETE FROM guilds WHERE guild=?", (guild,))
            # Consent and publication IDs survive a reset so prior choices and sends are honored.

    async def claim(self, guild, kind, period):
        async with self.write() as db:
            cursor = await db.execute(
                "INSERT OR IGNORE INTO publications (guild, kind, period) VALUES (?, ?, ?)",
                (guild, kind, period)
            )
            return cursor.rowcount == 1

    async def published(self, guild, kind, period):
        async with self.write() as db:
            await db.execute("UPDATE publications SET state='sent' WHERE guild=? AND kind=? AND period=?",
                             (guild, kind, period))

    async def has_publication(self, guild, kind, period):
        async with self.read() as db:
            return bool(await db.execute_fetchall(
                "SELECT 1 FROM publications WHERE guild=? AND kind=? AND period=?",
                (guild, kind, period),
            ))

    async def publication_status(self, guild):
        async with self.read() as db:
            return await db.execute_fetchall(
                """SELECT kind, period, state FROM publications WHERE guild=?
                   ORDER BY period DESC LIMIT 6""", (guild,)
            )

    async def backup(self, target):
        async with aiosqlite.connect(target) as copy:
            async with self.read() as db:
                await db.backup(copy)


def encode_members(members):
    return json.dumps(sorted(members), separators=(",", ":"))
