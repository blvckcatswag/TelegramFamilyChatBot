from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
async def test_delete_trigger_middleware_clears_state(setup_db):
    """_DeleteTriggerMiddleware должен сбрасывать FSM-состояние перед вызовом хендлера."""
    from app.bot.handlers.reply_keyboards import _DeleteTriggerMiddleware
    from unittest.mock import AsyncMock, MagicMock

    middleware = _DeleteTriggerMiddleware()

    state = AsyncMock()
    state.get_state = AsyncMock(return_value="FeedbackForm:waiting_content")
    state.clear = AsyncMock()

    handler = AsyncMock(return_value=None)
    event = AsyncMock()
    event.delete = AsyncMock()

    data = {"state": state}

    await middleware(handler, event, data)

    state.clear.assert_awaited_once()
    handler.assert_awaited_once_with(event, data)


@pytest.mark.asyncio
async def test_delete_trigger_middleware_no_state(setup_db):
    """Middleware не падает если state=None (например нет хранилища)."""
    from app.bot.handlers.reply_keyboards import _DeleteTriggerMiddleware

    middleware = _DeleteTriggerMiddleware()
    handler = AsyncMock(return_value=None)
    event = AsyncMock()
    event.delete = AsyncMock()

    await middleware(handler, event, {"state": None})

    handler.assert_awaited_once()
