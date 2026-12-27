from app.i18n import game
from app.i18n import tr
import random

from app.db.repositories import cactus as cactus_repo
from app.db.repositories import cat as cat_repo
from app.db.repositories import home as home_repo
from app.db.repositories import settings as settings_repo
from app.config import settings as cfg
from app.utils.helpers import today_str, progress_bar
from app.texts.games import GAMES_DISABLED
from app.texts.cat import (
    CAT_NEUTRAL, CAT_NEGATIVE, CAT_EASTER_EGG,
    CAT_FEED_DONE, CAT_PET_DONE, CAT_PLAY_DONE,
    CAT_FEED_COOLDOWN, CAT_PET_COOLDOWN, CAT_PLAY_COOLDOWN,
    CAT_LOW_AFFINITY_EVENTS,
)

def _affinity_bar(affinity: int) -> str:
    """Visual bar for affinity level."""
    if affinity >= 80:
        label = tr("games.cat_service.affinity_bar")
    elif affinity >= 55:
        label = tr("games.cat_service.affinity_bar_2")
    elif affinity >= 30:
        label = tr("games.cat_service.affinity_bar_3")
    elif affinity >= 19:
        label = tr("games.cat_service.affinity_bar_4")
    else:
        label = tr("games.cat_service.affinity_bar_5")
    return f"{progress_bar(affinity)} ({label})"


async def _check_games_enabled(chat_id: int) -> bool:
    s = await settings_repo.get_settings(chat_id)
    return bool(s.get("games_enabled"))


async def play_cat(chat_id: int, user_id: int, action: str) -> str:
    """Compute cat action result, update DB, return text to display."""
    if not await _check_games_enabled(chat_id):
        return game(GAMES_DISABLED)

    cat = await cat_repo.get_cat(chat_id, user_id)
    today = today_str()
    affinity = cat.affinity
    if affinity is None:
        affinity = 25
    actions_today = cat.actions_today or 0

    cooldown_field, last_action = {
        "feed": ("last_feed_date", cat.last_feed_date),
        "pet": ("last_pet_date", cat.last_pet_date),
        "play": ("last_played_date", cat.last_played_date),
    }[action]

    if last_action == today:
        return game({"feed": CAT_FEED_COOLDOWN, "pet": CAT_PET_COOLDOWN, "play": CAT_PLAY_COOLDOWN}[action])

    if cat.last_play_date != today:
        actions_today = 0

    actions_today += 1

    # Easter egg check (very rare)
    if random.random() < cfg.CAT_CACTUS_EASTER_EGG_CHANCE:
        cactus = await cactus_repo.get_cactus(chat_id, user_id)
        new_height = max(0, cactus.height_cm - 3)
        await cactus_repo.update_cactus(chat_id, user_id, new_height, today)
        new_mood = cat.mood_score - 5
        new_affinity = max(0, affinity - 5)
        await cat_repo.update_cat(chat_id, user_id, new_mood, today,
                              affinity=new_affinity, action_field=cooldown_field,
                              actions_today=actions_today)
        await home_repo.update_home_order(chat_id, -10)
        return game(CAT_EASTER_EGG)

    # Low affinity negative events (<19%)
    if affinity < 19 and random.random() < 0.35:
        event = random.choice(CAT_LOW_AFFINITY_EVENTS)
        new_mood = cat.mood_score - 2

        if "кактус" in event.lower():
            await cactus_repo.reset_cactus(chat_id, user_id)

        delta = random.randint(2, 5)
        new_order = await home_repo.update_home_order(chat_id, -delta)
        await cat_repo.update_cat(chat_id, user_id, new_mood, today,
                              affinity=affinity, action_field=cooldown_field,
                              actions_today=actions_today)
        text = tr(
            "games.cat_service.play_cat_2",
            event=game(event),
            delta=delta,
            order_bar=progress_bar(new_order),
        )
        text += tr("games.cat_service.play_cat_3", affinity_bar=_affinity_bar(affinity))
        return text

    text, mood_delta, new_affinity, damage = _normal_action(action, affinity)
    await cat_repo.update_cat(
        chat_id, user_id, cat.mood_score + mood_delta, today,
        affinity=new_affinity, action_field=cooldown_field, actions_today=actions_today,
    )
    if damage:
        new_order = await home_repo.update_home_order(chat_id, -damage)
        text += tr("games.cat_service.play_cat_4", damage=damage, order_bar=progress_bar(new_order))
    if actions_today >= 3:
        text += tr("games.cat_service.play_cat_5", affinity_bar=_affinity_bar(new_affinity))
    return text


def _normal_action(action: str, affinity: int) -> tuple[str, int, int, int]:
    """Return message, mood change, new affinity and damage to home order."""
    positive_chance = cfg.CAT_POSITIVE_CHANCE + affinity / 100 * 0.15
    gain = {"feed": 2, "pet": 3, "play": 2}[action]
    new_affinity = min(100, affinity + gain)
    roll = random.random()
    if roll < positive_chance:
        phrases = {"feed": CAT_FEED_DONE, "pet": CAT_PET_DONE, "play": CAT_PLAY_DONE}[action]
        return tr("games.cat_service.normal_action", phrase=game(random.choice(phrases))), 2, new_affinity, 0
    if roll < positive_chance + cfg.CAT_NEUTRAL_CHANCE:
        return game(random.choice(CAT_NEUTRAL)), 0, new_affinity, 0
    return game(random.choice(CAT_NEGATIVE)), -1, min(100, affinity + 1), random.randint(1, 3)
