"""Restore roulette timers before accepting new updates."""
from datetime import datetime, timezone
from math import ceil

from app.db.repositories import roulette as repo
from app.services.games.roulette.engine import _parse_game
from app.services.games.roulette.service import COLLECT_TIMEOUT, TURN_TIMEOUT, RouletteService, timer_token
from app.utils.helpers import now_kyiv


async def restore_active_roulettes(
    roulette: RouletteService, turns: dict[int, tuple[datetime, str | None]],
):
    for row in await repo.get_all_active_roulettes():
        chat = row["chat_id"]
        if row["phase"] == "collecting":
            created = row["created_at"]
            if isinstance(created, str):
                created = datetime.fromisoformat(created)
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            remaining = ceil(COLLECT_TIMEOUT - (now_kyiv() - created).total_seconds())
            if remaining <= 0:
                await roulette.collect_timeout(chat)
            else:
                roulette.timers.schedule_roulette_collect(chat, remaining)
        elif row["phase"] == "playing":
            game = _parse_game(row)
            saved = turns.get(chat)
            remaining = TURN_TIMEOUT
            # Old timer records have no token. A stale timer cannot expire a newer turn.
            if saved and saved[1] in (None, timer_token(game)):
                remaining = ceil((saved[0] - now_kyiv()).total_seconds())
            if remaining <= 0 or not game["play_order"]:
                await roulette.turn_timeout(chat)
            else:
                await roulette.show_turn(game, remaining)
        elif row["phase"] == "finished":
            await roulette.finish(_parse_game(row))
