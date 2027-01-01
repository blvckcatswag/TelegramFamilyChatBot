"""Тренировка с общим столом в памяти одного локального процесса."""
from collections import deque
from copy import deepcopy
from uuid import uuid4

from app.services.games.blackjack.engine import BlackjackGame, _score, valid_stake
from app.services.games.blackjack.table import Table

PLAYER = 1
STARTING_BALANCE = 5000


def balance(table: Table) -> int:
    return STARTING_BALANCE + table.totals.get(str(PLAYER), 0)


def actions(table: Table) -> list[str]:
    if table.phase == "lobby":
        return ["deal"]
    if table.phase == "result":
        return ["repeat"]

    seat = table.players[0]
    game = BlackjackGame(seat.stake, seat.hands[0], split=seat.split, _deck=[])
    allowed = ["hit", "stand"]
    if game.can_double(balance(table)):
        allowed.append("double")
    if game.can_split(balance(table)):
        allowed.append("split")
    return allowed


def advance_guests(table: Table, now: int) -> None:
    while table.phase == "play" and table.turn.uid != PLAYER:
        table.move("stand", table.turn.uid, "", now)


def view_cards(cards: list[str]) -> dict:
    return {"cards": cards.copy(), "score": _score(cards)}


class Practice:
    """Методы синхронны и вызываются в одном цикле событий без смены задачи."""

    def __init__(self) -> None:
        self.table = Table(1, PLAYER, 0)
        self.epoch = uuid4().hex
        self.history: deque[dict] = deque(maxlen=10)

    @property
    def version(self) -> str:
        return f"{self.epoch}-{self.table.version}"

    def expire(self, now: int) -> None:
        # При возвращении после долгой паузы учитываем сроки обеих рук.
        while self.table.phase == "play" and self.table.deadline <= now:
            table = deepcopy(self.table)
            table.move("timeout", PLAYER, "", table.deadline)
            self._commit(table, now)

    def move(self, action: str, stake: int, now: int) -> bool:
        if action not in actions(self.table):
            return False
        table = deepcopy(self.table)
        if action == "deal":
            if not valid_stake(stake) or stake > balance(table):
                return False
            for uid, name in enumerate(("Игрок", "Мама", "Макс"), start=PLAYER):
                table.move("bet", uid, name, now, stake)
            table.move("start", PLAYER, "", now)
        elif action == "repeat":
            table.move("again", PLAYER, "", now)
            if balance(table) < 2:
                table.totals.clear()
        else:
            table.move(action, PLAYER, "", now)
        self._commit(table, now)
        return True

    def _commit(self, table: Table, now: int) -> None:
        advance_guests(table, now)
        self.table = table
        if table.phase == "result":
            result = self.view(now)
            record = {key: result[key] for key in ("round", "balance", "dealer", "hands", "delta")}
            player = table.players[0]
            moves = player.split.moves if player.split else [player.moves or []]
            for hand, actions_taken in zip(record["hands"], moves or [], strict=True):
                hand["moves"] = actions_taken or []
            self.history.appendleft(record)

    def view(self, now: int) -> dict:
        table = self.table
        state = {
            "phase": table.phase,
            "version": self.version,
            "round": table.rounds + int(table.phase == "lobby"),
            "balance": balance(table),
            "actions": actions(table),
        }
        if table.phase == "lobby":
            return state
        player, *guests = table.players
        playing = table.phase == "play"
        stakes = player.split.stakes if player.split else [player.stake]
        deltas = player.split.deltas if player.split else [player.delta]
        return {
            **state,
            "dealer": view_cards(table.dealer[:1] if playing else table.dealer),
            "guests": [view_cards(guest.hands[0]) for guest in guests],
            "hands": [
                {**view_cards(hand), "stake": stakes[i], "delta": None if playing else deltas[i]}
                for i, hand in enumerate(player.hands)
            ],
            "active": (player.split.active if player.split else 0) if playing else None,
            "remaining": max(0, table.deadline - now) if playing else 0,
            "balance": balance(table) - (player.stake if playing else 0),
            "delta": None if playing else player.delta,
        }
