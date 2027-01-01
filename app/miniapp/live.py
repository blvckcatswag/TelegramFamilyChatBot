"""Доступ к существующим партиям из того же процесса, что обрабатывает кнопки чата."""
import time
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiohttp import web

from app.db import database
from app.db.repositories import blackjack_history, settings
from app.db.repositories.locales import delivery_locale, user_locale
from app.i18n import language
from app.models.games import InsufficientFunds
from app.services.games.blackjack import table_handlers, table_store
from app.services.games.blackjack.engine import valid_stake
from app.services.games.blackjack.service import BlackjackService, InvalidMove, Session
from app.services.games.blackjack.views import render_menu, render_round
from app.services.games.duel_service import Duels

from .api import Connected
from .auth import Launch
from .duel import DuelConnected, Portraits, member_present
from .invitations import Invitations, Target, add_button
from .live_views import receipt, solo_view, table_view
from .practice import Practice


@dataclass
class Player:
    bot: Bot
    service: BlackjackService
    launch: Launch
    target: Target
    locale: str
    checked_until: float = 0

    @property
    def key(self) -> tuple[int, int]:
        return self.target.chat, self.launch.uid

    async def check(self, *, refresh: bool, posting: bool = False) -> None:
        chat, uid = self.key
        db = await database.get_db()
        if not await db.fetchval(
            "SELECT 1 FROM Chat WHERE chat_id=$1 AND is_active AND NOT is_banned", chat,
        ):
            raise web.HTTPForbidden()
        if chat > 0:
            if chat != uid:
                raise web.HTTPForbidden()
            return
        if not refresh and time.monotonic() < self.checked_until:
            return
        self.checked_until = 0
        try:
            member = await self.bot.get_chat_member(chat, uid)
        except TelegramAPIError:
            raise web.HTTPForbidden() from None
        if not member_present(member) or (
            posting and member.status == "restricted" and not getattr(member, "can_send_messages", False)
        ):
            raise web.HTTPForbidden()
        self.checked_until = time.monotonic() + 15

    async def history_response(self) -> web.Response:
        await self.check(refresh=True)
        rows = await blackjack_history.recent(*self.key)
        return web.json_response({"rounds": [
            receipt(number, item, item["balance"], item["delta"]) for number, item in rows
        ]})

    async def view(self) -> dict:
        chat, uid = self.key
        enabled = bool((await settings.get_settings(chat)).get("games_enabled"))
        with language(self.locale):
            if self.target.owner:
                profile = await self.service.accounts.get_blackjack_profile(chat, uid)
                return solo_view(self.service.sessions.get(self.key), self.service.finished.get(self.key),
                                 self.target.ref, profile, enabled)
            table = await table_store.lookup(chat)
            if not table or str(table.mid) != self.target.ref:
                raise web.HTTPForbidden()
            profile = await self.service.accounts.get_blackjack_profile(chat, uid)
            return table_view(table, uid, profile, enabled)

    async def response(self, command: dict | None) -> web.Response:
        await self.check(refresh=command is not None)
        if not command:
            return web.json_response(await self.view())
        if self.target.owner:
            return await self.apply(command)
        chat = self.target.chat
        async with table_handlers.locks[chat % len(table_handlers.locks)]:
            return await self.apply(command)

    async def apply(self, command: dict) -> web.Response:
        before = await self.view()
        if command["version"] != before["version"]:
            return web.json_response(before, status=409)
        action = command["action"]
        stake = command.get("stake", 0)
        if action not in before["actions"] or (
            not valid_stake(stake) if action in ("bet", "deal") else stake != 0
        ):
            return web.json_response(before, status=422)
        status = 200
        try:
            if self.target.owner:
                if action == "repeat":
                    await self.repeat()
                else:
                    await self.solo(action, stake)
            else:
                chat, uid = self.key
                table = await table_store.change(
                    chat, int(self.target.ref), int(before["version"]),
                    "again" if action == "repeat" else action, uid, self.launch.name, stake,
                )
                try:
                    await table_handlers.publish(self.bot, chat, table)
                except TelegramAPIError:
                    # Ход уже сохранён. Повтор публикации выполнит watch().
                    pass
        except (InvalidMove, InsufficientFunds):
            status = 422
        after = await self.view()
        if status == 422 and before["version"] != after["version"]:
            status = 409
        return web.json_response(after, status=status)

    async def repeat(self) -> None:
        # Новое сообщение исключает ставку со старой клавиатуры.
        if not self.service.reserve(self.key, None):
            raise InvalidMove
        try:
            chat, uid = self.key
            profile = await self.service.accounts.get_blackjack_profile(chat, uid)
            with language(await delivery_locale(chat)):
                text, buttons = render_menu(profile, self.target.ref)
                add_button(buttons, chat, uid, self.target.ref)
            sent = await self.bot.send_message(chat, text, reply_markup=buttons, parse_mode="HTML")
            self.service.open(self.key, sent.message_id, menu_id=self.target.ref)
        finally:
            self.service.release(self.key)

    async def solo(self, action: str, stake: int) -> None:
        session: Session = self.service.sessions[self.key]
        mid = session.message_id
        revision = session.game.revision if session.game else ""
        state = await self.service.move(
            self.key, mid, "stake" if action == "deal" else action, stake, revision=revision,
        )
        with self.service.updating_display(self.key, mid):
            chat, uid = self.key
            with language(await delivery_locale(chat)):
                text, buttons = render_round(*state)
                if state[1] is None:
                    add_button(buttons, chat, uid, self.target.ref)
            try:
                await self.bot.edit_message_text(
                    text, chat_id=chat, message_id=mid, reply_markup=buttons, parse_mode="HTML",
                )
            except TelegramBadRequest as error:
                if "message is not modified" not in error.message.lower():
                    return
            except TelegramAPIError:
                return
            self.service.display_updated(self.key)


def connector(bot: Bot, service: BlackjackService, links: Invitations, duels: Duels | None = None):
    portraits = Portraits(bot)

    async def connect(launch: Launch, practice: Practice | None = None) -> tuple[Connected, str]:
        if not launch.invitation:
            from .rooms import Rooms

            locale = await user_locale(launch.uid, launch.locale)
            return Rooms(bot, service, launch, locale, practice or Practice(), duels, portraits), locale
        target = links.read(launch.invitation, launch.uid)
        if not target:
            raise web.HTTPUnauthorized()
        player = Player(bot, service, launch, target, "ru")
        await player.check(refresh=True)
        if target.ref.startswith("duel:"):
            if not duels or target.owner or target.chat >= 0:
                raise web.HTTPForbidden()
            game = DuelConnected(player, duels, target.ref[5:], portraits)
            await game.state()
            player.locale = await user_locale(launch.uid, launch.locale)
            return game, player.locale
        if not target.owner:
            table = await table_store.lookup(target.chat)
            if not table or str(table.mid) != target.ref:
                raise web.HTTPForbidden()
        else:
            session = service.sessions.get(player.key)
            last = service.finished.get(player.key)
            ref = (session.menu_id or str(session.message_id)) if session else last.ref if last else None
            if target.ref != ref:
                raise web.HTTPForbidden()
        player.locale = await user_locale(launch.uid, launch.locale)
        return player, player.locale

    return connect
