"""Локализованные страницы раздач. Подробности показываем по одному месту за столом."""
from datetime import datetime
from html import escape

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.db.repositories.blackjack_history import Page
from app.i18n import tr
from app.models.blackjack_history import Hand, Player
from app.utils.helpers import KYIV_TZ

from .engine import _score


def _reason(hand: Hand, dealer: list[str], split: bool) -> str:
    cards = hand["cards"]
    if _score(cards) > 21:
        return tr("history.bust")
    if not split and len(cards) == 2 and _score(cards) == 21:
        return tr("history.push" if hand["delta"] == 0 else "history.natural")
    if len(dealer) == 2 and _score(dealer) == 21:
        return tr("history.dealer_natural")
    if _score(dealer) > 21:
        return tr("history.dealer_bust")
    if hand["delta"] == 0:
        return tr("history.tie")
    return tr("history.win" if hand["delta"] > 0 else "history.loss")


def _cards(cards: list[str]) -> str:
    return f"{' '.join(cards)} ({_score(cards)})"


def _actions(hand: Hand) -> str:
    moves = hand["moves"]
    if moves is None:
        return tr("history.unknown")
    steps = [" ".join(hand["cards"][:2])]
    draws = iter(hand["cards"][2:])
    for action in moves:
        text = tr(f"history.{action}")
        if action in ("double", "hit"):
            text += " " + next(draws)
        steps.append(text)
    return " → ".join(steps)


def _player(player: Player, dealer: list[str], detail: bool) -> list[str]:
    hands = player["hands"]
    lines = []
    if player["name"]:
        lines.append(f"👤 <b>{escape(player['name'])}</b>")
    if len(hands) == 2:
        lines.append(tr("history.split", pair=" ".join(h["cards"][0] for h in hands)))
    for index, hand in enumerate(hands, 1):
        stake = hand["stake"]
        bet = f"{stake // 2} × 2 = {stake}" if hand["doubled"] else str(stake)
        lines.append(tr("history.hand", number=index, bet=bet, cards=_cards(hand["cards"])))
        if detail:
            lines.append(_actions(hand))
        reason = _reason(hand, dealer, len(hands) == 2)
        lines.append(f"{reason} → {hand['delta']:+}💰")
    return lines


def _controls(page: Page, owner: int, detail: int) -> InlineKeyboardMarkup:
    def button(label: str, target: int, seat: int = 0) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=label, callback_data=f"bh:{owner}:{target}:{seat}")

    rows = []
    if detail:
        count = len(page.receipt["players"])
        seats = []
        if detail > 1:
            seats.append(button("◀️ 👤", page.id, detail - 1))
        seats.append(button(tr("history.summary"), page.id))
        if detail < count:
            seats.append(button("👤 ▶️", page.id, detail + 1))
        rows.append(seats)
    else:
        rows.append([button(tr("history.details"), page.id, page.receipt["seat"] + 1)])
    nav = []
    if page.newer:
        nav.append(button(tr("history.newer"), page.newer))
    if page.older:
        nav.append(button(tr("history.older"), page.older))
    if nav:
        rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def render(page: Page, owner: int, detail: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    data = page.receipt
    players = data["players"]
    dealer = data["dealer"]
    mode = tr("history.table" if len(players) > 1 else "history.solo")
    when = datetime.fromtimestamp(page.finished_at, KYIV_TZ).strftime("%d.%m.%Y · %H:%M")
    lines = [
        tr("history.title", id=data.get("round_id", page.id), pos=page.position, count=page.count),
        f"{mode} · {when}",
        tr("history.dealer", cards=_cards(dealer)),
    ]
    if detail:
        lines.append(tr("history.turn", pos=detail, count=len(players)))
    seat = detail - 1 if detail else data["seat"]
    player = players[seat]
    lines.extend(_player(player, dealer, bool(detail)))
    if detail and detail == len(players):
        steps = [" ".join(dealer[:2]), *dealer[2:]]
        lines.append(tr("history.dealer_moves", steps=" → ".join(steps)))
    if seat == data["seat"]:
        balance, delta = data["balance"], data["delta"]
        lines.append(tr("history.total", delta=delta, before=balance - delta, after=balance))
    else:
        lines.append(tr("history.subtotal", delta=sum(h["delta"] for h in player["hands"])))
    if not detail and len(players) > 1:
        lines.append(tr("history.participants"))
        for p in players:
            net = sum(h["delta"] for h in p["hands"])
            lines.append(f"{escape(p['name'])} · {net:+}💰")
    return "\n".join(lines), _controls(page, owner, detail)
