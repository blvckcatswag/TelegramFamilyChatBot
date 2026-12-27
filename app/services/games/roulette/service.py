"""Coordinate Telegram and timer events without holding database locks across network I/O."""
from app.i18n import language, personal, tr
from app.db.repositories.locales import delivery_locale
import asyncio
import json
from html import escape
from typing import Protocol
from weakref import WeakValueDictionary

from aiogram import Bot

from app.models.roulette import Lobby, Player, Round
from app.config import settings as cfg
from app.db.repositories import roulette as repo, settings
from ..common import apply_mute, cooldown
from . import engine
from .views import _collecting_text, _edit_msg, _edit_or_send, _final_text, _join_kb, _playing_text, _shoot_kb

COLLECT_TIMEOUT = cfg.ROULETTE_JOIN_TIMEOUT
TURN_TIMEOUT = 60
SHOOT_DELAY = 2.0
SOLO_SHOOT_DELAY = 7.0


class RouletteTimers(Protocol):
    def schedule_roulette_collect(self, chat_id: int, seconds: int) -> None: ...
    def schedule_roulette_turn(self, chat_id: int, seconds: int, token: str) -> None: ...
    def cancel_roulette_job(self, chat_id: int, kind: str) -> None: ...


def _check_cooldown_sync(last: str | None) -> int | None:
    return cooldown(last, cfg.ROULETTE_COOLDOWN_MINUTES)


async def _apply_mute(bot: Bot, chat_id: int, loser: Player) -> str:
    return await apply_mute(bot, chat_id, loser["id"], cfg.ROULETTE_MUTE_MINUTES, "roulette", loser["name"])


def timer_token(game: Round) -> str:
    return f"{game['msg_id']}:{engine.turn_id(game)}"


