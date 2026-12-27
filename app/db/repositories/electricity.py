"""Общие очереди, привязки участников и однократный перенос старых карточек."""
from contextlib import asynccontextmanager, nullcontext
from secrets import token_hex

from app.db.database import get_db
from app.services.electricity_catalog import CITIES, FAMILY_CITIES, available_lines

PERSON_LIMIT = 3
CHAT_LIMIT = 20
PINNED = "db.repositories.electricity.pinned"
DELETED = "db.repositories.electricity.deleted"
UNPINNED = "db.repositories.electricity.unpinned"
UPDATED = "db.repositories.electricity.updated"
PERSONAL = "db.repositories.electricity.personal"
STALE = "db.repositories.electricity.stale"


async def _create(conn, chat, city, line, *, shared=False):
    muted = await conn.fetchval(
        "SELECT 1 FROM ElectricityMute WHERE chat_id=$1 AND city=$2", chat, city)
    await conn.execute(
        """INSERT INTO ElectricityQueue(chat_id,city,line,version,changes,warning,shared)
           VALUES ($1,$2,$3,$4,$5,$5,$6)""", chat, city, line, token_hex(8), int(not muted), int(shared))


async def migrate_legacy(db):
    async with db.transaction() as conn:
        token = token_hex(16)
        await conn.execute("INSERT INTO ElectricityMigration VALUES (1,$1) ON CONFLICT DO NOTHING", token)
        if token != await conn.fetchval("SELECT token FROM ElectricityMigration WHERE singleton=1"):
            return
        family = await conn.fetchval("SELECT chat_id FROM ElectricityFamily")
        cards = {row["chat_id"]: row["user_id"] for row in await conn.fetch(
            "SELECT chat_id,user_id FROM ElectricityCard WHERE chat_id<0")}
        if family is not None:
            cards.setdefault(family, 0)
        for chat, user in cards.items():
            choices = {city: (CITIES[city][2], 0) for city in FAMILY_CITIES} if chat == family else {}
            for row in await conn.fetch(
                """SELECT * FROM ElectricityLine WHERE chat_id=$1 AND user_id IN ($2,$3)
                   ORDER BY user_id,city""", chat, user, 0 if chat == family else user,
            ):
                city, line = row["city"], row["line"]
                if city in CITIES and line in available_lines(city):
                    choices[city] = (line, row["user_id"])
            assigned = 0
            for city, (line, author) in choices.items():
                if not line:
                    continue
                shared = author <= 0 or assigned >= PERSON_LIMIT
                await _create(conn, chat, city, line, shared=shared)
                if not shared:
                    await conn.execute(
                        """INSERT INTO ElectricityWatch(chat_id,city,line,user_id)
                           VALUES ($1,$2,$3,$4)""", chat, city, line, author)
                    assigned += 1


@asynccontextmanager
async def _write(chat):
    db = await get_db()
    # SQLite :memory: использует одно соединение даже для параллельных транзакций.
    async with nullcontext() if db.is_postgres else db.electricity_lock, db.transaction() as conn:
        if db.is_postgres:
            await conn.fetchval("SELECT chat_id FROM Chat WHERE chat_id=$1 FOR UPDATE", chat)
        # UPSERT блокирует запись группы и при отсутствии Chat в старой базе.
        await conn.execute(
            """INSERT INTO ElectricityBoard(chat_id) VALUES ($1)
               ON CONFLICT(chat_id) DO UPDATE SET page=ElectricityBoard.page""", chat)
        yield conn


async def queues(chat, user=0):
    db = await get_db()
    return await db.fetch(
        """SELECT q.*,w.user_id,w.changes AS personal_changes,w.warning AS personal_warning
           FROM ElectricityQueue q LEFT JOIN ElectricityWatch w
           ON w.chat_id=q.chat_id AND w.city=q.city AND w.line=q.line AND w.user_id=$2
           WHERE q.chat_id=$1 ORDER BY q.city,q.line""", chat, user)


