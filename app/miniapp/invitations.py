"""Адрес стола и владелец соло передаются только в зашифрованном приглашении."""
import base64
import hmac
import json
from contextvars import ContextVar
from dataclasses import dataclass

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from cryptography.fernet import Fernet, InvalidToken

from app.i18n import current


@dataclass(frozen=True)
class Target:
    chat: int
    owner: int
    ref: str


class Invitations:
    def __init__(self, username: str, token: str):
        self.username = username
        key = hmac.digest(token.encode(), b"family-blackjack-invitations-v1", "sha256")
        self.cipher = Fernet(base64.urlsafe_b64encode(key))

    def link(self, chat: int, owner: int, ref: str) -> str:
        raw = json.dumps([chat, owner, ref]).encode()
        invitation = self.cipher.encrypt(raw).decode().rstrip("=")
        return f"https://t.me/{self.username}?startapp={invitation}"

    def read(self, invitation: str, user: int) -> Target | None:
        try:
            raw = self.cipher.decrypt((invitation + "=" * (-len(invitation) % 4)).encode(), ttl=86400)
        except InvalidToken:
            return None
        target = Target(*json.loads(raw))
        if target.owner and target.owner != user:
            return None
        if target.chat > 0 and target.chat != user:
            return None
        return target


active: ContextVar[Invitations | None] = ContextVar("miniapp_links", default=None)


def add_button(keyboard: InlineKeyboardMarkup, chat: int, owner: int, ref: str | int) -> None:
    links = active.get()
    if not links:
        return
    text = "🎰 Відкрити Mini App" if current.get() == "uk" else "🎰 Открыть Mini App"
    keyboard.inline_keyboard.append([
        InlineKeyboardButton(text=text, url=links.link(chat, owner, str(ref)))
    ])
