"""Замеры за время жизни процесса без аргументов запросов и данных чатов."""
import logging
import sys
from collections import deque
from contextlib import contextmanager
from functools import wraps
from html import escape
from math import ceil
from time import monotonic

from aiogram.methods import GetUpdates
from aiogram.types import CallbackQuery

logger = logging.getLogger(__name__)
LIMIT_MS = {"Команды": 1500, "Игры": 1500, "Кнопки": 1500, "БД": 250, "Telegram": 1000}
samples: dict[str, deque[tuple[str, float]]] = {k: deque(maxlen=1000) for k in LIMIT_MS}


@contextmanager
def measure(category: str, operation: str):
    start = monotonic()
    try:
        yield
    finally:
        ms = (monotonic() - start) * 1000
        samples[category].append((operation, ms))
        if ms >= LIMIT_MS[category]:
            logger.warning("Задержка · %s · %s · %.0f мс", category, operation, ms)


def timing_lines() -> list[str]:
    lines = ["", "<b>Задержки p50 / p95, мс · до 1000 последних в каждой группе</b>"]
    for category, entries in samples.items():
        if not entries:
            continue
        times = sorted(ms for _, ms in entries)
        p50, p95 = (times[ceil(len(times) * p) - 1] for p in (0.50, 0.95))
        slow = sum(ms >= LIMIT_MS[category] for ms in times)
        lines.append(f"{category} · {p50:.0f} / {p95:.0f} · медленных {slow} из {len(times)}")
        if slow:
            name, ms = max(entries, key=lambda x: x[1])
            lines.append(f"Максимум · {escape(name)} · {ms:.0f} мс")
    return lines


async def measure_action(handler, event, data):
    callback = data["handler"].callback
    module = getattr(callback, "__module__", "") or ""
    name = getattr(callback, "__name__", type(callback).__name__)
    if module.startswith("app.services.games.") or name.startswith(
        ("handle_cactus", "handle_cat", "handle_duel", "handle_roulette", "handle_blackjack", "handle_home")
    ):
        category = "Игры"
        if isinstance(event, CallbackQuery) and module.startswith("app.services.games.blackjack."):
            action = ":".join((event.data or "").split(":")[:2])
            if action in {"bj:stake", "bj:hit", "bj:stand", "bj:double"}:
                name = action
    elif isinstance(event, CallbackQuery):
        category = "Кнопки"
    elif data.get("command") or name.startswith(("cmd_", "handle_")):
        category = "Команды"
    else:
        return await handler(event, data)
    with measure(category, name):
        return await handler(event, data)


async def measure_telegram(make_request, bot, method):
    if isinstance(method, GetUpdates):
        return await make_request(bot, method)
    with measure("Telegram", type(method).__name__):
        return await make_request(bot, method)


def timed_query(func):
    @wraps(func)
    async def wrapper(*args, **kwargs):
        # Место вызова различает запросы без сохранения SQL и параметров.
        caller = sys._getframe(1)
        location = f"{caller.f_globals.get('__name__')}.{caller.f_code.co_name}:{caller.f_lineno}"
        del caller
        with measure("БД", f"{location} {func.__name__}"):
            return await func(*args, **kwargs)

    return wrapper
