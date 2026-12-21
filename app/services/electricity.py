"""Personal electricity schedules, scoped to a user and chat."""
import asyncio
import logging
from weakref import WeakValueDictionary

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import aiohttp
from app.services.power_report import POLL_MINUTES
from app.texts.core import BUTTON_UNAVAILABLE
from app.utils.helpers import accessible_message
from app.bot.keyboards.labels import ELECTRICITY
from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.database import get_db
from app.services.access import AccessPolicy
from app.services.electricity_locations import (
    CITIES, FAMILY_CITIES, LINES as LINES, available_lines, line_menu, location_menu,
)
from app.services.kolybude import REGIONS, queue_schedule
from app.services.electricity_alerts import changes, muted_cities, notify, set_muted

router = Router(name="electricity")
KYIV = ZoneInfo("Europe/Kyiv")
API = "https://svitlopulse.andrewboyko.name/api/v1"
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


async def is_family(chat: int) -> bool:
    if chat >= 0:
        return False
    db = await get_db()
    return chat == await db.fetchval("SELECT chat_id FROM ElectricityFamily WHERE singleton=1")


async def save(chat, user, city, line):
    db = await get_db()
    family = await is_family(chat)
    upsert = """INSERT INTO ElectricityLine(chat_id,user_id,city,line) VALUES ($1,$2,$3,$4)
                ON CONFLICT(chat_id,user_id,city) DO UPDATE SET line=excluded.line"""
    async with db.transaction() as conn:
        if not family:
            # В обычном чате смена региона заменяет линию только этого пользователя.
            await conn.execute(
                "DELETE FROM ElectricityLine WHERE chat_id=$1 AND user_id=$2 AND city<>$3",
                chat, user, city,
            )
        await conn.execute(upsert, chat, user, city, line)
        if family and city == "pl":
            # Общая линия Полтавы для тех, кто не выбирал свою.
            await conn.execute(upsert, chat, 0, city, line)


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


async def selected_lines(chat, user):
    db = await get_db()
    family = await is_family(chat)
    if not family and not user:
        return False, {}
    saved = await db.fetch(
        "SELECT city,line FROM ElectricityLine WHERE chat_id=$1 AND user_id IN ($2,$3) ORDER BY user_id",
        chat, user, 0 if family else user,
    )
    choices = {key: CITIES[key][2] for key in FAMILY_CITIES} if family else {}
    for row in saved:
        key = row["city"]
        if key in CITIES and row["line"] in available_lines(key):
            choices[key] = row["line"]
    return family, choices


async def render(chat, user, cache, *, compact=False, candidates=None):
    family, choices = await selected_lines(chat, user)
    return await render_choices(chat, family, choices, cache, compact=compact, candidates=candidates)


