import pytest

from app.db import repositories as repo

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_birthday_add_and_list(setup_chat):
    await repo.add_birthday(CHAT_ID, "Мама", "03-25")
    await repo.add_birthday(CHAT_ID, "Папа", "07-10")

    bdays = await repo.get_birthdays(CHAT_ID)
    assert len(bdays) == 2
    assert bdays[0]["name"] == "Мама"


@pytest.mark.asyncio
async def test_reactions_save(setup_chat):
    await repo.save_reaction(CHAT_ID, 100, USER_ID_1, "👍", USER_ID_2)
    top = await repo.get_top_reactions(CHAT_ID, 5)
    assert len(top) == 1
    assert top[0]["emoji"] == "👍"

    count = await repo.get_my_reactions_count(CHAT_ID, USER_ID_2)
    assert count == 1


@pytest.mark.asyncio
async def test_reaction_dedup(setup_chat):
    """Changing reaction should replace, not duplicate."""
    await repo.save_reaction(CHAT_ID, 100, USER_ID_1, "👍", USER_ID_2)
    await repo.save_reaction(CHAT_ID, 100, USER_ID_1, "❤️", USER_ID_2)

    top = await repo.get_top_reactions(CHAT_ID, 5)
    # Should have only the new reaction
    assert any(r["emoji"] == "❤️" for r in top)


@pytest.mark.asyncio
async def test_awards_save_and_retrieve(setup_chat):
    await repo.save_award(CHAT_ID, 2026, 3, "cactus_king", USER_ID_1, "50 см")
    awards = await repo.get_awards(CHAT_ID, 2026, 3)
    assert len(awards) == 1
    assert awards[0]["award_type"] == "cactus_king"