async def pin(chat, user, city, line, *, version=None):
    if city not in CITIES or line not in available_lines(city) or user <= 0:
        return "db.repositories.electricity.pin"
    async with _write(chat) as conn:
        mine = await conn.fetch(
            "SELECT city,line FROM ElectricityWatch WHERE chat_id=$1 AND user_id=$2", chat, user)
        if any(row["city"] == city and row["line"] == line for row in mine):
            return "db.repositories.electricity.pin_2"
        if len(mine) >= PERSON_LIMIT:
            return "db.repositories.electricity.pin_3"
        args = (chat, city, line)
        current = await conn.fetchval(
            "SELECT version FROM ElectricityQueue WHERE chat_id=$1 AND city=$2 AND line=$3", *args)
        if version and current != version:
            return STALE
        if not current:
            if await conn.fetchval("SELECT COUNT(*) FROM ElectricityQueue WHERE chat_id=$1", chat) >= CHAT_LIMIT:
                return "db.repositories.electricity.pin_4"
            await _create(conn, *args)
        else:
            await conn.execute(
                "UPDATE ElectricityQueue SET version=$4 WHERE chat_id=$1 AND city=$2 AND line=$3",
                *args, token_hex(8))
        await conn.execute(
            "INSERT INTO ElectricityWatch(chat_id,city,line,user_id) VALUES ($1,$2,$3,$4)", *args, user)
    return PINNED


async def _detach(conn, chat, user, city, line):
    args = (chat, city, line)
    await conn.execute(
        "DELETE FROM ElectricityWatch WHERE chat_id=$1 AND city=$2 AND line=$3 AND user_id=$4",
        *args, user)
    if await conn.fetchval(
        """SELECT 1 FROM ElectricityWatch WHERE chat_id=$1 AND city=$2 AND line=$3
           UNION ALL SELECT 1 FROM ElectricityQueue WHERE chat_id=$1 AND city=$2 AND line=$3 AND shared=1""", *args
    ):
        await conn.execute("UPDATE ElectricityQueue SET version=$4 WHERE chat_id=$1 AND city=$2 AND line=$3",
                           *args, token_hex(8))
    else:
        await conn.execute("DELETE FROM ElectricityQueue WHERE chat_id=$1 AND city=$2 AND line=$3", *args)


async def leave(chat, user):
    async with _write(chat) as conn:
        rows = await conn.fetch(
            "SELECT city,line FROM ElectricityWatch WHERE chat_id=$1 AND user_id=$2", chat, user)
        for row in rows:
            await _detach(conn, chat, user, row["city"], row["line"])
        return bool(rows)


async def owner(chat, user, conn=None):
    db = conn or await get_db()
    return bool(await db.fetchval(
        """SELECT 1 FROM "User" WHERE chat_id=$1 AND user_id=$2 AND role='owner'""", chat, user))


async def started(user):
    db = await get_db()
    await db.execute("INSERT INTO ElectricityStarted VALUES ($1) ON CONFLICT DO NOTHING", user)


async def _sync_personal_plans(conn, chat, city, line, *, user=0, destination=0):
    # До смены режима копируем уже объявленный график для включаемого участника
    # или для всех условных подписчиков. При слиянии приоритет у настроек нового чата.
    # Активным подписчикам других групп или личной карточки сохраняем их собственную точку отсчёта.
    await conn.execute(
        """INSERT INTO ElectricityPlan(chat_id,city,line,day,periods,revision_ns)
           SELECT w.user_id,p.city,p.line,p.day,p.periods,p.revision_ns
           FROM ElectricityPlan p JOIN ElectricityWatch w USING(chat_id,city,line)
           WHERE p.chat_id=$1 AND p.city=$2 AND p.line=$3
             AND ((CAST($4 AS BIGINT)=0 AND w.changes=2) OR w.user_id=$4)
             AND NOT EXISTS (
                SELECT 1 FROM ElectricityWatch dest
                WHERE dest.chat_id=$5 AND dest.city=$2 AND dest.line=$3 AND dest.user_id=w.user_id)
             AND NOT EXISTS (
                SELECT 1 FROM ElectricityWatch x JOIN ElectricityQueue q USING(chat_id,city,line)
                LEFT JOIN Chat c ON c.chat_id=x.chat_id
                WHERE x.user_id=w.user_id AND x.city=$2 AND x.line=$3
                AND (c.chat_id IS NULL OR (c.is_active AND NOT c.is_banned))
                AND (x.changes=1 OR (x.changes=2 AND q.changes=0)))
             AND NOT EXISTS (
                SELECT 1 FROM ElectricityLine l JOIN ElectricityCard k USING(chat_id,user_id)
                LEFT JOIN ElectricityMute m USING(chat_id,city)
                WHERE l.chat_id=w.user_id AND l.city=$2 AND l.line=$3 AND m.city IS NULL)
           ON CONFLICT(chat_id,city,line,day) DO UPDATE
              SET periods=excluded.periods,token=NULL,revision_ns=excluded.revision_ns
              WHERE excluded.revision_ns>ElectricityPlan.revision_ns""",
        chat, city, line, user, destination)


