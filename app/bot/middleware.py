from typing import Any, Awaitable, Callable, Dict
from collections import OrderedDict, deque
from time import monotonic

from app.db.repositories import chats as chats_repo
from app.db.repositories import messages as messages_repo
from app.db.repositories import users as users_repo
from app.config import settings as cfg
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery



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

            await chats_repo.get_or_create_chat(chat_id, chat_title)
            await users_repo.get_or_create_user(
                user.id, chat_id, user.username, user.first_name,
                last_name=user.last_name,
                language_code=user.language_code,
                is_premium=bool(user.is_premium),
            )

            # Reaction counts need only the author. Text caching is opt-in.
            if isinstance(event, Message) and event.message_id:
                msg_text = None
                if (cfg.CACHE_GROUP_QUOTE_TEXT and event.chat.type in ("group", "supergroup")
                        and not (event.text or event.caption or "").startswith("/")):
                    msg_text = event.text or event.caption or None
                media_type = None
                if event.photo:
                    media_type = "photo"
                elif event.voice:
                    media_type = "voice"
                elif event.video_note:
                    media_type = "video_note"
                elif event.video:
                    media_type = "video"
                elif event.sticker:
                    media_type = "sticker"
                elif event.audio:
                    media_type = "audio"
                elif event.document:
                    media_type = "document"
                await messages_repo.save_message_author(
                    chat_id, event.message_id, user.id, msg_text, media_type,
                )

        return await handler(event, data)


class RateLimitMiddleware(BaseMiddleware):
    """Shared sliding window for messages, callbacks and reactions per process."""

    def __init__(self, limit=12, window=5, capacity=10000):
        self.limit, self.window, self.capacity = limit, window, capacity
        self.requests = OrderedDict()

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None) or getattr(event, "user", None)
        if user is None:
            return await handler(event, data)
        now = monotonic()
        times = self.requests.setdefault(user.id, deque())
        self.requests.move_to_end(user.id)
        if len(self.requests) > self.capacity:
            self.requests.popitem(last=False)
        while times and times[0] <= now - self.window:
            times.popleft()
        if len(times) >= self.limit:
            return
        times.append(now)
        return await handler(event, data)
