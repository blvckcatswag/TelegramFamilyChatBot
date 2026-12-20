from app.db import database
from app.db.repositories._rows import records
from app.models.content import Reminder


async def create_reminder(chat_id: int, user_id: int, text: str, run_at: str,
                          rtype: str = "once", rrule: str | None = None) -> int | None:
    db = await database.get_db()
    from app.config.settings import MAX_REMINDERS_PER_CHAT
    count = await db.fetchval(
        "SELECT COUNT(*) FROM Reminder WHERE chat_id=$1 AND is_active=$2", chat_id, True,
    )
    if count >= MAX_REMINDERS_PER_CHAT:
        return None
    rid = await db.execute(
        "INSERT INTO Reminder (chat_id, user_id, text, type, run_at, rrule) VALUES ($1, $2, $3, $4, $5, $6) RETURNING id",
        chat_id, user_id, text, rtype, run_at, rrule,
    )
    return rid


async def get_active_reminders(chat_id: int) -> list[Reminder]:
    db = await database.get_db()
    return records(Reminder, await db.fetch(
        "SELECT * FROM Reminder WHERE chat_id=$1 AND is_active=$2 ORDER BY run_at", chat_id, True,
    ))


async def get_all_active_reminders() -> list[Reminder]:
    db = await database.get_db()
    return records(Reminder, await db.fetch("SELECT * FROM Reminder WHERE is_active=$1 ORDER BY run_at", True))


async def deactivate_reminder(reminder_id: int) -> None:
    db = await database.get_db()
    await db.execute("UPDATE Reminder SET is_active=$1 WHERE id=$2", False, reminder_id)


async def delete_reminder(reminder_id: int, chat_id: int, actor_id: int) -> bool:
    db = await database.get_db()
    deleted = await db.write_returning(
        """DELETE FROM Reminder WHERE id=$1 AND chat_id=$2 AND
           (user_id=$3 OR EXISTS (
              SELECT 1 FROM "User" WHERE chat_id=$2 AND user_id=$3 AND role='owner'
           )) RETURNING id""", reminder_id, chat_id, actor_id)
    return deleted is not None
