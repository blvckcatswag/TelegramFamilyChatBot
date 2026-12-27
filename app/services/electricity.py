"""Личные графики и общие карточки отключений в группах."""
import asyncio
import logging
from datetime import datetime, timedelta
from weakref import WeakKeyDictionary, WeakValueDictionary
from zoneinfo import ZoneInfo

import aiohttp
from aiogram import F, Router
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
)
from aiogram.filters import Command, CommandObject
from aiogram.filters.chat_member_updated import (
    IS_MEMBER,
    IS_NOT_MEMBER,
    ChatMemberUpdatedFilter,
)
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.keyboards.labels import ELECTRICITY, variants
from app.db.database import get_db
from app.db.repositories import electricity as store
from app.db.repositories.locales import delivery_locale
from app.i18n import language, personal, tr
from app.services import electricity_menu as menu
from app.services.electricity_alerts import changes, muted_cities, notify, set_muted
from app.services.electricity_catalog import CITIES, available_lines
from app.services.electricity_locations import line_menu, location_menu
from app.services.kolybude import REGIONS, queue_schedule
from app.services.power_report import POLL_MINUTES
from app.utils.helpers import accessible_message

router = Router(name="electricity")
KYIV = ZoneInfo("Europe/Kyiv")
API = "https://svitlopulse.andrewboyko.name/api/v1"
STATUS = {"on": "electricity.status", "off": "electricity.status_2",
          "maybe": "electricity.status_3", "unknown": "electricity.status_4"}


def parse_time(value):
    return datetime.fromisoformat(value).astimezone(KYIV)


