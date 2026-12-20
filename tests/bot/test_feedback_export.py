import pytest

from app.services.feedback.export import generate_html


@pytest.mark.asyncio
async def test_export_generate_html_empty():
    html = generate_html([])
    assert "Обращений не найдено" in html
    assert "<!DOCTYPE html>" in html


@pytest.mark.asyncio
async def test_export_generate_html_with_items():
    items = [
        {"id": 1, "user_id": 111, "chat_id": -100, "username": "alice",
         "category": "bug", "text": "Кнопка не работает", "status": "open",
         "created_at": "2026-03-10T12:00:00"},
        {"id": 2, "user_id": 222, "chat_id": -100, "username": None,
         "category": "idea", "text": "Добавить спидтест", "status": "done",
         "created_at": "2026-03-09T10:00:00"},
    ]
    html = generate_html(items)
    assert "Кнопка не работает" in html
    assert "@alice" in html
    assert "id222" in html
    assert "🐛" in html
    assert "💡" in html
    assert "открыто" in html
    assert "закрыто" in html


@pytest.mark.asyncio
async def test_export_generate_html_escapes_xss():
    items = [
        {"id": 1, "user_id": 111, "chat_id": -100, "username": "<script>alert(1)</script>",
         "category": "bug", "text": "<b>bold</b>", "status": "open",
         "created_at": None},
    ]
    html = generate_html(items)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "&lt;b&gt;bold&lt;/b&gt;" in html


@pytest.mark.asyncio
async def test_export_generate_html_stats():
    items = [
        {"id": i, "user_id": 111, "chat_id": -100, "username": "u",
         "category": cat, "text": "t", "status": st,
         "created_at": "2026-03-10T12:00:00"}
        for i, (cat, st) in enumerate([
            ("bug", "open"), ("bug", "open"), ("idea", "done"), ("complaint", "open"),
        ])
    ]
    html = generate_html(items)
    # Stats: 4 total, 3 open, 1 done
    assert ">4<" in html
    assert ">3<" in html
    assert ">1<" in html


@pytest.mark.asyncio
async def test_export_generate_html_no_text():
    """Media-only feedback (text=None) should show placeholder."""
    items = [
        {"id": 1, "user_id": 111, "chat_id": -100, "username": "u",
         "category": "bug", "text": None, "status": "open",
         "created_at": "2026-03-10T12:00:00"},
    ]
    html = generate_html(items)
    assert "медиа без текста" in html