async def render_choices(chat, family, choices, cache, *, compact=False, candidates=None):
    if not choices:
        if compact:
            return ""
        return "⚡ Выберите город или область, затем свою линию.", location_menu()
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
            lookup(CITIES[key][1], line) for key, line in choices.items()
        ))
    if compact:
        lines = ["⚡ <b>Свет по графику</b> · /bot_svet"]
        for (key, line), result in zip(choices.items(), results):
            city = CITIES[key][0]
            lines.append(f"{city} {line} · {brief_status(result)}" if line else f"{city} · выберите линию")
        return "\n".join(lines)

    for (key, line), result in zip(choices.items(), results):
        city = CITIES[key][0]
        kb.button(text=city, callback_data=f"sv:{key}")
        if not line:
            rows.append(f"{city} · нажмите «{city}» и выберите очередь")
            continue
        if key == "ok" and result.startswith("⚪"):
            result += " · Проверьте адрес в Сумыоблэнерго ↓"
        rows.append(f"{city} · {line}\n{result}")
    muted = await muted_cities(chat)
    for key, line in choices.items():
        city, op, _ = CITIES[key]
        if not line:
            kb.button(text="Выбрать линию", callback_data=f"sv:{key}")
            continue
        enabled = key not in muted
        icon = "🔔" if enabled else "🔕"
        kb.button(text=f"{icon} {city}", callback_data=f"sv:alert:{key}:{int(enabled)}")
        data = cache.get((op, line), (None, None))[1]
        if candidates is not None and data:
            candidates.append((key, city, line, data))
    rows.append("🔔 Изменения графика и за 30 мин до отключения · нажмите, чтобы изменить для всего чата.")
    if not family:
        kb.button(text="Сменить город или область", callback_data="sv:locations")
    kb.button(text="🔄 Обновить", callback_data="sv:refresh")
    if "ok" in choices:
        kb.button(text="Ахтырка · Сумыоблэнерго", url="https://www.soe.com.ua/consumers/shutdowns")
        kb.button(text="Без світла", url="https://bezsvitla.com.ua/sumska-oblast/ohtirka")
        kb.button(text="Коли буде", url="https://kolybude.com/ru/sumy/okhtyrka")
    rows.append(f"Проверка каждые {POLL_MINUTES} мин. Возможны отклонения. Нажмите на город для смены линии.")
    if family:
        rows.append("Выбранная линия Полтавы используется в чате, если своей линии нет.")
    return "\n\n".join(rows), kb.adjust(len(choices), len(choices), 1, 1, 2).as_markup()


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
        target = None if message is not None else (source_id or previous)
        candidates: list[tuple[str, str, str, dict]] = []
        family, choices = await selected_lines(chat, owner)
        text, markup = await render_choices(chat, family, choices, {} if cache is None else cache,
                                            candidates=candidates)
        if not choices and message is not None:
            await message.answer(text, reply_markup=markup)
            return
        if not choices and user is not None and previous == target:
            # Не сбрасываем активную карточку при нажатии другого участника.
            return
        if target:
            try:
                await bot.edit_message_text(chat_id=chat, message_id=target, text=text,
                                            reply_markup=markup)
            except (TelegramBadRequest, TelegramForbiddenError) as exc:
                reason = str(exc).lower()
                if isinstance(exc, TelegramForbiddenError) or "message to edit not found" in reason or "message can't be edited" in reason:
                    await db.execute("DELETE FROM ElectricityCard WHERE chat_id=$1 AND message_id=$2", chat, target)
                    return
                elif "message is not modified" not in reason:
                    raise
        if not choices:
            if user is None:
                await db.execute("DELETE FROM ElectricityCard WHERE chat_id=$1 AND message_id=$2", chat, target)
            return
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
        if user is not None and previous and previous != target:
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


@router.message(Command("svet_family"))
async def family_mode(message: Message, access: AccessPolicy):
    if (not message.from_user or message.sender_chat
            or not access.is_superadmin(message.from_user.id)):
        return
    if message.chat.type not in ("group", "supergroup"):
        await message.answer("Отправьте /svet_family в семейной группе.")
        return
    db = await get_db()
    await db.execute(
        """INSERT INTO ElectricityFamily(singleton,chat_id) VALUES (1,$1)
           ON CONFLICT(singleton) DO UPDATE SET chat_id=excluded.chat_id""", message.chat.id,
    )
    await show(message, message.from_user.id)


@router.message(Command("bot_svet"))
@router.message(F.text.casefold().in_({ELECTRICITY.casefold(), "бот свет", "бот світло", "bot svet"}))
async def svet(message: Message, command: CommandObject | None = None):
    if message.from_user is None:
        return
    if command and command.args:
        args = command.args.lower().replace(",", ".").rsplit(maxsplit=1)
        city = next((k for k, (name, _, _) in CITIES.items() if name.lower() == args[0]), None) if args else None
        if len(args) != 2 or not city or args[1] not in available_lines(city):
            await message.answer("Выберите город или область, затем линию.", reply_markup=location_menu())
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
    if city == "locations" and not args:
        await callback.answer("Выберите город или область")
        markup = location_menu(back=True)
    elif city in CITIES and not args:
        await callback.answer(f"{CITIES[city][0]} · выберите линию")
        markup = line_menu(city)
    else:
        markup = None
    if markup is not None:
        try:
            await callback.message.edit_reply_markup(reply_markup=markup)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise
        return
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
        db = await get_db()
        owner = await db.fetchval(
            "SELECT user_id FROM ElectricityCard WHERE chat_id=$1 AND message_id=$2",
            chat, callback.message.message_id,
        )
        await update_card(callback.bot, chat, owner or user, source_id=callback.message.message_id)
        return
    if city not in CITIES or len(args) != 1 or args[0] not in available_lines(city):
        await callback.answer("Неизвестная линия")
        return
    await save(chat, user, city, args[0])
    await callback.answer("Линия сохранена")
    await update_card(callback.bot, chat, user, source_id=callback.message.message_id)
