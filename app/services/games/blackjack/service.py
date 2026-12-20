"""Own active rounds and their timeouts for one dispatcher."""
import asyncio
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from typing import Protocol

from app.models.games import BlackjackProfile
from .engine import BlackjackGame, Result, STAKES

Key = tuple[int, int]  # chat, player
TimeoutHandler = Callable[[int, int], Awaitable[None]]


class AccountStore(Protocol):
    async def get_blackjack_profile(self, chat_id: int, user_id: int) -> BlackjackProfile: ...
    async def update_blackjack_balance(self, chat_id: int, user_id: int, delta: int, outcome: str) -> int: ...


class InvalidMove(Exception):
    """A rejected action that can be explained to the player."""


@dataclass
class Session:
    message_id: int
    game: BlackjackGame | None = None
    timer: asyncio.Task | None = None
    busy: bool = False
    needs_refresh: bool = False


class BlackjackService:
    def __init__(self, accounts: AccountStore, on_timeout: TimeoutHandler, timeout: float = 180):
        self.accounts = accounts
        self.on_timeout = on_timeout
        self.timeout = timeout
        self.sessions: dict[Key, Session] = {}
        self._opening: dict[Key, int | None] = {}

    def reserve(self, key: Key, message_id: int | None) -> bool:
        """Claim the player and optional shared menu before the first network call."""
        if key in self.sessions or key in self._opening:
            return False
        if message_id is not None:
            if any(k[0] == key[0] and s.message_id == message_id for k, s in self.sessions.items()):
                return False
            if any(k[0] == key[0] and m == message_id for k, m in self._opening.items()):
                return False
        self._opening[key] = message_id
        return True

    def release(self, key: Key):
        self._opening.pop(key, None)

    @contextmanager
    def updating_display(self, key: Key, message_id: int):
        """Не принимаем ход со старой клавиатуры до окончания обновления."""
        session = self.sessions.get(key)
        if session is None:
            # Баланс уже рассчитан. Не отдаём сообщение новой игре до показа итога.
            self._opening[key] = message_id
            try:
                yield
            finally:
                self.release(key)
            return
        session.busy = True
        session.needs_refresh = True
        if session.timer:
            session.timer.cancel()
        try:
            yield
        finally:
            session.busy = False
            if self.sessions.get(key) is session:
                self._arm(key, session)

    def display_updated(self, key: Key):
        session = self.sessions.get(key)
        if session:
            session.needs_refresh = False

    def open(self, key: Key, message_id: int):
        if key in self.sessions:
            raise InvalidMove("У тебя уже идёт игра!")
        session = Session(message_id)
        self.sessions[key] = session
        self._arm(key, session)

    def _arm(self, key: Key, session: Session):
        session.timer = asyncio.create_task(self._expire(key, session))

    async def _expire(self, key: Key, session: Session):
        await asyncio.sleep(self.timeout)
        if self.sessions.get(key) is session:
            del self.sessions[key]
            await self.on_timeout(key[0], session.message_id)

    async def close(self):
        timers = [s.timer for s in self.sessions.values() if s.timer]
        self.sessions.clear()
        for timer in timers:
            timer.cancel()
        await asyncio.gather(*timers, return_exceptions=True)

    async def move(
        self, key: Key, message_id: int, action: str, stake: int = 0,
    ) -> tuple[BlackjackGame, Result | None, int]:
        session = self.sessions.get(key)
        if not session or session.message_id != message_id:
            raise InvalidMove("Игра не найдена, начни заново.")
        if session.busy:
            raise InvalidMove("Дождись завершения хода.")
        if not session.needs_refresh:
            if action == "stake":
                if session.game or stake not in STAKES:
                    raise InvalidMove("Ставка недоступна.")
            elif not session.game or action not in ("hit", "stand", "double"):
                raise InvalidMove("Ход недоступен.")

        session.busy = True
        if session.timer:
            session.timer.cancel()
        try:
            # Commit the new hand only after the account operation succeeds.
            game = deepcopy(session.game) if session.game else BlackjackGame(stake)
            balance = (await self.accounts.get_blackjack_profile(*key))["balance"]
            if session.needs_refresh:
                # Первое нажатие со старой клавиатуры только обновляет руку.
                return game, None, balance
            if action == "stake":
                if balance < stake:
                    raise InvalidMove("Недостаточно кредитов!")
                game.deal()
                result = game.natural()
            else:
                if action == "double" and not game.can_double(balance):
                    raise InvalidMove("Удвоение недоступно. Проверь баланс и число карт.")
                result = game.play(action, balance)
            if result is not None:
                balance = await self.accounts.update_blackjack_balance(
                    *key, game.payout(result), result.outcome
                )
                del self.sessions[key]
            else:
                session.game = game
            return game, result, balance
        finally:
            session.busy = False
            if self.sessions.get(key) is session:
                self._arm(key, session)
