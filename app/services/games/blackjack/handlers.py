import logging
from asyncio import sleep

import sentry_sdk
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.texts.core import BUTTON_UNAVAILABLE
from app.db.repositories import settings
from app.texts.games import GAMES_DISABLED
from app.texts.blackjack import BJ_BALANCE_ZERO, BJ_TIMEOUT
from app.utils.helpers import accessible_message, safe_edit_text
from .engine import STAKES
from .service import BlackjackService, InvalidMove
from .views import _borrow_kb, _play_again_kb, _stake_kb, render_round

router = Router()
logger = logging.getLogger(__name__)


async def _ack(callback: CallbackQuery, text: str | None = None, *, alert: bool = False) -> None:
    try:
        await callback.answer(text, show_alert=alert)
    except TelegramAPIError:
        # Ошибка подтверждения кнопки не должна прерывать показ уже сделанного хода.
        logger.warning("Не удалось подтвердить кнопку блэкджека")


async def _display(message: Message, callback: CallbackQuery | None,
                   text: str, keyboard: InlineKeyboardMarkup) -> int | None:
    """Повторяем только запрос к Telegram, не ход и не списание ставки."""
    remaining = 60
    for attempt in range(3):
        try:
            if callback is None:
                sent = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
                return sent.message_id
            await safe_edit_text(message, text, reply_markup=keyboard, parse_mode="HTML")
            if not attempt:
                await _ack(callback)
            return message.message_id
        except TelegramRetryAfter as exc:
            delay = max(1, exc.retry_after)
            retry = attempt < 2 and delay <= remaining
            if callback and not attempt:
                notice = (f"Telegram ограничил обновления. Повторю через {delay} с."
                          if retry else f"Пауза Telegram. Попробуй снова через {delay} с.")
                await _ack(callback, notice)
            if not retry:
                sentry_sdk.capture_exception(exc, level="warning")
                logger.warning("Лимит Telegram в блэкджеке, пауза %s с", delay)
                return None
            remaining -= delay
            await sleep(delay)
    return None


async def show_timeout(bot: Bot, chat_id: int, message_id: int):
    try:
        await bot.edit_message_text(
            BJ_TIMEOUT, chat_id=chat_id, message_id=message_id, reply_markup=_play_again_kb()
        )
    except TelegramAPIError:
        logger.warning("Could not display blackjack timeout", exc_info=True)


@router.message(Command("blackjack"))
@router.callback_query(F.data == "game:blackjack")
async def cmd_blackjack(event: Message | CallbackQuery, blackjack: BlackjackService):
    if event.from_user is None:
        return
    if isinstance(event, CallbackQuery):
        if not accessible_message(event.message):
            await event.answer(BUTTON_UNAVAILABLE)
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
        return await notify(GAMES_DISABLED)
    if not blackjack.reserve(key, message.message_id if callback else None):
        return await notify("🃏 У тебя уже идёт игра или это сообщение занято.")
    try:
        profile = await blackjack.accounts.get_blackjack_profile(*key)
        balance = profile["balance"]
        if balance <= 0:
            text, kb = BJ_BALANCE_ZERO, _borrow_kb()
        elif balance < min(STAKES):
            return await notify(f"💰 Баланс {balance}💰 — слишком мало для ставки. Получи /weekly")
        else:
            text = f"🃏 <b>Блэкджек</b>\n\n💰 Баланс: {balance}💰\n\nВыбери ставку:"
            kb = _stake_kb(profile)
        message_id = await _display(message, callback, text, kb)
        if balance > 0 and message_id is not None:
            blackjack.open(key, message_id)
    finally:
        blackjack.release(key)


@router.callback_query(F.data.startswith("bj:stake:"))
@router.callback_query(F.data.in_({"bj:hit", "bj:stand", "bj:double"}))
async def play(callback: CallbackQuery, blackjack: BlackjackService):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    _, action, *args = callback.data.split(":")
    key = callback.message.chat.id, callback.from_user.id
    stake = int(args[0]) if len(args) == 1 and args[0] in {str(s) for s in STAKES} else 0
    try:
        state = await blackjack.move(key, callback.message.message_id, action, stake)
    except InvalidMove as error:
        await _ack(callback, str(error), alert=True)
        return
    with blackjack.updating_display(key, callback.message.message_id):
        text, keyboard = render_round(*state)
        if await _display(callback.message, callback, text, keyboard) is not None:
            blackjack.display_updated(key)
