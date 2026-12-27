"""Chat-wide outage reminders. Claim before sending to prevent duplicate delivery."""
import logging
import math
from datetime import datetime, timedelta
from time import time_ns
from uuid import uuid4

from app.db.database import get_db
from app.db.repositories.locales import delivery_locale
from app.i18n import language, tr
from app.services.electricity_catalog import CITIES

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
                """INSERT INTO ElectricityPlan(chat_id,city,line,day,periods,revision_ns)
                   VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT DO NOTHING""", *args, value, time_ns())
            if seed:
                continue
            old = await db.fetchval(
                """SELECT periods FROM ElectricityPlan
                   WHERE chat_id=$1 AND city=$2 AND line=$3 AND day=$4""", *args)
            if old is None or old == value:
                continue
            token = uuid4().hex
            await db.execute(
                """UPDATE ElectricityPlan SET periods=$5, token=$6, revision_ns=$8
                   WHERE chat_id=$1 AND city=$2 AND line=$3 AND day=$4 AND periods=$7""",
                *args, value, token, old, time_ns())
            if token != await db.fetchval(
                    """SELECT token FROM ElectricityPlan
                       WHERE chat_id=$1 AND city=$2 AND line=$3 AND day=$4""", *args):
                continue
            previous = old.split(",") if old else []
            removed = ", ".join(p for p in previous if p not in current)
            added = ", ".join(p for p in current if p not in previous)
            if added or removed:
                updates.append(f"{day:%d.%m} · {removed or tr('electricity.added')} → {added or tr('electricity.removed')}")
    return updates


async def recipients(chat):
    db = await get_db()
    rows = await db.fetch(
        """SELECT q.city,q.line,q.changes,q.warning,w.user_id,
                  w.changes AS personal_changes,w.warning AS personal_warning,
                  (c.chat_id IS NULL OR (c.is_active AND NOT c.is_banned)) AS allowed
           FROM ElectricityQueue q LEFT JOIN ElectricityWatch w USING(chat_id,city,line)
           LEFT JOIN Chat c ON c.chat_id=w.user_id
           WHERE q.chat_id=$1""", chat)
    targets: dict[int, dict] = {chat: {}}
    for row in rows:
        pair = row["city"], row["line"]
        group = row["changes"], row["warning"]
        targets[chat][pair] = group
        if row["user_id"] and row["allowed"]:
            modes = row["personal_changes"], row["personal_warning"]
            flags = tuple(mode == 1 or (mode == 2 and not enabled)
                          for mode, enabled in zip(modes, group))
            if any(flags):
                targets.setdefault(row["user_id"], {})[pair] = flags
    return targets


async def notify(bot, chat, candidates, now):
    if chat > 0:
        muted = await muted_cities(chat)
        flags = {(key, line): (key not in muted, key not in muted)
                 for key, _, line, _ in candidates}
        await _deliver(bot, chat, candidates, now, flags)
        return
    targets = await recipients(chat)
    group_flags = targets.pop(chat)
    for target, flags in targets.items():
        try:
            await _deliver(bot, target, candidates, now, flags)
        except Exception:
            logger.exception("Не удалось отправить личное оповещение о свете")
    await _deliver(bot, chat, candidates, now, group_flags)


async def _deliver(bot, chat, candidates, now, flags):
    with language(await delivery_locale(chat)):
        await _send_alerts(bot, chat, candidates, now, flags)


async def _send_alerts(bot, chat, candidates, now, flags):
    messages = []
    updates = []
    for key, city, line, data in candidates:
        if (key, line) not in flags:
            continue
        changed, warning = flags[key, line]
        try:
            delta = await changes(chat, key, line, data, now, seed=chat > 0 and not changed)
            event = upcoming(data, now) if warning else None
        except (ValueError, TypeError, KeyError, AttributeError):
            logger.warning("Invalid outage schedule for %s", key)
            continue
        city = tr(CITIES[key][0]) if key in CITIES else city
        label = f"{city} · {line}"
        update = "\n".join(delta) if changed else ""
        if event:
            start, end, minutes = event
            if await claim(chat, key, line, start):
                reminder = tr("electricity_alerts.deliver", minutes=minutes, start=start, end=end)
                if update:
                    update += tr("electricity_alerts.deliver_2") + reminder
                else:
                    messages.append(f"{label} — {reminder}")
        if update:
            updates.append(f"{label}\n{update}")
    blocks = []
    if updates:
        blocks.append(tr("electricity_alerts.deliver_3") + "\n".join(updates))
    if messages:
        blocks.append(tr("electricity_alerts.deliver_4") + "\n".join(messages))
    if blocks:
        text = "\n\n".join(blocks)
        while len(text) > 4000:
            end = text.rfind("\n", 1, 4000)
            if end == -1:
                end = 4000
            await bot.send_message(chat, text[:end])
            text = text[end:].lstrip("\n")
        await bot.send_message(chat, text)
