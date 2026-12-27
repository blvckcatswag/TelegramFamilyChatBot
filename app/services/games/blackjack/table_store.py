from app.i18n import tr
import json
import time
from dataclasses import asdict

from app.db import database
from app.db.repositories import blackjack_history
from app.db.repositories.blackjack import hold, settle
from .engine import SplitHands
from .receipt import table_round
from .service import InvalidMove
from .table import Seat, Table


def load(state):
    data = json.loads(state)
    for player in data["players"]:
        if player.get("split"):
            player["split"]["hands"] = player["hands"]
            player["split"] = SplitHands(**player["split"])
    data["players"] = [Seat(**p) for p in data["players"]]
    return Table(**data)


def snapshot(table):
    # Сравнение state в displayed должно работать и для старых карточек без поля split.
    data = asdict(table)
    for player in data["players"]:
        if player["moves"] is None:
            del player["moves"]
        if player["split"]:
            if player["split"]["moves"] is None:
                del player["split"]["moves"]
            del player["split"]["hands"]
        else:
            del player["split"]
    return data


async def change(chat, mid, version, action, uid=0, name="", stake=0, *, replacement_mid=None):
    db = await database.get_db()
    async with db.transaction() as conn:
        if action == "create":
            await conn.execute(
                """INSERT INTO BlackjackTable VALUES ($1,'',0,0)
                   ON CONFLICT DO NOTHING""", chat,
            )
        state = await conn.fetchval(
            "SELECT state FROM BlackjackTable WHERE chat_id=$1" +
            (" FOR UPDATE" if db.is_postgres else ""), chat,
        )
        now = int(time.time())
        old = load(state) if state else None
        if action == "create":
            if old and old.phase != "closed":
                raise InvalidMove(tr("games.blackjack.table_handlers.table_click_2"))
            table = Table(mid, uid, now + 60, version=old.version + 1 if old else 1, fresh_lobby=True)
        else:
            if (not old or old.mid != mid or old.version != version or
                    action != "timeout" and now >= old.deadline):
                raise InvalidMove(tr("games.blackjack.table_store.stale"))
            table = load(state)
            if action == "replace":
                table.mid = replacement_mid
                table.version += 1
            else:
                enabled = True
                if old.phase == "lobby" and action in ("start", "timeout"):
                    setting = await conn.fetchval(
                        "SELECT games_enabled FROM Settings WHERE chat_id=$1" +
                        (" FOR SHARE" if db.is_postgres else ""), chat,
                    )
                    enabled = setting is None or bool(setting)
                table.move(action, uid, name, now, stake, games_enabled=enabled)
                await apply_changes(conn, db.is_postgres, chat, old, table)
        await conn.execute(
            """UPDATE BlackjackTable SET state=$1, deadline=$2, dirty=1 WHERE chat_id=$3""",
            json.dumps(snapshot(table)), table.deadline, chat,
        )
        return table


async def apply_changes(conn, postgres, chat, old, table):
    before = {p.uid: p.stake for p in old.players} if old.phase in ("lobby", "play") else {}
    after = {p.uid: p for p in table.players} if table.phase != "closed" else {}
    round_id = None
    for uid in sorted(before.keys() | after.keys()):
        player = after.get(uid)
        amount = (player.stake if player else 0) - before.get(uid, 0)
        if amount:
            if uid not in before:
                await conn.execute(
                    """INSERT INTO BlackjackProfile(chat_id,user_id)
                       VALUES ($1,$2) ON CONFLICT DO NOTHING""", chat, uid,
                )
            if not await hold(conn, chat, uid, amount):
                raise InvalidMove(tr("games.blackjack.table_store.insufficient"))
        if table.phase == "result" and player:
            outcomes = player.split.outcomes if player.split else player.outcome
            balance = await settle(conn, postgres, chat, uid, player.delta, outcomes, player.stake)
            data = table_round(table, player)
            # Номер первой записи общий для стола. Навигация использует личный id.
            if round_id is not None:
                data["round_id"] = round_id
            entry_id = await blackjack_history.record(conn, chat, uid, data, balance, player.delta)
            if round_id is None:
                round_id = entry_id
            table.wins[str(uid)] = await conn.fetchval(
                "SELECT wins FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2", chat, uid
            )


async def lookup(chat):
    db = await database.get_db()
    state = await db.fetchval("SELECT state FROM BlackjackTable WHERE chat_id=$1", chat)
    return load(state) if state else None


async def pending():
    db = await database.get_db()
    return await db.fetch(
        "SELECT chat_id,state,dirty FROM BlackjackTable WHERE dirty=1 OR (deadline>0 AND deadline<=$1)",
        int(time.time()),
    )


async def current(chat, state):
    db = await database.get_db()
    return await db.fetchval(
        "SELECT dirty FROM BlackjackTable WHERE chat_id=$1 AND state=$2", chat, state,
    )


async def displayed(chat, table, *, missing=False):
    db = await database.get_db()
    if table.display_window and not missing:
        deadline = int(time.time()) + table.display_window
        await db.execute(
            """UPDATE BlackjackTable SET dirty=0, state=$1, deadline=$2
               WHERE chat_id=$3 AND state=$4 AND dirty=1""",
            json.dumps({**snapshot(table), "deadline": deadline, "fresh_lobby": False}),
            deadline, chat, json.dumps(snapshot(table)),
        )
        return
    await db.execute(
        "UPDATE BlackjackTable SET dirty=0 WHERE chat_id=$1 AND state=$2",
        chat, json.dumps(snapshot(table)),
    )
