import logging
from asyncio import sleep
from uuid import uuid4

import sentry_sdk
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.miniapp.invitations import add_button
from app.db.repositories.locales import delivery_locale
from app.i18n import game, language, group_language, personal, tr
from app.db.repositories import settings
from app.db.repositories.blackjack import InsufficientFunds
from app.texts.games import GAMES_DISABLED
from app.texts.blackjack import BJ_BALANCE_ZERO, BJ_TIMEOUT
from app.utils.helpers import accessible_message, safe_edit_text
from . import table_store
from .engine import STAKES, _score
from .service import BlackjackService, InvalidMove, Session
from .views import _borrow_kb, _play_again_kb, cancellation_text, render_menu, render_offer, render_round

router = Router()
logger = logging.getLogger(__name__)


async def _ack(callback: CallbackQuery, text: str | None = None, *, alert: bool = False) -> None:
    try:
        await callback.answer(text, show_alert=alert)
    except TelegramAPIError:
        # Ошибка подтверждения кнопки не должна прерывать показ уже сделанного хода.
        logger.warning("Не удалось подтвердить кнопку блэкджека")


async def _display(message: Message, callback: CallbackQuery | None,
                   text: str, keyboard: InlineKeyboardMarkup, *, edit: bool = False) -> int | None:
    """Повторяем только запрос к Telegram, не ход и не списание ставки."""
    remaining = 60
    for attempt in range(3):
        try:
            if callback is None and not edit:
                sent = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
                return sent.message_id
            await safe_edit_text(message, text, reply_markup=keyboard, parse_mode="HTML")
            if callback and not attempt:
                await _ack(callback)
            return message.message_id
        except TelegramRetryAfter as exc:
            delay = max(1, exc.retry_after)
            retry = attempt < 2 and delay <= remaining
            if callback and not attempt:
                notice = tr(
                    "games.blackjacks.display" if retry else "games.blackjacks.display_2",
                    delay=delay, locale=personal.get(),
                )
                await _ack(callback, notice)
            if not retry:
                sentry_sdk.capture_exception(exc, level="warning")
                logger.warning("Лимит Telegram в блэкджеке, пауза %s с", delay)
                return None
            remaining -= delay
            await sleep(delay)
    return None


async def show_split_timeout(bot: Bot, chat_id: int, message_id: int, game, result, balance):
    with language(await delivery_locale(chat_id)):
        text, keyboard = render_round(game, result, balance)
        text = tr("games.blackjack.split.timeout") + "\n" + text
    try:
        await bot.edit_message_text(
            text, chat_id=chat_id, message_id=message_id,
            reply_markup=keyboard, parse_mode="HTML",
        )
    except TelegramAPIError:
        logger.warning("Не удалось показать итог двух рук")


async def show_timeout(bot: Bot, chat_id: int, message_id: int):
    try:
        with language(await delivery_locale(chat_id)):
            await bot.edit_message_text(
                game(BJ_TIMEOUT), chat_id=chat_id, message_id=message_id, reply_markup=_play_again_kb()
            )
    except TelegramAPIError:
        logger.warning("Could not display blackjack timeout", exc_info=True)


@router.message(Command("blackjack"))
@router.callback_query(F.data == "game:blackjack")
async def cmd_blackjack(event: Message | CallbackQuery, blackjack: BlackjackService):
    if isinstance(event, Message) and event.sender_chat:
        return await event.answer(tr("games.blackjacks.cmd_blackjack"))
    if event.from_user is None:
        return
    if isinstance(event, CallbackQuery):
        if not accessible_message(event.message):
            await event.answer(tr("core.unavailable", locale=personal.get()))
            return
        callback = event
        message = event.message
    else:
        callback = None
        message = event
    key = message.chat.id, event.from_user.id

    async def notify(text: str):
        if callback:
            await _ack(callback, text, alert=True)
        else:
            await message.answer(text)

    if not (await settings.get_settings(key[0])).get("games_enabled"):
        return await notify(game(GAMES_DISABLED))
    if not blackjack.reserve(key, message.message_id if callback else None):
        if callback is None and key in blackjack.sessions:
            try:
                token, seconds = blackjack.offer(key)
                hand = blackjack.sessions[key].game
                async with group_language():
                    text, kb = render_offer(token, seconds, split=bool(hand and hand.split))
                    session = blackjack.sessions[key]
                    add_button(kb, *key, session.menu_id or session.message_id)
            except InvalidMove as error:
                return await notify(str(error))
            return await _display(message, None, text, kb)
        return await notify(tr("games.blackjacks.cmd_blackjack_2"))
    try:
        if callback and key[0] < 0:
            table = await table_store.lookup(key[0])
            if table and table.mid == message.message_id:
                return await notify(tr("games.blackjacks.cmd_blackjack_3"))
        profile = await blackjack.accounts.get_blackjack_profile(*key)
        balance = profile["balance"]
        if balance <= 0:
            async with group_language():
                text, kb = game(BJ_BALANCE_ZERO), _borrow_kb()
        elif balance < 2:
            return await notify(tr("games.blackjacks.cmd_blackjack_4", balance=balance))
        else:
            menu_id = uuid4().hex[:12]
            async with group_language():
                text, kb = render_menu(profile, menu_id)
                add_button(kb, *key, menu_id)
        message_id = await _display(message, callback, text, kb)
        if balance > 0 and message_id is not None:
            blackjack.open(key, message_id, menu_id=menu_id)
    finally:
        blackjack.release(key)


