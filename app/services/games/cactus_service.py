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
    (0, "🌱", "Семечко"),
    (5, "🌿", "Росток"),
    (15, "🌵", "Маленький кактус"),
    (30, "🏜️🌵", "Взрослый кактус"),
    (50, "🌸🌵", "Цветущий кактус"),
    (100, "👑🌵", "Легендарный кактус"),
]

def _get_stage(height: int) -> tuple[str, str]:
    """Return (emoji, name) for cactus height."""
    result = STAGES[0][1:]
    for threshold, emoji, name in STAGES:
        if height >= threshold:
            result = (emoji, name)
    return result


async def water(chat_id: int, user_id: int) -> tuple[str, bool]:
    """Return the result text and whether a mute should be attempted."""
    s = await settings_repo.get_settings(chat_id)
    if not s.get("games_enabled"):
        return GAMES_DISABLED, False

    cactus = await cactus_repo.get_cactus(chat_id, user_id)
    today = today_str()

    waters_today = cactus.get("waters_today", 0) or 0
    if cactus["last_play_date"] != today:
        waters_today = 0

    chance_idx = min(waters_today, len(OVERWATER_CHANCES) - 1)
    overwater_chance = OVERWATER_CHANCES[chance_idx]

    if random.random() < overwater_chance:
        old_height = cactus["height_cm"]
        await cactus_repo.reset_cactus(chat_id, user_id)
        return random.choice(CACTUS_DEATH).format(height=old_height), False

    waters_today += 1

    roll = random.random()
    if roll < cfg.CACTUS_NEGATIVE_CHANCE:
        new_height = max(0, cactus["height_cm"] - 1)
        await cactus_repo.update_cactus(chat_id, user_id, new_height, today, waters_today)

        return random.choice(CACTUS_NEGATIVE) + f"\n📉 Штраф: -1 см (= {new_height} см)", True

    # Success
    new_height = cactus["height_cm"] + 1
    await cactus_repo.update_cactus(chat_id, user_id, new_height, today, waters_today)

    stage_emoji, stage_name = _get_stage(new_height)
    pos_text = random.choice(CACTUS_POSITIVE)
    pos_text += f"\n{stage_emoji} {stage_name} | {new_height} см"

    next_chance_idx = min(waters_today, len(OVERWATER_CHANCES) - 1)
    next_chance = OVERWATER_CHANCES[next_chance_idx]
    if next_chance > 0:
        warning = random.choice(CACTUS_OVERWATER)
        pos_text += f"\n\n⚠️ {warning} (шанс перелива: {int(next_chance * 100)}%)"

    return pos_text, False
