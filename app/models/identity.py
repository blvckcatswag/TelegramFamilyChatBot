from datetime import datetime
from typing import TypedDict


class Chat(TypedDict):
    chat_id: int
    title: str | None
    is_active: bool
    is_banned: bool
    owner_user_id: int | None
    created_at: str | datetime


class ChatSummary(TypedDict):
    title: str | None
    is_active: bool
    is_banned: bool
    user_count: int


class ChatCount(TypedDict):
    total: int
    active: int


class User(TypedDict):
    id: int
    user_id: int
    chat_id: int
    username: str | None
    first_name: str | None
    last_name: str | None
    language_code: str | None
    is_premium: bool
    last_seen_at: str | datetime | None
    role: str
    created_at: str | datetime


class Settings(TypedDict):
    chat_id: int
    weather_enabled: bool
    weather_time: str
    translator_enabled: bool
    games_enabled: bool
    birthdays_enabled: bool
    quotes_enabled: bool