@router.callback_query(F.data.startswith("bj:resume:"))
@router.callback_query(F.data.startswith("bj:cancel:"))
async def manage_game(callback: CallbackQuery, blackjack: BlackjackService):
    if not callback.data or not accessible_message(callback.message):
        return await _ack(callback, tr("core.unavailable", locale=personal.get()))
    message = callback.message
    key = message.chat.id, callback.from_user.id
    _, action, token = callback.data.split(":", 2)

    @group_language()
    async def display(session: Session):
        if session.game:
            if blackjack.escrow:
                balance = await blackjack.escrow.solo_balance(*key, session.game.reserved)
            else:
                balance = (await blackjack.accounts.get_blackjack_profile(*key))["balance"]
            text, kb = render_round(session.game, None, balance)
        else:
            profile = await blackjack.accounts.get_blackjack_profile(*key)
            text, kb = render_menu(profile, session.menu_id or uuid4().hex[:12])
        add_button(kb, *key, session.menu_id or session.message_id)
        return await _display(message, callback, text, kb)

    try:
        if action == "cancel":
            amount = await blackjack.cancel(key, token)
            text = cancellation_text(amount)
            await _ack(callback, text, alert=True)
            try:
                async with group_language():
                    await safe_edit_text(message, cancellation_text(amount), reply_markup=None)
            except TelegramAPIError:
                logger.warning("Не удалось убрать кнопки после отмены блэкджека", exc_info=True)
        else:
            await blackjack.resume(key, token, display)
    except InvalidMove as error:
        await _ack(callback, str(error), alert=True)
    except TelegramAPIError:
        logger.warning("Не удалось перенести карточку блэкджека", exc_info=True)
        await _ack(callback, tr("games.blackjacks.manage_game"), alert=True)


@router.callback_query(F.data.startswith("bj:stake:"))
@router.callback_query(F.data.regexp(r"^bj:(hit|stand|double|split)(:[a-f0-9]{16})?$"))
async def play(callback: CallbackQuery, blackjack: BlackjackService):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    _, action, *args = callback.data.split(":")
    key = callback.message.chat.id, callback.from_user.id
    stake = int(args[0]) if len(args) == 1 and args[0] in {str(s) for s in STAKES} else 0
    try:
        revision = args[0] if args and action != "stake" else ""
        state, refresh_only = await blackjack.move_button(
            key, callback.message.message_id, action, stake, revision,
        )
    except InsufficientFunds:
        return await _ack(callback, tr("games.blackjacks.play"), alert=True)
    except InvalidMove as error:
        await _ack(callback, str(error), alert=True)
        return
    with blackjack.updating_display(key, callback.message.message_id, refresh_only=refresh_only):
        if refresh_only:
            split = state[0].split
            cards = split.hands[split.active] if split else state[0].player_hand
            await _ack(callback, tr("games.blackjack.stale", card=cards[-1], score=_score(cards),
                                    locale=personal.get()))
        async with group_language():
            text, keyboard = render_round(*state)
            session = blackjack.sessions.get(key)
            if session:
                add_button(keyboard, *key, session.menu_id or session.message_id)
        if await _display(callback.message, None if refresh_only else callback, text, keyboard, edit=True) is not None:
            blackjack.display_updated(key)
