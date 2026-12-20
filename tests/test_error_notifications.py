from unittest.mock import AsyncMock, MagicMock

import pytest

from app.bot import error_handler


@pytest.mark.asyncio
async def test_admin_notification_excludes_user_input(monkeypatch, caplog):
    monkeypatch.setattr(error_handler.cfg, "SUPERADMIN_ID", 123)
    bot = AsyncMock()
    event = MagicMock(exception=ValueError("<bad> & invalid"))
    event.update.message.text = "<user>"
    await error_handler.global_error_handler(event, bot)
    recipient, text = bot.send_message.await_args.args
    assert recipient == 123
    assert "ValueError" in text
    for output in (text, caplog.text):
        assert "invalid" not in output
        assert "user" not in output
