from typing import TypedDict


class CactusRank(TypedDict):
    id: int
    chat_id: int
    user_id: int
    height_cm: int
    total_plays: int
    waters_today: int | None
    last_play_date: str | None
    first_name: str | None
    username: str | None


class CatRank(TypedDict):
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
    first_name: str | None
    username: str | None


class DuelRank(TypedDict):
    winner_id: int
    wins: int
    first_name: str | None
    username: str | None


class BlackjackRank(TypedDict):
    user_id: int
    balance: int
    wins: int
    losses: int
    total_games: int
    first_name: str | None
    username: str | None


class Lender(TypedDict):
    user_id: int
    balance: int
    first_name: str | None
    username: str | None
