from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.texts.core import BUTTON_UNAVAILABLE
from app.config import settings as cfg
from app.utils.helpers import accessible_message, safe_edit_text
from .service import RouletteService

router = Router()


@router.message(Command("roulette"))
async def cmd_roulette(message: Message, roulette: RouletteService):
    if message.from_user is None:
        return
    user = message.from_user
    result = await roulette.enter(message.chat.id, user.id, user.first_name, create=True)
    if result:
        await message.answer(result)


@router.callback_query(F.data == "game:roulette")
@router.callback_query(F.data == "roulette:join")
@router.callback_query(F.data.startswith("roulette:join:"))
async def cb_join(callback: CallbackQuery, roulette: RouletteService):
    message, user = callback.message, callback.from_user
    if not accessible_message(message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    menu = callback.data == "game:roulette"
    result = await roulette.enter(
        message.chat.id, user.id, user.first_name, message_id=None if menu else message.message_id,
    )
    if result:
        await callback.answer(result, show_alert=not result.startswith("✅"))
        return
    await safe_edit_text(
        message, "🔫 <b>Русская рулетка</b>\n\nИспользуй /roulette для запуска.\n"
        f"2–6 игроков, 1 минута на сбор.\nПроигравший получает мут на {cfg.ROULETTE_MUTE_MINUTES} мин.\n"
        "Соло: 1/6 шанс мута.", parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("roulette:shoot:"))
async def cb_shoot(callback: CallbackQuery, roulette: RouletteService):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    result = await roulette.shoot(
        callback.message.chat.id, callback.from_user.id, callback.message.message_id,
        callback.data.removeprefix("roulette:shoot:"),
    )
    await callback.answer(result)
