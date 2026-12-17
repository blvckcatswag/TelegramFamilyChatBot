"""Personal electricity schedules, scoped to a user and chat."""
import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import aiohttp
from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.database import get_db

router = Router(name="electricity")
KYIV = ZoneInfo("Europe/Kyiv")
API = "https://svitlopulse.andrewboyko.name/api/v1"
CITIES = {
    "od": ("Одесса", "dtek-oem", "3.1"),
    "ok": ("Ахтырка", "sumyoblenergo", "5.1"),
    "pl": ("Полтава", "poltavaoblenergo", "1.1"),
}
LINES = [f"{n}.{part}" for n in range(1, 7) for part in (1, 2)]
STATUS = {"on": "🟢 Свет есть", "off": "🔴 Света нет",
          "maybe": "🟡 Возможно отключение", "unknown": "⚪ Нет данных"}


def parse_time(value):
    return datetime.fromisoformat(value).astimezone(KYIV)


def describe(data, now):
    group = data["group"]
    operator = data["operator"]
    age = now - parse_time(operator["updated_at"])
    if data.get("demo") or operator["stale"] or not timedelta() <= age <= timedelta(minutes=45):
        return "⚪ Нет свежих данных"
    if group.get("class") == "emergency":
        return "⚠️ Аварийные отключения, график может не действовать"
    rows = [STATUS.get(group["state"], STATUS["unknown"])]
    if group.get("next_at"):
        change = parse_time(group["next_at"])
        minutes = int((change - now).total_seconds() // 60)
        if minutes >= 0:
            label = STATUS.get(group.get("next_state"), STATUS["unknown"])
            rows.append(f"{change:%H:%M} · {label} (через {minutes // 60} ч {minutes % 60} мин)")
    for kind, title in (("off", "Без света"), ("maybe", "Возможны отключения")):
        periods = []
        for slot in group.get("today") or []:
            if slot["kind"] != kind:
                continue
            start, end = map(parse_time, (slot["start"], slot["end"]))
            if start.date() != now.date():
                continue
            if periods and periods[-1][1] == start:
                periods[-1] = (periods[-1][0], end)
            else:
                periods.append((start, end))
        if periods:
            rows.append(title + ": " + ", ".join(f"{a:%H:%M}–{b:%H:%M}" for a, b in periods))
    return "\n".join(rows)


async def fetch(session, path):
    async with session.get(API + path) as response:
        response.raise_for_status()
        return await response.json()


async def schedule(session, operator, line, now):
    try:
        data = await fetch(session, f"/groups/{operator}/{line}")
        if data["group"]["key"] == f"{operator}:{line}":
            return describe(data, now)
    except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return "⚪ График недоступен"


async def save(chat, user, city, line):
    db = await get_db()
    await db.execute(
        """INSERT INTO ElectricityLine(chat_id,user_id,city,line) VALUES ($1,$2,$3,$4)
           ON CONFLICT(chat_id,user_id,city) DO UPDATE SET line=excluded.line""",
        chat, user, city, line,
    )


async def show(message, user):
    db = await get_db()
    saved = await db.fetch(
        "SELECT city,line FROM ElectricityLine WHERE chat_id=$1 AND user_id=$2",
        message.chat.id, user,
    )
    choices = {row["city"]: row["line"] for row in saved}
    now = datetime.now(KYIV)
    rows = [f"⚡ По графику · {now:%d.%m %H:%M} (Киев)"]
    kb = InlineKeyboardBuilder()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
        try:
            summary = await fetch(session, "/summary")
            live = isinstance(summary, dict) and summary.get("demo") is False
        except (aiohttp.ClientError, TimeoutError, ValueError):
            live = False
        if live:
            results = await asyncio.gather(*(
                schedule(session, op, choices.get(key, default), now)
                for key, (_, op, default) in CITIES.items()
            ))
        else:
            results = ["⚪ Нет подтверждённых данных"] * len(CITIES)
    for (key, (city, _, default)), result in zip(CITIES.items(), results):
        note = "" if key in choices else {"ok": " (уточните)", "pl": " (пример)"}.get(key, "")
        rows.append(f"{city} · {choices.get(key, default)}{note}\n{result}")
        kb.button(text=city, callback_data=f"sv:{key}")
    kb.button(text="Ахтырка · проверить адрес", url="https://sumy.energy-ua.info/grafik/Охтирка/Київська/96-132")
    kb.adjust(3, 1)
    rows.append("Источник: SvitloPulse. Фактические отключения могут отличаться.\n"
                "Выберите город, чтобы сохранить свою линию в этом чате.")
    await message.answer("\n\n".join(rows), reply_markup=kb.as_markup())


@router.message(Command("bot_svet"))
@router.message(F.text.casefold().in_({"⚡ свет", "бот свет", "бот світло", "bot svet"}))
async def svet(message: Message, command: CommandObject | None = None):
    if command and command.args:
        args = command.args.lower().split()
        city = next((k for k, (name, _, _) in CITIES.items() if name.lower() == args[0]), None) if args else None
        if len(args) != 2 or not city or args[1] not in LINES:
            await message.answer("Пример: /bot_svet Одесса 3.1. Города: Одесса, Ахтырка, Полтава.")
            return
        await save(message.chat.id, message.from_user.id, city, args[1])
    await show(message, message.from_user.id)


@router.callback_query(F.data.startswith("sv:"))
async def choose(callback: CallbackQuery):
    _, city, *args = callback.data.split(":")
    if city not in CITIES or (args and args[0] not in LINES):
        await callback.answer("Неизвестная линия")
        return
    if args:
        await save(callback.message.chat.id, callback.from_user.id, city, args[0])
        await callback.answer("Линия сохранена")
        await show(callback.message, callback.from_user.id)
        return
    await callback.answer()
    kb = InlineKeyboardBuilder()
    for line in LINES:
        kb.button(text=line, callback_data=f"sv:{city}:{line}")
    await callback.message.answer(f"{CITIES[city][0]} · выберите свою линию",
                                  reply_markup=kb.adjust(4).as_markup())
