"""Адаптер общего матча. Идентификаторы участников остаются на сервере."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from io import BytesIO
from time import monotonic
from typing import TYPE_CHECKING

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiohttp import ClientError, web

from app.db.repositories import mutes, users
from app.services.games.duel_service import Duels, DuelUnavailable

if TYPE_CHECKING:
    from .live import Player


class _Thumbnail(BytesIO):
    def write(self, data):
        if self.tell() + len(data) > 128 * 1024:
            raise ValueError("Слишком большое фото")
        return super().write(data)


class Portraits:
    def __init__(self, bot: Bot):
        self.bot = bot
        self.cache: dict[int, tuple[float, bytes]] = {}
        self.locks = [asyncio.Lock() for _ in range(8)]

    async def get(self, uid: int) -> bytes:
        async with self.locks[uid % len(self.locks)]:
            expiry, data = self.cache.get(uid, (0, b""))
            if expiry > monotonic():
                return data
            data = b""
            try:
                async with asyncio.timeout(4):
                    photos = await self.bot.get_user_profile_photos(uid, limit=1)
                    if photos.photos and photos.photos[0]:
                        buf = _Thumbnail()
                        await self.bot.download(photos.photos[0][0], destination=buf)
                        if buf.getvalue().startswith(b"\xff\xd8\xff"):
                            data = buf.getvalue()
            except (TelegramAPIError, ClientError, OSError, ValueError):
                pass
            if len(self.cache) >= 128:
                self.cache.pop(next(iter(self.cache)))
            self.cache[uid] = monotonic() + 300, data
            return data


def member_present(member) -> bool:
    return member.status in ("creator", "administrator", "member") or (
        member.status == "restricted" and getattr(member, "is_member", False)
    )


async def challenge(player: Player, duels: Duels, username: str) -> str:
    chat, uid = player.key
    if chat >= 0 or not re.fullmatch(r"@[A-Za-z0-9_]{1,32}", username):
        raise DuelUnavailable
    await player.check(refresh=True, posting=True)
    if await mutes.is_user_muted(chat, uid):
        raise DuelUnavailable
    row = await users.get_user_by_username(chat, username[1:])
    if not row or row["user_id"] == uid:
        raise DuelUnavailable
    member = await player.bot.get_chat_member(chat, row["user_id"])
    user = member.user
    if (not member_present(member) or user.is_bot or user.id != row["user_id"]
            or not user.username or user.username.casefold() != username[1:].casefold()):
        raise DuelUnavailable
    return await duels.invite(chat, uid, player.launch.name or "User", user.id, "@" + user.username, 30)


@dataclass
class DuelConnected:
    player: Player
    duels: Duels
    key: str
    portraits: Portraits

    async def history_response(self) -> web.Response:
        raise web.HTTPForbidden()

    async def state(self) -> dict:
        chat, uid = self.player.key
        try:
            return await self.duels.state(chat, self.key, uid)
        except DuelUnavailable:
            raise web.HTTPForbidden() from None

    async def photo_response(self) -> web.Response:
        await self.player.check(refresh=False)
        match = await self.state()
        uid = self.player.launch.uid
        if uid not in (match["challenger"], match["opponent"]):
            raise web.HTTPForbidden()
        other = match["opponent"] if uid == match["challenger"] else match["challenger"]
        data = await self.portraits.get(other) if other else b""
        if not data:
            raise web.HTTPNotFound()
        return web.Response(body=data, content_type="image/jpeg")

    async def response(self, command: dict | None) -> web.Response:
        await self.player.check(refresh=command is not None)
        match = await self.state()
        chat, uid = self.player.key
        status = 200
        if command:
            if command["version"] != str(match["version"]):
                status = 409
            elif command.keys() != {"action", "version"} or command["action"] not in match["actions"]:
                status = 422
            else:
                try:
                    match = await self.duels.act(chat, self.key, uid, command["action"],
                                                 match["version"], self.player.launch.name or "User")
                except DuelUnavailable:
                    match = await self.state()
                    status = 409 if command["version"] != str(match["version"]) else 422

        def side(user: int | None) -> str | None:
            if user is None:
                return None
            if user == match["challenger"]:
                return "challenger"
            return "opponent" if user == match["opponent"] else "viewer"

        view = {field: match[field] for field in (
            "phase", "actions", "deadline", "now", "challenger_name", "opponent_name",
            "minutes", "multiplier", "penalty", "amount",
        )}
        view.update(mode="duel", role=side(uid), winner=side(match["winner"]),
                    rare=int.from_bytes(self.key.encode(), "big") % 100 == 0,
                    version=str(match["version"]), hasOpponent=match["opponent"] is not None,
                    second=match["phase"] == "rolling" and match["first_winner"] is not None)
        return web.json_response(view, status=status)
