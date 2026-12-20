"""Personal electricity schedules, scoped to a user and chat."""
import asyncio
import logging
from weakref import WeakValueDictionary

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import aiohttp
from app.texts.core import BUTTON_UNAVAILABLE
from app.utils.helpers import accessible_message
from app.bot.keyboards.labels import ELECTRICITY
from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.database import get_db
from app.services.kolybude import REGIONS, queue_schedule
from app.services.electricity_alerts import changes, muted_cities, notify, set_muted

router = Router(name="electricity")
KYIV = ZoneInfo("Europe/Kyiv")
API = "https://svitlopulse.andrewboyko.name/api/v1"
CITIES = {
    "od": ("Одесса", "dtek-oem", "3.1"),
    "ok": ("Ахтырка", "sumyoblenergo", "5.1"),
    "pl": ("Полтава", "poltavaoblenergo", None),
}
LINES = [f"{n}.{part}" for n in range(1, 7) for part in (1, 2)]
STATUS = {"on": "🟢 Свет есть", "off": "🔴 Света нет",
          "maybe": "🟡 Возможно отключение", "unknown": "⚪ Нет данных"}


def parse_time(value):
    return datetime.fromisoformat(value).astimezone(KYIV)


def duration(minutes):
    hours, rest = divmod(minutes, 60)
    return f"{hours} ч {rest} мин" if rest else f"{hours} ч"


