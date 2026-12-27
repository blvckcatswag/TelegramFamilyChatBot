from app.i18n import game as phrase, tr
from app.models.roulette import Shot
from app.texts.roulette import ROULETTE_DEATH, ROULETTE_SURVIVE
import logging
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.models.roulette import Lobby, Round
from .engine import _current_player

logger = logging.getLogger(__name__)


def _join_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=tr("games.roulette.views.join_kb"), callback_data="roulette:join"),
    ]])


def _shoot_kb(turn: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=tr("games.roulette.views.shoot_kb"), callback_data=f"roulette:shoot:{turn}"),
    ]])


# ── Message builders ─────────────────────────────────────────────────

def _collecting_text(game: Lobby) -> str:
    players = game["players"]
    plist = "\n".join(
        f"  {i + 1}. {escape(p['name'])}" for i, p in enumerate(players)
    )
    return (
        tr("games.roulette.views.collecting_text", len_players=len(players), plist=plist)
    )


def _result(shot: str | Shot) -> str:
    if isinstance(shot, str):
        return shot  # История партий, начатых до обновления.
    name = escape(shot["name"])
    if shot["kind"] == "miss":
        return tr("games.roulette.engine.miss_turn", player=name)
    if shot["kind"] == "death":
        return phrase(ROULETTE_DEATH).format(name=name)
    prefix = "" if shot["kind"] == "solo" else "✅ "
    return prefix + phrase(ROULETTE_SURVIVE[shot["variant"]]).format(name=name)


def _playing_text(game: Round, *, suspense: bool = False) -> str:
    lines = [tr("games.roulette.views.playing_text", shot_number=game['shot_count'] + 1)]
    for r in game["results"]:
        lines.append(_result(r))
    cp = _current_player(game)
    if cp and game["phase"] == "playing":
        lines.append(tr(
            "games.roulette.views.playing_text_2",
            current_player=escape(cp['name']),
            action=tr("games.roulette.service.shoot_4" if suspense else "games.roulette.service.shoot_3"),
        ))
    return "\n".join(lines)


def _final_text(game: Round) -> str:
    lines = [tr("games.roulette.views.final_text")]
    for r in game["results"]:
        lines.append(_result(r))
    return "\n".join(lines)


# ── Telegram message helpers ─────────────────────────────────────────

async def _edit_msg(bot: Bot, chat_id: int, msg_id: int, text: str, kb=None) -> bool:
    try:
        await bot.edit_message_text(
            text, chat_id=chat_id, message_id=msg_id,
            reply_markup=kb, parse_mode="HTML",
        )
        return True
    except TelegramBadRequest as e:
        if "message is not modified" in str(e):
            return True
        logger.warning("Failed to edit roulette msg chat=%s msg=%s: %s", chat_id, msg_id, e)
        return False
    except Exception as e:
        logger.warning("Failed to edit roulette msg chat=%s msg=%s: %s", chat_id, msg_id, e)
        return False


async def _send_fallback(bot: Bot, chat_id: int, text: str, kb=None) -> int | None:
    """Send a new message, return new msg_id or None."""
    try:
        sent = await bot.send_message(chat_id, text, reply_markup=kb, parse_mode="HTML")
        return sent.message_id
    except Exception as e:
        logger.warning("Failed to send fallback msg chat=%s: %s", chat_id, e)
        return None


async def _edit_or_send(bot: Bot, chat_id: int, msg_id: int, text: str, kb=None) -> int:
    """Try to edit; if that fails, send new message. Returns the actual msg_id."""
    ok = await _edit_msg(bot, chat_id, msg_id, text, kb)
    if ok:
        return msg_id
    new_id = await _send_fallback(bot, chat_id, text, kb)
    return new_id or msg_id
