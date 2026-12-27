"""One active challenge per challenger and chat; no Telegram dependencies."""
import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import isfinite

from app.i18n import personal, tr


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


@dataclass(frozen=True)
class Challenge:
    opponent: int | None
    minutes: int
    message_id: int
    challenger_name: str

    def winner_and_loser(self, challenger: int, acceptor: int) -> tuple[int, int]:
        return random.choice(((challenger, acceptor), (acceptor, challenger)))


class DuelUnavailable(Exception):
    """Short explanation suitable for a Telegram alert."""


class Duels:
    def __init__(self, seconds: int, on_expire: Callable[[int, int], Awaitable[None]]):
        self.seconds = seconds
        self.on_expire = on_expire
        self._pending: dict[tuple[int, int], tuple[Challenge, asyncio.Task]] = {}
        self._opening: set[tuple[int, int]] = set()

    async def issue(self, chat: int, challenger: int, send: Callable[[], Awaitable[Challenge]]) -> bool:
        key = chat, challenger
        if key in self._opening or key in self._pending:
            return False
        self._opening.add(key)
        try:
            challenge = await send()
            task = asyncio.create_task(self._expire(key, challenge))
            self._pending[key] = challenge, task
            return True
        finally:
            self._opening.discard(key)

    async def _expire(self, key: tuple[int, int], challenge: Challenge):
        await asyncio.sleep(self.seconds)
        current = self._pending.get(key)
        if current and current[0] is challenge:
            del self._pending[key]
            await self.on_expire(key[0], challenge.message_id)

    def accept(self, chat: int, challenger: int, acceptor: int, message_id: int) -> Challenge:
        key = chat, challenger
        entry = self._pending.get(key)
        if not entry or entry[0].message_id != message_id:
            raise DuelUnavailable(tr("games.duel_service.accept", locale=personal.get()))
        challenge, task = entry
        if challenger == acceptor:
            raise DuelUnavailable(tr("games.duel_service.accept_2", locale=personal.get()))
        if challenge.opponent is not None and challenge.opponent != acceptor:
            raise DuelUnavailable(tr("games.duel_service.accept_3", locale=personal.get()))
        del self._pending[key]
        task.cancel()
        return challenge

    async def close(self):
        tasks = [task for _, task in self._pending.values()]
        self._pending.clear()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
