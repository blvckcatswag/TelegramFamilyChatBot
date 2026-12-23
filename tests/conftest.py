"""Изолированные базы для тестов репозиториев и планировщика."""
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import asyncpg
import pytest_asyncio

from app.config import settings
from app.db import database

# При сборе тестов импортируется main. Не отправляем тестовые ошибки в проект из .env.
settings.SENTRY_DSN = ""


@asynccontextmanager
async def temporary_database(tmp_path):
    if os.getenv("TEST_POSTGRES") != "1":
        yield f"sqlite:///{tmp_path / 'integration.db'}"
        return

    # Никогда не брать адрес из DATABASE_URL. Подключаемся только к сервису CI.
    server = "postgresql://postgres:polling_test@127.0.0.1:5432"
    name = f"bot_test_{uuid4().hex}"
    admin = await asyncpg.connect(f"{server}/postgres", timeout=5)
    try:
        await admin.execute(f"CREATE DATABASE {name}")
        try:
            yield f"{server}/{name}"
        finally:
            await admin.execute(f"DROP DATABASE {name}")
    finally:
        await admin.close()


@pytest_asyncio.fixture
async def integration_db(tmp_path):
    async with temporary_database(tmp_path) as url:
        try:
            await database.init_db(url)
            db = await database.get_db()
            assert db.is_postgres == url.startswith("postgresql://")
            yield url
        finally:
            await database.close_db()
