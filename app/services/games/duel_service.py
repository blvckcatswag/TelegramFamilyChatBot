"""Единый цикл матча для Telegram и Mini App."""
import asyncio
import logging
import secrets
from math import isfinite
from time import time
from weakref import WeakValueDictionary

from aiogram import Bot

from app.config import settings as cfg
from app.db.repositories import duel_matches as matches
from app.db.repositories import duels, mutes, settings
from app.db.repositories.duel_matches import Match
from app.i18n import tr

from .common import cooldown, mute_member
from .duel_views import publish

logger = logging.getLogger(__name__)
ROLL_SECONDS = 2.5
REMATCH_SECONDS = 30


def duration(args: list[str], default: int) -> int:
    minutes = default
    for arg in args:
        try:
            value = float(arg)
        except ValueError:
            continue
        if isfinite(value):
            minutes = max(5, min(120, round(value)))
    return minutes


class DuelUnavailable(Exception):
    """Short explanation suitable for a Telegram alert."""


def actions(m: Match, user: int | None = None) -> list[str]:
    """Без пользователя — кнопки общей карточки, иначе разрешённые действия."""
    if m.phase == "waiting" and user != m.challenger:
        if m.opponent is None:
            return ["accept"]
        if user is None or user == m.opponent:
            return ["accept", "decline"]
    if m.first_winner is not None:
        if m.phase == "rematch" and user in (None, m.other(m.first_winner)):
            return ["offer", "decline"]
        if m.phase == "offered" and user in (None, m.first_winner):
            return ["agree", "decline"]
    return []


def snapshot(m: Match, user: int) -> dict:
    return {
        "key": m.match_key, "phase": m.phase, "version": m.version, "deadline": m.deadline, "now": time(),
        "challenger": m.challenger, "challenger_name": m.challenger_name,
        "opponent": m.opponent, "opponent_name": m.opponent_name,
        "first_winner": m.first_winner, "winner": m.winner if m.phase == "finished" else m.first_winner,
        "minutes": m.minutes, "multiplier": m.multiplier, "penalty": m.penalty, "amount": m.amount,
        "actions": actions(m, user),
    }


