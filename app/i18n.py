"""Выбор языка действует только в текущей асинхронной задаче."""
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar

from app.texts.ru import RU
from app.texts.uk import UK
from app.texts.uk_games import UK_GAMES
from app.texts.uk_help import UK_HELP

CATALOGS = {"ru": RU, "uk": UK}
personal = ContextVar("personal", default="ru")
shared = ContextVar("shared", default="ru")
current = ContextVar("current", default="ru")


def telegram_locale(code: str | None) -> str:
    return "uk" if (code or "").lower().replace("_", "-").partition("-")[0] == "uk" else "ru"


@contextmanager
def languages(user: str, chat: str) -> Iterator[None]:
    author = personal.set(user)
    group = shared.set(chat)
    try:
        with language(user):
            yield
    finally:
        shared.reset(group)
        personal.reset(author)


@contextmanager
def language(locale: str) -> Iterator[None]:
    token = current.set(locale)
    try:
        yield
    finally:
        current.reset(token)


def tr(key: str, *, locale: str | None = None, **values: object) -> str:
    template = CATALOGS[locale or current.get()][key]
    return template.format(**values) if values else template


def plural(n: float) -> str:
    if int(n) != n:
        return "other"
    n = abs(n)
    if 11 <= n % 100 <= 14:
        return "many"
    if n % 10 == 1:
        return "one"
    return "few" if 2 <= n % 10 <= 4 else "many"


def game(template: str, *, locale: str | None = None) -> str:
    return UK_GAMES[template] if (locale or current.get()) == "uk" else template


def help_text(template: str) -> str:
    from app.texts.help import HELP_FULL

    text = UK_HELP.get(template, template) if current.get() == "uk" else template
    if template == HELP_FULL:
        text += "\n/language — " + tr("language.personal")
    return text


@asynccontextmanager
async def group_language() -> AsyncIterator[None]:
    with language(shared.get()):
        yield
