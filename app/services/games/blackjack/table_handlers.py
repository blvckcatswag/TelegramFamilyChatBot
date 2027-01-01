from app.miniapp.invitations import add_button
from app.db.repositories.locales import delivery_locale
from app.i18n import group_language, language, tr
import asyncio
import logging
import re
import time
from html import escape

from aiogram import F, Router
from aiogram.exceptions import (
    TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramMigrateToChat, TelegramRetryAfter,
)
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton as Button, InlineKeyboardMarkup, ReplyParameters

from app.db.repositories import chats, settings
from app.utils.helpers import accessible_message
from app.db.repositories.blackjack import InsufficientFunds
from . import table_store
from .engine import STAKES, _score, is_pair, valid_stake
from .handlers import _ack, _display
from .service import InvalidMove
from .views import achievements, render_round, split_lines, title

router = Router()
logger = logging.getLogger(__name__)
locks = [asyncio.Lock() for _ in range(64)]


def _result(delta: int, *, session: bool = False) -> str:
    if delta > 0:
        label = tr("games.blackjack.table_handlers.result") if session else tr("games.blackjack.table_handlers.result_2")
        return f"{label} +{delta}💰"
    if delta < 0:
        label = tr("games.blackjack.table_handlers.result_3") if session else tr("games.blackjack.table_handlers.result_4")
        return f"{label} −{-delta}💰"
    return tr("games.blackjack.table_handlers.result_5") if session else tr("games.blackjack.table_handlers.result_6")


