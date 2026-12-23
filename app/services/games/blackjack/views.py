from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.models.games import BlackjackProfile
from app.texts import blackjack as texts
from .engine import STAKES, BlackjackGame, Result, _card_value, _score


def _hand_str(hand: list[str]) -> str:
    return "  ".join(hand)


def _win_rate(profile: BlackjackProfile) -> str:
    total = profile.get("total_games") or 0
    wins = profile.get("wins") or 0
    losses = profile.get("losses") or 0
    if total == 0:
        return "W:0 / L:0"
    pct = round(wins / total * 100)
    return f"W:{wins} / L:{losses} ({pct}%)"


def render_offer(token: str, seconds: int):
    minutes, seconds = divmod(seconds, 60)
    text = (f"🃏 У тебя уже идёт игра. До автоотмены {minutes} мин {seconds:02} сек.\n"
            "При отмене ставка вернётся на баланс. Можно также отправить /cancel.")
    return text, InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Продолжить игру", callback_data=f"bj:resume:{token}")],
        [InlineKeyboardButton(text="Отменить игру", callback_data=f"bj:cancel:{token}")],
    ])


def cancellation_text(amount: int) -> str:
    return "Игра отменена." + (f" Возвращено {amount}💰." if amount else "")


def render_menu(profile: BlackjackProfile, menu_id: str):
    text = f"🃏 Блэкджек\n\n💰 Баланс: {profile['balance']}💰\n\nВыбери ставку:"
    return text, _stake_kb(profile, menu_id)


def _stake_kb(profile: BlackjackProfile, menu_id: str) -> InlineKeyboardMarkup:
    balance = profile["balance"]
    buttons = []
    row = []
    for s in STAKES:
        if s <= balance:
            row.append(InlineKeyboardButton(text=f"{s}💰", callback_data=f"bj:stake:{s}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.extend([
        [InlineKeyboardButton(text="Своя ставка", callback_data=f"bj:custom:{menu_id}"),
         InlineKeyboardButton(text="Общий стол", callback_data="bj:table")],
        [InlineKeyboardButton(text="Правила", callback_data="bj:rules"),
         InlineKeyboardButton(text="Статистика", callback_data="bj:stats")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def title(wins):
    return next(name for n, name in [(100, "Легенда"), (50, "Виртуоз"), (10, "Картёжник"),
                                     (1, "Счастливчик"), (0, "Новичок")] if wins >= n)


def achievements(profile):
    badges = [(profile["total_games"] >= 100, "Первые сто · 100 партий"),
              (profile["draws"] >= 10, "Миротворец · 10 ничьих"),
              (profile["max_balance"] >= 10000, "На коне · рекорд 10 000")]
    return f"Достижения {sum(ok for ok, _ in badges)}/3\n" + "\n".join(
        ("✅ " if ok else "🔒 ") + name for ok, name in badges
    )


def _action_kb(can_double: bool = False) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(text="🃏 Ещё", callback_data="bj:hit"),
        InlineKeyboardButton(text="✋ Хватит", callback_data="bj:stand"),
    ]
    buttons = [row]
    if can_double:
        buttons.append([InlineKeyboardButton(text="2️⃣ Удвоить ставку", callback_data="bj:double")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _play_again_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔄 Сыграть ещё", callback_data="game:blackjack"),
    ]])


def _borrow_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🙏 Унизительно попросить в долг", callback_data="bj:borrow"),
    ]])


def _game_text(game: BlackjackGame, dealer_hidden: bool = True) -> str:
    pscore = _score(game.player_hand)
    stake_label = f"{game.stake}💰" + (" (×2)" if game.doubled else "")
    if dealer_hidden:
        dealer_display = f"{game.dealer_hand[0]}  🂠"
        dscore_str = f"~{_card_value(game.dealer_hand[0])}"
    else:
        dealer_display = _hand_str(game.dealer_hand)
        dscore_str = str(_score(game.dealer_hand))

    return (
        f"🃏 <b>Блэкджек</b> | Ставка: {stake_label}\n\n"
        f"<b>Дилер</b> [{dscore_str}]:\n  {dealer_display}\n\n"
        f"<b>Ты</b> [{pscore}]:\n  {_hand_str(game.player_hand)}"
    )


_NORMAL = {
    Result.NATURAL: texts.BJ_NATURAL, Result.PUSH: texts.BJ_NATURAL_PUSH,
    Result.WIN: texts.BJ_WIN, Result.LOSS: texts.BJ_LOSS, Result.DRAW: texts.BJ_DRAW,
    Result.BUST: texts.BJ_BUST, Result.DEALER_BUST: texts.BJ_DEALER_BUST,
}
_DOUBLE = {
    Result.WIN: texts.BJ_DOUBLE_DOWN_WIN, Result.LOSS: texts.BJ_DOUBLE_DOWN_LOSS,
    Result.BUST: texts.BJ_DOUBLE_DOWN_BUST, Result.DEALER_BUST: texts.BJ_DOUBLE_DOWN_DEALER_BUST,
    Result.DRAW: texts.BJ_DRAW,
}


def render_round(game: BlackjackGame, result: Result | None, balance: int):
    if result is None:
        return _game_text(game), _action_kb(game.can_double(balance))
    delta = game.payout(result)
    result_line = (_DOUBLE if game.doubled else _NORMAL)[result]
    new_balance = balance
    sign = "+" if delta > 0 else ""
    text = (
        f"{_game_text(game, dealer_hidden=False)}\n\n"
        f"{result_line}\n"
        f"{'➕' if delta >= 0 else '➖'} {sign}{delta}💰 → Баланс: {new_balance}💰"
    )
    kb = _play_again_kb()
    if new_balance == 0:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Сыграть ещё", callback_data="game:blackjack")],
            [InlineKeyboardButton(text="🙏 Унизительно попросить в долг", callback_data="bj:borrow")],
        ])
    return text, kb