def daily_totals(group, now):
    """Count each Kyiv minute once, with confirmed outages taking precedence."""
    slots = group.get("today")
    if (group.get("plan_status") != "applies" or not slots
            or group.get("state") == "unknown"):
        return None
    midnight = now.astimezone(KYIV).replace(hour=0, minute=0, second=0, microsecond=0)
    origin = int(midnight.timestamp())
    size = (int((midnight + timedelta(days=1)).timestamp()) - origin) // 60
    kinds = {"on": 0, "maybe": 1, "off": 2}
    minutes = bytearray(size)
    relevant = False
    for slot in slots:
        if slot["kind"] not in kinds:
            return None
        start, end = (int(parse_time(slot[k]).timestamp()) for k in ("start", "end"))
        if start >= end or start % 60 or end % 60:
            return None
        left = max(0, (start - origin) // 60)
        right = min(size, (end - origin) // 60)
        relevant |= left < right
        for i in range(left, right):
            minutes[i] = max(minutes[i], kinds[slot["kind"]])
    if relevant:
        return minutes.count(0), minutes.count(2), minutes.count(1)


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
        periods: list[tuple[datetime, datetime]] = []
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
    totals = daily_totals(group, now)
    if totals:
        on, off, possible = totals
        summary = f"За сутки · 🟢 со светом {duration(on)} · 🔴 без света {duration(off)}"
        if possible:
            summary += f" · 🟡 под вопросом {duration(possible)}"
        rows.append(summary)
    return "\n".join(rows)


async def fetch(session, path):
    async with session.get(API + path) as response:
        response.raise_for_status()
        return await response.json()


async def schedule(session, operator, line, now):
    try:
        data = await fetch(session, f"/groups/{operator}/{line}")
        if data["group"]["key"] == f"{operator}:{line}":
            return describe(data, now), data
    except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return "⚪ График недоступен", None


async def with_backup(session, operator, line, now, primary):
    text, data = primary
    group = data["group"] if data else {}
    if group.get("class") == "emergency":
        return primary
    fresh = False
    if data and not data.get("demo"):
        source = data["operator"]
        age = now.timestamp() - parse_time(source["updated_at"]).timestamp()
        fresh = not source["stale"] and 0 <= age <= 2700
        if fresh and group.get("today") and group.get("state") != "unknown":
            return primary
    try:
        backup = await queue_schedule(session, operator, line, now)
        if backup:
            if fresh:
                backup["group"]["tomorrow"] = group.get("tomorrow") or []
            backup["source"] = "kolybude"
            logger.info("Резервный график для %s %s", operator, line)
            return describe(backup, now) + "\nИсточник · Коли буде", backup
    except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
        logger.warning("Не удалось получить резервный график для %s %s", operator, line)
    if data and not group.get("today") and not text.startswith("⚪"):
        return text + "\n⚪ Нет графика на сегодня", data
    return primary


async def save(chat, user, city, line):
    db = await get_db()
    # Telegram user IDs are positive. Row 0 holds the group's last explicit Poltava choice.
    if city == "pl" and chat < 0:
        await db.execute(
            """INSERT INTO ElectricityLine(chat_id,user_id,city,line)
               VALUES ($1,$2,$3,$4), ($5,0,$6,$7)
               ON CONFLICT(chat_id,user_id,city) DO UPDATE SET line=excluded.line""",
            chat, user, city, line, chat, city, line,
        )
        return
    await db.execute(
        """INSERT INTO ElectricityLine(chat_id,user_id,city,line) VALUES ($1,$2,$3,$4)
           ON CONFLICT(chat_id,user_id,city) DO UPDATE SET line=excluded.line""",
        chat, user, city, line,
    )


def brief_status(result):
    status, *details = result.splitlines()
    if status.startswith("⚪"):
        return "⚪ нет данных"
    if status.startswith("⚠"):
        return "⚠️ аварийные"
    if details and details[0][:1].isdigit():
        time, _, next_status = details[0].partition(" · ")
        return f"{status[0]} → {next_status[:1]} в {time}"
    return status


async def morning_summary(chat, cache):
    db = await get_db()
    user = await db.fetchval("SELECT user_id FROM ElectricityCard WHERE chat_id=$1", chat)
    return await render(chat, user or 0, cache, compact=True)


async def render(chat, user, cache, *, compact=False, candidates=None):
    db = await get_db()
    saved = await db.fetch(
        "SELECT city,line FROM ElectricityLine WHERE chat_id=$1 AND user_id IN (0,$2) ORDER BY user_id",
        chat, user,
    )
    choices = {row["city"]: row["line"] for row in saved}
    now = datetime.now(KYIV)
    rows = [f"⚡ По графику · {now:%d.%m %H:%M} (Киев)"]
    kb = InlineKeyboardBuilder()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
        try:
            if "summary" not in cache:
                cache["summary"] = await fetch(session, "/summary")
            summary = cache["summary"]
            live = isinstance(summary, dict) and summary.get("demo") is False
        except (aiohttp.ClientError, TimeoutError, ValueError):
            live = False
        async def lookup(op, line):
            if not line:
                return ""
            if (op, line) not in cache:
                result = ("⚪ Нет подтверждённых данных", None)
                if live:
                    result = await schedule(session, op, line, now)
                if op in REGIONS:
                    result = await with_backup(session, op, line, now, result)
                cache[op, line] = result
            return cache[op, line][0]

        results = await asyncio.gather(*(
            lookup(op, choices.get(key, default))
            for key, (_, op, default) in CITIES.items()
        ))
    if compact:
        lines = ["⚡ <b>Свет по графику</b> · /bot_svet"]
        for (key, (city, _, default)), result in zip(CITIES.items(), results):
            line = choices.get(key, default)
            if key == "pl" and key not in choices:
                lines.append("Полтава · выберите линию")
                continue
            lines.append(f"{city} {line} · {brief_status(result)}")
        return "\n".join(lines)

    for (key, (city, _, default)), result in zip(CITIES.items(), results):
        if key == "pl" and key not in choices:
            rows.append("Полтава · нажмите «Полтава» и выберите очередь")
            kb.button(text=city, callback_data=f"sv:{key}")
            continue
        if key == "ok" and result.startswith("⚪"):
            result += " · Проверьте адрес в Сумыоблэнерго ↓"
        rows.append(f"{city} · {choices.get(key, default)}\n{result}")
        kb.button(text=city, callback_data=f"sv:{key}")
    muted = await muted_cities(chat)
    for key, (city, op, default) in CITIES.items():
        line = choices.get(key, default)
        if key == "pl" and key not in choices:
            kb.button(text="Выбрать линию", callback_data="sv:pl")
            continue
        enabled = key not in muted
        icon = "🔔" if enabled else "🔕"
        kb.button(text=f"{icon} {city}", callback_data=f"sv:alert:{key}:{int(enabled)}")
        data = cache.get((op, line), (None, None))[1]
        if candidates is not None and data:
            candidates.append((key, city, line, data))
    rows.append("🔔 Изменения графика и за 30 мин до отключения · нажмите, чтобы изменить для всего чата.")
    kb.button(text="🔄 Обновить", callback_data="sv:refresh")
    kb.button(text="Ахтырка · Сумыоблэнерго", url="https://www.soe.com.ua/consumers/shutdowns")
    kb.button(text="Без світла", url="https://bezsvitla.com.ua/sumska-oblast/ohtirka")
    kb.button(text="Коли буде", url="https://kolybude.com/ru/sumy/okhtyrka")
    rows.append("SvitloPulse и Коли буде · проверка каждые 15 мин. Возможны отклонения.\n"
                "Выберите город для смены линии. Для Полтавы ваш выбор виден чату и используется, если своей линии нет.")
    return "\n\n".join(rows), kb.adjust(3, 3, 1, 1, 2).as_markup()


_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
logger = logging.getLogger(__name__)


def chat_lock(chat):
    return _locks.setdefault(chat, asyncio.Lock())


async def update_card(bot, chat, user=None, message=None, source_id=None, cache=None):
    """Only explicit requests may create a card. Cron uses the last viewer's lines."""
    async with chat_lock(chat):
        db = await get_db()
        card = await db.fetchrow("SELECT * FROM ElectricityCard WHERE chat_id=$1", chat)
        if card is None and not message and not source_id:
            return
        if user is None:
            if card is None:
                return
            owner = card["user_id"]
        else:
            owner = user
        # Explicit requests must be visible at the bottom of a busy chat.
        previous = card["message_id"] if card else None
        target = None if message is not None else (previous or source_id)
        candidates: list[tuple[str, str, str, dict]] = []
        text, markup = await render(chat, owner, {} if cache is None else cache,
                                    candidates=candidates)
        if target:
            try:
                await bot.edit_message_text(chat_id=chat, message_id=target, text=text,
                                            reply_markup=markup)
            except (TelegramBadRequest, TelegramForbiddenError) as exc:
                reason = str(exc).lower()
                if isinstance(exc, TelegramForbiddenError) or "message to edit not found" in reason or "message can't be edited" in reason:
                    await db.execute("DELETE FROM ElectricityCard WHERE chat_id=$1", chat)
                    return
                elif "message is not modified" not in reason:
                    raise
        if candidates and user is None:
            await notify(bot, chat, candidates, datetime.now(KYIV))
        if not target:
            sent = await message.answer(text, reply_markup=markup)
            target = sent.message_id
        if user is not None:
            await db.execute(
                """INSERT INTO ElectricityCard(chat_id,user_id,message_id) VALUES ($1,$2,$3)
                   ON CONFLICT(chat_id) DO UPDATE SET user_id=excluded.user_id,
                   message_id=excluded.message_id""", chat, owner, target,
            )
            # Seed the first view without consuming a change before cron can announce it.
            for key, _, line, data in candidates:
                await changes(chat, key, line, data, datetime.now(KYIV), seed=True)
        if message is not None and previous and previous != target:
            try:
                await bot.edit_message_reply_markup(chat_id=chat, message_id=previous,
                                                    reply_markup=None)
            except TelegramAPIError:
                logger.warning("Could not retire previous electricity keyboard in %s", chat)


async def show(message, user):
    await update_card(message.bot, message.chat.id, user, message=message)


async def refresh_cards(bot):

    db = await get_db()
    await db.execute("DELETE FROM ElectricityPlan WHERE day < $1", datetime.now(KYIV).date().isoformat())
    await db.execute("DELETE FROM ElectricityAlert WHERE starts < $1",
                     int(datetime.now(KYIV).timestamp()) - 86400)
    cache: dict = {}
    failures = 0
    for row in await db.fetch("SELECT chat_id FROM ElectricityCard"):
        try:
            await update_card(bot, row["chat_id"], cache=cache)
        except Exception:
            failures += 1
            logger.exception("Electricity refresh failed for chat %s", row["chat_id"])
    from app.services.power_report import summarize
    return summarize(cache, CITIES, failures, datetime.now(KYIV))


@router.message(Command("bot_svet"))
@router.message(F.text.casefold().in_({ELECTRICITY.casefold(), "бот свет", "бот світло", "bot svet"}))
async def svet(message: Message, command: CommandObject | None = None):
    if message.from_user is None:
        return
    if command and command.args:
        args = command.args.lower().replace(",", ".").split()
        city = next((k for k, (name, _, _) in CITIES.items() if name.lower() == args[0]), None) if args else None
        if len(args) != 2 or not city or args[1] not in LINES:
            await message.answer("Пример: /bot_svet Одесса 3.1. Города: Одесса, Ахтырка, Полтава.")
            return
        await save(message.chat.id, message.from_user.id, city, args[1])
    await show(message, message.from_user.id)


@router.callback_query(F.data.startswith("sv:"))
async def choose(callback: CallbackQuery):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    _, city, *args = callback.data.split(":")
    chat = callback.message.chat.id
    user = callback.from_user.id
    if city == "alert" and len(args) == 2 and args[0] in CITIES and args[1] in ("0", "1"):
        key, flag = args
        muted = flag == "1"
        async with chat_lock(chat):
            await set_muted(chat, key, muted)
        status = "выключены" if muted else "включены"
        await callback.answer(f"{CITIES[key][0]} · уведомления {status} для чата")
        db = await get_db()
        owner = await db.fetchval("SELECT user_id FROM ElectricityCard WHERE chat_id=$1", chat)
        await update_card(callback.bot, chat, owner or user, source_id=callback.message.message_id)
        return
    if city == "refresh":
        await callback.answer()
        await update_card(callback.bot, chat, user, source_id=callback.message.message_id)
        return
    if city not in CITIES or (args and args[0] not in LINES):
        await callback.answer("Неизвестная линия")
        return
    if args:
        await save(chat, user, city, args[0])
        await callback.answer("Линия сохранена")
        await update_card(callback.bot, chat, user, source_id=callback.message.message_id)
        return
    await callback.answer(f"{CITIES[city][0]} · выберите линию")
    kb = InlineKeyboardBuilder()
    for line in LINES:
        kb.button(text=line, callback_data=f"sv:{city}:{line}")
    kb.button(text="Назад", callback_data="sv:refresh")
    try:
        markup = InlineKeyboardMarkup(inline_keyboard=kb.adjust(4, 4, 4, 1).export())
        await callback.message.edit_reply_markup(reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise
