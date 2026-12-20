import asyncio
import sqlite3
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import asyncpg
import pytest
import pytest_asyncio
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage

from app.db import database
from app.db.repositories import awards, blackjack, cactus, cat, chats, home, users
from app.models.awards import Award, Month
from app.scheduler import broadcasts
from app.services.access import AccessPolicy
from app.services.awards import handler
from app.services.awards.service import AwardsService
from app.utils.helpers import KYIV_TZ

pytestmark = pytest.mark.asyncio
DEC = Month(2026, 12)
JAN = datetime(2027, 1, 1, 9, tzinfo=KYIV_TZ)


@pytest_asyncio.fixture
async def db(integration_db):
    await chats.get_or_create_chat(-1, "Group", 10)
    await users.get_or_create_user(10, -1, "alice", "<Alice>", "owner")
    await users.get_or_create_user(20, -1, "bob", "Bob")
    return await database.get_db()


@pytest.mark.parametrize("period", [DEC, Month(2026, 3), Month(2026, 10)])
async def test_month_boundaries(db, period):
    start, end = period.bounds(db.is_postgres)
    for moment in [start, end]:
        await db.execute("INSERT INTO Duel(chat_id, challenger_id, opponent_id, winner_id, created_at) "
                         "VALUES(-1,10,20,10,$1)", moment)
        await db.execute("INSERT INTO Roulette(chat_id, participants, loser_id, created_at) "
                         "VALUES(-1,'[10,20]',20,$1)", moment)
        await db.execute("INSERT INTO TranslatorLog(chat_id, user_id, trigger_word, created_at) "
                         "VALUES(-1,10,'test',$1)", moment)
        await db.execute("INSERT INTO MessageReaction(chat_id,message_id,from_user_id,to_user_id,emoji,created_at) "
                         "VALUES(-1,$1,20,10,'🤡',$2)", 1 if moment == start else 2, moment)
    for date in [period.first, period.following]:
        await home.add_home_action(-1, 10, "clean", date.isoformat())
    result = await AwardsService().preview(-1, period)
    assert {a.kind for a in result} == {
        "duel_master", "lucky_survivor", "clown", "beloved", "clean_master", "yasno_master",
    }
    assert all(a.user_id == 10 and a.value.startswith("1 ") for a in result)
    assert await AwardsService().preview(-1, period.previous) == []
    assert await AwardsService().preview(-2, period) == []
    assert await awards.get_all_awards(-1) == []


async def test_monthly_growth_and_card_results(db, monkeypatch):
    await cactus.get_cactus(-1, 10)
    await cat.get_cat(-1, 10)
    await cactus.update_cactus(-1, 10, 100, "2026-11-30")
    await cat.update_cat(-1, 10, 50, "2026-11-30")
    await cactus.update_cactus(-1, 10, 102, "2026-12-31")
    await cat.update_cat(-1, 10, 53, "2026-12-31")
    monkeypatch.setattr(blackjack, "now_kyiv", lambda: datetime(2026, 12, 31, 23, 59, tzinfo=KYIV_TZ))
    for delta, outcome in [(500, "win"), (-200, "loss"), (0, "draw")]:
        await blackjack.update_blackjack_balance(-1, 10, delta, outcome)
    await blackjack.update_blackjack_balance(-1, 20, -10, "loss")
    monkeypatch.setattr(blackjack, "now_kyiv", lambda: JAN)
    await blackjack.update_blackjack_balance(-1, 20, 1000, "win")
    result = await AwardsService().preview(-1, DEC)
    assert {a.kind: (a.user_id, a.value.split()[0]) for a in result} == {
        "cactus_king": (10, "2"), "cat_lover": (10, "3"),
        "blackjack_profit": (10, "300"), "blackjack_wins": (10, "1"),
    }


async def test_failure_rolls_back_entire_month_and_allows_retry(db):
    first = Award("clown", 10, "1", "Alice")
    invalid = Award("beloved", None, "2", "Bob")
    with pytest.raises((sqlite3.IntegrityError, asyncpg.NotNullViolationError)):
        await awards.save_month(-1, DEC, [first, invalid], announce=True)
    assert await awards.get_all_awards(-1) == []
    assert await awards.last_closed(-1) is None
    assert await awards.save_month(-1, DEC, [first], announce=True)


async def test_parallel_schedulers_publish_once(db, monkeypatch):
    await home.add_home_action(-1, 10, "clean", "2026-12-31")
    monkeypatch.setattr(broadcasts, "now_kyiv", lambda: JAN)
    bot = AsyncMock()
    await asyncio.gather(*(broadcasts.monthly_awards_job(bot) for _ in range(3)))
    await broadcasts.monthly_awards_job(bot)
    assert len(await awards.get_awards(-1, 2026, 12)) == 1
    bot.send_message.assert_awaited_once()
    assert "&lt;Alice&gt;" in bot.send_message.await_args.args[1]


