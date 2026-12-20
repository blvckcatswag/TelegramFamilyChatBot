from app.db import database
from app.db.repositories._rows import records
from app.models.content import Birthday


async def add_birthday(chat_id: int, name: str, bdate: str) -> None:
    db = await database.get_db()
    await db.execute("INSERT INTO Birthday (chat_id, name, date) VALUES ($1, $2, $3)", chat_id, name, bdate)


async def get_birthdays(chat_id: int) -> list[Birthday]:
    db = await database.get_db()
    return records(Birthday, await db.fetch("SELECT * FROM Birthday WHERE chat_id=$1 ORDER BY date", chat_id))


async def get_all_birthdays() -> list[Birthday]:
    db = await database.get_db()
    return records(Birthday, await db.fetch("SELECT * FROM Birthday"))


async def update_birthday_notified(birthday_id: int, year: int) -> None:
    db = await database.get_db()
    await db.execute("UPDATE Birthday SET notified_year=$1 WHERE id=$2", year, birthday_id)


async def delete_birthday(birthday_id: int, chat_id: int) -> None:
    db = await database.get_db()
    await db.execute("DELETE FROM Birthday WHERE id=$1 AND chat_id=$2", birthday_id, chat_id)
