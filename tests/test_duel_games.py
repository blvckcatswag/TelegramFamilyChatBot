import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.types import MessageEntity, User

from app.db.repositories import duels as repo, mutes, settings, users
from app.services.games import duel
from app.services.games.common import apply_mute
from app.services.games.duel_service import Challenge, Duels, DuelUnavailable, duration
from app.utils.helpers import now_kyiv

pytestmark = pytest.mark.asyncio


async def test_explicit_mention_wins_over_reply_with_utf16_offset(monkeypatch):
    user = User(id=20, first_name="Bob", is_bot=False)
    text = "/duel ⚔️ 🎲 @alice 10"
    offset = len(text.split("@")[0].encode("utf-16-le")) // 2
    msg = SimpleNamespace(
        text=text, chat=Mock(id=-1), reply_to_message=Mock(from_user=user),
        entities=[MessageEntity(type="mention", offset=offset, length=6)],
    )
    bot = AsyncMock()
    bot.me.return_value.username = "test_bot"
    lookup = AsyncMock(return_value=dict(user_id=12, first_name="Alice", username="alice"))
    monkeypatch.setattr(users, "get_user_by_username", lookup)
    assert (await duel._opponent(msg, bot)).id == 12
    lookup.assert_awaited_once_with(-1, "alice")
    lookup.return_value = None
    with pytest.raises(DuelUnavailable):
        await duel._opponent(msg, bot)
    msg.entities = [MessageEntity(type="text_mention", offset=6, length=2, user=user)]
    assert (await duel._opponent(msg, bot)).id == 20


async def test_reply_without_arguments_and_duplicate_accept(monkeypatch):
    challenger = User(id=10, first_name="A&B", is_bot=False)
    opponent = User(id=11, first_name="Bob", is_bot=False)
    msg = SimpleNamespace(
        text="/duel", chat=Mock(id=-1), from_user=challenger, entities=[],
        reply_to_message=Mock(from_user=opponent), answer=AsyncMock(return_value=Mock(message_id=77)),
    )
    monkeypatch.setattr(settings, "get_settings", AsyncMock(return_value={"games_enabled": True}))
    monkeypatch.setattr(repo, "get_last_duel_time", AsyncMock(return_value=None))
    monkeypatch.setattr(mutes, "is_user_muted", AsyncMock(return_value=False))
    save = AsyncMock()
    monkeypatch.setattr(repo, "create_duel", save)
    bot = AsyncMock()
    bot.id = 90
    bot.get_chat_member.side_effect = RuntimeError("membership unavailable")
    games = Duels(60, AsyncMock())
    try:
        await duel.cmd_duel(msg, bot, games)
        assert "A&amp;B" in msg.answer.await_args.args[0]
        click = SimpleNamespace(
            data="duel:accept:10:9999", from_user=opponent, answer=AsyncMock(),
            message=SimpleNamespace(chat=msg.chat, message_id=77, edit_text=AsyncMock()),
        )
        await asyncio.gather(*(duel.cb_duel_accept(click, bot, games) for _ in range(2)))
        save.assert_awaited_once()
        assert save.await_args.args[-1] == duel.cfg.DUEL_DEFAULT_MUTE_MINUTES
        assert "Дуэль завершена" in click.message.edit_text.await_args.args[0]
        bot.restrict_chat_member.assert_not_awaited()
    finally:
        await games.close()


async def test_wrong_chat_message_and_player_leave_challenge_intact():
    games = Duels(60, AsyncMock())
    challenge = Challenge(2, 15, 10, "Alice")
    send = AsyncMock(return_value=challenge)
    try:
        assert await games.issue(-1, 1, send)
        assert not await games.issue(-1, 1, send)
        send.assert_awaited_once()
        for args in [(-2, 1, 2, 10), (-1, 1, 2, 9), (-1, 1, 1, 10), (-1, 1, 3, 10)]:
            with pytest.raises(DuelUnavailable):
                games.accept(*args)
        assert games.accept(-1, 1, 2, 10) is challenge
        assert await games.issue(-1, 1, AsyncMock(return_value=Challenge(2, 15, 11, "Alice")))
        with pytest.raises(DuelUnavailable):
            games.accept(-1, 1, 2, 10)
        assert games.accept(-1, 1, 2, 11).message_id == 11
    finally:
        await games.close()


async def test_cancelled_timeout_does_not_remove_next_challenge():
    done = asyncio.Event()
    expired = AsyncMock(side_effect=lambda *_: done.set())
    games = Duels(0, expired)
    await games.issue(-1, 1, AsyncMock(return_value=Challenge(2, 10, 5, "A")))
    games.accept(-1, 1, 2, 5)
    await games.issue(-1, 1, AsyncMock(return_value=Challenge(3, 10, 6, "A")))
    await asyncio.wait_for(done.wait(), timeout=2)
    expired.assert_awaited_once_with(-1, 6)
    with pytest.raises(DuelUnavailable):
        games.accept(-1, 1, 3, 6)


async def test_duration_handles_bad_values_and_bounds():
    assert duration(["@alice", "inf", "nan"], 30) == 30
    assert duration(["@alice", "125"], 30) == 120
    assert duration(["1"], 30) == 5


async def test_mute_never_shortens_existing_restriction(monkeypatch):
    bot = AsyncMock()
    bot.get_chat_member.return_value.status = "member"
    monkeypatch.setattr(mutes, "get_active_mute_until", AsyncMock(
        return_value=now_kyiv() + timedelta(hours=1)))
    await apply_mute(bot, -1, 2, 10, "duel")
    bot.restrict_chat_member.assert_not_awaited()
