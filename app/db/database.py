"""
Unified database layer: PostgreSQL (asyncpg) for production, SQLite (aiosqlite) for dev/tests.

All queries use $1, $2 style placeholders. For SQLite they are auto-converted to ?.
"""
import asyncio
import logging
import re
from contextlib import asynccontextmanager

import aiosqlite
import asyncpg

from app.diagnostics import timed_query

logger = logging.getLogger(__name__)

_db: "Database | None" = None


class TransactionQueries:
    """В транзакции PostgreSQL запросы идут напрямую через соединение."""

    def __init__(self, connection):
        self.fetch = timed_query(connection.fetch)
        self.fetchrow = timed_query(connection.fetchrow)
        self.fetchval = timed_query(connection.fetchval)
        self.execute = timed_query(connection.execute)


class Database:
    def __init__(self):
        self._pg_pool: asyncpg.Pool | None = None
        self._sqlite: aiosqlite.Connection | None = None
        self._is_postgres = False
        self.electricity_lock = asyncio.Lock()
        self._in_transaction = False

    @property
    def is_postgres(self) -> bool:
        return self._is_postgres

    async def connect(self, url: str):
        if url.startswith("postgresql") or url.startswith("postgres://"):
            self._pg_pool = await asyncpg.create_pool(url, min_size=2, max_size=10)
            self._is_postgres = True
            logger.info("Connected to PostgreSQL")
        else:
            path = url.replace("sqlite:///", "")
            self._sqlite_path = path
            self._sqlite = await aiosqlite.connect(path)
            self._sqlite.row_factory = aiosqlite.Row
            await self._sqlite.execute("PRAGMA journal_mode=WAL")
            await self._sqlite.execute("PRAGMA foreign_keys=ON")
            await self._sqlite.create_function("GREATEST", -1, lambda *args: max(args))
            logger.info(f"Connected to SQLite: {path}")

    async def close(self):
        if self._pg_pool:
            await self._pg_pool.close()
            self._pg_pool = None
        if self._sqlite:
            await self._sqlite.close()
            self._sqlite = None

    @property
    def _pool(self) -> asyncpg.Pool:
        if self._pg_pool is None:
            raise RuntimeError("PostgreSQL pool is not connected")
        return self._pg_pool

    @property
    def _connection(self) -> aiosqlite.Connection:
        if self._sqlite is None:
            raise RuntimeError("SQLite database is not connected")
        return self._sqlite

    def _q(self, query: str, args: tuple = ()) -> tuple[str, tuple]:
        """Convert $1,$2 placeholders to ? for SQLite, expanding args for reused params."""
        if self._is_postgres:
            return query, args
        refs = re.findall(r'\$(\d+)', query)
        if not refs:
            return query, args
        new_args = tuple(args[int(ref) - 1] for ref in refs)
        new_query = re.sub(r'\$\d+', '?', query)
        return new_query, new_args

    @timed_query
    async def fetch(self, query: str, *args) -> list[dict]:
        """Fetch multiple rows as list of dicts."""
        query, args = self._q(query, args)
        if self._is_postgres:
            async with self._pool.acquire() as conn:
                records = await conn.fetch(query, *args)
                return [dict(r) for r in records]
        else:
            cursor = await self._connection.execute(query, args)
            rows = await cursor.fetchall()
            await cursor.close()
            return [dict(r) for r in rows]

    @timed_query
    async def fetchrow(self, query: str, *args) -> dict | None:
        """Fetch single row as dict or None."""
        query, args = self._q(query, args)
        if self._is_postgres:
            async with self._pool.acquire() as conn:
                record = await conn.fetchrow(query, *args)
                return dict(record) if record else None
        else:
            cursor = await self._connection.execute(query, args)
            row = await cursor.fetchone()
            await cursor.close()
            return dict(row) if row else None

    @timed_query
    async def fetchval(self, query: str, *args):
        """Fetch single value from first column of first row."""
        query, args = self._q(query, args)
        if self._is_postgres:
            async with self._pool.acquire() as conn:
                return await conn.fetchval(query, *args)
        else:
            cursor = await self._connection.execute(query, args)
            row = await cursor.fetchone()
            await cursor.close()
            return row[0] if row else None

    @timed_query
    async def execute(self, query: str, *args) -> int | None:
        """Execute query. For INSERT RETURNING, returns the id."""
        query, args = self._q(query, args)
        if self._is_postgres:
            async with self._pool.acquire() as conn:
                if "RETURNING" in query.upper():
                    return await conn.fetchval(query, *args)
                await conn.execute(query, *args)
                return None
        else:
            # Strip RETURNING clause for SQLite — use lastrowid instead
            if "RETURNING" in query.upper():
                query = re.sub(r'\s+RETURNING\s+\S+', '', query, flags=re.IGNORECASE)
            cursor = await self._connection.execute(query, args)
            await cursor.close()
            if not self._in_transaction:
                await self._connection.commit()
            return cursor.lastrowid

    @asynccontextmanager
    async def transaction(self):
        if self._is_postgres:
            async with self._pool.acquire() as pg, pg.transaction():
                yield TransactionQueries(pg)
            return
        # Isolate the writes from commits on the shared SQLite connection.
        conn = self
        if self._sqlite_path != ":memory:":
            conn = Database()
            await conn.connect("sqlite:///" + self._sqlite_path)
        try:
            await conn._connection.execute("BEGIN IMMEDIATE")
            conn._in_transaction = True
            try:
                yield conn
                await conn._connection.commit()
            except BaseException:
                await conn._connection.rollback()
                raise
            finally:
                conn._in_transaction = False
        finally:
            if conn is not self:
                await conn.close()

    @timed_query
    async def write_returning(self, query: str, *args):
        """Return the first value of a conditional write, or None if no row matched."""
        if self._is_postgres:
            async with self._pool.acquire() as conn:
                return await conn.fetchval(query, *args)
        query, args = self._q(query, args)
        async with self._connection.execute(query, args) as cursor:
            row = await cursor.fetchone()
        await self._connection.commit()
        return row[0] if row else None

    @timed_query
    async def execute_many(self, query: str, args_list: list):
        """Execute query multiple times with different args."""
        if self._is_postgres:
            async with self._pool.acquire() as conn:
                await conn.executemany(query, args_list)
        else:
            converted_query, _ = self._q(query)
            refs = re.findall(r'\$(\d+)', query)
            if refs:
                new_args_list = [
                    tuple(row[int(ref) - 1] for ref in refs) for row in args_list
                ]
            else:
                new_args_list = args_list
            await self._connection.executemany(converted_query, new_args_list)
            await self._connection.commit()

    @timed_query
    async def execute_script(self, script: str):
        """Execute raw DDL script (used only for init_db)."""
        if self._is_postgres:
            async with self._pool.acquire() as conn:
                await conn.execute(script)
        else:
            await self._connection.executescript(script)
            await self._connection.commit()


