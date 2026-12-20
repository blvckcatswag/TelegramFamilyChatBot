"""Chat-wide outage reminders. Claim before sending to prevent duplicate delivery."""
import logging
import math
from datetime import datetime, timedelta
from uuid import uuid4

from app.db.database import get_db

logger = logging.getLogger(__name__)


async def muted_cities(chat):
    db = await get_db()
    return {row["city"] for row in await db.fetch(
        "SELECT city FROM ElectricityMute WHERE chat_id=$1", chat)}


async def set_muted(chat, city, muted):
    db = await get_db()
    if muted:
        await db.execute("INSERT INTO ElectricityMute(chat_id,city) VALUES ($1,$2) "
                         "ON CONFLICT DO NOTHING", chat, city)
    else:
        await db.execute("DELETE FROM ElectricityMute WHERE chat_id=$1 AND city=$2", chat, city)


def upcoming(data, now):
    from app.services.electricity import parse_time

    group = data["group"]
    operator = data["operator"]
    age = now.timestamp() - parse_time(operator["updated_at"]).timestamp()
    if (data.get("demo") or operator["stale"] or not 0 <= age <= 2700
            or group.get("plan_status") != "applies"
            or group.get("class") == "emergency" or group.get("state") == "unknown"):
        return
    slots = (group.get("today") or []) + (group.get("tomorrow") or [])
    periods = sorted((parse_time(s["start"]), parse_time(s["end"]))
                     for s in slots if s["kind"] == "off")
    merged: list[tuple[datetime, datetime]] = []
    for start, end in periods:
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    for start, end in merged:
        seconds = start.timestamp() - now.timestamp()
        if 0 < seconds <= timedelta(minutes=30).total_seconds():
            return start, end, math.ceil(seconds / 60)


async def claim(chat, city, line, start):
    db = await get_db()
    token = uuid4().hex
    # One durable winner even if two workers see the same slot.
    await db.execute(
        """INSERT INTO ElectricityAlert(chat_id,city,line,starts,token)
           VALUES ($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING""",
        chat, city, line, int(start.timestamp()), token)
    return token == await db.fetchval(
        """SELECT token FROM ElectricityAlert
           WHERE chat_id=$1 AND city=$2 AND line=$3 AND starts=$4""",
        chat, city, line, int(start.timestamp()))


async def changes(chat, key, line, data, now, *, seed=False):
    """Store one normalized schedule per date, independent of countdown and current state."""
    from app.services.electricity import parse_time

    group = data["group"]
    operator = data["operator"]
    age = now.timestamp() - parse_time(operator["updated_at"]).timestamp()
    if (data.get("demo") or operator["stale"] or not 0 <= age <= 2700
            or group.get("class") == "emergency" or group.get("state") == "unknown"
            or group.get("plan_status") != "applies"):
        return []
    db = await get_db()
    updates = []
    for offset, field in enumerate(("today", "tomorrow")):
        day = now.date() + timedelta(days=offset)
        slots = group.get(field)
        if not slots:
            continue
        intervals = []
        for slot in slots:
            start, end = parse_time(slot["start"]), parse_time(slot["end"])
            if start.date() != day or end <= start or slot["kind"] not in ("off", "maybe", "on"):
                break
            if slot["kind"] == "off":
                intervals.append((start, end))
        else:
            merged: list[tuple[datetime, datetime]] = []
            for start, end in sorted(intervals):
                if merged and start <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
                else:
                    merged.append((start, end))
            current = [f"{a:%H:%M}–{b:%H:%M}" for a, b in merged]
            value = ",".join(current)
            args = (chat, key, line, day.isoformat())
            await db.execute(
                """INSERT INTO ElectricityPlan(chat_id,city,line,day,periods)
                   VALUES ($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING""", *args, value)
            if seed:
                continue
            old = await db.fetchval(
                """SELECT periods FROM ElectricityPlan
                   WHERE chat_id=$1 AND city=$2 AND line=$3 AND day=$4""", *args)
            if old is None or old == value:
                continue
            token = uuid4().hex
            await db.execute(
                """UPDATE ElectricityPlan SET periods=$5, token=$6
                   WHERE chat_id=$1 AND city=$2 AND line=$3 AND day=$4 AND periods=$7""",
                *args, value, token, old)
            if token != await db.fetchval(
                    """SELECT token FROM ElectricityPlan
                       WHERE chat_id=$1 AND city=$2 AND line=$3 AND day=$4""", *args):
                continue
            previous = old.split(",") if old else []
            removed = ", ".join(p for p in previous if p not in current)
            added = ", ".join(p for p in current if p not in previous)
            if added or removed:
                updates.append(f"{day:%d.%m} · {removed or 'добавлено'} → {added or 'отменено'}")
    return updates


async def notify(bot, chat, candidates, now):
    messages = []
    updates = []
    muted = await muted_cities(chat)
    for key, city, line, data in candidates:
        try:
            delta = await changes(chat, key, line, data, now)
            event = upcoming(data, now)
        except (ValueError, TypeError, KeyError, AttributeError):
            logger.warning("Invalid outage schedule for %s", key)
            continue
        if key in muted:
            continue
        label = f"{city} · {line}"
        update = "\n".join(delta)
        if event:
            start, end, minutes = event
            if await claim(chat, key, line, start):
                reminder = f"через {minutes} мин. ({start:%H:%M}–{end:%H:%M})"
                if update:
                    update += "\nОтключение " + reminder
                else:
                    messages.append(f"{label} — {reminder}")
        if update:
            updates.append(f"{label}\n{update}")
    blocks = []
    if updates:
        blocks.append("🔄 ОБНОВЛЕНИЕ ГРАФИКА\n" + "\n".join(updates))
    if messages:
        blocks.append("⚠️ Плановое отключение света\n" + "\n".join(messages))
    if blocks:
        await bot.send_message(chat, "\n\n".join(blocks))
