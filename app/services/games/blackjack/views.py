from app.i18n import game as phrase, tr
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.models.games import BlackjackProfile
from app.texts import blackjack as texts
from .engine import STAKES, BlackjackGame, Result, SplitHands, _card_value, _score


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


def render_offer(token: str, seconds: int, *, split: bool = False):
    minutes, seconds = divmod(seconds, 60)
    key = "games.blackjack.split.offer" if split else "games.blackjack.views.render_offer"
    text = tr(key, minutes=minutes, seconds=seconds)
    rows = [[InlineKeyboardButton(text=tr("games.blackjack.views.render_offer_2"), callback_data=f"bj:resume:{token}")]]
    if not split:
        rows.append([InlineKeyboardButton(text=tr("games.blackjack.views.render_offer_3"), callback_data=f"bj:cancel:{token}")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def cancellation_text(amount: int) -> str:
    return tr("games.blackjack.views.cancellation_text") + (tr(
        "games.blackjack.views.cancellation_text_2",
        amount=amount,
    ) if amount else "")


def render_menu(profile: BlackjackProfile, menu_id: str):
    text = tr("games.blackjack.views.render_menu", profile__balance=profile['balance'])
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
        [InlineKeyboardButton(text=tr("games.blackjack.views.stake_kb"), callback_data=f"bj:custom:{menu_id}"),
         InlineKeyboardButton(text=tr("games.blackjack.views.stake_kb_2"), callback_data="bj:table")],
        [InlineKeyboardButton(text=tr("games.blackjack.views.stake_kb_3"), callback_data="bj:rules"),
         InlineKeyboardButton(text=tr("games.blackjack.views.stake_kb_4"), callback_data="bj:stats")],
        [InlineKeyboardButton(text=tr("history.button"), callback_data="bj:history")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def title(wins):
    return next(name for n, name in [(100, tr("games.blackjack.views.title")), (50, tr("games.blackjack.views.title_2")), (10, tr("games.blackjack.views.title_3")),
                                     (1, tr("games.blackjack.views.title_4")), (0, tr("games.blackjack.views.title_5"))] if wins >= n)


def achievements(profile):
    badges = [(profile["total_games"] >= 100, tr("games.blackjack.views.achievements")),
              (profile["draws"] >= 10, tr("games.blackjack.views.achievements_2")),
              (profile["max_balance"] >= 10000, tr("games.blackjack.views.achievements_3"))]
    return tr(
        "games.blackjack.views.achievements_4",
        sum__ok_for_ok____in_badges=sum((ok for ok, _ in badges)),
    ) + "\n".join(
        ("✅ " if ok else "🔒 ") + name for ok, name in badges
    )


def _action_kb(can_double: bool, revision: str, *, can_split: bool = False) -> InlineKeyboardMarkup:
    suffix = f":{revision}" if revision else ""
    row = [
        InlineKeyboardButton(text=tr("games.blackjack.views.action_kb"), callback_data=f"bj:hit{suffix}"),
        InlineKeyboardButton(text=tr("games.blackjack.views.action_kb_2"), callback_data=f"bj:stand{suffix}"),
    ]
    buttons = [row]
    if can_double:
        buttons.append([InlineKeyboardButton(text=tr("games.blackjack.views.action_kb_3"), callback_data=f"bj:double{suffix}")])
    if can_split:
        buttons.append([InlineKeyboardButton(text=tr("games.blackjack.split.button"), callback_data=f"bj:split{suffix}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _play_again_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=tr("games.blackjack.views.play_again_kb"), callback_data="game:blackjack"),
        InlineKeyboardButton(text=tr("history.button"), callback_data="bj:history"),
    ]])


def _borrow_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=tr("games.blackjack.views.borrow_kb"), callback_data="bj:borrow"),
        InlineKeyboardButton(text=tr("history.button"), callback_data="bj:history"),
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
        tr(
            "games.blackjack.views.game_text",
            stake_label=stake_label,
            dscore_str=dscore_str,
            dealer_display=dealer_display,
            pscore=pscore,
            hand_str_game_player_hand=_hand_str(game.player_hand),
        )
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


def split_lines(split: SplitHands, *, playing: bool) -> list[str]:
    lines = []
    for i, cards in enumerate(split.hands):
        marker = "👉 " if playing and i == split.active else ""
        line = marker + tr(
            "games.blackjack.split.hand", number=i + 1, stake=split.stakes[i],
            cards=" ".join(cards), score=_score(cards),
        )
        if split.deltas:
            delta = split.deltas[i]
            line += f" → {delta:+}💰" if delta else tr("games.blackjack.split.draw")
        elif _score(cards) > 21:
            line += tr("games.blackjack.split.bust")
        elif i < split.active or _score(cards) == 21:
            line += " ✓"
        lines.append(line)
    return lines


def _split_text(game: BlackjackGame) -> str:
    assert game.split
    dealer = (f"{_hand_str(game.dealer_hand)} ({_score(game.dealer_hand)})" if game.split.done
              else f"{game.dealer_hand[0]} 🂠")
    lines = [tr("games.blackjack.split.title", stake=game.reserved, dealer=dealer), ""]
    lines.extend(split_lines(game.split, playing=True))
    if not game.split.done:
        lines.append("\n" + tr("games.blackjack.split.hint"))
    return "\n".join(lines)


def render_round(game: BlackjackGame, result: Result | None, balance: int):
    if result is None:
        text = _split_text(game) if game.split else _game_text(game)
        return text, _action_kb(game.can_double(balance), game.revision, can_split=game.can_split(balance))
    delta = game.payout(result)
    result_line = tr("games.blackjack.split.total") if game.split else phrase((_DOUBLE if game.doubled else _NORMAL)[result])
    new_balance = balance
    sign = "+" if delta > 0 else ""
    text = (
        tr(
            "games.blackjack.views.render_round",
            game_text_game__dealer_hidden_=_split_text(game) if game.split else _game_text(game, dealer_hidden=False),
            result_line=result_line,
            if_delta____0_else='➕' if delta >= 0 else '➖',
            sign=sign,
            delta=delta,
            new_balance=new_balance,
        )
    )
    kb = _play_again_kb()
    if new_balance == 0:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=tr("games.blackjack.views.play_again_kb"), callback_data="game:blackjack")],
            [InlineKeyboardButton(text=tr("games.blackjack.views.borrow_kb"), callback_data="bj:borrow")],
        ])
    return text, kb
