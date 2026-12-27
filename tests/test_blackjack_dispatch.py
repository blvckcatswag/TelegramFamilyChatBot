import itertools
import random
import time
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage, EditMessageText, GetMe, AnswerCallbackQuery
from aiogram.types import Update, Message, User

from app.bot.middleware import RegisterMiddleware
from app.db.repositories import blackjack as accounts
from app.services.games.blackjack.routes import router
from app.services.games.blackjack.service import BlackjackService
from app.services.games.blackjack.table_store import lookup


@pytest.mark.asyncio
@pytest.mark.usefixtures("integration_db")
async def test_six_seats_through_dispatcher(monkeypatch):
    service = BlackjackService(accounts, AsyncMock(), escrow=accounts)
    dp = Dispatcher(blackjack=service)
    dp.message.middleware(RegisterMiddleware())
    dp.callback_query.middleware(RegisterMiddleware())
    from app.bot.handlers_core import router as core
    dp.include_router(deepcopy(core))
    dp.include_router(deepcopy(router))
    bot = Bot("123:test")
    ids = itertools.count(1)
    monkeypatch.setattr(random, "shuffle", random.Random(794).shuffle)
    chat = {"id": -91, "type": "supergroup", "title": "Play"}

    def person(uid):
        return {
            "id": uid,
            "is_bot": uid == 123,
            "first_name": f"Kim{uid}",
            "username": "testbot" if uid == 123 else f"person{uid}",
        }

    def msg(uid, text, mid):
        return {
            "chat": chat,
            "from": person(uid),
            "text": text,
            "date": int(time.time()),
            "message_id": mid,
        }

    messages = []
    alerts = []
    fail_edit = False

    async def request(bot, method, **kw):
        if isinstance(method, AnswerCallbackQuery):
            alerts.append(method)
        if fail_edit and isinstance(method, EditMessageText):
            raise TelegramBadRequest(method, "message to edit not found")
        if isinstance(method, GetMe):
            return User.model_validate(person(123))
        if isinstance(method, (SendMessage, EditMessageText)):
            messages.append(method)
            return Message.model_validate(
                msg(123, method.text, 88), context={"bot": bot}
            )
        return True

    monkeypatch.setattr(bot.session, "make_request", request)

    async def feed(uid, cmd, *, anonymous=False, snapshot=None, reply=True, author=123, mid=88):
        u = {"update_id": next(ids)}
        if cmd.startswith("/"):
            m = msg(uid, cmd, 120 + uid)
            if anonymous:
                m["sender_chat"] = chat
            if cmd.startswith("/bet") and reply:
                card = snapshot or messages[-1]
                m["reply_to_message"] = dict(msg(author, card.text, mid), reply_markup=card.reply_markup)
            u["message"] = m
        else:
            u["callback_query"] = {
                "id": str(u["update_id"]),
                "chat_instance": "1",
                "from": person(uid),
                "message": dict(msg(123, (snapshot or messages[-1]).text, mid),
                                reply_markup=(snapshot or messages[-1]).reply_markup),
                "data": cmd,
            }
        await dp.feed_update(bot, Update.model_validate(u, context={"bot": bot}))

    try:
        await feed(1087968824, "/blackjack", anonymous=True)
        assert not service.sessions
        await feed(7, "/blackjack")
        old_solo = messages[-1]
        await service.close()
        await feed(7, "/blackjack")
        new_solo = messages[-1]
        assert old_solo.text == new_solo.text and "№" not in new_solo.text
        await feed(7, "/bet 124", reply=False)
        assert "ответ" in messages[-1].text.lower()
        for kwargs in [{"author": 9}, {"mid": 89}, {}]:
            card = new_solo if kwargs else new_solo.model_copy(update={"reply_markup": None})
            await feed(7, "/bet 124", snapshot=card, **kwargs)
            assert service.sessions[-91, 7].game is None
        before_solo = await accounts.get_blackjack_profile(-91, 7)
        await feed(7, "/bet 124", snapshot=old_solo)
        assert "устарела" in messages[-1].text
        assert await accounts.get_blackjack_profile(-91, 7) == before_solo
        assert service.sessions[-91, 7].game is None
        await feed(7, "/bet 124", snapshot=new_solo)
        if (-91, 7) in service.sessions:
            assert service.sessions[-91, 7].game.stake == 124
            card = messages[-1]
            await feed(7, card.reply_markup.inline_keyboard[0][1].callback_data)
        assert (await accounts.get_blackjack_profile(-91, 7))["total_games"] == 1
        await feed(1, "/blackjack")
        assert any(
            b.callback_data == "bj:table"
            for row in messages[-1].reply_markup.inline_keyboard
            for b in row
        )
        await feed(1, "bj:table")
        assert (await lookup(-91)).phase == "lobby"

        await feed(1087968824, "/bet 124", anonymous=True)
        assert not (await lookup(-91)).players
        assert "от своего имени" in messages.pop().text
        count = len(messages)
        await feed(2, "game:blackjack")
        assert len(messages) == count
        assert (-91, 2) not in service.sessions

        async def move(uid, a):
            kb = messages[-1].reply_markup
            cmd = next(
                b.callback_data
                for row in kb.inline_keyboard
                for b in row
                if b.callback_data.endswith(":" + a)
            )
            await feed(uid, cmd)

        for uid in range(1, 7):
            if uid == 3:
                await feed(uid, "/bet 124")
            else:
                await move(uid, "100")
            assert len((await lookup(-91)).players) == uid
        assert (await lookup(-91)).players[2].stake == 124
        previous_lobby = messages[-1]
        assert "№" not in previous_lobby.text
        await move(1, "start")
        for _ in range(6):
            s = await lookup(-91)
            if s.phase == "result":
                break
            active = next(p.uid for p in s.players if not p.done)
            await move(active, "stand")
        s = await lookup(-91)
        assert s.phase == "result"
        for p in s.players:
            profile = await accounts.get_blackjack_profile(-91, p.uid)
            assert profile["total_games"] == 1
            assert profile["balance"] == 5000 + p.delta
        await move(1, "again")
        before = await accounts.get_blackjack_profile(-91, 3)
        await feed(3, "/bet 124", snapshot=previous_lobby)
        assert not (await lookup(-91)).players
        assert await accounts.get_blackjack_profile(-91, 3) == before
        assert "устарела" in messages[-1].text
        chat.update(id=9, type="private")
        await feed(9, "/bet 1500", reply=False)
        assert "/blackjack" in messages[-1].text
        await feed(9, "/blackjack")
        menu = messages[-1]
        await accounts.update_blackjack_balance(9, 9, -500, "loss")
        for cmd, hint in [("/bet", "/bet 1500"), ("/bet1500", "пробел"),
                          ("/bet 4500.01", "целое"), ("/bet 151", "чётное"),
                          ("/bet 4600", "4500")]:
            await feed(9, cmd, reply=False)
            assert hint in messages[-1].text.lower()
        await feed(9, "/bet 1500", snapshot=menu, mid=89)
        assert service.sessions[9, 9].game is None
        button = next(b for row in menu.reply_markup.inline_keyboard for b in row if b.text == "Своя ставка")
        await feed(9, button.callback_data, snapshot=menu)
        assert alerts[-1].show_alert and "/bet 1500" in alerts[-1].text
        service.shoes[9, 9] = ["8♥"] * 90
        await feed(9, "/bet 1500", reply=False)
        assert isinstance(messages[-2], EditMessageText)
        assert messages[-2].message_id == 88 and "1500💰" in messages[-2].text
        assert messages[-1].reply_parameters.message_id == 88
        assert "Ставка 1 500 принята" in messages[-1].text
        before = await accounts.get_blackjack_profile(9, 9)
        assert before["balance"] == 3000
        await feed(9, "/bet 1500", reply=False)
        assert "Раздача уже идёт" in messages[-1].text
        assert await accounts.get_blackjack_profile(9, 9) == before
        session = service.sessions[9, 9]
        deadline = session.deadline
        hand = session.game
        await feed(9, "/blackjack")
        offer = messages[-1]
        assert "мин" in offer.text and "сек" in offer.text and deadline == session.deadline
        resume, cancel = [b.callback_data for row in offer.reply_markup.inline_keyboard for b in row]
        await feed(8, cancel, mid=91)
        assert alerts[-1].show_alert and service.sessions[9, 9] is session
        fail_edit = True
        await feed(9, resume, mid=91)
        assert session.message_id == 88 and session.deadline == deadline and not session.busy
        fail_edit = False
        await feed(9, resume, mid=91)
        assert session.message_id == 91 and session.game is hand and "1500💰" in messages[-1].text
        await feed(9, cancel, mid=91)
        await feed(9, "bj:stand")
        assert await accounts.get_blackjack_profile(9, 9) == before
        state = dp.fsm.get_context(bot=bot, chat_id=9, user_id=9)
        await state.set_state("test")
        await feed(9, "/cancel")
        assert await state.get_state() is None and service.sessions[9, 9] is session
        await feed(9, "/cancel")
        assert (9, 9) not in service.sessions
        assert (await accounts.get_blackjack_profile(9, 9))["balance"] == 4500
        await feed(9, "/blackjack")
        await feed(9, "/blackjack")
        resume = messages[-1].reply_markup.inline_keyboard[0][0].callback_data
        await feed(9, resume, mid=92)
        await feed(9, "/bet 124", mid=92)
        assert service.sessions[9, 9].game.stake == 124
        await feed(9, "/blackjack")
        cancel = messages[-1].reply_markup.inline_keyboard[-1][-1].callback_data
        await feed(9, cancel, mid=93)
        assert isinstance(messages[-1], EditMessageText) and messages[-1].reply_markup is None
        assert "124💰" in messages[-1].text == alerts[-1].text
        await feed(9, cancel, mid=93)
        assert (9, 9) not in service.sessions
        assert (await accounts.get_blackjack_profile(9, 9))["balance"] == 4500
        chat.update(id=10)
        await feed(10, "/blackjack")
        service.shoes[10, 10] = ["8♥"] * 90
        fail_edit = True
        await feed(10, "/bet 1500", reply=False)
        assert "Не повторяй ставку" in messages[-1].text
        fail_edit = False
        await feed(10, "/bet 1500", reply=False)
        assert isinstance(messages[-2], EditMessageText)
        assert "повторно не списана" in messages[-1].text
        assert (await accounts.get_blackjack_profile(10, 10))["balance"] == 3500
    finally:
        await service.close()
        await bot.session.close()