def duration(minutes):
    hours, rest = divmod(minutes, 60)
    return tr(
        "electricity.duration",
        hours=hours,
        rest=rest,
    ) if rest else tr("electricity.duration_2", hours=hours)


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
        return tr("electricity.describe")
    if group.get("class") == "emergency":
        return tr("electricity.describe_2")
    rows = [tr(STATUS.get(group["state"], STATUS["unknown"]))]
    if group.get("next_at"):
        change = parse_time(group["next_at"])
        minutes = int((change - now).total_seconds() // 60)
        if minutes >= 0:
            label = tr(STATUS.get(group.get("next_state"), STATUS["unknown"]))
            rows.append(tr(
                "electricity.describe_3",
                change=change,
                label=label,
                hours=minutes // 60,
                minutes=minutes % 60,
            ))
    for kind, title in (("off", tr("electricity.describe_4")), ("maybe", tr("electricity.describe_5"))):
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
        summary = tr("electricity.describe_6", duration_on=duration(on), duration_off=duration(off))
        if possible:
            summary += tr("electricity.describe_7", duration_possible=duration(possible))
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
    return tr("electricity.schedule"), None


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
            return describe(backup, now) + tr("electricity.with_backup"), backup
    except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
        logger.warning("Не удалось получить резервный график для %s %s", operator, line)
    if data and not group.get("today") and not text.startswith("⚪"):
        return text + tr("electricity.with_backup_2"), data
    return primary


async def save(chat, user, city, line):
    if chat < 0:
        return await store.pin(chat, user, city, line)
    db = await get_db()
    async with db.transaction() as conn:
        await conn.execute("DELETE FROM ElectricityLine WHERE chat_id=$1 AND user_id=$2", chat, user)
        await conn.execute("INSERT INTO ElectricityLine(chat_id,user_id,city,line) VALUES ($1,$2,$3,$4)",
                           chat, user, city, line)
    return tr("electricity.save")


def brief_status(data, now):
    if not data or data.get("demo"):
        return tr("electricity.brief_status")
    source, group = data["operator"], data["group"]
    age = now - parse_time(source["updated_at"])
    if source["stale"] or not timedelta() <= age <= timedelta(minutes=45):
        return tr("electricity.brief_status")
    if group.get("class") == "emergency":
        return tr("electricity.brief_status_2")
    state = group.get("state")
    icons = {"on": "🟢", "off": "🔴", "maybe": "🟡"}
    if state not in icons:
        return tr("electricity.brief_status")
    if group.get("next_at") and (change := parse_time(group["next_at"])) >= now:
        events = {"on": "electricity.brief_status_3", "off": "electricity.brief_status_4",
                  "maybe": "electricity.brief_status_5"}
        return tr("electricity.brief_status_6", icon=icons[state],
                  event=tr(events.get(group.get("next_state"), "electricity.change")),
                  time=change.strftime("%H:%M"))
    return tr(STATUS[state])


def outcome(code):
    return tr(code, CHAT_LIMIT=store.CHAT_LIMIT, PERSON_LIMIT=store.PERSON_LIMIT)


async def morning_summary(chat, cache):
    db = await get_db()
    user = await db.fetchval("SELECT user_id FROM ElectricityCard WHERE chat_id=$1", chat)
    return await render(chat, user or 0, cache, compact=True)


async def selected_lines(chat, user):
    if chat < 0:
        return await store.queues(chat, user)
    db = await get_db()
    saved = await db.fetch("SELECT city,line FROM ElectricityLine WHERE chat_id=$1 AND user_id=$2",
                           chat, user)
    return [row for row in saved if row["city"] in CITIES and row["line"] in available_lines(row["city"])]


_pending: dict = {}
_recent: WeakKeyDictionary = WeakKeyDictionary()
_limits: WeakValueDictionary = WeakValueDictionary()
CACHE_SECONDS = 30
SUMMARY_TIMEOUT = 15


async def shared(key, loader):
    key = (asyncio.get_running_loop(), key)
    if key not in _pending:
        task = asyncio.create_task(loader())
        _pending[key] = task
        task.add_done_callback(lambda _: _pending.pop(key, None))
    return await asyncio.shield(_pending[key])


async def live_source():
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
        try:
            summary = await fetch(session, "/summary")
            return isinstance(summary, dict) and summary.get("demo") is False
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return False


async def lookup(cache, op, line, now):
    async def load():
        if "live" not in cache:
            cache["live"] = await shared("live", live_source)
        limit = _limits.setdefault(loop, asyncio.Semaphore(5))
        async with limit, aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
            result = (tr("electricity.load"), None)
            if cache["live"]:
                result = await schedule(session, op, line, now)
            if op in REGIONS:
                result = await with_backup(session, op, line, now, result)
        if not result[1]:
            result = ("electricity.schedule" if cache["live"] else "electricity.load", None)
        # Результат доступен следующему запросу ещё до снятия задачи из _pending.
        recent[key] = (loop.time() + CACHE_SECONDS, now.date(), result)
        return result

    loop = asyncio.get_running_loop()
    recent = _recent.setdefault(loop, {})
    key = (op, line)
    if key in recent and not cache.get("poll"):
        until, day, cached = recent[key]
        if loop.time() < until and day == now.date():
            cache[key] = cached
    if key not in cache:
        cache[key] = await shared(key, load)
    text, data = cache[key]
    if not data:
        text = tr(text)
    else:
        text = describe(data, now)
        if data.get("source") == "kolybude":
            text += tr("electricity.with_backup")
        elif not data["group"].get("today") and not text.startswith("⚪"):
            text += tr("electricity.with_backup_2")
    return text, data


async def render(chat, user, cache, *, compact=False, candidates=None, page=0, poll=False):
    choices = await selected_lines(chat, user)
    if not choices:
        if compact:
            return ""
        if chat < 0:
            return menu.card([], [], 0, 0, datetime.now(KYIV))
        return tr("electricity.render"), location_menu()
    now = datetime.now(KYIV)
    page, last = menu.page_bounds(len(choices), page)
    offset = page * menu.PAGE_SIZE
    visible = choices[offset:offset + menu.PAGE_SIZE]
    requested = choices if compact or poll else visible
    async def read_line(row):
        request = lookup(cache, CITIES[row["city"]][1], row["line"], now)
        try:
            return await asyncio.wait_for(request, SUMMARY_TIMEOUT) if compact else await request
        except (TimeoutError, ValueError, TypeError, AttributeError, KeyError):
            return tr("electricity.schedule"), None

    results = await asyncio.gather(*(read_line(row) for row in requested))
    if candidates is not None:
        for row, (_, data) in zip(requested, results):
            if data:
                key = row["city"]
                candidates.append((key, tr(CITIES[key][0]), row["line"], data))
    if compact:
        lines = [tr("electricity.render_2")]
        for row, (_, data) in zip(requested, results):
            lines.append(f"{tr(CITIES[row['city']][0])} {row['line']} · {brief_status(data, now)}")
        return "\n".join(lines)
    if chat < 0:
        if poll:
            results = results[offset:offset + menu.PAGE_SIZE]
        return menu.card(visible, [brief_status(item[1], now) for item in results], page, last, now)
    key, line = choices[0]["city"], choices[0]["line"]
    city = tr(CITIES[key][0])
    result = results[0][0]
    if key == "ok" and result.startswith("⚪"):
        result += tr("electricity.render_3")
    rows = [tr("electricity.render_4", now=now), f"{city} · {line}\n{result}"]
    kb = InlineKeyboardBuilder()
    kb.button(text=city, callback_data=f"sv:{key}")
    enabled = key not in await muted_cities(chat)
    icon = "🔔" if enabled else "🔕"
    kb.button(text=f"{icon} {city}", callback_data=f"sv:alert:{key}:{int(enabled)}")
    rows.append(tr("electricity.render_5"))
    kb.button(text=tr("electricity.render_6"), callback_data="sv:locations")
    kb.button(text=tr("electricity.render_7"), callback_data="sv:refresh")
    if key == "ok":
        kb.button(text=tr("electricity.render_8"), url="https://www.soe.com.ua/consumers/shutdowns")
        kb.button(text="Без світла", url="https://bezsvitla.com.ua/sumska-oblast/ohtirka")
        kb.button(text="Коли буде", url="https://kolybude.com/ru/sumy/okhtyrka")
    rows.append(tr("electricity.render_11", poll_minutes=POLL_MINUTES))
    return "\n\n".join(rows), kb.adjust(len(choices), len(choices), 1, 1, 2).as_markup()


_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
logger = logging.getLogger(__name__)


def chat_lock(chat):
    return _locks.setdefault(chat, asyncio.Lock())


async def update_card(bot, chat, user=None, message=None, source_id=None, cache=None, page=None, fallback=None):
    """Фоновая проверка группы не зависит от доступности сообщения."""
    async with chat_lock(chat):
        db = await get_db()
        card = await db.fetchrow("SELECT * FROM ElectricityCard WHERE chat_id=$1", chat)
        if chat > 0 and not card and not message and not source_id:
            return
        owner = user if user is not None else (card["user_id"] if card else 0)
        previous = card["message_id"] if card else None
        if chat < 0 and source_id and source_id != previous:
            return
        if chat < 0:
            if page is None:
                page = await db.fetchval("SELECT page FROM ElectricityBoard WHERE chat_id=$1", chat) or 0
            else:
                await db.execute(
                    """INSERT INTO ElectricityBoard(chat_id,page) VALUES ($1,$2)
                       ON CONFLICT(chat_id) DO UPDATE SET page=excluded.page""", chat, page)
        target = None if message is not None else (source_id or previous)
        candidates: list[tuple[str, str, str, dict]] = []
        with language(await delivery_locale(chat)):
            text, markup = await render(chat, owner, {} if cache is None else cache, candidates=candidates,
                                    page=page or 0, poll=user is None)
        if chat < 0 and user is None:
            if candidates:
                await notify(bot, chat, candidates, datetime.now(KYIV))
            if not target:
                return
        choices = chat < 0 or bool(await selected_lines(chat, owner))
        if not choices and message is not None:
            await message.answer(text, reply_markup=markup)
            return
        if chat < 0 and not target and not message:
            if not fallback:
                return
            message = fallback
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
        if chat > 0 and candidates and user is None:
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
                try:
                    await changes(chat, key, line, data, datetime.now(KYIV), seed=True)
                except (ValueError, TypeError, KeyError, AttributeError):
                    logger.warning("Некорректные интервалы для %s", key)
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
    cache: dict = {"poll": True}
    failures = 0
    for row in await db.fetch("""
        SELECT sources.chat_id FROM (
            SELECT chat_id FROM ElectricityCard WHERE chat_id>0 UNION SELECT chat_id FROM ElectricityQueue
        ) sources LEFT JOIN Chat c ON c.chat_id=sources.chat_id
        WHERE c.chat_id IS NULL OR (c.is_active AND NOT c.is_banned)
    """):
        try:
            await update_card(bot, row["chat_id"], cache=cache)
        except Exception:
            failures += 1
            logger.exception("Electricity refresh failed for chat %s", row["chat_id"])
    from app.services.power_report import summarize
    return summarize(cache, CITIES, failures, datetime.now(KYIV))


@router.message(Command("bot_svet"))
@router.message(F.text.casefold().in_({*(label.casefold() for label in variants(ELECTRICITY)), "бот свет", "бот світло", "bot svet"}))
async def svet(message: Message, command: CommandObject | None = None):
    if message.from_user is None or message.sender_chat:
        return
    if command and command.args:
        args = command.args.lower().replace(",", ".").rsplit(maxsplit=1)
        city = next((k for k, (name, _, _) in CITIES.items() if any(tr(name, locale=lang).lower() == args[0] for lang in ("ru", "uk"))), None) if args else None
        if len(args) != 2 or not city or args[1] not in available_lines(city):
            prefix = f"sm:{message.from_user.id}" if message.chat.id < 0 else "sv"
            await message.answer(tr("electricity.svet"), reply_markup=location_menu(prefix=prefix))
            return
        status = await save(message.chat.id, message.from_user.id, city, args[1])
        if message.chat.id < 0 and status != store.PINNED:
            await message.answer(outcome(status))
            return
    await show(message, message.from_user.id)


@router.callback_query(F.data.startswith(("sv:", "sg:", "sm:")))
async def choose(callback: CallbackQuery):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    prefix, city, *args = callback.data.split(":")
    chat = callback.message.chat.id
    user = callback.from_user.id
    if chat < 0:
        await group_choice(callback, chat, user, prefix, city, args)
        return
    if prefix != "sv":
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    if city == "locations" and not args:
        await callback.answer(tr("electricity.choose", locale=personal.get()))
        markup = location_menu(back=True)
    elif city in CITIES and not args:
        await callback.answer(tr("electricity.choose_2", city=tr(CITIES[city][0]), locale=personal.get()))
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
        status = tr("electricity.choose_3") if muted else tr("electricity.choose_4")
        await callback.answer(tr(
            "electricity.choose_5",
            city=tr(CITIES[key][0]),
            status=status,
            locale=personal.get(),
        ))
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
        await callback.answer(tr("electricity.choose_6", locale=personal.get()))
        return
    await save(chat, user, city, args[0])
    await callback.answer(tr("electricity.save", locale=personal.get()))
    await update_card(callback.bot, chat, user, source_id=callback.message.message_id)


def tomorrow_details(data, now):
    day = now.date() + timedelta(days=1)
    periods = []
    try:
        for slot in data["group"]["tomorrow"]:
            start, end = parse_time(slot["start"]), parse_time(slot["end"])
            if start.date() != day or end <= start or slot["kind"] not in STATUS:
                return ""
            if slot["kind"] != "on":
                periods.append(f"{tr(STATUS[slot['kind']])} · {start:%H:%M}–{end:%H:%M}")
    except (ValueError, KeyError, TypeError, AttributeError):
        return ""
    return tr("electricity.tomorrow_details", day=day) + ("\n".join(periods) or tr("electricity.tomorrow_details_2"))


async def group_choice(callback, chat, user, prefix, action, args):
    if prefix == "sg":
        await public_choice(callback, chat, user, action, args)
        return
    if prefix != "sm" or action != str(user) or not args:
        await callback.answer(tr("electricity.group_choice", locale=personal.get()))
        return
    await personal_choice(callback, chat, user, args)


def valid_page(value):
    # При слиянии двух групп старые привязки могут временно превышать лимит.
    # Текущую последнюю страницу выбирает page_bounds после чтения актуального списка.
    return len(value) <= 9 and value.isascii() and value.isdecimal()


async def public_choice(callback, chat, user, action, args):
    msg = callback.message
    prefix = f"sm:{user}"
    db = await get_db()
    current = await db.fetchval("SELECT message_id FROM ElectricityCard WHERE chat_id=$1", chat)
    if current != msg.message_id:
        await callback.answer(tr("electricity.public_choice", locale=personal.get()))
        return
    if action == "add":
        await callback.answer()
        await msg.answer(tr("electricity.svet"),
                         reply_markup=location_menu(prefix=prefix))
        return
    if action == "manage":
        await callback.answer()
        text, kb = menu.management(await store.queues(chat, user), user, 0)
        await msg.answer(text, reply_markup=kb)
        return
    if action == "refresh" or (action == "page" and args and valid_page(args[0])):
        await callback.answer()
        await update_card(callback.bot, chat, user, source_id=current,
                          page=int(args[0]) if action == "page" else None)
        return
    if action == "info" and args:
        for row in await store.queues(chat):
            if row["version"] == args[0]:
                await callback.answer()
                now = datetime.now(KYIV)
                result, data = await lookup({}, CITIES[row["city"]][1], row["line"], now)
                if data and data["group"].get("tomorrow") and not result.startswith(("⚪", "⚠")):
                    result += tomorrow_details(data, now)
                await msg.answer(f"⚡ {menu.label(row)}\n{result}")
                return
    await callback.answer(outcome(store.STALE))


def confirmed(message, data):
    # Telegram допускает произвольные callback_data. Удаление доступно только из диалога подтверждения.
    keyboard = message.reply_markup
    return keyboard and any(button.callback_data == data
                            for row in keyboard.inline_keyboard for button in row)


async def personal_choice(callback, chat, user, args):
    msg = callback.message
    prefix = f"sm:{user}"
    action, *args = args
    if action == "locations" or (action in CITIES and not args):
        await callback.answer()
        if action == "locations":
            text, kb = tr("electricity.personal_choice"), location_menu(prefix=prefix)
        else:
            text, kb = tr(
                "electricity.personal_choice_2",
                city=tr(CITIES[action][0]),
            ), line_menu(action, prefix)
        await msg.edit_text(text, reply_markup=kb)
        return
    if len(args) != 1:
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    value = args[0]
    rows = await store.queues(chat, user)
    row = next((q for q in rows if q["version"] == value), None)
    changed = False
    status = None
    page = 0
    if action == "manage" and valid_page(value):
        page = int(value)
        row = None
    elif action in CITIES or (row and action == "join"):
        city, line = (row["city"], row["line"]) if row and action == "join" else (action, value)
        status = await store.pin(chat, user, city, line, version=value if action == "join" else None)
        changed = status == store.PINNED
        rows = await store.queues(chat, user)
        row = next((q for q in rows if q["city"] == city and q["line"] == line), None)
    elif not row:
        await callback.answer(outcome(store.STALE))
        return
    elif action == "confirm" and await store.owner(chat, user):
        await callback.answer()
        text, kb = menu.confirmation(row, user)
        await msg.edit_text(text, reply_markup=kb)
        return
    elif action == "delete" and not confirmed(msg, callback.data):
        await callback.answer(tr("electricity.personal_choice_3", locale=personal.get()))
        return
    elif action != "select":
        status = await store.modify(chat, user, value, action)
        changed = status in (store.DELETED, store.UNPINNED, store.UPDATED, store.PERSONAL)
        rows = await store.queues(chat, user)
        pair = row["city"], row["line"]
        row = next((q for q in rows if (q["city"], q["line"]) == pair), None)
        if action == "unpin":
            row = None
    await callback.answer(outcome(status) if status else None)
    if row:
        text, kb = menu.settings(row, user, await store.owner(chat, user))
    else:
        text, kb = menu.management(rows, user, page)
    try:
        await msg.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise
    finally:
        if changed:
            await update_card(callback.bot, chat, user, fallback=msg)


async def member_left(bot, chat, user):
    if await store.leave(chat, user):
        await update_card(bot, chat, user)


@router.chat_member(ChatMemberUpdatedFilter(IS_MEMBER >> IS_NOT_MEMBER))
async def chat_member_left(event):
    await member_left(event.bot, event.chat.id, event.new_chat_member.user.id)


@router.message(F.left_chat_member)
async def service_member_left(message):
    await member_left(message.bot, message.chat.id, message.left_chat_member.id)
