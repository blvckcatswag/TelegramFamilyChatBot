"""Месячные показатели игр без истории отдельных партий."""


async def add_points(conn, chat_id: int, user_id: int, day: str, kind: str, points: int):
    if points:
        await conn.execute(
            """INSERT INTO GameMonth (chat_id, user_id, period, kind, points)
               VALUES ($1,$2,$3,$4,$5)
               ON CONFLICT (chat_id, user_id, period, kind)
               DO UPDATE SET points=GameMonth.points + excluded.points""",
            chat_id, user_id, day[:7], kind, points,
        )