class Duels:
    def __init__(self, bot: Bot):
        self.bot = bot
        self._closed = False
        # Один процесс владеет polling и HTTP. Переходы в разных чатах независимы.
        self._locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self._tasks: set[asyncio.Task] = set()

    def _lock(self, chat: int) -> asyncio.Lock:
        return self._locks.setdefault(chat, asyncio.Lock())

    async def restore(self):
        for row in await matches.active():
            self._schedule(row["match_key"], row["deadline"])

    def _schedule(self, key: str, deadline: float | None):
        old = self._timers.pop(key, None)
        if old:
            old.cancel()
        if deadline is not None and not self._closed:
            self._timers[key] = asyncio.get_running_loop().call_later(
                max(0, deadline - time()), self._fire, key,
            )

    def _fire(self, key: str):
        self._timers.pop(key, None)
        task = asyncio.create_task(self._expire(key))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _expire(self, key: str):
        try:
            m = await matches.read(key)
            if m:
                async with self._lock(m.chat_id):
                    m = await matches.read(key)
                    if m and m.deadline is not None:
                        if m.deadline <= time():
                            await self._advance(m)
                        else:
                            self._schedule(key, m.deadline)
        except Exception:
            logger.exception("Failed to advance duel")
            self._schedule(key, time() + 5)

    async def close(self):
        self._closed = True
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _role(self, chat: int, user: int) -> str | None:
        try:
            member = await self.bot.get_chat_member(chat, user)
            if not member.user.is_bot and member.status in ("member", "creator", "administrator"):
                return member.status
        except Exception:
            logger.warning("Could not verify duel participant", exc_info=True)
        return None

    async def _check_players(self, chat: int, challenger: int, opponent: int | None):
        for user in (challenger, opponent):
            if user is not None and await self._role(chat, user) is None:
                raise DuelUnavailable(tr("games.duel.ineligible"))

    async def invite(self, chat: int, user: int, name: str, opponent: int | None,
                     opponent_name: str, minutes: int = cfg.DUEL_DEFAULT_MUTE_MINUTES) -> str:
        async with self._lock(chat):
            if not (await settings.get_settings(chat)).get("games_enabled"):
                raise DuelUnavailable(tr("games.duel.cmd_duel"))
            if opponent == user:
                raise DuelUnavailable(tr("games.duel.cmd_duel_4"))
            if opponent == self.bot.id:
                raise DuelUnavailable(tr("games.duel.opponent"))
            if opponent is not None and await mutes.is_user_muted(chat, opponent):
                raise DuelUnavailable(tr("games.duel.cmd_duel_5"))
            remaining = cooldown(await duels.get_last_duel_time(chat, user), cfg.DUEL_COOLDOWN_MINUTES)
            if remaining:
                raise DuelUnavailable(tr("games.duel.cmd_duel_2", remaining=remaining))
            if await matches.busy(chat, user):
                raise DuelUnavailable(tr("games.duel.cmd_duel_6"))
            await self._check_players(chat, user, opponent)
            m = Match(secrets.token_urlsafe(12), chat, 0, user, opponent, name, opponent_name,
                      max(5, min(120, minutes)), time() + cfg.DUEL_ACCEPT_TIMEOUT)
            m.message_id = await publish(self.bot, m, actions(m))
            await matches.create(m)
            self._schedule(m.match_key, m.deadline)
            return m.match_key

    async def _current(self, chat: int, key: str) -> Match:
        m = await matches.read(key)
        if not m or m.chat_id != chat:
            raise DuelUnavailable(tr("games.duel_service.accept"))
        if m.deadline is not None and m.deadline <= time():
            await self._advance(m)
        return m

    async def state(self, chat: int, key: str, user: int) -> dict:
        async with self._lock(chat):
            return snapshot(await self._current(chat, key), user)

    async def act(self, chat: int, key: str, user: int, action: str, version: int,
                  name: str = "", *, message_id: int | None = None) -> dict:
        async with self._lock(chat):
            m = await self._current(chat, key)
            if m.version != version or (message_id is not None and m.message_id != message_id):
                raise DuelUnavailable(tr("games.duel_service.accept"))
            if action not in actions(m, user):
                raise DuelUnavailable(tr("games.duel_service.accept_3"))
            if action == "accept":
                if await matches.busy(chat, user):
                    raise DuelUnavailable(tr("games.duel.cmd_duel_6"))
                if m.opponent is None:
                    m.opponent, m.opponent_name = user, name or str(user)
            if action == "decline":
                await self._advance(m)
            else:
                if action == "offer":
                    m.phase = "offered"
                else:
                    assert m.opponent is not None
                    await self._check_players(chat, m.challenger, m.opponent)
                    if m.deadline is None or m.deadline <= time():
                        raise DuelUnavailable(tr("games.duel_service.accept"))
                    m.phase = "rolling"
                    m.winner = secrets.choice((m.challenger, m.opponent))
                    m.deadline = time() + ROLL_SECONDS
                await self._save(m)
            return snapshot(m, user)

    async def _advance(self, m: Match):
        if m.phase == "waiting":
            m.phase, m.deadline = "expired", None
            await self._save(m)
            return
        assert m.winner is not None
        if m.phase == "rolling":
            if m.first_winner is None:
                assert m.deadline is not None
                m.first_winner = m.winner
                m.phase, m.deadline = "rematch", m.deadline + REMATCH_SECONDS
                if m.deadline > time():
                    await self._save(m)
                    return
            elif m.winner == m.first_winner:
                m.multiplier = 2
        m.phase, m.deadline = "finished", None
        loser = m.other(m.winner)
        role = await self._role(m.chat_id, loser)
        m.penalty = "fine" if role in ("creator", "administrator") else "none"
        await self._save(m, mute=role == "member")

    async def _save(self, m: Match, *, mute: bool = False):
        if not await matches.save(m):
            raise DuelUnavailable(tr("games.duel_service.accept"))
        self._schedule(m.match_key, m.deadline)
        # Telegram не поддерживает ключи идемпотентности. Мут отправляет только
        # владелец успешно зафиксированного итога, без повторов после сбоя.
        if mute:
            assert m.winner is not None
            minutes = m.minutes * m.multiplier
            if not await mute_member(self.bot, m.chat_id, m.other(m.winner), minutes, "duel"):
                await _record_confirmed_mute(m, minutes)
        try:
            await publish(self.bot, m, actions(m))
        except Exception:
            logger.warning("Could not publish duel update", exc_info=True)


async def _record_confirmed_mute(m: Match, minutes: int) -> None:
    """При потере ответа БД повторяем запись той же версии, не сам мут."""
    m.penalty, m.amount = "mute", minutes
    m.version += 1
    for attempt in range(2):
        try:
            await matches.record_mute(m)
            return
        except Exception:
            if attempt:
                logger.exception("Could not persist confirmed duel mute")
            else:
                await asyncio.sleep(0.1)
