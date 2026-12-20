import pytest_asyncio

from app.db import repositories as repo
from app.db.database import close_db, init_db

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest_asyncio.fixture
async def setup_db(tmp_path):
    """Отдельная SQLite только для тестов, которым нужна база."""
    await close_db()
    try:
        await init_db(f"sqlite:///{tmp_path / 'test.db'}")
        yield
    finally:
        await close_db()


@pytest_asyncio.fixture
async def setup_chat(setup_db):
    await repo.get_or_create_chat(CHAT_ID, "Test Chat", USER_ID_1)
    await repo.get_or_create_user(USER_ID_1, CHAT_ID, "user1", "Alice", "owner")
    await repo.get_or_create_user(USER_ID_2, CHAT_ID, "user2", "Bob")
