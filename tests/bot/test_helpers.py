from unittest.mock import AsyncMock, MagicMock

import pytest

from app.utils.helpers import progress_bar, parse_date, format_birthday_date, safe_edit_text, safe_edit_reply_markup


def test_progress_bar():
    assert "█" in progress_bar(50)
    assert "100%" in progress_bar(100)
    assert "0%" in progress_bar(0)


def test_parse_date():
    d = parse_date("25.03")
    assert d is not None
    assert d.month == 3
    assert d.day == 25

    assert parse_date("invalid") is None


def test_format_birthday_date():
    assert format_birthday_date("03-25") == "25.03"


@pytest.mark.asyncio
async def test_safe_edit_text_calls_edit(setup_db):
    """safe_edit_text forwards the call to message.edit_text."""
    msg = AsyncMock()
    await safe_edit_text(msg, "hello", parse_mode="HTML")
    msg.edit_text.assert_awaited_once_with("hello", parse_mode="HTML")


@pytest.mark.asyncio
async def test_safe_edit_text_ignores_not_modified(setup_db):
    """safe_edit_text silently ignores 'message is not modified' TelegramBadRequest."""
    from aiogram.exceptions import TelegramBadRequest
    msg = AsyncMock()
    msg.edit_text.side_effect = TelegramBadRequest(
        method=MagicMock(), message="Bad Request: message is not modified"
    )
    # Should not raise
    await safe_edit_text(msg, "same text")


@pytest.mark.asyncio
async def test_safe_edit_text_reraises_other_errors(setup_db):
    """safe_edit_text re-raises TelegramBadRequest for other error types."""
    from aiogram.exceptions import TelegramBadRequest
    msg = AsyncMock()
    msg.edit_text.side_effect = TelegramBadRequest(
        method=MagicMock(), message="Bad Request: message to edit not found"
    )
    with pytest.raises(TelegramBadRequest):
        await safe_edit_text(msg, "some text")


@pytest.mark.asyncio
async def test_safe_edit_reply_markup_ignores_not_modified(setup_db):
    """safe_edit_reply_markup silently ignores 'message is not modified'."""
    from aiogram.exceptions import TelegramBadRequest
    msg = AsyncMock()
    msg.edit_reply_markup.side_effect = TelegramBadRequest(
        method=MagicMock(), message="Bad Request: message is not modified"
    )
    # Should not raise
    await safe_edit_reply_markup(msg, reply_markup=MagicMock())
