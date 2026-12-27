from app.i18n import game, group_language, tr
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
        await message.answer(game(BJ_WEEKLY_CLAIMED).format(balance=profile["balance"]))
    else:
        next_time = result.strftime(tr("games.blackjack.accounts.cmd_weekly"))
        await message.answer(game(BJ_WEEKLY_COOLDOWN).format(next_time=next_time))


@router.message(Command("balance"))
async def cmd_balance(message: Message):
    if message.from_user is None:
        return
    profile = await blackjack_repo.get_blackjack_profile(message.chat.id, message.from_user.id)
    wr = _win_rate(profile)
    await message.answer(
        tr(
            "games.blackjack.accounts.cmd_balance",
            profile__balance=profile['balance'],
            profile__max_balance=profile['max_balance'],
            profile__total_games=profile['total_games'],
            wr=wr,
            title_profile__wins=title(profile['wins']),
            achievements_profile=achievements(profile),
        ),
        parse_mode="HTML",
    )


@router.message(Command("top_blackjack"))
@group_language()
async def cmd_top_blackjack(message: Message):
    chat_id = message.chat.id
    top = await blackjack_repo.get_blackjack_top(chat_id, 10)
    if not top:
        await message.answer(tr("games.blackjack.accounts.cmd_top_blackjack"))
        return

    lines = [tr("games.blackjack.accounts.cmd_top_blackjack_2")]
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
