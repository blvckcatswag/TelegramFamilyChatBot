from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from app.db.repositories import blackjack as blackjack_repo
from app.texts.blackjack import BJ_WEEKLY_CLAIMED, BJ_WEEKLY_COOLDOWN
from .views import _win_rate, title, achievements

router = Router()


@router.message(Command("weekly"))
async def cmd_weekly(message: Message):
    if message.from_user is None:
        return
    chat_id = message.chat.id
    user_id = message.from_user.id
    result = await blackjack_repo.claim_weekly_credits(chat_id, user_id)
    if result is True:
        profile = await blackjack_repo.get_blackjack_profile(chat_id, user_id)
        await message.answer(BJ_WEEKLY_CLAIMED.format(balance=profile["balance"]))
    else:
        next_time = result.strftime("%d.%m в %H:%M")
        await message.answer(BJ_WEEKLY_COOLDOWN.format(next_time=next_time))


@router.message(Command("balance"))
async def cmd_balance(message: Message):
    if message.from_user is None:
        return
    profile = await blackjack_repo.get_blackjack_profile(message.chat.id, message.from_user.id)
    wr = _win_rate(profile)
    await message.answer(
        f"💰 <b>Твой баланс</b>\n\n"
        f"Кредиты: <b>{profile['balance']}💰</b>\n"
        f"Макс. баланс: {profile['max_balance']}💰\n"
        f"Партий: {profile['total_games']} | {wr}\n{title(profile['wins'])}\n{achievements(profile)}",
        parse_mode="HTML",
    )


@router.message(Command("top_blackjack"))
async def cmd_top_blackjack(message: Message):
    chat_id = message.chat.id
    top = await blackjack_repo.get_blackjack_top(chat_id, 10)
    if not top:
        await message.answer("💰 Никто ещё не играл в блэкджек.")
        return

    lines = ["💰 <b>Топ блэкджека</b>\n"]
    for i, row in enumerate(top, 1):
        name = row["first_name"] or row["username"] or "???"
        total = row["total_games"] or 0
        wins = row["wins"] or 0
        losses = row["losses"] or 0
        pct = round(wins / total * 100) if total else 0
        lines.append(
            f"{i}. {escape(name)} · {title(wins)} — {row['balance']}💰  "
            f"W:{wins}/L:{losses} ({pct}%)"
        )

    await message.answer("\n".join(lines), parse_mode="HTML")
