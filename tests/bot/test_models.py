import pytest

from app.db import repositories as repo

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_game_snapshots_are_immutable(setup_chat):
    from dataclasses import FrozenInstanceError

    cat = await repo.get_cat(CHAT_ID, USER_ID_1)
    cactus = await repo.get_cactus(CHAT_ID, USER_ID_1)
    with pytest.raises(FrozenInstanceError):
        cat.affinity = 100
    with pytest.raises(FrozenInstanceError):
        cactus.height_cm = 80


def test_incomplete_projection_reports_missing_column():
    from app.db.repositories._rows import record
    from app.models.content import Birthday

    with pytest.raises(KeyError, match="notified_year"):
        record(Birthday, {"id": 1, "chat_id": 2, "name": "Alice", "date": "01.01"})


@pytest.mark.asyncio
async def test_joined_rankings_match_repository_models(setup_chat):
    from app.db.repositories import blackjack, duels

    await repo.get_cat(CHAT_ID, USER_ID_1)
    await repo.get_cactus(CHAT_ID, USER_ID_1)
    await duels.create_duel(CHAT_ID, USER_ID_1, USER_ID_2, USER_ID_1, 5)
    await blackjack.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert (await repo.get_cat_top(CHAT_ID))[0]["first_name"] == "Alice"
    assert (await repo.get_cactus_top(CHAT_ID))[0]["username"] == "user1"
    assert (await duels.get_duel_top(CHAT_ID))[0]["wins"] == 1
    assert (await blackjack.get_blackjack_lenders(CHAT_ID, USER_ID_2))[0]["user_id"] == USER_ID_1