def test_session_totals_prioritize_returning_player():
    from app.services.games.blackjack.table import Seat, Table
    from app.services.games.blackjack.table_handlers import render

    table = Table(88, 1, 100, rounds=5, players=[Seat(1, "Kim1", 100)])
    for uid in range(1, 14):
        table.names[str(uid)] = f"Kim{uid}"
        table.totals[str(uid)] = 100 * uid
        table.wins[str(uid)] = 1
    summary = render(table)[0].split("Итоги сессии")[1]
    assert "Kim1</a>" in summary and "+100💰" in summary
    assert summary.count("tg://user") == 12
    assert "Скрыто участников · 1" in summary


def test_dealer_bust_and_completed_rounds():
    from app.services.games.blackjack.table import Seat, Table
    from app.services.games.blackjack.table_handlers import render

    table = Table(88, 1, 100, phase="play", rounds=2, dealer=["10♠", "6♥"], deck=["8♣"],
                  players=[Seat(1, "Kim", 100, [["10♠", "2♣"]]), Seat(2, "Sam", 200, [["10♠", "8♣"]])],
                  totals={"1": -300, "2": 200}, wins={"1": 1, "2": 1}, names={"1": "Kim", "2": "Sam"})
    assert "завершено раздач: 1" in render(table)[0]
    table.finish()
    assert [p.delta for p in table.players] == [100, 200]
    text = render(table)[0]
    assert "перебор" in text.lower() and text.count("выигрыш за раздачу") == 2
    assert "чистый проигрыш −200💰" in text and "чистый выигрыш +400💰" in text
    assert "Счастливчик" in text and "/balance" in text


def test_draw_and_loss_labels():
    from app.services.games.blackjack.table import Seat, Table
    from app.services.games.blackjack.table_handlers import render

    table = Table(88, 1, 100, phase="play", rounds=1, dealer=["10♠", "8♥"],
                  players=[Seat(1, "Kim", 100, [["10♠", "2♣"]]), Seat(2, "Sam", 200, [["10♠", "8♣"]])],
                  wins={"1": 0, "2": 0})
    assert "Итоги сессии" not in render(table)[0]
    table.finish()
    text = render(table)[0]
    assert "проигрыш за раздачу −100💰" in text
    assert "ничья за раздачу · возврат ставки" in text and "без изменений · 0💰" in text
