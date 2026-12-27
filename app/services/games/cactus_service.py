from app.i18n import game
from app.i18n import tr
import random

from app.db.repositories import cactus as cactus_repo
from app.db.repositories import settings as settings_repo
from app.config import settings as cfg
from app.utils.helpers import today_str
from app.texts.games import GAMES_DISABLED
from app.texts.cactus import (
    CACTUS_POSITIVE, CACTUS_NEGATIVE,
    CACTUS_OVERWATER, CACTUS_DEATH,
)

# Overwater chance by watering number today (0-indexed: 0=first, 1=second, ...)
# First watering is always safe, then risk grows
OVERWATER_CHANCES = [0.0, 0.10, 0.30, 0.60, 0.85, 1.0]

# Cactus growth stages
STAGES = [
    (0, "🌱", "games.cactus_service.stages"),
    (5, "🌿", "games.cactus_service.stages_2"),
    (15, "🌵", "games.cactus_service.stages_3"),
    (30, "🏜️🌵", "games.cactus_service.stages_4"),
    (50, "🌸🌵", "games.cactus_service.stages_5"),
    (100, "👑🌵", "games.cactus_service.stages_6"),
]

def _get_stage(height: int) -> tuple[str, str]:
    """Return (emoji, name) for cactus height."""
    result = STAGES[0][1:]
    for threshold, emoji, name in STAGES:
        if height >= threshold:
            result = (emoji, name)
    return result[0], tr(result[1])


async def water(chat_id: int, user_id: int) -> tuple[str, bool]:
    """Return the result text and whether a mute should be attempted."""
    s = await settings_repo.get_settings(chat_id)
    if not s.get("games_enabled"):
        return game(GAMES_DISABLED), False

    cactus = await cactus_repo.get_cactus(chat_id, user_id)
    today = today_str()

    waters_today = cactus.waters_today or 0
    if cactus.last_play_date != today:
        waters_today = 0

    chance_idx = min(waters_today, len(OVERWATER_CHANCES) - 1)
    overwater_chance = OVERWATER_CHANCES[chance_idx]

    if random.random() < overwater_chance:
        old_height = cactus.height_cm
        await cactus_repo.reset_cactus(chat_id, user_id)
        return game(random.choice(CACTUS_DEATH)).format(height=old_height), False

    waters_today += 1

    roll = random.random()
    if roll < cfg.CACTUS_NEGATIVE_CHANCE:
        new_height = max(0, cactus.height_cm - 1)
        await cactus_repo.update_cactus(chat_id, user_id, new_height, today, waters_today)

        return game(random.choice(CACTUS_NEGATIVE)) + tr(
            "games.cactus_service.water",
            new_height=new_height,
        ), True

    # Success
    new_height = cactus.height_cm + 1
    await cactus_repo.update_cactus(chat_id, user_id, new_height, today, waters_today)

    stage_emoji, stage_name = _get_stage(new_height)
    pos_text = game(random.choice(CACTUS_POSITIVE))
    pos_text += tr(
        "games.cactus_service.water_2",
        stage_emoji=stage_emoji,
        stage_name=stage_name,
        new_height=new_height,
    )

    next_chance_idx = min(waters_today, len(OVERWATER_CHANCES) - 1)
    next_chance = OVERWATER_CHANCES[next_chance_idx]
    if next_chance > 0:
        warning = game(random.choice(CACTUS_OVERWATER))
        pos_text += tr("games.cactus_service.water_3", warning=warning, chance_percent=int(next_chance * 100))

    return pos_text, False