async def get_db() -> Database:
    global _db
    if _db is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    return _db


async def close_db() -> None:
    global _db
    if _db is not None:
        await _db.close()
        _db = None


async def init_db(url: str | None = None) -> None:
    global _db
    if _db is not None:
        return

    from app.config import settings as cfg
    db_url = url or cfg.DATABASE_URL

    _db = Database()
    await _db.connect(db_url)

    if _db.is_postgres:
        await _init_postgres(_db)
        await _run_migrations(_db)
    else:
        await _init_sqlite(_db)

    await _db.execute_script("""
        CREATE TABLE IF NOT EXISTS DuelMatch (
            match_key TEXT PRIMARY KEY,
            chat_id BIGINT NOT NULL,
            message_id BIGINT NOT NULL,
            challenger BIGINT NOT NULL,
            opponent BIGINT,
            challenger_name TEXT NOT NULL,
            opponent_name TEXT NOT NULL,
            minutes INTEGER NOT NULL,
            phase TEXT NOT NULL,
            version INTEGER NOT NULL,
            deadline DOUBLE PRECISION,
            closed_at DOUBLE PRECISION,
            first_winner BIGINT,
            winner BIGINT,
            multiplier INTEGER NOT NULL DEFAULT 1,
            penalty TEXT,
            amount BIGINT NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS duel_closed ON DuelMatch(closed_at);
        CREATE INDEX IF NOT EXISTS duel_active ON DuelMatch(chat_id) WHERE deadline IS NOT NULL;
    """)

    await _db.execute(
        """CREATE TABLE IF NOT EXISTS UserLocale (
            user_id BIGINT PRIMARY KEY,
            locale TEXT CHECK(locale IN ('ru','uk')),
            telegram_locale TEXT CHECK(telegram_locale IN ('ru','uk'))
        )"""
    )
    # NULL только для новых групп, пока не назначен первый владелец.
    if _db.is_postgres or not await _db.fetchval(
        "SELECT 1 FROM pragma_table_info('Settings') WHERE name='locale'"
    ):
        guard = "IF NOT EXISTS " if _db.is_postgres else ""
        await _db.execute(f"ALTER TABLE Settings ADD COLUMN {guard}locale TEXT DEFAULT 'ru'")

    # У старых профилей нет истории выдачи стартовых кредитов, считаем старт обычным.
    if _db.is_postgres:
        await _db.execute(
            "ALTER TABLE BlackjackProfile ADD COLUMN IF NOT EXISTS received_start BOOLEAN NOT NULL DEFAULT TRUE"
        )
    elif not await _db.fetchval(
        "SELECT 1 FROM pragma_table_info('BlackjackProfile') WHERE name='received_start'"
    ):
        await _db.execute("ALTER TABLE BlackjackProfile ADD COLUMN received_start BOOLEAN NOT NULL DEFAULT TRUE")

    if _db.is_postgres:
        await _db.execute(
            "ALTER TABLE ElectricityPlan ADD COLUMN IF NOT EXISTS revision_ns BIGINT NOT NULL DEFAULT 0"
        )
    elif not await _db.fetchval(
        "SELECT 1 FROM pragma_table_info('ElectricityPlan') WHERE name='revision_ns'"
    ):
        await _db.execute("ALTER TABLE ElectricityPlan ADD COLUMN revision_ns BIGINT NOT NULL DEFAULT 0")

    history_id = "BIGSERIAL PRIMARY KEY" if _db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    await _db.execute_script(f"""
    CREATE TABLE IF NOT EXISTS BlackjackHistory (
        id {history_id},
        chat_id BIGINT NOT NULL, user_id BIGINT NOT NULL,
        finished_at BIGINT NOT NULL, payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS blackjack_history_owner ON BlackjackHistory(chat_id,user_id,id);
    CREATE INDEX IF NOT EXISTS blackjack_history_time ON BlackjackHistory(finished_at);
    """)

    await _db.execute_script("""
    CREATE TABLE IF NOT EXISTS BlackjackTable (
        chat_id BIGINT PRIMARY KEY, state TEXT NOT NULL, deadline BIGINT NOT NULL, dirty INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS BlackjackSolo (
        chat_id BIGINT NOT NULL, user_id BIGINT NOT NULL, stake INTEGER NOT NULL,
        PRIMARY KEY(chat_id,user_id)
    );
    CREATE TABLE IF NOT EXISTS BlackjackSoloState (
        chat_id BIGINT NOT NULL, user_id BIGINT NOT NULL, revision TEXT NOT NULL,
        message_id BIGINT NOT NULL, menu_id TEXT, deadline BIGINT NOT NULL, state TEXT NOT NULL,
        PRIMARY KEY(chat_id,user_id),
        FOREIGN KEY(chat_id,user_id) REFERENCES BlackjackSolo(chat_id,user_id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS BlackjackSplit (
        chat_id BIGINT NOT NULL, user_id BIGINT NOT NULL, revision TEXT NOT NULL,
        message_id BIGINT NOT NULL, deadline BIGINT NOT NULL, state TEXT NOT NULL,
        PRIMARY KEY(chat_id,user_id),
        FOREIGN KEY(chat_id,user_id) REFERENCES BlackjackSolo(chat_id,user_id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS ElectricityFamily (
        singleton INTEGER PRIMARY KEY CHECK (singleton=1), chat_id BIGINT NOT NULL CHECK (chat_id<0)
    );
    CREATE TABLE IF NOT EXISTS ElectricityMigration (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), token TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS ElectricityBoard (
        chat_id BIGINT PRIMARY KEY, page INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS ElectricityStarted (user_id BIGINT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS ElectricityQueue (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL, line TEXT NOT NULL,
        version TEXT UNIQUE NOT NULL, changes INTEGER NOT NULL, warning INTEGER NOT NULL,
        shared INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(chat_id,city,line)
    );
    CREATE TABLE IF NOT EXISTS ElectricityWatch (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL, line TEXT NOT NULL, user_id BIGINT NOT NULL,
        changes INTEGER NOT NULL DEFAULT 0, warning INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(chat_id,city,line,user_id),
        FOREIGN KEY(chat_id,city,line) REFERENCES ElectricityQueue(chat_id,city,line)
            ON UPDATE CASCADE ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS GameMonth (
        chat_id BIGINT NOT NULL, user_id BIGINT NOT NULL, period TEXT NOT NULL,
        kind TEXT NOT NULL, points BIGINT NOT NULL,
        PRIMARY KEY (chat_id, user_id, period, kind)
    );
    CREATE INDEX IF NOT EXISTS game_month_period ON GameMonth(chat_id, period);
    CREATE TABLE IF NOT EXISTS AwardPeriod (
        chat_id BIGINT NOT NULL, period TEXT NOT NULL,
        pending INTEGER NOT NULL DEFAULT 0, lease_until BIGINT NOT NULL DEFAULT 0,
        PRIMARY KEY (chat_id, period)
    );
    CREATE UNIQUE INDEX IF NOT EXISTS monthly_award_once
        ON MonthlyAward(chat_id, year, month, award_type);
    """)
    from app.db.repositories.electricity import migrate_legacy
    await migrate_legacy(_db)


