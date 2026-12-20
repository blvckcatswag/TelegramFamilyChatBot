import pytest

from app.db import repositories as repo
from app.config import settings as cfg

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_quote_save_and_retrieve(setup_chat):
    qid = await repo.save_quote(CHAT_ID, USER_ID_1, USER_ID_2, "Test quote", 12345)
    assert qid is not None

    quote = await repo.get_random_quote(CHAT_ID)
    assert quote is not None
    assert quote["text"] == "Test quote"


@pytest.mark.asyncio
async def test_quote_limit(setup_chat):
    for i in range(cfg.MAX_QUOTES_PER_CHAT):
        await repo.save_quote(CHAT_ID, USER_ID_1, USER_ID_2, f"Quote {i}")

    result = await repo.save_quote(CHAT_ID, USER_ID_1, USER_ID_2, "Over limit")
    assert result is None


@pytest.mark.asyncio
async def test_media_quote_preview_and_html(setup_chat):
    from app.services.quotes.views import render_quote

    await repo.save_quote(CHAT_ID, USER_ID_1, USER_ID_2, None, media_type="photo")
    quote = await repo.get_random_quote(CHAT_ID)
    assert "[Фото]" in render_quote(quote, preview=True)
    quote.update({"text": "a < b", "first_name": "A & B"})
    assert render_quote(quote, preview=True) == "💬 <i>«a &lt; b»</i> — A &amp; B"