class RouletteService:
    def __init__(self, bot: Bot, timers: RouletteTimers):
        self.bot = bot
        self.timers = timers
        self._locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    def _lock(self, chat: int) -> asyncio.Lock:
        return self._locks.setdefault(chat, asyncio.Lock())

    async def _display(self, game: Lobby, text: str, keyboard):
        chat, old = game["chat_id"], game["msg_id"]
        new = await _edit_or_send(self.bot, chat, old, text, keyboard)
        if new != old:
            await repo.update_active_roulette(chat, msg_id=new)
            game["msg_id"] = new

    async def enter(self, chat: int, user: int, name: str, *, create=False, message_id=None):
        """Command creates or joins, menu joins or shows help, game button only joins."""
        async with self._lock(chat):
            if not (await settings.get_settings(chat)).get("games_enabled"):
                return tr("games.roulette.service.enter", locale=personal.get())
            row = await repo.get_active_roulette(chat)
            if message_id is not None and (not row or row["msg_id"] != message_id):
                return tr("games.roulette.service.enter_2", locale=personal.get())
            player: Player = {"id": user, "name": name}
            if not row:
                if not create:
                    return None
                remaining = _check_cooldown_sync(await repo.get_last_roulette_time(chat, user))
                if remaining:
                    return tr("games.roulette.service.enter_3", locale=personal.get(), remaining=remaining)
                sent = await self.bot.send_message(chat, tr("games.roulette.service.enter_4"))
                await repo.create_active_roulette(chat, sent.message_id, json.dumps([player]))
                lobby = Lobby(chat_id=chat, msg_id=sent.message_id, players=[player])
                self.timers.schedule_roulette_collect(chat, COLLECT_TIMEOUT)
                await self._display(lobby, _collecting_text(lobby), _join_kb())
                return None

            game = engine._parse_game(row)
            if game["phase"] != "collecting":
                return tr("games.roulette.service.enter_5", locale=personal.get())
            players = game["players"]
            if any(p["id"] == user for p in players):
                return tr("games.roulette.service.enter_6", locale=personal.get())
            players.append(player)
            if len(players) >= cfg.ROULETTE_MAX_PLAYERS:
                engine.start(game)
                await self._commit(game)
                self.timers.cancel_roulette_job(chat, "collect")
            else:
                await repo.update_active_roulette(chat, players=json.dumps(players))
                await self._display(game, _collecting_text(game), _join_kb())
            return tr("games.roulette.service.enter_7", locale=personal.get())

    async def _commit(self, game: Round):
        chat = game["chat_id"]
        if game["phase"] == "finished":
            await self.finish(game)
            return
        await repo.update_active_roulette(
            chat, players=json.dumps(game["players"]), phase="playing",
            play_order=json.dumps(game["play_order"]), results=json.dumps(game["results"]),
            bullet_pos=game["bullet_pos"], current_idx=game["current_idx"],
            shot_count=game["shot_count"],
        )
        await self.show_turn(game, TURN_TIMEOUT)

    async def show_turn(self, game: Round, seconds: int):
        with language(await delivery_locale(game["chat_id"])):
            await self._display(game, _playing_text(game), _shoot_kb(engine.turn_id(game)))
        self.timers.schedule_roulette_turn(game["chat_id"], seconds, timer_token(game))

    async def finish(self, game: Round):
        chat = game["chat_id"]
        loser_id = game.get("loser_id") or 0
        participants = json.dumps([p["id"] for p in game["players"]])
        if not await repo.complete_round(chat, game["msg_id"], participants, loser_id):
            return
        self.timers.cancel_roulette_job(chat, "turn")
        with language(await delivery_locale(chat)):
            text = _final_text(game)
            loser = next((p for p in game["players"] if p["id"] == loser_id), None)
            if loser:
                text += "\n" + await _apply_mute(self.bot, chat, loser)
            await _edit_or_send(self.bot, chat, game["msg_id"], text)

    async def collect_timeout(self, chat: int):
        with language(await delivery_locale(chat)):
            async with self._lock(chat):
                row = await repo.get_active_roulette(chat)
                if not row or row["phase"] != "collecting":
                    return
                game = engine._parse_game(row)
                if not game["players"]:
                    await repo.delete_active_roulette(chat)
                    await _edit_or_send(self.bot, chat, game["msg_id"], tr("games.roulette.service.collect_timeout"))
                    return
                engine.start(game)
                if len(game["players"]) == 1:
                    name = escape(game["players"][0]["name"])
                    await _edit_msg(self.bot, chat, game["msg_id"],
                                    tr("games.roulette.service.collect_timeout_2", name=name))
                    await asyncio.sleep(SOLO_SHOOT_DELAY)
                    engine.shoot(game, solo=True)
                await self._commit(game)

    async def turn_timeout(self, chat: int, token: str | None = None):
        with language(await delivery_locale(chat)):
            async with self._lock(chat):
                row = await repo.get_active_roulette(chat)
                if not row or row["phase"] != "playing":
                    return
                game = engine._parse_game(row)
                if token is not None and token != timer_token(game):
                    return
                engine.miss_turn(game)
                await self._commit(game)

    async def shoot(self, chat: int, user: int, message_id: int, turn: str) -> str | None:
        async with self._lock(chat):
            row = await repo.get_active_roulette(chat)
            if not row or row["phase"] != "playing" or row["msg_id"] != message_id:
                return tr("games.roulette.service.enter_2", locale=personal.get())
            game = engine._parse_game(row)
            if turn != engine.turn_id(game):
                return tr("games.roulette.service.shoot", locale=personal.get())
            player = engine._current_player(game)
            if not player or user != player["id"]:
                return tr("games.roulette.service.shoot_2", locale=personal.get())
            # Keep the existing timer until commit. Its token cannot consume the next turn.
            suspense = _playing_text(game, suspense=True)
            await _edit_msg(self.bot, chat, message_id, suspense)
            await asyncio.sleep(SHOOT_DELAY)
            engine.shoot(game)
            await self._commit(game)
            return None
