import random

from app.db.repositories import home as home_repo
from app.db.repositories import settings as settings_repo
from app.utils.helpers import today_str, progress_bar
from app.texts.games import GAMES_DISABLED
from app.texts.home import (
    HOME_ACTIONS, HOME_TEXTS,
    HOME_ORDER_MIN_COMMENT, HOME_ORDER_MAX_COMMENT, HOME_ORDER_FULL_PHRASES,
    HOME_ALREADY_DONE, HOME_ALL_DONE,
)

def _score_tier(n: int) -> str:
    if n <= 9:
        return "low"
    elif n <= 14:
        return "mid"
    return "high"


def _build_status(order: int, done_today: set[str]) -> str:
    bar = progress_bar(order)
    if order <= 0:
        state = HOME_ORDER_MIN_COMMENT
    elif order >= 100:
        state = HOME_ORDER_MAX_COMMENT
    else:
        state = ""
    not_done = [
        f"{HOME_ACTIONS[k][0]} {HOME_ACTIONS[k][1]}"
        for k in HOME_ACTIONS if k not in done_today
    ]
    text = f"🧹 <b>Порядок дома</b>\n\n{bar}{state}"
    if order >= 100:
        return text
    if not not_done:
        text += f"\n\n{HOME_ALL_DONE}"
    else:
        text += f"\n\n💡 Ещё можно: {', '.join(not_done)}"
    return text


async def perform_action(chat_id: int, user_id: int, action: str) -> tuple[str, set[str] | None]:
    """A missing button state means a personal notification."""
    if not (await settings_repo.get_settings(chat_id)).get("games_enabled"):
        return GAMES_DISABLED, None
    if action not in HOME_ACTIONS:
        raise ValueError("Unknown home action")
    points = random.randint(5, 20)
    order, done, gain = await home_repo.complete_action(chat_id, user_id, action, today_str(), points)
    if not gain:
        if order >= 100:
            return "🏆 " + random.choice(HOME_ORDER_FULL_PHRASES), None
        available = [f"{emoji} {label}" for key, (emoji, label) in HOME_ACTIONS.items() if key not in done]
        if not available:
            return HOME_ALL_DONE, None
        return HOME_ALREADY_DONE.format(suggestion=random.choice(available)), None

    phrase = random.choice(HOME_TEXTS[action][_score_tier(points)])
    header = f"{HOME_ACTIONS[action][0]} {phrase}\n<b>+{gain} к порядку</b>\n\n"
    return header + _build_status(order, done), done
