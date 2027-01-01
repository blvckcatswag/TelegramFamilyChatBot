"""Одна карточка матча для всех участников чата."""
from html import escape
from math import ceil
from time import time

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.config import settings as cfg
from app.db.repositories.duel_matches import Match
from app.db.repositories.locales import delivery_locale
from app.i18n import language, tr
from app.miniapp.invitations import add_button
from app.utils.helpers import mention_user


def _text(m: Match) -> str:
    def label(user: int | None, name: str) -> str:
        if user is None or name.startswith("@"):
            return escape(name)
        return mention_user(escape(name), None, user)

    left = label(m.challenger, m.challenger_name)
    right = label(m.opponent, m.opponent_name)
    if m.phase == "waiting":
        return tr("games.duel.send", name_user=left, target=right, minutes=m.minutes,
                  timeout_seconds=cfg.DUEL_ACCEPT_TIMEOUT) + "\n" + tr("games.duel.rules")
    if m.phase == "expired":
        return tr("games.duel.show_expired_duel")
    if m.phase == "rolling":
        return tr("games.duel.rolling", left=left, right=right, round_number=2 if m.first_winner else 1)

    winner, loser = (left, right) if m.winner == m.challenger else (right, left)
    if m.phase == "finished":
        penalty = tr("games.duel." + str(m.penalty), amount=m.amount)
        return tr("games.duel.cb_duel_accept_2", names_winner=winner, names_loser=loser, mute=penalty)
    assert m.deadline is not None
    return tr("games.duel." + m.phase, winner=winner, loser=loser,
              seconds=max(0, ceil(m.deadline - time()))) + "\n" + tr("games.duel.rules")


def _keyboard(m: Match, buttons: list[str]) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(text=tr("games.duel." + action),
                             callback_data=f"duel:{action}:{m.match_key}:{m.version}")
        for action in buttons
    ]
    keyboard = InlineKeyboardMarkup(inline_keyboard=[row] if row else [])
    add_button(keyboard, m.chat_id, 0, "duel:" + m.match_key)
    return keyboard


async def publish(bot: Bot, m: Match, buttons: list[str]) -> int:
    with language(await delivery_locale(m.chat_id)):
        text, keyboard = _text(m), _keyboard(m, buttons)
    if m.message_id:
        try:
            await bot.edit_message_text(text, chat_id=m.chat_id, message_id=m.message_id,
                                        reply_markup=keyboard, parse_mode="HTML")
            return m.message_id
        except Exception:
            if m.phase != "finished":
                raise
    sent = await bot.send_message(m.chat_id, text, reply_markup=keyboard, parse_mode="HTML")
    return sent.message_id
