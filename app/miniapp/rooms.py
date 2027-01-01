"""Выбор чата только по профилям авторизованного пользователя."""
import asyncio
import secrets
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiohttp import web

from app.db import database
from app.db.repositories import settings
from app.services.games.blackjack import table_handlers, table_store
from app.services.games.blackjack.service import BlackjackService, InvalidMove
from app.services.games.duel_service import Duels, DuelUnavailable

from .api import practice_response
from .auth import Launch
from .duel import DuelConnected, Portraits, challenge
from .invitations import Target
from .live import Player
from .practice import Practice


class StaleRoom(Exception):
    """Выбранная партия изменилась с момента показа списка."""


class Rooms:
    def __init__(self, bot: Bot, service: BlackjackService, launch: Launch, locale: str, practice: Practice,
                 duels: Duels | None, portraits: Portraits):
        self.duels = duels
        self.portraits = portraits
        self.duel: DuelConnected | None = None
        self.bot = bot
        self.service = service
        self.launch = launch
        self.locale = locale
        self.practice = practice
        self.training = False
        self.player: Player | None = None
        self.lock = asyncio.Lock()
        self.keys: dict[str, int] = {}
        self.refs: dict[int, tuple[tuple[str | None, int] | None, int | None]] = {}
        self.version = secrets.token_urlsafe(16)
        self.last: list[dict] = []
        self.refresh = 0.0

    def candidate(self, chat: int, owner: int, ref: str) -> Player:
        return Player(self.bot, self.service, self.launch, Target(chat, owner, ref), self.locale)

    async def list_rooms(self) -> list[dict]:
        if time.monotonic() < self.refresh:
            return self.last
        uid = self.launch.uid
        db = await database.get_db()
        rows = await db.fetch(
            """SELECT p.chat_id, c.title, p.balance, s.games_enabled
               FROM BlackjackProfile p JOIN Chat c USING(chat_id) JOIN Settings s USING(chat_id)
               WHERE p.user_id=$1 AND c.is_active AND NOT c.is_banned
                 AND (p.chat_id<0 OR p.chat_id=$1) ORDER BY p.chat_id""", uid,
        )
        old = {chat: key for key, chat in self.keys.items()}
        keys = {}
        refs = {}
        rooms = []
        for row in rows:
            chat = row["chat_id"]
            try:
                await self.candidate(chat, uid, "").check(refresh=True)
            except web.HTTPForbidden:
                continue
            key = old.get(chat) or secrets.token_urlsafe(12)
            keys[key] = chat
            table = await table_store.lookup(chat) if chat < 0 else None
            solo = self.service.sessions.get((chat, uid))
            refs[chat] = (
                (solo.menu_id, solo.message_id) if solo else None,
                table.mid if table and table.phase != "closed" else None,
            )
            personal = "Особистий чат" if self.locale == "uk" else "Личный чат"
            rooms.append({
                "key": key, "title": row["title"] or (personal if chat > 0 else "Telegram"),
                "enabled": bool(row["games_enabled"]), "balance": row["balance"],
                "solo": solo is not None,
                "table": bool(table and table.phase != "closed") if chat < 0 else None,
            })
        if refs != self.refs:
            self.version = secrets.token_urlsafe(16)
        self.refs = refs
        self.keys = keys
        self.last = rooms
        self.refresh = time.monotonic() + 25
        return rooms

    async def choose(self, chat: int, action: str) -> Player:
        uid = self.launch.uid
        candidate = self.candidate(chat, uid, secrets.token_hex(6))
        async with table_handlers.locks[chat % len(table_handlers.locks)]:
            await candidate.check(refresh=True)
            enabled = (await settings.get_settings(chat)).get("games_enabled")
            if action == "solo":
                existing = self.service.sessions.get((chat, uid))
                ref = (existing.menu_id, existing.message_id) if existing else None
                if self.refs[chat][0] != ref:
                    raise StaleRoom
                if existing:
                    return self.candidate(chat, uid, existing.menu_id or str(existing.message_id))
                if not enabled:
                    raise InvalidMove
                await candidate.repeat()
                return candidate
            if chat >= 0:
                raise InvalidMove
            table = await table_store.lookup(chat)
            if self.refs[chat][1] != (table.mid if table and table.phase != "closed" else None):
                raise StaleRoom
            if not table or table.phase == "closed":
                if not enabled:
                    raise InvalidMove
                text = "🃏 Спільний стіл" if self.locale == "uk" else "🃏 Общий стол"
                sent = await self.bot.send_message(chat, text)
                table = await table_store.change(chat, sent.message_id, 0, "create", uid)
                try:
                    await table_handlers.publish(self.bot, chat, table)
                except TelegramAPIError:
                    # Повтор отображения выполняется watch().
                    pass
            return self.candidate(chat, 0, str(table.mid))

    async def photo_response(self) -> web.Response:
        if not self.duel:
            raise web.HTTPForbidden()
        return await self.duel.photo_response()

    async def response(self, command: dict | None) -> web.Response:
        async with self.lock:
            if self.duel:
                return await self.duel.response(command)
            if self.player:
                return await self.player.response(command)
            if self.training:
                return practice_response(self.practice, command, int(time.monotonic()))
            status = 200
            if command:
                action = command["action"]
                chat = self.keys.get(command.get("room", ""))
                if command["version"] != self.version:
                    status = 409
                elif action == "duel" and self.duels and chat is not None:
                    player = self.candidate(chat, 0, "")
                    try:
                        key = await challenge(player, self.duels, command["username"])
                    except (DuelUnavailable, TelegramAPIError, web.HTTPForbidden):
                        self.refresh = 0
                        status = 422
                    else:
                        self.duel = DuelConnected(player, self.duels, key, self.portraits)
                        return await self.duel.response(None)
                elif action == "practice":
                    self.training = True
                    return practice_response(self.practice, None, int(time.monotonic()))
                elif chat is not None and action in ("solo", "table"):
                    try:
                        self.player = await self.choose(chat, action)
                    except StaleRoom:
                        self.refresh = 0
                        status = 409
                    except (InvalidMove, TelegramAPIError, web.HTTPForbidden):
                        self.refresh = 0
                        status = 422
                    else:
                        return web.json_response(await self.player.view())
                else:
                    status = 422
            rooms = await self.list_rooms()
            actions = ["solo", "table", "practice"]
            if self.duels and any(chat < 0 for chat in self.keys.values()):
                actions.append("duel")
            return web.json_response({
                "mode": "choose", "phase": "choose", "rooms": rooms,
                "version": self.version, "actions": actions,
            }, status=status)

    async def history_response(self) -> web.Response:
        if self.player:
            return await self.player.history_response()
        if self.training:
            self.practice.expire(int(time.monotonic()))
            return web.json_response({"rounds": list(self.practice.history)})
        raise web.HTTPForbidden()
