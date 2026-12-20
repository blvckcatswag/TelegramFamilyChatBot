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
