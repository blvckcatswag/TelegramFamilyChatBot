from html import escape
from types import SimpleNamespace

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.config import settings as cfg
from app.db.repositories import users as users_repo
from app.i18n import group_language, personal, tr
from app.utils.helpers import accessible_message, safe_edit_text

from .duel_service import Duels, DuelUnavailable, duration

router = Router()


def _name(user) -> str:
    return f"@{user.username}" if user.username else user.first_name or "User"


async def _opponent(message: Message, bot: Bot):
    """Explicit mentions take priority over replies, including replies to the bot."""
    if message.text is None:
        return
    for entity in message.entities or ():
        if entity.type == "text_mention" and entity.user:
            return entity.user
        if entity.type == "mention":
            username = entity.extract_from(message.text).lstrip("@")
            if username.casefold() == ((await bot.me()).username or "").casefold():
                raise DuelUnavailable(tr("games.duel.opponent"))
            row = await users_repo.get_user_by_username(message.chat.id, username)
            if not row:
                raise DuelUnavailable(tr("games.duel.opponent_2", escape_username=escape(username)))
            return SimpleNamespace(id=row["user_id"], first_name=row["first_name"] or username,
                                   username=row["username"])
    if any(arg.startswith("@") for arg in message.text.split()[1:]):
        raise DuelUnavailable(tr("games.duel.opponent_3"))
    if message.reply_to_message:
        return message.reply_to_message.from_user
    return None


@router.message(Command("duel"))
async def cmd_duel(message: Message, bot: Bot, duels: Duels):
    if (message.from_user is None or message.text is None or message.from_user.is_bot
            or getattr(message, "sender_chat", None) is not None):
        return
    chat, user = message.chat.id, message.from_user
    args = message.text.split()[1:]
    try:
        opponent = await _opponent(message, bot)
        if not args and not opponent:
            raise DuelUnavailable(tr("games.duel.cmd_duel_3"))
        if getattr(opponent, "is_bot", False):
            raise DuelUnavailable(tr("games.duel.opponent"))
        await duels.invite(
            chat, user.id, _name(user), opponent.id if opponent else None,
            _name(opponent) if opponent else args[0], duration(args, cfg.DUEL_DEFAULT_MUTE_MINUTES),
        )
    except DuelUnavailable as error:
        await message.answer(str(error))


@router.callback_query(F.data.startswith("duel:"))
async def cb_duel_accept(callback: CallbackQuery, duels: Duels):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    try:
        _, action, key, raw_version = callback.data.split(":")
        version = int(raw_version)
    except ValueError:
        await callback.answer(tr("games.duel.cb_duel_accept"), show_alert=True)
        return
    try:
        await duels.act(callback.message.chat.id, key, callback.from_user.id, action, version,
                        _name(callback.from_user), message_id=callback.message.message_id)
    except DuelUnavailable as error:
        await callback.answer(str(error), show_alert=True)
        return
    await callback.answer()


@router.callback_query(F.data == "game:duel")
@group_language()
async def cb_duel_info(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message,
        tr("games.duel.cb_duel_info", mute_minutes=cfg.DUEL_DEFAULT_MUTE_MINUTES) + "\n" + tr("games.duel.rules"),
        parse_mode="HTML",
    )
    await callback.answer()