def render(table):
    def button(text, action):
        return Button(text=text, callback_data=f"bt:{table.version}:{action}")

    lines = [tr("games.blackjack.table_handlers.render")]
    if table.dealer:
        lines.append(tr("games.blackjack.table_handlers.render_2", table_rounds=table.rounds))
    rows = []
    if table.phase == "lobby":
        lines += [tr("games.blackjack.table_handlers.render_3", table_host=table.host),
                  tr("games.blackjack.table_handlers.render_4"),
                  tr("games.blackjack.table_handlers.render_5")]
        rows = [[button(str(s), str(s)) for s in STAKES],
                [button(tr("games.blackjack.table_handlers.render_6"), "start"), button(tr("games.blackjack.table_handlers.render_7"), "leave")]]
    elif table.phase == "play":
        lines += [tr(
            "games.blackjack.table_handlers.render_8",
            table_dealer_0=table.dealer[0],
        ), tr("games.blackjack.table_handlers.render_9")]
        rows = [[button(tr("games.blackjack.table_handlers.render_10"), "hit"), button(tr("games.blackjack.table_handlers.render_11"), "stand")]]
        split = table.turn.split
        can_double = split.can_double if split else len(table.turn.hands[0]) == 2
        if can_double:
            rows.append([button(tr("games.blackjack.table_handlers.render_12"), "double")])
            if not split and is_pair(table.turn.hands[0]):
                rows[-1].append(button(tr("games.blackjack.split.button"), "split"))
    elif table.phase == "result":
        rows = [[button(tr("games.blackjack.table_handlers.render_13"), "again")]]
    else:
        lines.append(tr("games.blackjack.table_handlers.render_14"))
    if table.phase in ("result", "closed") and table.dealer:
        lines.append(tr(
            "games.blackjack.table_handlers.render_15",
            join_table_dealer=' '.join(table.dealer),
            score_table_dealer=_score(table.dealer),
        ))
        if _score(table.dealer) > 21:
            lines.append(tr("games.blackjack.table_handlers.render_16"))
    for p in table.players:
        prefix = "👉 " if table.phase == "play" and table.turn is p else ""
        line = f'{prefix}<a href="tg://user?id={p.uid}">{escape(p.name)}</a> · {p.stake}💰'
        if p.split:
            if p.outcome:
                line += tr("games.blackjack.split.net", delta=p.delta)
            lines.append(line)
            lines.extend(split_lines(p.split, playing=bool(prefix)))
            continue
        if p.doubled:
            line += " (×2)"
        if p.hands:
            line += f" · {' '.join(p.hands[0])} ({_score(p.hands[0])})"
        if p.outcome:
            line += f" → {_result(p.delta)}"
        elif table.phase == "closed":
            line += tr("games.blackjack.table_handlers.render_17")
        lines.append(line)
    completed = table.rounds - int(table.phase == "play")
    if completed > 0:
        lines.append(tr("games.blackjack.table_handlers.render_18", completed=completed))
        active = [str(p.uid) for p in table.players if str(p.uid) in table.totals]
        others = [uid for uid in table.totals if uid not in active]
        visible = active + others[-(12 - len(active)):]
        for uid in visible:
            total = table.totals[uid]
            lines.append(f'<a href="tg://user?id={uid}">{escape(table.names[uid])}</a> · {title(table.wins[uid])} · {_result(total, session=True)}')
        if len(table.totals) > len(visible):
            lines.append(tr(
                "games.blackjack.table_handlers.render_19",
                len_table_totals____len_visibl=len(table.totals) - len(visible),
            ))
        lines.append(tr("games.blackjack.table_handlers.render_20"))
    if rows:
        rows.append([Button(text=tr("games.blackjack.table_handlers.render_21"), callback_data="bj:rules"),
                     Button(text=tr("games.blackjack.table_handlers.render_22"), callback_data="bj:stats")])
        rows.append([Button(text=tr("history.button"), callback_data="bj:history")])
        if table.phase == "lobby":
            rows.append([Button(text=tr("games.blackjack.table_handlers.render_23"), callback_data="bj:custom")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


retry_at: dict[int, float] = {}


async def publish(bot, chat, table) -> bool:
    """Возвращает False, если карточка удалена или её больше нельзя редактировать."""
    if retry_at.get(chat, 0) > time.time():
        return True
    retry_at.pop(chat, None)
    with language(await delivery_locale(chat)):
        text, keyboard = render(table)
        if table.phase != "closed":
            add_button(keyboard, chat, 0, table.mid)
    try:
        await bot.edit_message_text(text, chat_id=chat, message_id=table.mid,
                                    parse_mode="HTML", reply_markup=keyboard)
    except TelegramRetryAfter as error:
        retry_at[chat] = time.time() + error.retry_after
        return True
    except TelegramForbiddenError:
        await table_store.displayed(chat, table, missing=True)
        return False
    except TelegramBadRequest as error:
        if "message is not modified" not in error.message.lower():
            await table_store.displayed(chat, table, missing=True)
            return False
    await table_store.displayed(chat, table)
    return True


async def watch(bot):
    while True:
        try:
            for row in await table_store.pending():
                chat = row["chat_id"]
                async with locks[chat % len(locks)]:
                    try:
                        table = table_store.load(row["state"])
                        if row["dirty"] and table.display_window:
                            # Отсчёт времени начинается после показа доступных действий.
                            if await table_store.current(chat, row["state"]):
                                await publish(bot, chat, table)
                            continue
                        if table.deadline and table.deadline <= time.time():
                            table = await table_store.change(chat, table.mid, table.version, "timeout")
                        else:
                            # Не возвращаем старую клавиатуру после параллельного хода.
                            if not await table_store.current(chat, row["state"]):
                                continue
                        await publish(bot, chat, table)
                    except InvalidMove:
                        continue
                    except TelegramMigrateToChat as exc:
                        retry_at.pop(chat, None)
                        try:
                            await chats.migrate_chat(chat, exc.migrate_to_chat_id)
                        except Exception as error:
                            logger.warning("Ошибка переноса стола (%s)", type(error).__name__)
                            try:
                                await table_store.displayed(chat, table, missing=True)
                            except Exception:
                                logger.exception("Не удалось отметить недоступную карточку")
                    except TelegramAPIError:
                        retry_at[chat] = time.time() + 30
                        logger.warning("Не удалось обновить общий стол")
                    except Exception:
                        logger.exception("Не удалось обработать стол")
        except Exception:
            logger.exception("Ошибка обработки таймеров блэкджека")
        await asyncio.sleep(2)


@router.callback_query(F.data.startswith("bj:custom:"))
@router.callback_query(F.data.in_({"bj:rules", "bj:custom", "bj:stats"}))
async def help_game(callback, blackjack):
    if not accessible_message(callback.message):
        return await _ack(callback)
    hint = (tr("games.blackjack.table_handlers.help_game")
            if callback.message.chat.type == "private" else tr("games.blackjack.table_handlers.group_bet"))
    if callback.data == "bj:stats":
        profile = await blackjack.accounts.get_blackjack_profile(callback.message.chat.id, callback.from_user.id)
        await _ack(callback)
        return await callback.message.answer(
            tr(
                "games.blackjack.table_handlers.help_game_2",
                escape_callback_from_user_firs=escape(callback.from_user.first_name),
                title_profile__wins=title(profile['wins']),
                profile__total_games=profile['total_games'],
                profile__wins=profile['wins'],
                profile__losses=profile['losses'],
                profile__draws=profile['draws'],
                achievements_profile=achievements(profile),
            ), parse_mode="HTML")
    if callback.data == "bj:rules":
        await _ack(callback)
        return await callback.message.answer(
            tr("games.blackjack.table_handlers.rules") + "\n\n"
            + tr("games.blackjack.table_handlers.bet") + "\n"
            + tr("games.blackjack.table_handlers.group_bet")
            + tr("games.blackjack.table_handlers.help_game_3")
        )
    await _ack(callback, hint, alert=True)


@router.callback_query(F.data == "bj:table")
@router.callback_query(F.data.startswith("bt:"))
async def table_click(callback, blackjack, bot):
    msg = callback.message
    if not accessible_message(msg):
        return await _ack(callback)
    chat, uid = msg.chat.id, callback.from_user.id
    async with locks[chat % len(locks)]:
        try:
            if callback.data == "bj:table":
                if chat >= 0 or not (await settings.get_settings(chat)).get("games_enabled"):
                    raise InvalidMove(tr("games.blackjack.table_handlers.table_click"))
                with blackjack.opening_table((chat, uid), msg.message_id):
                    existing = await table_store.lookup(chat)
                    if existing and existing.phase != "closed":
                        if await publish(bot, chat, existing):
                            raise InvalidMove(tr("games.blackjack.table_handlers.table_click_2"))
                        table = await table_store.change(chat, existing.mid, existing.version,
                                                         "replace", replacement_mid=msg.message_id)
                    else:
                        table = await table_store.change(chat, msg.message_id, 0, "create", uid)
            else:
                match = re.fullmatch(r"bt:([0-9]{1,16}):(start|leave|again|hit|stand|double|split|[0-9]{1,8})", callback.data)
                if not match:
                    raise InvalidMove(tr("games.blackjack.table_handlers.table_click_3"))
                version, action = match.groups()
                stake = int(action) if action.isdigit() else 0
                if action.isdigit() and stake not in STAKES:
                    raise InvalidMove(tr("games.blackjack.table_handlers.table_click_4"))
                if (stake or action in ("again", "start")) and not (
                    await settings.get_settings(chat)
                ).get("games_enabled"):
                    raise InvalidMove(tr("games.blackjack.table_handlers.table_click_5"))
                table = await table_store.change(chat, msg.message_id, int(version),
                                                 "bet" if stake else action, uid,
                                                 callback.from_user.first_name[:24], stake)
        except InvalidMove as exc:
            return await _ack(callback, str(exc), alert=True)
        await _ack(callback)
        await publish(bot, chat, table)


def _marked(reply, marker: str) -> bool:
    return bool(reply.reply_markup and any(
        button.callback_data == marker
        for row in reply.reply_markup.inline_keyboard for button in row
    ))


@router.message(Command(re.compile(r"bet[0-9]+$")))
async def missing_space(message):
    await message.answer(tr("games.blackjack.table_handlers.missing_space"))


@router.message(Command("bet"))
async def custom(message, blackjack, bot):
    if message.sender_chat or not message.from_user:
        return await message.answer(tr("games.blackjack.table_handlers.custom"))
    private = message.chat.type == "private"
    reply = message.reply_to_message
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        return await message.answer(tr("games.blackjack.table_handlers.bet") if private else tr("games.blackjack.table_handlers.group_bet"))
    if not re.fullmatch(r"[0-9]+", args[1]):
        return await message.answer(tr("games.blackjack.table_handlers.custom_2"))
    if not re.fullmatch(r"[1-9][0-9]{0,7}", args[1]):
        return await message.answer(tr("games.blackjack.table_handlers.bet"))
    stake = int(args[1])
    if not valid_stake(stake):
        return await message.answer(tr("games.blackjack.table_handlers.bet"))
    if not reply and not private:
        return await message.answer(tr("games.blackjack.table_handlers.group_bet"))
    if reply and (not reply.from_user or reply.from_user.id != bot.id):
        return await message.answer(tr("games.blackjack.table_handlers.custom_3"))
    key = chat, uid = message.chat.id, message.from_user.id
    if not (await settings.get_settings(chat)).get("games_enabled"):
        return await message.answer(tr("games.blackjack.table_handlers.table_click_5"))
    existing = await table_store.lookup(chat) if not private else None
    try:
        if existing and existing.mid == reply.message_id and existing.phase == "lobby":
            if not _marked(reply, f"bt:{existing.version}:start"):
                raise InvalidMove(tr("games.blackjack.table_handlers.custom_4"))
            async with locks[chat % len(locks)]:
                table = await table_store.change(chat, reply.message_id, existing.version, "bet",
                                                 uid, message.from_user.first_name[:24], stake)
                await publish(bot, chat, table)
        else:
            session = blackjack.sessions.get(key)
            if not session or not session.menu_id:
                raise InvalidMove(tr("games.blackjack.table_handlers.custom_5"))
            mid = session.message_id
            if reply and (reply.message_id != mid or not _marked(reply, f"bj:custom:{session.menu_id}")):
                raise InvalidMove(tr("games.blackjack.table_handlers.custom_6"))
            refreshing = session.game is not None
            if refreshing and not session.needs_refresh:
                raise InvalidMove(tr("games.blackjack.table_handlers.custom_7"))
            state = await blackjack.move(key, mid, "stake", stake)
            with blackjack.updating_display(key, mid):
                async with group_language():
                    text, keyboard = render_round(*state)
                    if key in blackjack.sessions:
                        add_button(keyboard, *key, session.menu_id or mid)
                target = reply or message.model_copy(update={"message_id": mid})
                try:
                    shown = await _display(target, None, text, keyboard, edit=True)
                except TelegramAPIError:
                    if not private:
                        raise
                    logger.warning("Не удалось показать карты после принятия ставки")
                    shown = None
                if shown is not None:
                    blackjack.display_updated(key)
            if private:
                if shown is None:
                    return await message.answer(tr("games.blackjack.table_handlers.custom_8"))
                amount = f"{state[0].stake:,}".replace(",", " ")
                notice = (tr("games.blackjack.table_handlers.custom_9") if refreshing else
                          tr("games.blackjack.table_handlers.custom_10", amount=amount))
                await message.answer(
                    notice,
                    reply_parameters=ReplyParameters(message_id=mid, allow_sending_without_reply=True),
                )
    except InsufficientFunds:
        await message.answer(tr("games.blackjack.table_handlers.custom_11"))
    except InvalidMove as error:
        await message.answer(str(error))