async def modify(chat, user, version, action):
    async with _write(chat) as conn:
        row = await conn.fetchrow("SELECT * FROM ElectricityQueue WHERE chat_id=$1 AND version=$2",
                                  chat, version)
        if not row:
            return STALE
        args = (chat, row["city"], row["line"])
        if action in ("delete", "changes0", "changes1", "warning0", "warning1"):
            if not await owner(chat, user, conn):
                return "db.repositories.electricity.modify"
            if action == "delete":
                await conn.execute("DELETE FROM ElectricityQueue WHERE version=$1", version)
                return DELETED
            if action == "changes0" and row["changes"]:
                await _sync_personal_plans(conn, *args)
            await conn.execute(
                f"UPDATE ElectricityQueue SET {action[:-1]}=$2,version=$3 WHERE version=$1",
                version, int(action[-1]), token_hex(8))
            return UPDATED
        if not await conn.fetchval(
            "SELECT 1 FROM ElectricityWatch WHERE chat_id=$1 AND city=$2 AND line=$3 AND user_id=$4",
            *args, user,
        ):
            return "db.repositories.electricity.modify_2"
        if action == "unpin":
            await _detach(conn, chat, user, *args[1:])
            return UNPINNED
        if action not in {f"my{field}{mode}" for field in ("changes", "warning") for mode in range(3)}:
            return STALE
        if action[-1] != "0" and not await conn.fetchval(
            "SELECT 1 FROM ElectricityStarted WHERE user_id=$1", user
        ):
            return "db.repositories.electricity.modify_3"
        if action == "mychanges1" or (action == "mychanges2" and not row["changes"]):
            await _sync_personal_plans(conn, *args, user=user)
        await conn.execute(
            f"""UPDATE ElectricityWatch SET {action[2:-1]}=$5
                WHERE chat_id=$1 AND city=$2 AND line=$3 AND user_id=$4""", *args, user, int(action[-1]))
        return PERSONAL


async def merge_chats(conn, old, new):
    overlaps = await conn.fetch(
        """SELECT src.city,src.line,src.shared,src.changes,src.warning,
                  dest.shared AS new_shared,dest.changes AS new_changes,dest.warning AS new_warning
           FROM ElectricityQueue src JOIN ElectricityQueue dest USING(city,line)
           WHERE src.chat_id=$1 AND dest.chat_id=$2""", old, new)
    # До переноса истории используем график именно той группы, где участники видели обновления.
    for row in overlaps:
        if row["changes"] and not row["new_changes"]:
            await _sync_personal_plans(conn, old, row["city"], row["line"], destination=new)
        elif row["new_changes"] and not row["changes"]:
            await _sync_personal_plans(conn, new, row["city"], row["line"])

    # Сохраняем карточку, страницу и историю уже работающего нового чата при совпадении ключей.
    keys = {
        "ElectricityBoard": (), "ElectricityCard": (), "ElectricityFamily": (),
        "ElectricityLine": ("user_id", "city"), "ElectricityMute": ("city",),
        "ElectricityAlert": ("city", "line", "starts"), "ElectricityPlan": ("city", "line", "day"),
    }
    for table, fields in keys.items():
        match = "".join(f" AND dest.{field}={table}.{field}" for field in fields)
        await conn.execute(
            f"""DELETE FROM {table} WHERE chat_id=$1 AND EXISTS (
                SELECT 1 FROM {table} dest WHERE dest.chat_id=$2{match})""", old, new)
        await conn.execute(f"UPDATE {table} SET chat_id=$2 WHERE chat_id=$1", old, new)

    for row in overlaps:
        city, line = row["city"], row["line"]
        # Не включаем отключённые уведомления. При совпадении пользователя остаётся его новый выбор.
        await conn.execute(
            """UPDATE ElectricityQueue SET shared=$4,changes=$5,warning=$6,version=$7
               WHERE chat_id=$1 AND city=$2 AND line=$3""",
            new, city, line, max(row["shared"], row["new_shared"]),
            min(row["changes"], row["new_changes"]), min(row["warning"], row["new_warning"]), token_hex(8))
        await conn.execute(
            """INSERT INTO ElectricityWatch(chat_id,city,line,user_id,changes,warning)
               SELECT $2,city,line,user_id,changes,warning FROM ElectricityWatch
               WHERE chat_id=$1 AND city=$3 AND line=$4 ON CONFLICT DO NOTHING""", old, new, city, line)
        await conn.execute("DELETE FROM ElectricityQueue WHERE chat_id=$1 AND city=$2 AND line=$3",
                           old, city, line)
    # Для остальных очередей привязки переходят вместе с ключом через ON UPDATE CASCADE.
    await conn.execute("UPDATE ElectricityQueue SET chat_id=$2 WHERE chat_id=$1", old, new)
