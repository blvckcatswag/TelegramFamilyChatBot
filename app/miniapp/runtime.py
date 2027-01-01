"""HTTP-сервер общего стола работает только у владельца блокировки polling."""
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from aiogram import Bot
from aiohttp import web

from app.services.games.blackjack.service import BlackjackService
from app.services.games.duel_service import Duels

from .cloud import create_app
from .invitations import Invitations, active
from .live import connector


@asynccontextmanager
async def serve(bot: Bot, service: BlackjackService, duels: Duels) -> AsyncIterator[None]:
    if os.getenv("MINIAPP_ENABLED") != "1":
        yield
        return
    username = (await bot.me()).username
    if not username:
        raise RuntimeError("Не удалось определить имя бота для Mini App")
    links = Invitations(username, bot.token)
    app = create_app(bot.id, connector(bot, service, links, duels))
    runner = web.AppRunner(app, access_log=None)
    token = active.set(links)
    try:
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "8080")))
        await site.start()
        yield
    finally:
        active.reset(token)
        await runner.cleanup()
