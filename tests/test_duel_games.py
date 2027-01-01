import asyncio
from datetime import timedelta
from time import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from aiogram.types import MessageEntity, User

from app.db import database
from app.db.repositories import chats, mutes, users
from app.miniapp.invitations import Invitations, active
from app.services.games import duel, duel_service
from app.services.games.common import apply_mute
from app.services.games.duel_service import Duels, DuelUnavailable, duration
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
    lookup = AsyncMock(return_value={"user_id": 12, "first_name": "Alice", "username": "alice"})
    monkeypatch.setattr(users, "get_user_by_username", lookup)
    assert (await duel._opponent(msg, bot)).id == 12
    lookup.assert_awaited_once_with(-1, "alice")
    lookup.return_value = None
    with pytest.raises(DuelUnavailable):
        await duel._opponent(msg, bot)
    msg.entities = [MessageEntity(type="text_mention", offset=6, length=2, user=user)]
    assert (await duel._opponent(msg, bot)).id == 20


@pytest_asyncio.fixture
async def game(integration_db, monkeypatch):
    await chats.get_or_create_chat(-1)
    bot = AsyncMock(id=90)
    bot.send_message.return_value.message_id = 77
    bot.get_chat_member.return_value.status = "administrator"
    bot.get_chat_member.return_value.user.is_bot = False
    clock = Mock(return_value=time())
    monkeypatch.setattr(duel_service, "time", clock)
    monkeypatch.setattr(duel_service.secrets, "choice", lambda pair: pair[0])
    games = Duels(bot)
    try:
        yield games, bot, clock, await database.get_db()
    finally:
        await games.close()


async def test_reply_without_arguments_and_duplicate_accept(game):
    games, bot, clock, db = game
    challenger = User(id=10, first_name="A&B", is_bot=False)
    opponent = User(id=11, first_name="Bob", is_bot=False)
    msg = SimpleNamespace(
        text="/duel", chat=Mock(id=-1), from_user=challenger, entities=[],
        reply_to_message=Mock(from_user=opponent), answer=AsyncMock(),
    )
    links = Invitations("testbot", "test")
    token = active.set(links)
    try:
        await duel.cmd_duel(msg, bot, games)
    finally:
        active.reset(token)
    call = bot.send_message.await_args
    assert "A&amp;B" in call.args[1] and "10%" in call.args[1] and "реванш" in call.args[1]
    keyboard = call.kwargs["reply_markup"].inline_keyboard
    data = keyboard[0][0].callback_data
    key = data.split(":")[2]
    assert links.read(keyboard[-1][0].url.split("=")[1], 99).ref == "duel:" + key
    click = SimpleNamespace(
        data=data, from_user=opponent, answer=AsyncMock(), message=SimpleNamespace(chat=msg.chat, message_id=77),
    )
    await asyncio.gather(*(duel.cb_duel_accept(click, games) for _ in range(2)))
    assert click.answer.await_count == 2
    assert bot.edit_message_text.await_count == 1
    state = await games.state(-1, key, 10)
    assert state["phase"] == "rolling" and state["winner"] is None
    assert state["deadline"] == clock() + 2.5
    assert await db.fetchval("SELECT COUNT(*) FROM Duel") == 0
    bot.get_chat_member.side_effect = RuntimeError("membership unavailable")
    clock.return_value += 33
    assert (await games.state(-1, key, 10))["penalty"] == "none"
    assert "Дуэль завершена" in bot.edit_message_text.await_args.args[0]
    assert await db.fetchval("SELECT mute_minutes FROM Duel") == duel.cfg.DUEL_DEFAULT_MUTE_MINUTES
    bot.restrict_chat_member.assert_not_awaited()


@pytest.mark.parametrize("anonymous", [True, False])
async def test_skip_anonymous_and_bot_duels(anonymous):
    msg = SimpleNamespace(
        text="/duel 10", from_user=User(id=10, first_name="Alice", is_bot=not anonymous),
        sender_chat=Mock() if anonymous else None, entities=[], chat=Mock(id=-1), reply_to_message=None,
        answer=AsyncMock(),
    )
    bot, games = AsyncMock(), AsyncMock()
    await duel.cmd_duel(msg, bot, games)
    assert not bot.mock_calls and not games.mock_calls
    msg.answer.assert_not_awaited()


