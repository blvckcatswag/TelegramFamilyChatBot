import asyncio
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db import repositories as repo

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_home_order_changes(setup_chat):
    order = await repo.get_home_order(CHAT_ID)
    assert order == 50  # Default

    new_order = await repo.update_home_order(CHAT_ID, 5)
    assert new_order == 55

    new_order = await repo.update_home_order(CHAT_ID, -60)
    assert new_order == 0  # Clamped to min

    new_order = await repo.update_home_order(CHAT_ID, 200)
    assert new_order == 100  # Clamped to max


@pytest.mark.asyncio
async def test_home_action_tracking(setup_chat):
    """Действия по уборке сохраняются и читаются."""
    today = date.today().isoformat()
    done = await repo.get_home_actions_today(CHAT_ID, USER_ID_1, today)
    assert len(done) == 0

    await repo.add_home_action(CHAT_ID, USER_ID_1, "sweep", today)
    await repo.add_home_action(CHAT_ID, USER_ID_1, "mop", today)

    done = await repo.get_home_actions_today(CHAT_ID, USER_ID_1, today)
    assert done == {"sweep", "mop"}


@pytest.mark.asyncio
async def test_home_action_per_user(setup_chat):
    """Действия считаются на пользователя — один сделал, другой нет."""
    today = date.today().isoformat()
    await repo.add_home_action(CHAT_ID, USER_ID_1, "sweep", today)

    done1 = await repo.get_home_actions_today(CHAT_ID, USER_ID_1, today)
    done2 = await repo.get_home_actions_today(CHAT_ID, USER_ID_2, today)
    assert "sweep" in done1
    assert "sweep" not in done2


def test_home_score_tier():
    """Тиры очков правильно определяются."""
    from app.services.games.home_service import _score_tier
    assert _score_tier(5) == "low"
    assert _score_tier(9) == "low"
    assert _score_tier(10) == "mid"
    assert _score_tier(14) == "mid"
    assert _score_tier(15) == "high"
    assert _score_tier(20) == "high"


@pytest.mark.asyncio
async def test_home_decay(setup_chat):
    """Ночной распад порядка работает."""
    await repo.update_home_order(CHAT_ID, 30)  # 50 + 30 = 80
    await repo.decay_home_orders(min_decay=10, max_decay=10)
    order = await repo.get_home_order(CHAT_ID)
    assert order == 70  # 80 - 10


@pytest.mark.asyncio
async def test_home_reset(setup_chat):
    """Понедельничный сброс ставит указанное значение."""
    await repo.update_home_order(CHAT_ID, 40)  # 50 + 40 = 90
    await repo.reset_home_orders(score=20)
    order = await repo.get_home_order(CHAT_ID)
    assert order == 20


@pytest.mark.asyncio
async def test_home_concurrent_repeat_awards_once(setup_chat):
    from app.db.repositories.home import complete_action

    async def clean():
        return await complete_action(CHAT_ID, USER_ID_1, "clean", "2026-01-01", 10)

    results = await asyncio.gather(clean(), clean())
    assert sorted(result.gain for result in results) == [0, 10]
    assert await repo.get_home_order(CHAT_ID) == 60


@pytest.mark.asyncio
async def test_home_shared_button_uses_current_player_and_caps_gain(setup_chat):
    from app.services.games import home
    from app.utils.helpers import today_str

    action = next(iter(home.HOME_ACTIONS))
    await repo.add_home_action(CHAT_ID, USER_ID_1, action, today_str())
    await repo.update_home_order(CHAT_ID, 49)
    callback = MagicMock(data=f"home:done:{action}", answer=AsyncMock())
    callback.from_user.id = USER_ID_2
    callback.message.chat.id = CHAT_ID
    with patch.object(home, "safe_edit_text", new_callable=AsyncMock) as edit:
        await home.cb_home_action(callback)
        assert "+1 к порядку" in edit.await_args.args[1]
    assert await repo.get_home_actions_today(CHAT_ID, USER_ID_2, today_str()) == {action}