async def _run_migrations(db: Database):
    """Add columns to existing tables (safe to run multiple times)."""
    migrations = [
        "ALTER TABLE GameCactus ADD COLUMN IF NOT EXISTS waters_today INTEGER DEFAULT 0",
        "ALTER TABLE GameCat ADD COLUMN IF NOT EXISTS affinity INTEGER DEFAULT 25",
        "ALTER TABLE GameCat ADD COLUMN IF NOT EXISTS last_feed_date TEXT",
        "ALTER TABLE GameCat ADD COLUMN IF NOT EXISTS last_pet_date TEXT",
        "ALTER TABLE GameCat ADD COLUMN IF NOT EXISTS last_played_date TEXT",
        "ALTER TABLE GameCat ADD COLUMN IF NOT EXISTS actions_today INTEGER DEFAULT 0",
        'ALTER TABLE "User" ADD COLUMN IF NOT EXISTS last_name TEXT',
        'ALTER TABLE "User" ADD COLUMN IF NOT EXISTS language_code TEXT',
        'ALTER TABLE "User" ADD COLUMN IF NOT EXISTS is_premium BOOLEAN DEFAULT FALSE',
        'ALTER TABLE "User" ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ',
    ]
    for sql in migrations:
        try:
            await db.execute(sql)
        except Exception:
            pass
    # HomeActions table (added in v3)
    try:
        await db.execute_script("""
            CREATE TABLE IF NOT EXISTS HomeActions (
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                action TEXT NOT NULL,
                date TEXT NOT NULL,
                PRIMARY KEY (chat_id, user_id, action, date)
            );
        """)
    except Exception:
        pass

    # RouletteActiveGame table (added in v3)
    try:
        await db.execute_script("""
            CREATE TABLE IF NOT EXISTS RouletteActiveGame (
                chat_id BIGINT PRIMARY KEY,
                msg_id BIGINT NOT NULL,
                phase TEXT NOT NULL DEFAULT 'collecting',
                players TEXT NOT NULL DEFAULT '[]',
                play_order TEXT NOT NULL DEFAULT '[]',
                bullet_pos INTEGER NOT NULL DEFAULT 0,
                shot_count INTEGER NOT NULL DEFAULT 0,
                current_idx INTEGER NOT NULL DEFAULT 0,
                results TEXT NOT NULL DEFAULT '[]',
                loser_id BIGINT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)
    except Exception:
        pass

    # Таблица уже создана в _init_postgres. Меняем обе колонки за один проход.
    if await db.fetchval("""
        SELECT EXISTS (
            SELECT 1 FROM pg_attribute
            WHERE attrelid = 'blackjackprofile'::regclass
              AND attname IN ('balance', 'max_balance')
              AND atttypid = 'integer'::regtype
        )
    """):
        await db.execute("""
            ALTER TABLE BlackjackProfile
                ALTER COLUMN balance TYPE BIGINT,
                ALTER COLUMN max_balance TYPE BIGINT
        """)


async def _init_postgres(db: Database):
    await db.execute_script("""
    CREATE TABLE IF NOT EXISTS Chat (
        chat_id BIGINT PRIMARY KEY,
        title TEXT,
        is_active BOOLEAN DEFAULT TRUE,
        is_banned BOOLEAN DEFAULT FALSE,
        owner_user_id BIGINT,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS "User" (
        id SERIAL PRIMARY KEY,
        user_id BIGINT NOT NULL,
        chat_id BIGINT NOT NULL,
        username TEXT,
        first_name TEXT,
        last_name TEXT,
        language_code TEXT,
        is_premium BOOLEAN DEFAULT FALSE,
        last_seen_at TIMESTAMPTZ DEFAULT NOW(),
        role TEXT DEFAULT 'user',
        created_at TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE(user_id, chat_id),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS Settings (
        chat_id BIGINT PRIMARY KEY,
        weather_enabled BOOLEAN DEFAULT TRUE,
        weather_time TEXT DEFAULT '07:00',
        translator_enabled BOOLEAN DEFAULT TRUE,
        games_enabled BOOLEAN DEFAULT TRUE,
        birthdays_enabled BOOLEAN DEFAULT TRUE,
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS ElectricityMute (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL,
        PRIMARY KEY(chat_id, city)
    );

    CREATE TABLE IF NOT EXISTS ElectricityPlan (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL, line TEXT NOT NULL,
        day TEXT NOT NULL, periods TEXT NOT NULL, token TEXT,
        PRIMARY KEY(chat_id, city, line, day)
    );

    CREATE TABLE IF NOT EXISTS ElectricityAlert (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL, line TEXT NOT NULL,
        starts BIGINT NOT NULL, token TEXT NOT NULL,
        PRIMARY KEY(chat_id, city, line, starts)
    );

    CREATE TABLE IF NOT EXISTS ElectricityCard (
        chat_id BIGINT PRIMARY KEY,
        user_id BIGINT NOT NULL,
        message_id BIGINT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS ElectricityLine (
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        city TEXT NOT NULL,
        line TEXT NOT NULL,
        PRIMARY KEY(chat_id, user_id, city)
    );

    CREATE TABLE IF NOT EXISTS WeatherCity (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        city_name TEXT NOT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE(chat_id, city_name),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS Reminder (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        text TEXT NOT NULL,
        type TEXT DEFAULT 'once',
        run_at TEXT NOT NULL,
        rrule TEXT,
        is_active BOOLEAN DEFAULT TRUE,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS Birthday (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        name TEXT NOT NULL,
        date TEXT NOT NULL,
        notified_year INTEGER DEFAULT 0,
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS GameCactus (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        height_cm INTEGER DEFAULT 0,
        last_play_date TEXT,
        total_plays INTEGER DEFAULT 0,
        waters_today INTEGER DEFAULT 0,
        UNIQUE(chat_id, user_id),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS GameCat (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        mood_score INTEGER DEFAULT 0,
        last_play_date TEXT,
        total_plays INTEGER DEFAULT 0,
        affinity INTEGER DEFAULT 25,
        last_feed_date TEXT,
        last_pet_date TEXT,
        last_played_date TEXT,
        actions_today INTEGER DEFAULT 0,
        UNIQUE(chat_id, user_id),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS HomeOrder (
        chat_id BIGINT PRIMARY KEY,
        order_score INTEGER DEFAULT 50,
        updated_at TIMESTAMPTZ DEFAULT NOW(),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS HomeActions (
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        action TEXT NOT NULL,
        date TEXT NOT NULL,
        PRIMARY KEY (chat_id, user_id, action, date)
    );

    CREATE TABLE IF NOT EXISTS Duel (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        challenger_id BIGINT NOT NULL,
        opponent_id BIGINT NOT NULL,
        winner_id BIGINT,
        mute_minutes INTEGER DEFAULT 30,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS Roulette (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        participants TEXT,
        loser_id BIGINT,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS TranslatorLog (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        trigger_word TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS MuteLog (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        reason TEXT,
        muted_until TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS MessageReaction (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        message_id BIGINT NOT NULL,
        from_user_id BIGINT NOT NULL,
        to_user_id BIGINT,
        emoji TEXT NOT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS MonthlyAward (
        id SERIAL PRIMARY KEY,
        chat_id BIGINT NOT NULL,
        year INTEGER NOT NULL,
        month INTEGER NOT NULL,
        award_type TEXT NOT NULL,
        user_id BIGINT NOT NULL,
        value TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS MessageAuthor (
        chat_id BIGINT NOT NULL,
        message_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        PRIMARY KEY (chat_id, message_id)
    );

    CREATE TABLE IF NOT EXISTS Feedback (
        id SERIAL PRIMARY KEY,
        user_id BIGINT NOT NULL,
        chat_id BIGINT NOT NULL,
        username TEXT,
        category TEXT NOT NULL,
        text TEXT,
        status TEXT NOT NULL DEFAULT 'open',
        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS BlackjackProfile (
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        balance BIGINT NOT NULL DEFAULT 5000,
        total_games INTEGER NOT NULL DEFAULT 0,
        wins INTEGER NOT NULL DEFAULT 0,
        losses INTEGER NOT NULL DEFAULT 0,
        draws INTEGER NOT NULL DEFAULT 0,
        max_balance BIGINT NOT NULL DEFAULT 5000,
        last_weekly TEXT,
        received_start BOOLEAN NOT NULL DEFAULT TRUE,
        UNIQUE(chat_id, user_id)
    );

    CREATE TABLE IF NOT EXISTS RouletteActiveGame (
        chat_id BIGINT PRIMARY KEY,
        msg_id BIGINT NOT NULL,
        phase TEXT NOT NULL DEFAULT 'collecting',
        players TEXT NOT NULL DEFAULT '[]',
        play_order TEXT NOT NULL DEFAULT '[]',
        bullet_pos INTEGER NOT NULL DEFAULT 0,
        shot_count INTEGER NOT NULL DEFAULT 0,
        current_idx INTEGER NOT NULL DEFAULT 0,
        results TEXT NOT NULL DEFAULT '[]',
        loser_id BIGINT,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );
    """)


async def _init_sqlite(db: Database):
    await db.execute_script("""
    CREATE TABLE IF NOT EXISTS Chat (
        chat_id INTEGER PRIMARY KEY,
        title TEXT,
        is_active INTEGER DEFAULT 1,
        is_banned INTEGER DEFAULT 0,
        owner_user_id INTEGER,
        created_at TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS User (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        chat_id INTEGER NOT NULL,
        username TEXT,
        first_name TEXT,
        last_name TEXT,
        language_code TEXT,
        is_premium INTEGER DEFAULT 0,
        last_seen_at TEXT DEFAULT (datetime('now')),
        role TEXT DEFAULT 'user',
        created_at TEXT DEFAULT (datetime('now')),
        UNIQUE(user_id, chat_id),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS Settings (
        chat_id INTEGER PRIMARY KEY,
        weather_enabled INTEGER DEFAULT 1,
        weather_time TEXT DEFAULT '07:00',
        translator_enabled INTEGER DEFAULT 1,
        games_enabled INTEGER DEFAULT 1,
        birthdays_enabled INTEGER DEFAULT 1,
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS ElectricityMute (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL,
        PRIMARY KEY(chat_id, city)
    );

    CREATE TABLE IF NOT EXISTS ElectricityPlan (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL, line TEXT NOT NULL,
        day TEXT NOT NULL, periods TEXT NOT NULL, token TEXT,
        PRIMARY KEY(chat_id, city, line, day)
    );

    CREATE TABLE IF NOT EXISTS ElectricityAlert (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL, line TEXT NOT NULL,
        starts BIGINT NOT NULL, token TEXT NOT NULL,
        PRIMARY KEY(chat_id, city, line, starts)
    );

    CREATE TABLE IF NOT EXISTS ElectricityCard (
        chat_id BIGINT PRIMARY KEY,
        user_id BIGINT NOT NULL,
        message_id BIGINT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS ElectricityLine (
        chat_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        city TEXT NOT NULL,
        line TEXT NOT NULL,
        PRIMARY KEY(chat_id, user_id, city)
    );

    CREATE TABLE IF NOT EXISTS WeatherCity (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        city_name TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        UNIQUE(chat_id, city_name),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS Reminder (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        text TEXT NOT NULL,
        type TEXT DEFAULT 'once',
        run_at TEXT NOT NULL,
        rrule TEXT,
        is_active INTEGER DEFAULT 1,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS Birthday (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        date TEXT NOT NULL,
        notified_year INTEGER DEFAULT 0,
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS GameCactus (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        height_cm INTEGER DEFAULT 0,
        last_play_date TEXT,
        total_plays INTEGER DEFAULT 0,
        waters_today INTEGER DEFAULT 0,
        UNIQUE(chat_id, user_id),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS GameCat (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        mood_score INTEGER DEFAULT 0,
        last_play_date TEXT,
        total_plays INTEGER DEFAULT 0,
        affinity INTEGER DEFAULT 25,
        last_feed_date TEXT,
        last_pet_date TEXT,
        last_played_date TEXT,
        actions_today INTEGER DEFAULT 0,
        UNIQUE(chat_id, user_id),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS HomeOrder (
        chat_id INTEGER PRIMARY KEY,
        order_score INTEGER DEFAULT 50,
        updated_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS HomeActions (
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        action TEXT NOT NULL,
        date TEXT NOT NULL,
        PRIMARY KEY (chat_id, user_id, action, date)
    );

    CREATE TABLE IF NOT EXISTS Duel (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        challenger_id INTEGER NOT NULL,
        opponent_id INTEGER NOT NULL,
        winner_id INTEGER,
        mute_minutes INTEGER DEFAULT 30,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS Roulette (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        participants TEXT,
        loser_id INTEGER,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS TranslatorLog (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        trigger_word TEXT,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS MuteLog (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        reason TEXT,
        muted_until TEXT,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS MessageReaction (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        from_user_id INTEGER NOT NULL,
        to_user_id INTEGER,
        emoji TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS MonthlyAward (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        year INTEGER NOT NULL,
        month INTEGER NOT NULL,
        award_type TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        value TEXT,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (chat_id) REFERENCES Chat(chat_id)
    );

    CREATE TABLE IF NOT EXISTS MessageAuthor (
        chat_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        PRIMARY KEY (chat_id, message_id)
    );

    CREATE TABLE IF NOT EXISTS Feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        chat_id INTEGER NOT NULL,
        username TEXT,
        category TEXT NOT NULL,
        text TEXT,
        status TEXT NOT NULL DEFAULT 'open',
        created_at TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS BlackjackProfile (
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        balance INTEGER NOT NULL DEFAULT 5000,
        total_games INTEGER NOT NULL DEFAULT 0,
        wins INTEGER NOT NULL DEFAULT 0,
        losses INTEGER NOT NULL DEFAULT 0,
        draws INTEGER NOT NULL DEFAULT 0,
        max_balance INTEGER NOT NULL DEFAULT 5000,
        last_weekly TEXT,
        received_start BOOLEAN NOT NULL DEFAULT TRUE,
        UNIQUE(chat_id, user_id)
    );

    CREATE TABLE IF NOT EXISTS RouletteActiveGame (
        chat_id INTEGER PRIMARY KEY,
        msg_id INTEGER NOT NULL,
        phase TEXT NOT NULL DEFAULT 'collecting',
        players TEXT NOT NULL DEFAULT '[]',
        play_order TEXT NOT NULL DEFAULT '[]',
        bullet_pos INTEGER NOT NULL DEFAULT 0,
        shot_count INTEGER NOT NULL DEFAULT 0,
        current_idx INTEGER NOT NULL DEFAULT 0,
        results TEXT NOT NULL DEFAULT '[]',
        loser_id INTEGER,
        created_at TEXT DEFAULT (datetime('now'))
    );
    """)
