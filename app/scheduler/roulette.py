import logging
from datetime import datetime

from aiogram import Bot

from app.services.games.roulette import RouletteTimers
from app.utils.helpers import KYIV_TZ, now_kyiv

from app.db.repositories import roulette as roulette_repo

logger = logging.getLogger(__name__)


async def restore_active_roulettes(bot: Bot, timers: RouletteTimers):
    """Restore roulette games after bot restart."""

    from app.services.games.roulette import COLLECT_TIMEOUT, handle_collect_timeout, handle_turn_timeout
    games = await roulette_repo.get_all_active_roulettes()
    restored = 0

    for game in games:
        chat_id = game["chat_id"]
        phase = game["phase"]

        if phase == "collecting":
            created = game["created_at"]
            if isinstance(created, str):
                created = datetime.fromisoformat(created)
            if created.tzinfo is None:
                created = created.replace(tzinfo=KYIV_TZ)
            elapsed = (now_kyiv() - created).total_seconds()
            remaining = max(1, COLLECT_TIMEOUT - int(elapsed))
            if elapsed >= COLLECT_TIMEOUT:
                await handle_collect_timeout(chat_id, bot, timers)
            else:
                timers.schedule_roulette_collect(chat_id, remaining)
                restored += 1
        elif phase == "playing":
            # Player had their chance during downtime — immediate timeout
            await handle_turn_timeout(chat_id, bot, timers)
            restored += 1

    logger.info("Restored %d active roulette games", restored)
