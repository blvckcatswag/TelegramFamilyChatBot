from datetime import datetime

from app.db import database
from app.utils.helpers import now_kyiv


async def log_mute(chat_id: int, user_id: int, reason: str, muted_until: str) -> None:
    db = await database.get_db()
    await db.execute(
        "INSERT INTO MuteLog (chat_id, user_id, reason, muted_until) VALUES ($1, $2, $3, $4)",
        chat_id, user_id, reason, muted_until,
    )


async def is_user_muted(chat_id: int, user_id: int) -> bool:
    return await get_active_mute_until(chat_id, user_id) is not None


async def get_active_mute_until(chat_id: int, user_id: int):
    """Returns the active mute expiry datetime, or None if not muted."""
    db = await database.get_db()
    row = await db.fetchrow(
        "SELECT muted_until FROM MuteLog WHERE chat_id=$1 AND user_id=$2 ORDER BY created_at DESC LIMIT 1",
        chat_id, user_id,
    )
    if not row:
        return None
    muted_until = datetime.fromisoformat(str(row["muted_until"]))
    if muted_until.tzinfo is None:
        from app.utils.helpers import KYIV_TZ
        muted_until = muted_until.replace(tzinfo=KYIV_TZ)
    return muted_until if now_kyiv() < muted_until else None
