from app.db.repositories.locales import delivery_locale
from app.i18n import group_language
import logging
from html import escape
from types import SimpleNamespace
from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery

from app.i18n import personal, tr
from app.db.repositories import duels as duels_repo
from app.db.repositories import mutes as mutes_repo
from app.db.repositories import settings as settings_repo
from app.db.repositories import users as users_repo
from app.config import settings as cfg
from app.bot.keyboards.inline import duel_accept_kb
from app.utils.helpers import accessible_message, mention_user, safe_edit_text

from .common import apply_mute, cooldown
from .duel_service import Challenge, Duels, DuelUnavailable, duration

router = Router()
logger = logging.getLogger(__name__)


async def show_expired_duel(bot: Bot, chat_id: int, message_id: int):
    try:
        await bot.edit_message_text(
            tr("games.duel.show_expired_duel", locale=await delivery_locale(chat_id)),
            chat_id=chat_id, message_id=message_id,
        )
    except Exception:
        logger.warning("Could not display expired duel", exc_info=True)


def _name(user) -> str:
    return mention_user(escape(user.first_name or "User"), user.username, user.id)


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
    if message.from_user is None or message.text is None:
        return
    chat, user = message.chat.id, message.from_user
    if not (await settings_repo.get_settings(chat)).get("games_enabled"):
        await message.answer(tr("games.duel.cmd_duel"))
        return
    remaining = cooldown(await duels_repo.get_last_duel_time(chat, user.id), cfg.DUEL_COOLDOWN_MINUTES)
    if remaining:
        await message.answer(tr("games.duel.cmd_duel_2", remaining=remaining))
        return
    args = message.text.split()[1:]
    try:
        opponent = await _opponent(message, bot)
    except DuelUnavailable as error:
        await message.answer(str(error))
        return
    if not args and not opponent:
        await message.answer(tr("games.duel.cmd_duel_3"))
        return
    if opponent:
        if opponent.id == user.id:
            await message.answer(tr("games.duel.cmd_duel_4"))
            return
        if opponent.id == bot.id or getattr(opponent, "is_bot", False):
            await message.answer(tr("games.duel.opponent"))
            return
        if await mutes_repo.is_user_muted(chat, opponent.id):
            await message.answer(tr("games.duel.cmd_duel_5"))
            return

    minutes = duration(args, cfg.DUEL_DEFAULT_MUTE_MINUTES)
    target = _name(opponent) if opponent else escape(args[0])

    @group_language()
    async def send():
        sent = await message.answer(
            tr(
                "games.duel.send",
                name_user=_name(user),
                target=target,
                minutes=minutes,
                timeout_seconds=cfg.DUEL_ACCEPT_TIMEOUT,
            ),
            reply_markup=duel_accept_kb(user.id, minutes), parse_mode="HTML",
        )
        return Challenge(opponent.id if opponent else None, minutes, sent.message_id, _name(user))

    if not await duels.issue(chat, user.id, send):
        await message.answer(tr("games.duel.cmd_duel_6"))


@router.callback_query(F.data.startswith("duel:accept:"))
@group_language()
async def cb_duel_accept(callback: CallbackQuery, bot: Bot, duels: Duels):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    chat, user = callback.message.chat.id, callback.from_user
    try:
        challenger = int(callback.data.split(":")[2])
        challenge = duels.accept(chat, challenger, user.id, callback.message.message_id)
    except ValueError:
        await callback.answer(tr("games.duel.cb_duel_accept", locale=personal.get()), show_alert=True)
        return
    except DuelUnavailable as error:
        await callback.answer(str(error), show_alert=True)
        return

    # Registration is handled by RegisterMiddleware. The button never sets the penalty.
    winner, loser = challenge.winner_and_loser(challenger, user.id)
    await duels_repo.create_duel(chat, challenger, user.id, winner, challenge.minutes)
    names = {challenger: challenge.challenger_name, user.id: _name(user)}
    mute = await apply_mute(bot, chat, loser, challenge.minutes, "duel")
    result = (
        tr("games.duel.cb_duel_accept_2", names_winner=names[winner], names_loser=names[loser], mute=mute)
    )
    try:
        await safe_edit_text(callback.message, result, parse_mode="HTML")
    except Exception:
        await bot.send_message(chat, result, parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "game:duel")
@group_language()
async def cb_duel_info(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message,
        tr("games.duel.cb_duel_info", mute_minutes=cfg.DUEL_DEFAULT_MUTE_MINUTES),
        parse_mode="HTML",
    )
    await callback.answer()