async def test_recovery_and_retry_after_telegram_failure(db, monkeypatch):
    service = AwardsService()
    await service.recover(-1, JAN.replace(hour=8))
    assert await awards.last_closed(-1) is None
    await service.recover(-1, JAN.replace(year=2026, month=11, day=2))
    for day in ["2026-11-02", "2026-12-31"]:
        await home.add_home_action(-1, 10, "clean", day)
    monkeypatch.setattr(broadcasts, "now_kyiv", lambda: JAN.replace(day=3))
    bot = AsyncMock()
    bot.send_message.side_effect = TimeoutError()
    await broadcasts.monthly_awards_job(bot)
    assert len(await awards.get_all_awards(-1)) == 2
    await db.execute("UPDATE AwardPeriod SET lease_until=0")
    bot.send_message.side_effect = None
    await broadcasts.monthly_awards_job(bot)
    assert bot.send_message.await_count == 2
    assert "12.2026" in bot.send_message.await_args.args[1]
    assert len(await awards.get_all_awards(-1)) == 2
    assert await awards.claim_delivery(-1) is None


async def test_preview_is_private_and_read_only(db, monkeypatch):
    await home.add_home_action(-1, 10, "clean", "2026-12-04")
    monkeypatch.setattr(handler, "now_kyiv", lambda: JAN.replace(year=2026, month=12, day=10))
    bot = AsyncMock()
    access = AccessPolicy(999, users)
    bot.get_chat_member.return_value = SimpleNamespace(status="member")
    message = SimpleNamespace(chat=SimpleNamespace(id=-1, type="group"), sender_chat=None,
                              from_user=SimpleNamespace(id=20), answer=AsyncMock())
    await handler.cmd_preview(message, bot, access)
    bot.send_message.assert_not_awaited()
    message.from_user.id = 10
    message.answer.reset_mock()
    await handler.cmd_preview(message, bot, access)
    message.answer.assert_not_awaited()
    assert bot.send_message.await_args.args[0] == 10
    assert "Чистюля" in bot.send_message.await_args.args[1]
    assert await awards.get_all_awards(-1) == []
    assert await awards.last_closed(-1) is None


async def test_telegram_admin_preview_and_anonymous_denial(db):
    bot = AsyncMock()
    bot.get_chat_member.return_value = SimpleNamespace(status="administrator")
    access = AccessPolicy(999, users)
    message = SimpleNamespace(chat=SimpleNamespace(id=-1, type="supergroup"), sender_chat=None,
                              from_user=SimpleNamespace(id=20), answer=AsyncMock())
    await handler.cmd_preview(message, bot, access)
    bot.get_chat_member.assert_awaited_once_with(-1, 20)
    assert bot.send_message.await_args.args[0] == 20
    message.sender_chat = message.chat
    await handler.cmd_preview(message, bot, access)
    bot.send_message.assert_awaited_once()


async def test_bad_roulette_rows_do_not_cancel_other_awards(db):
    start, _ = DEC.bounds(db.is_postgres)
    for participants in ["broken", "null", "[10,10,20]"]:
        await db.execute("INSERT INTO Roulette(chat_id, participants, loser_id, created_at) "
                         "VALUES(-1,$1,20,$2)", participants, start)
    await home.add_home_action(-1, 20, "clean", "2026-12-20")
    result = await AwardsService().preview(-1, DEC)
    assert {a.kind: a.user_id for a in result} == {"clean_master": 20, "lucky_survivor": 10}
    assert all(a.value.startswith("1 ") for a in result)


async def test_private_delivery_failure_does_not_reveal_results(db, monkeypatch):
    await home.add_home_action(-1, 10, "clean", "2026-12-04")
    monkeypatch.setattr(handler, "now_kyiv", lambda: JAN.replace(year=2026, month=12, day=10))
    bot = AsyncMock()
    bot.send_message.side_effect = TelegramForbiddenError(
        method=SendMessage(chat_id=10, text="test"), message="blocked",
    )
    message = SimpleNamespace(chat=SimpleNamespace(id=-1, type="group"), sender_chat=None,
                              from_user=SimpleNamespace(id=10), answer=AsyncMock())
    await handler.cmd_preview(message, bot, AccessPolicy(999, users))
    message.answer.assert_awaited_once()
    reply = message.answer.await_args.args[0]
    assert "/start" in reply and "Alice" not in reply and "Чистюля" not in reply
    assert await awards.last_closed(-1) is None


async def test_archive_and_previous_month_are_separate(db, monkeypatch):
    monkeypatch.setattr(handler, "now_kyiv", lambda: JAN)
    message = SimpleNamespace(chat=SimpleNamespace(id=-1), answer=AsyncMock())
    await handler.cmd_awards_all(message)
    assert "Нет наград" in message.answer.await_args.args[0]
    for period in [DEC.previous, DEC]:
        await home.add_home_action(-1, 10, "clean", period.first.isoformat())
        winners = await AwardsService().preview(-1, period)
        await awards.save_month(-1, period, winners, announce=False)
    await handler.cmd_awards(message)
    last = message.answer.await_args.args[0]
    assert "12.2026" in last and "11.2026" not in last
    await handler.cmd_awards_all(message)
    archive = message.answer.await_args.args[0]
    assert archive.index("12.2026") < archive.index("11.2026")
    assert await awards.claim_delivery(-1) is None