@pytest.mark.parametrize("status", ["restricted", "left", "bot", "unknown"])
async def test_ineligible_challenger_cannot_publish(game, status):
    games, bot, *_ = game
    member = bot.get_chat_member.return_value
    member.status = "member" if status == "bot" else status
    member.user.is_bot = status == "bot"
    member.is_member = member.can_send_messages = True
    if status == "unknown":
        bot.get_chat_member.side_effect = RuntimeError("unavailable")
    with pytest.raises(DuelUnavailable):
        await games.invite(-1, 1, "Alice", 2, "Bob")
    bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("restricted", [1, 2])
async def test_recheck_both_players_before_each_roll(game, restricted):
    games, bot, clock, db = game
    key = await games.invite(-1, 1, "Alice", 2, "Bob")
    limited = SimpleNamespace(status="restricted", is_member=True, can_send_messages=True,
                              user=SimpleNamespace(is_bot=False))
    for action, uid, version in [("accept", 2, 1), ("agree", 1, 4)]:
        bot.get_chat_member.side_effect = lambda chat, user: (
            limited if user == restricted else bot.get_chat_member.return_value
        )
        with pytest.raises(DuelUnavailable):
            await games.act(-1, key, uid, action, version)
        assert (await games.state(-1, key, uid))["version"] == version
        if action == "accept":
            bot.get_chat_member.side_effect = None
            await games.act(-1, key, 2, "accept", 1)
            clock.return_value += 3
            await games.act(-1, key, 2, "offer", 3)
    assert await db.fetchval("SELECT COUNT(*) FROM Duel") == 0
    bot.restrict_chat_member.assert_not_awaited()


async def test_wrong_chat_message_and_player_leave_challenge_intact(game):
    games, bot, clock, db = game
    key = await games.invite(-1, 1, "Alice", 2, "Bob")
    with pytest.raises(DuelUnavailable):
        await games.invite(-1, 1, "Alice", 3, "Charlie")
    bot.send_message.assert_awaited_once()
    for chat, user, message in [(-2, 2, 77), (-1, 2, 9), (-1, 1, 77), (-1, 3, 77)]:
        with pytest.raises(DuelUnavailable):
            await games.act(chat, key, user, "accept", 1, message_id=message)
    assert (await games.act(-1, key, 2, "decline", 1))["phase"] == "expired"
    new = await games.invite(-1, 1, "Alice", 2, "Bob")
    with pytest.raises(DuelUnavailable):
        await games.act(-1, key, 2, "accept", 1)
    clock.return_value += 60
    with pytest.raises(DuelUnavailable):
        await games.act(-1, new, 2, "accept", 1)
    assert (await games.state(-1, new, 2))["phase"] == "expired"
    assert await db.fetchval("SELECT COUNT(*) FROM Duel") == 0


async def first_round(games, clock):
    key = await games.invite(-1, 1, "Alice", 2, "Bob", 15)
    await games.act(-1, key, 2, "accept", 1)
    clock.return_value += 3
    state = await games.state(-1, key, 2)
    assert state["actions"] == ["offer", "decline"] and state["first_winner"] == 1
    assert state["deadline"] == clock() + 29.5
    return key


@pytest.mark.parametrize("balance,expected", [(5009, 1000), (199, 199), (0, 0), (None, 0)])
async def test_double_fine_once_per_match(game, balance, expected):
    games, bot, clock, db = game
    if balance is not None:
        await db.execute("INSERT INTO BlackjackProfile (chat_id,user_id,balance) VALUES (-1,2,$1)", balance)
    await chats.get_or_create_chat(-2)
    await db.execute("INSERT INTO BlackjackProfile (chat_id,user_id,balance) VALUES (-2,2,9000)")
    key = await first_round(games, clock)
    for user in (1, 2):
        with pytest.raises(DuelUnavailable):
            await games.invite(-1, user, "A", 3, "C")
    for user in (1, 3):
        with pytest.raises(DuelUnavailable):
            await games.act(-1, key, user, "offer", 3)
    await games.act(-1, key, 2, "offer", 3)
    with pytest.raises(DuelUnavailable):
        await games.act(-1, key, 2, "agree", 4)
    await games.act(-1, key, 1, "agree", 4)
    clock.return_value += 3
    states = await asyncio.gather(*(games.state(-1, key, 1) for _ in range(3)))
    assert all(s["amount"] == expected and s["penalty"] == "fine" and not s["actions"] for s in states)
    assert str(expected) in bot.edit_message_text.await_args.args[0]
    assert await db.fetchval("SELECT COUNT(*) FROM Duel") == 1
    assert await db.fetchval("SELECT balance FROM BlackjackProfile WHERE chat_id=-2") == 9000
    row = await db.fetchrow("SELECT * FROM BlackjackProfile WHERE chat_id=-1")
    if balance is None:
        assert row is None
    else:
        assert row["balance"] == balance - expected and row["total_games"] == 0
    bot.restrict_chat_member.assert_not_awaited()
    with pytest.raises(DuelUnavailable, match="Кулдаун"):
        await games.invite(-1, 1, "Alice", 2, "Bob")


