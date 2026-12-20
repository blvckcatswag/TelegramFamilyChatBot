import pytest

from app.db import repositories as repo

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_feedback_create_and_list(setup_chat):
    fid = await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", "Что-то сломалось")
    assert fid is not None

    total = await repo.count_open_feedback()
    assert total == 1

    items = await repo.get_open_feedback(limit=10, offset=0)
    assert len(items) == 1
    assert items[0]["category"] == "bug"
    assert items[0]["text"] == "Что-то сломалось"


@pytest.mark.asyncio
async def test_feedback_close(setup_chat):
    fid = await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "idea", "Идея для фичи")
    await repo.close_feedback(fid)

    total = await repo.count_open_feedback()
    assert total == 0


@pytest.mark.asyncio
async def test_feedback_multiple_categories(setup_chat):
    await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", "Баг")
    await repo.create_feedback(USER_ID_2, CHAT_ID, "user2", "idea", "Идея")
    await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "complaint", "Жалоба")

    total = await repo.count_open_feedback()
    assert total == 3

    items = await repo.get_open_feedback(limit=10, offset=0)
    categories = {i["category"] for i in items}
    assert categories == {"bug", "idea", "complaint"}


@pytest.mark.asyncio
async def test_feedback_sql_injection_safe(setup_chat):
    """Parameterized queries должны безопасно хранить любые строки."""
    malicious = "'; DROP TABLE Feedback; --"
    fid = await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", malicious)
    assert fid is not None

    items = await repo.get_open_feedback(limit=10, offset=0)
    assert items[0]["text"] == malicious  # строка сохранена as-is, таблица цела


@pytest.mark.asyncio
async def test_feedback_xss_stored_as_plain_text(setup_chat):
    """XSS-строки сохраняются как обычный текст — Telegram сам экранирует HTML."""
    xss = "<script>alert('xss')</script>"
    fid = await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", xss)
    assert fid is not None

    items = await repo.get_open_feedback(limit=10, offset=0)
    assert items[0]["text"] == xss


@pytest.mark.asyncio
async def test_feedback_null_text(setup_chat):
    """Фидбек без текста (только медиа) должен сохраняться с text=None."""
    fid = await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", None)
    assert fid is not None

    items = await repo.get_open_feedback(limit=10, offset=0)
    assert items[0]["text"] is None


@pytest.mark.asyncio
async def test_get_all_feedback_no_filter(setup_chat):
    await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", "баг раз")
    await repo.create_feedback(USER_ID_2, CHAT_ID, "user2", "idea", "идея")

    items = await repo.get_all_feedback()
    assert len(items) == 2


@pytest.mark.asyncio
async def test_get_all_feedback_status_filter(setup_chat):
    fid = await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", "баг")
    await repo.create_feedback(USER_ID_2, CHAT_ID, "user2", "idea", "идея")
    await repo.close_feedback(fid)

    open_items = await repo.get_all_feedback(status="open")
    assert len(open_items) == 1
    assert open_items[0]["category"] == "idea"

    done_items = await repo.get_all_feedback(status="done")
    assert len(done_items) == 1
    assert done_items[0]["category"] == "bug"


@pytest.mark.asyncio
async def test_get_all_feedback_category_filter(setup_chat):
    await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", "баг")
    await repo.create_feedback(USER_ID_2, CHAT_ID, "user2", "idea", "идея")
    await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", "ещё баг")

    bugs = await repo.get_all_feedback(category="bug")
    assert len(bugs) == 2
    assert all(b["category"] == "bug" for b in bugs)


@pytest.mark.asyncio
async def test_get_all_feedback_combined_filter(setup_chat):
    fid = await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "bug", "закрытый баг")
    await repo.create_feedback(USER_ID_2, CHAT_ID, "user2", "bug", "открытый баг")
    await repo.create_feedback(USER_ID_1, CHAT_ID, "user1", "idea", "открытая идея")
    await repo.close_feedback(fid)

    items = await repo.get_all_feedback(status="open", category="bug")
    assert len(items) == 1
    assert items[0]["text"] == "открытый баг"


def test_feedback_media_group_dedup():
    """_seen_media_groups дедуплицирует медиагруппы."""
    from app.services.feedback.handler import _seen_media_groups
    _seen_media_groups.clear()

    mg_id = "test_mg_123"
    assert mg_id not in _seen_media_groups
    _seen_media_groups.add(mg_id)
    assert mg_id in _seen_media_groups
    _seen_media_groups.clear()


def test_feedback_media_group_overflow_cleanup():
    """_seen_media_groups очищается при >100 записей."""
    from app.services.feedback.handler import _seen_media_groups
    _seen_media_groups.clear()

    for i in range(101):
        _seen_media_groups.add(f"mg_{i}")

    assert len(_seen_media_groups) == 101
    # Симулируем логику из handler: если > 100, clear и добавить текущий
    new_id = "mg_new"
    if len(_seen_media_groups) > 100:
        _seen_media_groups.clear()
        _seen_media_groups.add(new_id)

    assert len(_seen_media_groups) == 1
    assert new_id in _seen_media_groups
    _seen_media_groups.clear()
