import asyncio
from collections import OrderedDict, deque
from math import ceil
from time import monotonic
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.db.repositories import chats as chats_repo
from app.db.repositories import locales
from app.db.repositories import messages as messages_repo
from app.db.repositories import users as users_repo
from app.i18n import languages, telegram_locale, tr


class RegisterMiddleware(BaseMiddleware):
    """Auto-register chat and user on every incoming update."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        # Диагностика проверяет доступ по Telegram ID и должна работать при сбое БД.
        if getattr(data.get("handler"), "flags", {}).get("health_probe"):
            with languages(telegram_locale(getattr(getattr(event, "from_user", None), "language_code", None)), "ru"):
                return await handler(event, data)

        chat_id = None
        user = None

        if isinstance(event, Message) and event.chat and event.from_user:
            chat_id = event.chat.id
            user = event.from_user
            chat_title = event.chat.title or event.chat.full_name
        elif isinstance(event, CallbackQuery) and event.message and event.from_user:
            chat_id = event.message.chat.id
            user = event.from_user
            chat_title = event.message.chat.title or event.message.chat.full_name
        else:
            return await handler(event, data)

        if chat_id and user:
            # Check if chat is banned
            if await chats_repo.is_chat_banned(chat_id):
                return

            if getattr(data.get("handler"), "flags", {}).get("read_only"):
                author = await locales.user_locale(user.id, user.language_code)
                with languages(author, await locales.destination_locale(chat_id) if chat_id < 0 else author):
                    return await handler(event, data)

            await chats_repo.get_or_create_chat(chat_id, chat_title)
            await users_repo.get_or_create_user(
                user.id, chat_id, user.username, user.first_name,
                last_name=user.last_name,
                language_code=user.language_code,
                is_premium=bool(user.is_premium),
            )

            # Reaction counts need only the author.
            if isinstance(event, Message) and event.message_id:
                await messages_repo.save_message_author(
                    chat_id, event.message_id, user.id,
                )

            author = await locales.user_locale(user.id, user.language_code, remember=True)
            with languages(author, await locales.destination_locale(chat_id) if chat_id < 0 else author):
                return await handler(event, data)
        return await handler(event, data)


class RateLimitMiddleware(BaseMiddleware):
    """Shared sliding window for messages, callbacks and reactions per process."""

    def __init__(self, limit=12, window=5, capacity=10000):
        self.limit, self.window, self.capacity = limit, window, capacity
        self.requests = OrderedDict()
        self._limited_locales: dict[int, asyncio.Task[str]] = {}

    @staticmethod
    async def _limited_locale(user_id: int, code: str | None) -> str:
        try:
            return await locales.user_locale(user_id, code)
        except Exception:  # noqa: BLE001 — лимит действует даже при сбое БД
            return telegram_locale(code)

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None) or getattr(event, "user", None)
        if user is None:
            return await handler(event, data)
        now = monotonic()
        times = self.requests.setdefault(user.id, deque())
        self.requests.move_to_end(user.id)
        if len(self.requests) > self.capacity:
            expired, _ = self.requests.popitem(last=False)
            self._limited_locales.pop(expired, None)
        while times and times[0] <= now - self.window:
            times.popleft()
        if len(times) >= self.limit:
            if isinstance(event, CallbackQuery):
                wait = max(1, ceil(times[0] + self.window - now))
                # Один запрос к БД на серию отклонённых нажатий.
                lookup = self._limited_locales.get(user.id)
                if lookup is None:
                    lookup = asyncio.create_task(self._limited_locale(user.id, user.language_code))
                    self._limited_locales[user.id] = lookup
                locale = await asyncio.shield(lookup)
                try:
                    await event.answer(tr(
                        "core.limited",
                        wait=wait,
                        locale=locale,
                    ))
                except TelegramAPIError:
                    # Telegram может отклонить ответ на устаревшую кнопку.
                    pass
            return
        self._limited_locales.pop(user.id, None)
        times.append(now)
        return await handler(event, data)
