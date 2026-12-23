from dataclasses import dataclass
from typing import NamedTuple, TypedDict


@dataclass(frozen=True, slots=True)
class Cactus:
    id: int
    chat_id: int
    user_id: int
    height_cm: int
    last_play_date: str | None
    total_plays: int
    waters_today: int | None


@dataclass(frozen=True, slots=True)
class Cat:
    id: int
    chat_id: int
    user_id: int
    mood_score: int
    last_play_date: str | None
    total_plays: int
    affinity: int | None
    last_feed_date: str | None
    last_pet_date: str | None
    last_played_date: str | None
    actions_today: int | None


class HomeResult(NamedTuple):
    order: int
    done: set[str]
    gain: int


@dataclass(frozen=True, slots=True)
class DuelStats:
    total: int
    wins: int


class InsufficientFunds(Exception):
    pass


class MissingSoloReservation(InsufficientFunds):
    pass


class BlackjackProfile(TypedDict):
    chat_id: int
    user_id: int
    balance: int
    total_games: int
    wins: int
    losses: int
    draws: int
    max_balance: int
    last_weekly: str | None
