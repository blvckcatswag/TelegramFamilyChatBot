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
from .engine import STAKES, _score, valid_stake
from .handlers import _ack, _display
from .service import InvalidMove
from .views import achievements, render_round, title

router = Router()
logger = logging.getLogger(__name__)
locks = [asyncio.Lock() for _ in range(64)]
BET = "Напиши /bet 1500. Ставка — чётное число от 2 до 10 000 000 в пределах баланса."
GROUP_BET = "В группе ответь на карточку игры командой /bet 1500."
RULES = ("Ближе к 21 без перебора. Туз 1 или 11, картинки 10. Дилер стоит на 17. "
         "Блэкджек 3:2, победа 1:1, ничья — возврат. Удвоение даёт одну карту. Шесть колод.")


def _result(delta: int, *, session: bool = False) -> str:
    if delta > 0:
        label = "чистый выигрыш" if session else "выигрыш за раздачу"
        return f"{label} +{delta}💰"
    if delta < 0:
        label = "чистый проигрыш" if session else "проигрыш за раздачу"
        return f"{label} −{-delta}💰"
    return "без изменений · 0💰" if session else "ничья за раздачу · возврат ставки"


def render(table):
    def button(text, action):
        return Button(text=text, callback_data=f"bt:{table.version}:{action}")

    lines = ["🃏 Общий стол"]
    if table.dealer:
        lines.append(f"Раздача {table.rounds}")
    rows = []
    if table.phase == "lobby":
        lines += [f'👑 <a href="tg://user?id={table.host}">Хозяин</a> · 2–6 игроков',
                  "Ставка занимает место. Приглашайте друзей!",
                  "Через 60 секунд с открытия лобби стол стартует или вернёт ставки, если игроков меньше двух."]
        rows = [[button(str(s), str(s)) for s in STAKES],
                [button("Старт", "start"), button("Выйти", "leave")]]
    elif table.phase == "play":
        lines += [f"Дилер · {table.dealer[0]} 🂠", "На ход 30 с, затем автоматически «Хватит»."]
        rows = [[button("Ещё", "hit"), button("Хватит", "stand")]]
        if len(table.turn.hands[0]) == 2:
            rows.append([button("Удвоить", "double")])
    elif table.phase == "result":
        rows = [[button("Реванш · 60 с", "again")]]
    else:
        lines.append("Стол закрыт.")
    if table.phase in ("result", "closed") and table.dealer:
        lines.append(f"Дилер · {' '.join(table.dealer)} ({_score(table.dealer)})")
        if _score(table.dealer) > 21:
            lines.append("У дилера перебор. Все игроки без перебора выиграли.")
    for p in table.players:
        prefix = "👉 " if table.phase == "play" and table.turn is p else ""
        line = f'{prefix}<a href="tg://user?id={p.uid}">{escape(p.name)}</a> · {p.stake}💰'
        if p.doubled:
            line += " (×2)"
        if p.hands:
            line += f" · {' '.join(p.hands[0])} ({_score(p.hands[0])})"
        if p.outcome:
            line += f" → {_result(p.delta)}"
        elif table.phase == "closed":
            line += " · возврат"
        lines.append(line)
    completed = table.rounds - int(table.phase == "play")
    if completed > 0:
        lines.append(f"\nИтоги сессии · завершено раздач: {completed}")
        active = [str(p.uid) for p in table.players if str(p.uid) in table.totals]
        others = [uid for uid in table.totals if uid not in active]
        visible = active + others[-(12 - len(active)):]
        for uid in visible:
            total = table.totals[uid]
            lines.append(f'<a href="tg://user?id={uid}">{escape(table.names[uid])}</a> · {title(table.wins[uid])} · {_result(total, session=True)}')
        if len(table.totals) > len(visible):
            lines.append(f"Скрыто участников · {len(table.totals) - len(visible)}")
        lines.append("Текущий баланс · /balance")
    if rows:
        rows.append([Button(text="Правила", callback_data="bj:rules"),
                     Button(text="Статистика", callback_data="bj:stats")])
        if table.phase == "lobby":
            rows.append([Button(text="Своя ставка", callback_data="bj:custom")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


retry_at: dict[int, float] = {}


async def publish(bot, chat, table) -> bool:
    """Возвращает False, если карточка удалена или её больше нельзя редактировать."""
    if retry_at.get(chat, 0) > time.time():
        return True
    retry_at.pop(chat, None)
    text, keyboard = render(table)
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
    hint = ("Отправь отдельным сообщением /bet 1500. Карты появятся в этом меню."
            if callback.message.chat.type == "private" else GROUP_BET)
    if callback.data == "bj:stats":
        profile = await blackjack.accounts.get_blackjack_profile(callback.message.chat.id, callback.from_user.id)
        await _ack(callback)
        return await callback.message.answer(
            f"{escape(callback.from_user.first_name)} · {title(profile['wins'])}\n"
            f"Партий {profile['total_games']} · побед {profile['wins']} · поражений {profile['losses']} · "
            f"ничьих {profile['draws']}\n{achievements(profile)}", parse_mode="HTML")
    if callback.data == "bj:rules":
        await _ack(callback)
        return await callback.message.answer(
            RULES + "\n\n" + BET + "\n" + GROUP_BET + "\n\nОбщий стол · 2–6 игроков. Ставки резервируются сразу. "
            "До старта можно изменить ставку или уйти. Хозяин может начать досрочно. "
            "Через 60 секунд с открытия лобби стол стартует или вернёт ставки. На ход 30 секунд, затем «Хватит». "
            "При реванше ставки выбираются заново.\nТитулы за победы · 1 Счастливчик, 10 Картёжник, "
            "50 Виртуоз, 100 Легенда."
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
                    raise InvalidMove("Стол доступен в группе с включёнными играми.")
                with blackjack.opening_table((chat, uid), msg.message_id):
                    existing = await table_store.lookup(chat)
                    if existing and existing.phase != "closed":
                        if await publish(bot, chat, existing):
                            raise InvalidMove("В этом чате уже есть стол.")
                        table = await table_store.change(chat, existing.mid, existing.version,
                                                         "replace", replacement_mid=msg.message_id)
                    else:
                        table = await table_store.change(chat, msg.message_id, 0, "create", uid)
            else:
                match = re.fullmatch(r"bt:([0-9]{1,16}):(start|leave|again|hit|stand|double|[0-9]{1,8})", callback.data)
                if not match:
                    raise InvalidMove("Кнопка недоступна.")
                version, action = match.groups()
                stake = int(action) if action.isdigit() else 0
                if action.isdigit() and stake not in STAKES:
                    raise InvalidMove("Ставка недоступна.")
                if (stake or action in ("again", "start")) and not (
                    await settings.get_settings(chat)
                ).get("games_enabled"):
                    raise InvalidMove("Игры отключены.")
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
    await message.answer("Поставь пробел после команды: /bet 1500.")


@router.message(Command("bet"))
async def custom(message, blackjack, bot):
    if message.sender_chat or not message.from_user:
        return await message.answer("Для ставки отправь команду от своего имени.")
    private = message.chat.type == "private"
    reply = message.reply_to_message
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        return await message.answer(BET if private else GROUP_BET)
    if not re.fullmatch(r"[0-9]+", args[1]):
        return await message.answer("Введи целое число без дробной части. Например, /bet 1500.")
    if not re.fullmatch(r"[1-9][0-9]{0,7}", args[1]):
        return await message.answer(BET)
    stake = int(args[1])
    if not valid_stake(stake):
        return await message.answer(BET)
    if not reply and not private:
        return await message.answer(GROUP_BET)
    if reply and (not reply.from_user or reply.from_user.id != bot.id):
        return await message.answer("Ответь на карточку игры от этого бота.")
    key = chat, uid = message.chat.id, message.from_user.id
    if not (await settings.get_settings(chat)).get("games_enabled"):
        return await message.answer("Игры отключены.")
    existing = await table_store.lookup(chat) if not private else None
    try:
        if existing and existing.mid == reply.message_id and existing.phase == "lobby":
            if not _marked(reply, f"bt:{existing.version}:start"):
                raise InvalidMove("Карточка устарела. Ответь на обновлённую карточку стола.")
            async with locks[chat % len(locks)]:
                table = await table_store.change(chat, reply.message_id, existing.version, "bet",
                                                 uid, message.from_user.first_name[:24], stake)
                await publish(bot, chat, table)
        else:
            session = blackjack.sessions.get(key)
            if not session or not session.menu_id:
                raise InvalidMove("Нет открытого меню ставок. Открой /blackjack.")
            mid = session.message_id
            if reply and (reply.message_id != mid or not _marked(reply, f"bj:custom:{session.menu_id}")):
                raise InvalidMove("Карточка устарела. Ответь на обновлённое меню /blackjack.")
            refreshing = session.game is not None
            if refreshing and not session.needs_refresh:
                raise InvalidMove("Раздача уже идёт. Продолжай игру на карточке.")
            state = await blackjack.move(key, mid, "stake", stake)
            with blackjack.updating_display(key, mid):
                text, keyboard = render_round(*state)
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
                    return await message.answer("Ставка принята, но карты показать не удалось. Не повторяй ставку.")
                amount = f"{state[0].stake:,}".replace(",", " ")
                notice = ("Карты обновлены. Ставка повторно не списана." if refreshing else
                          f"✅ Ставка {amount} принята. Карты в сообщении выше.")
                await message.answer(
                    notice,
                    reply_parameters=ReplyParameters(message_id=mid, allow_sending_without_reply=True),
                )
    except InsufficientFunds:
        await message.answer("Баланс изменился, проверь /balance и попробуй снова.")
    except InvalidMove as error:
        await message.answer(str(error))
