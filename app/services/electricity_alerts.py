"""Chat-wide outage reminders. Claim before sending to prevent duplicate delivery."""
import logging
import math
from datetime import timedelta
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
    merged = []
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


async def notify(bot, chat, candidates, now):
    messages = []
    muted = await muted_cities(chat)
    for key, city, line, data in candidates:
        if key in muted:
            continue
        try:
            event = upcoming(data, now)
        except (ValueError, TypeError, KeyError, AttributeError):
            logger.warning("Invalid outage schedule for %s", key)
            continue
        if not event:
            continue
        start, end, minutes = event
        if await claim(chat, key, line, start):
            messages.append(f"{city} · {line} — через {minutes} мин. ({start:%H:%M}–{end:%H:%M})")
    if messages:
        await bot.send_message(chat, "⚠️ Плановое отключение света\n" + "\n".join(messages))