@pytest.mark.parametrize("winner,minutes", [(1, 30), (2, 15)])
async def test_rematch_mute(game, monkeypatch, winner, minutes):
    games, bot, clock, db = game
    bot.get_chat_member.return_value.status = "member"
    key = await first_round(games, clock)
    await games.act(-1, key, 2, "offer", 3)
    monkeypatch.setattr(duel_service.secrets, "choice", lambda pair: winner)
    await games.act(-1, key, 1, "agree", 4)
    clock.return_value += 3
    result = await games.state(-1, key, 1)
    assert result["penalty"] == "mute" and result["amount"] == minutes
    assert result["winner"] == winner == await db.fetchval("SELECT winner_id FROM Duel")
    bot.restrict_chat_member.assert_awaited_once()
    assert bot.restrict_chat_member.await_args.args == (-1, 3 - winner)
    assert await mutes.is_user_muted(-1, 3 - winner)


@pytest.mark.parametrize("failure", ["before_commit", "after_commit", "permanent"])
async def test_record_mute_retry_without_second_restriction(game, monkeypatch, failure):
    games, bot, clock, db = game
    bot.get_chat_member.return_value.status = "member"
    key = await first_round(games, clock)
    original = duel_service.matches.record_mute

    async def unreliable(match):
        if record.await_count == 1 or failure == "permanent":
            if failure == "after_commit":
                await original(match)
            raise ConnectionError("database unavailable")
        await original(match)

    record = AsyncMock(side_effect=unreliable)
    monkeypatch.setattr(duel_service.matches, "record_mute", record)
    result = await games.act(-1, key, 2, "decline", 3)
    bot.restrict_chat_member.assert_awaited_once()
    assert record.await_count == 2
    assert result["penalty"] == "mute" and result["amount"] == 15
    assert "Мут на 15 мин." in bot.edit_message_text.await_args.args[0]
    assert await db.fetchval("SELECT COUNT(*) FROM Duel") == 1
    if failure != "permanent":
        saved = await games.state(-1, key, 1)
        assert saved["version"] == result["version"] == 5
        assert saved["penalty"] == "mute" and saved["amount"] == 15


async def test_concurrent_decline_settles_only_once(game):
    games, bot, clock, db = game
    await db.execute("INSERT INTO BlackjackProfile (chat_id,user_id,balance) VALUES (-1,2,5009)")
    key = await first_round(games, clock)
    offered = await games.act(-1, key, 2, "offer", 3)
    assert offered["deadline"] == clock() + 29.5
    with pytest.raises(DuelUnavailable):
        await games.act(-1, key, 2, "decline", 3)
    second = Duels(bot)
    try:
        results = await asyncio.gather(
            games.act(-1, key, 1, "decline", 4), second.act(-1, key, 1, "decline", 4),
            return_exceptions=True,
        )
        assert sum(isinstance(result, DuelUnavailable) for result in results) == 1
        clock.return_value += 60
        state = await games.state(-1, key, 2)
        assert state["phase"] == "finished" and state["amount"] == 500
        assert await db.fetchval("SELECT COUNT(*) FROM Duel") == 1
        assert await db.fetchval("SELECT balance FROM BlackjackProfile") == 4509
    finally:
        await second.close()


async def test_restore_overdue_roll_without_extending_rematch(game):
    games, bot, clock, db = game
    await db.execute("INSERT INTO BlackjackProfile (chat_id,user_id,balance) VALUES (-1,2,501)")
    key = await games.invite(-1, 1, "Alice", 2, "Bob")
    await games.act(-1, key, 2, "accept", 1)
    await games.close()
    clock.return_value += 3600
    bot.get_chat_member.return_value.status = "creator"
    restored = Duels(bot)
    done = asyncio.Event()
    bot.edit_message_text.side_effect = lambda *args, **kwargs: done.set()
    try:
        await restored.restore()
        await asyncio.wait_for(done.wait(), 3)
        assert await db.fetchval("SELECT balance FROM BlackjackProfile") == 401
        assert (await restored.state(-1, key, 1))["multiplier"] == 1
    finally:
        await restored.close()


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
