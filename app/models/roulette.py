from datetime import datetime
from typing import TypedDict


class Player(TypedDict):
    id: int
    name: str


class RouletteRow(TypedDict):
    chat_id: int
    msg_id: int
    phase: str
    players: str
    play_order: str
    bullet_pos: int
    shot_count: int
    current_idx: int
    results: str
    loser_id: int | None
    created_at: str | datetime



class Lobby(TypedDict):
    chat_id: int
    msg_id: int
    players: list[Player]


class Shot(TypedDict):
    kind: str
    name: str
    variant: int


class Round(Lobby):
    phase: str
    play_order: list[Player]
    bullet_pos: int
    shot_count: int
    current_idx: int
    results: list[str | Shot]
    loser_id: int | None
    created_at: str | datetime
