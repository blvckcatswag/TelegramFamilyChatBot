"""Версионируемый снимок завершённой раздачи. Только раскрытые данные."""
from typing import NotRequired, TypedDict


class Hand(TypedDict):
    cards: list[str]
    stake: int
    delta: int
    doubled: bool | None
    moves: list[str] | None


class Player(TypedDict):
    name: str
    hands: list[Hand]


class Round(TypedDict):
    version: int
    round_id: NotRequired[int]
    dealer: list[str]
    players: list[Player]
    seat: int


class Receipt(Round):
    balance: int
    delta: int
