from datetime import datetime
from typing import TypedDict


class Reminder(TypedDict):
    id: int
    chat_id: int
    user_id: int
    text: str
    type: str
    run_at: str
    rrule: str | None
    is_active: bool
    created_at: str | datetime


class Birthday(TypedDict):
    id: int
    chat_id: int
    name: str
    date: str
    notified_year: int


class Quote(TypedDict):
    id: int
    chat_id: int
    author_id: int
    saved_by_id: int
    text: str | None
    message_id: int | None
    category: str
    media_type: str | None
    created_at: str | datetime
    first_name: str | None
    username: str | None


class MessageData(TypedDict):
    user_id: int
    text: str | None
    media_type: str | None


class CategoryCount(TypedDict):
    category: str
    cnt: int


class AuthorCount(TypedDict):
    author_id: int
    cnt: int
    first_name: str | None
    username: str | None
