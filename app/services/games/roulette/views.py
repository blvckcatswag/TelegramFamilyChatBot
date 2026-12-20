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
        InlineKeyboardButton(text="🔫 Я участвую", callback_data="roulette:join"),
    ]])


def _shoot_kb(turn: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔫 Нажать курок", callback_data=f"roulette:shoot:{turn}"),
    ]])


# ── Message builders ─────────────────────────────────────────────────

def _collecting_text(game: Lobby) -> str:
    players = game["players"]
    plist = "\n".join(
        f"  {i + 1}. {escape(p['name'])}" for i, p in enumerate(players)
    )
    return (
        f"🔫 <b>Русская рулетка!</b>\n\n"
        f"Барабан на 6 позиций, 1 патрон.\n"
        f"⏳ 1 минута на сбор!\n\n"
        f"<b>Участники ({len(players)}):</b>\n{plist}"
    )


def _playing_text(game: Round) -> str:
    lines = [f"🎰 <b>Русская рулетка</b> | Выстрел {game['shot_count'] + 1} из 6\n"]
    for r in game["results"]:
        lines.append(r)
    cp = _current_player(game)
    if cp and game["phase"] == "playing":
        lines.append(f"\n🔫 <b>{escape(cp['name'])}</b> — ТВОЙ ХОД")
    return "\n".join(lines)


def _final_text(game: Round) -> str:
    lines = ["🎰 <b>Русская рулетка — ФИНАЛ</b>\n"]
    for r in game["results"]:
        lines.append(r)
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
