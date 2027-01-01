"""Own active rounds and their timeouts for one dispatcher."""
from app.i18n import tr
import asyncio
import json
import logging
import time
from asyncio import sleep
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass
from math import ceil
from typing import Protocol
from uuid import uuid4

from app.models.blackjack_history import Round
from app.models.games import BlackjackProfile, MissingSoloReservation

from .engine import BlackjackGame, Result, SplitHands, valid_stake
from .receipt import solo_round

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
    menu_id: str | None = None
    deadline: float = 0
    token: str = ""


@dataclass(frozen=True)
class LastSolo:
    ref: str
    revision: str
    result: Round
    delta: int


class BlackjackService:
    def __init__(self, accounts: AccountStore, on_timeout: TimeoutHandler, timeout: float = 180, *, escrow=None, on_split_timeout=None):
        self.on_split_timeout = on_split_timeout
        self.escrow = escrow
        self.shoes: dict[Key, list[str]] = {}
        self.accounts = accounts
        self.on_timeout = on_timeout
        self.timeout = timeout
        self.sessions: dict[Key, Session] = {}
        self.finished: dict[Key, LastSolo] = {}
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
    def opening_table(self, key: Key, message_id: int):
        """Занимаем меню до создания стола. При отказе возвращаем таймер меню."""
        session = self.sessions.get(key)
        if not session or session.message_id != message_id or session.busy or session.game:
            raise InvalidMove(tr("games.blackjack.service.opening_table"))
        session.busy = True
        if session.timer:
            session.timer.cancel()
        try:
            yield
        except BaseException:
            if self.sessions.get(key) is session:
                session.busy = False
                self._arm(key, session)
            raise
        else:
            if self.sessions.get(key) is session:
                del self.sessions[key]

    @contextmanager
    def updating_display(self, key: Key, message_id: int, *, refresh_only: bool = False):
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
                self._arm(key, session, renew=not refresh_only)

    def display_updated(self, key: Key):
        session = self.sessions.get(key)
        if session:
            session.needs_refresh = False

    def open(self, key: Key, message_id: int, *, menu_id: str | None = None):
        if key in self.sessions:
            raise InvalidMove(tr("games.blackjack.service.open"))
        session = Session(message_id, menu_id=menu_id)
        self.finished.pop(key, None)
        self.sessions[key] = session
        self._arm(key, session)

    def _arm(self, key: Key, session: Session, *, renew: bool = True):
        if renew:
            if not session.game or (not session.game.split and not self.escrow):
                session.deadline = asyncio.get_running_loop().time() + self.timeout
            session.token = uuid4().hex
        session.timer = asyncio.create_task(self._expire(key, session))

    @staticmethod
    def _local_deadline(expires_ms: int) -> float:
        remaining = expires_ms / 1000 - time.time()
        return asyncio.get_running_loop().time() + remaining

    async def restore_solos(self):
        for row in await self.escrow.active_solos():
            key = row["chat_id"], row["user_id"]
            game = BlackjackGame(**json.loads(row["state"]))
            session = Session(row["message_id"], game, menu_id=row["menu_id"],
                              deadline=self._local_deadline(row["deadline"]))
            self.sessions[key] = session
            self._arm(key, session)

    async def _save_solo(self, key: Key, session: Session, game: BlackjackGame, mid: int):
        expires = int((time.time() + self.timeout) * 1000)
        snapshot = (game.revision, mid, session.menu_id, expires, json.dumps(asdict(game)))
        if session.game:
            await self.escrow.save_solo(*key, session.game.revision, snapshot)
        elif not await self.escrow.reserve_solo(*key, game.stake, snapshot):
            raise InvalidMove(tr("games.blackjack.service.move_6"))
        session.deadline = self._local_deadline(expires)

    async def restore_splits(self):
        for row in await self.escrow.active_splits():
            key = row["chat_id"], row["user_id"]
            data = json.loads(row["state"])
            data["split"] = SplitHands(**data["split"])
            game = BlackjackGame(**data)
            session = Session(row["message_id"], game, menu_id=str(row["message_id"]),
                              deadline=self._local_deadline(row["deadline"]))
            self.sessions[key] = session
            self._arm(key, session)

    async def _save_split(
        self, key: Key, session: Session, game: BlackjackGame, mid: int, previous: str | None,
    ):
        assert game.split
        expires = int((time.time() + self.timeout) * 1000)
        balance = None
        if self.escrow:
            delta = sum(game.split.deltas)
            balance = await self.escrow.save_split(
                *key, previous, game.reserved, game.revision, message_id=mid, deadline=expires,
                state=json.dumps(asdict(game)) if not game.split.done else "",
                outcomes=game.split.outcomes, delta=delta,
                solo_revision=session.game.revision if previous is None and session.game else None,
                history=solo_round(game, delta) if game.split.done else None,
            )
        # Запись могла занять часть хода. После рестарта действует тот же срок.
        session.deadline = self._local_deadline(expires)
        return balance

    @staticmethod
    def _check_deadline(session: Session) -> None:
        if (session.game and session.timer is not asyncio.current_task()
                and session.deadline <= asyncio.get_running_loop().time()):
            raise InvalidMove(tr("games.blackjack.split.expired"))

    def _available(self, key: Key, token: str | None = None) -> Session:
        session = self.sessions.get(key)
        if not session or (token is not None and session.token != token):
            raise InvalidMove(tr("games.blackjack.service.available"))
        if session.busy:
            raise InvalidMove(tr("games.blackjack.service.available_2"))
        self._check_deadline(session)
        return session

    def offer(self, key: Key) -> tuple[str, int]:
        session = self._available(key)
        return session.token, max(0, ceil(session.deadline - asyncio.get_running_loop().time()))

    async def resume(self, key: Key, token: str, display: Callable[[Session], Awaitable[int | None]]):
        session = self._available(key, token)
        session.busy = True
        if session.timer:
            session.timer.cancel()
        mid = None
        try:
            target = await display(session)
            if target is not None and session.game and session.game.split:
                game = session.game
                await self._save_split(key, session, game, target, game.revision)
            elif target is not None and session.game and self.escrow:
                await self._save_solo(key, session, session.game, target)
            mid = target
        except MissingSoloReservation as error:
            if self.sessions.get(key) is session:
                del self.sessions[key]
            raise InvalidMove(tr("games.blackjack.service.resume")) from error
        finally:
            session.busy = False
            if self.sessions.get(key) is session:
                if mid is None:
                    session.timer = asyncio.create_task(self._expire(key, session))
                else:
                    session.message_id = mid
                    session.needs_refresh = False
                    self._arm(key, session)

    async def cancel(self, key: Key, token: str | None = None) -> int:
        session = self._available(key, token)
        if session.game and session.game.split:
            raise InvalidMove(tr("games.blackjack.split.cancel"))
        session.busy = True
        if session.timer and session.timer is not asyncio.current_task():
            session.timer.cancel()
        try:
            amount = await self.escrow.refund_solo(*key, session.game.revision) if session.game and self.escrow else 0
        except MissingSoloReservation as error:
            self.sessions.pop(key, None)
            raise InvalidMove(tr("games.blackjack.service.resume")) from error
        except BaseException:
            session.busy = False
            if self.sessions.get(key) is session and session.timer is not asyncio.current_task():
                self._arm(key, session)
            raise
        if self.sessions.get(key) is session:
            del self.sessions[key]
        return amount

    async def _expire(self, key: Key, session: Session):
        await sleep(max(0, session.deadline - asyncio.get_running_loop().time()))
        while self.sessions.get(key) is session:
            try:
                if session.game and session.game.split:
                    state = await self.move(key, session.message_id, "expire", revision=session.game.revision)
                    if self.on_split_timeout:
                        await self.on_split_timeout(key[0], session.message_id, *state)
                    return
                await self.cancel(key)
            except Exception:
                logging.getLogger(__name__).exception("Не удалось завершить игру по таймеру")
                if self.sessions.get(key) is not session or not session.game:
                    return
                # Повторяем расчёт без переноса срока, в который игрок мог сделать ход.
                await sleep(10)
                continue
            await self.on_timeout(key[0], session.message_id)
            return

    async def close(self):
        timers = [s.timer for s in self.sessions.values() if s.timer]
        self.sessions.clear()
        for timer in timers:
            timer.cancel()
        await asyncio.gather(*timers, return_exceptions=True)

    async def move_button(
        self, key: Key, message_id: int, action: str, stake: int, revision: str,
    ) -> tuple[tuple[BlackjackGame, Result | None, int], bool]:
        """Кнопка предыдущей руки может только повторно показать текущие карты."""
        session = self.sessions.get(key)
        refresh_only = bool(session and session.game and (
            session.needs_refresh or (action != "stake" and revision != session.game.revision)
        ))
        state = await self.move(key, message_id, action, stake, refresh_only=refresh_only)
        return state, refresh_only

    async def move(
        self, key: Key, message_id: int, action: str, stake: int = 0, *,
        revision: str | None = None, refresh_only: bool = False,
    ) -> tuple[BlackjackGame, Result | None, int]:
        session = self.sessions.get(key)
        if not session or session.message_id != message_id:
            raise InvalidMove(tr("games.blackjack.service.move"))
        if session.busy:
            raise InvalidMove(tr("games.blackjack.service.available_2"))
        expiring = action == "expire" and session.timer is asyncio.current_task()
        if not expiring:
            self._check_deadline(session)
            if session.game and revision is not None and revision != session.game.revision:
                raise InvalidMove(tr("games.blackjack.service.available"))
        # Веб-клиент подтверждает ревизию независимо от доставки карточки в чат.
        refresh_only = (refresh_only or (session.needs_refresh and revision is None)) and not expiring
        if not refresh_only and not expiring:
            if action == "stake":
                if session.game or not valid_stake(stake):
                    raise InvalidMove(tr("games.blackjack.service.move_2"))
            elif not session.game or action not in ("hit", "stand", "double", "split"):
                raise InvalidMove(tr("games.blackjack.service.move_3"))

        session.busy = True
        if session.timer and not expiring:
            session.timer.cancel()
        try:
            # Commit the new hand only after the account operation succeeds.
            game = deepcopy(session.game) if session.game else BlackjackGame(stake)
            if session.game and self.escrow:
                balance = await self.escrow.solo_balance(*key, game.reserved)
            else:
                balance = (await self.accounts.get_blackjack_profile(*key))["balance"]
            if refresh_only:
                # Первое нажатие со старой клавиатуры только обновляет руку.
                return game, None, balance
            if action == "stake":
                if balance < stake:
                    raise InvalidMove(tr("games.blackjack.service.move_4", balance=balance))
                if len(self.shoes.get(key, [])) > 78:
                    game._deck = self.shoes[key].copy()
                game.deal()
                result = game.natural()
            else:
                if action == "double" and not game.can_double(balance):
                    raise InvalidMove(tr("games.blackjack.service.move_5"))
                if action == "split" and not game.can_split(balance):
                    raise InvalidMove(tr("games.blackjack.split.unavailable"))
                result = game.play("timeout" if expiring else action, balance)
                if expiring and result is None:
                    result = game.play("timeout", balance)
            game.revision = uuid4().hex[:16]
            if game.split:
                previous = session.game.revision if session.game and session.game.split else None
                settled = await self._save_split(key, session, game, message_id, previous)
                if settled is not None:
                    balance = settled
            if result is not None:
                if self.escrow and not game.split:
                    delta = game.payout(result)
                    balance = await self.escrow.settle_solo(
                        *key, game.stake, game.doubled, action == "stake", delta, result.outcome,
                        solo_round(game, delta), session.game.revision if session.game else None,
                    )
                elif not self.escrow:
                    balance = await self.accounts.update_blackjack_balance(
                        *key, game.payout(result), result.outcome
                    )
                if len(self.finished) >= 1024:
                    self.finished.pop(next(iter(self.finished)))
                delta = game.payout(result)
                self.finished[key] = LastSolo(
                    session.menu_id or str(message_id), game.revision, solo_round(game, delta), delta,
                )
                del self.sessions[key]
            else:
                if self.escrow and not game.split:
                    await self._save_solo(key, session, game, message_id)
                session.game = game
            if key not in self.shoes and len(self.shoes) >= 1024:
                self.shoes.pop(next(iter(self.shoes)))
            self.shoes[key] = game._deck
            return game, result, balance
        except MissingSoloReservation as error:
            if self.sessions.get(key) is session:
                del self.sessions[key]
            raise InvalidMove(tr("games.blackjack.service.resume")) from error
        finally:
            session.busy = False
            if not expiring and self.sessions.get(key) is session:
                self._arm(key, session, renew=not refresh_only)
