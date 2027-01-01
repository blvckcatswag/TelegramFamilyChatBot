"""Публичное представление игры. Колода и закрытая карта никогда не сериализуются."""
import asyncio
import hashlib
import time
from math import ceil

from app.models.blackjack_history import Round
from app.models.games import BlackjackProfile
from app.services.games.blackjack.engine import BlackjackGame
from app.services.games.blackjack.service import LastSolo, Session
from app.services.games.blackjack.table import Seat, Table
from app.services.games.blackjack.views import achievements, title

from .practice import view_cards


def receipt(number: int | None, item: Round, balance: int, delta: int) -> dict:
    players = [
        {"name": player["name"], "hands": [
            {**view_cards(h["cards"]), "stake": h["stake"], "delta": h["delta"], "moves": h["moves"] or []}
            for h in player["hands"]
        ]}
        for player in item["players"]
    ]
    return {
        "round": number, "dealer": view_cards(item["dealer"]), "players": players,
        "hands": players[item["seat"]]["hands"], "balance": balance, "delta": delta,
    }


def base(mode: str, profile: BlackjackProfile) -> dict:
    return {
        "mode": mode, "phase": "closed", "version": "closed", "round": 0,
        "balance": profile["balance"], "dealer": view_cards([]), "guests": [], "players": [],
        "hands": [], "active": None, "remaining": 0, "delta": None, "actions": [],
        "profile": {
            "wins": profile["wins"], "draws": profile["draws"], "losses": profile["losses"],
            "total_games": profile["total_games"], "title": title(profile["wins"]),
            "achievements": achievements(profile),
        },
    }


def moves(game: BlackjackGame, available: int) -> list[str]:
    result = ["hit", "stand"]
    total = available + game.reserved
    if game.can_double(total):
        result.append("double")
    if game.can_split(total):
        result.append("split")
    return result


def seat_view(seat: Seat, table: Table, uid: int) -> dict:
    turn = table.phase == "play" and table.turn is seat
    split = seat.split
    hands = []
    for index, cards in enumerate(seat.hands):
        delta = None
        if seat.outcome:
            delta = split.deltas[index] if split else seat.delta
        hands.append({**view_cards(cards), "stake": split.stakes[index] if split else seat.stake, "delta": delta})
    return {
        "name": seat.name, "me": seat.uid == uid, "host": seat.uid == table.host,
        "stake": seat.stake, "hands": hands, "turn": turn,
        "active": (split.active if split else 0) if turn else None,
    }


def table_view(table: Table | None, uid: int, profile: BlackjackProfile, enabled: bool) -> dict:
    state = base("table", profile)
    if table is None:
        return state
    remaining = max(0, table.deadline - int(time.time()))
    player = next((p for p in table.players if p.uid == uid), None)
    players = [seat_view(p, table, uid) for p in table.players]
    allowed: list[str] = []
    if table.phase == "lobby":
        if enabled and (player or len(players) < 6):
            allowed.append("bet")
        if enabled and table.host == uid and len(players) >= 2:
            allowed.append("start")
        if player or table.host == uid:
            allowed.append("leave")
    elif table.phase == "result" and player and enabled:
        allowed.append("repeat")
    elif table.phase == "play" and player and table.turn is player:
        game = BlackjackGame(player.stake, player.hands[0], split=player.split, _deck=[])
        allowed = moves(game, profile["balance"])
    own = next((p for p in players if p["me"]), None)
    return {
        **state, "phase": table.phase, "version": str(table.version),
        "actions": allowed if remaining else [], "remaining": remaining,
        "round": table.rounds + int(table.phase == "lobby"), "players": players,
        "dealer": view_cards(table.dealer[:1] if table.phase == "play" else table.dealer),
        "hands": own["hands"] if own else [], "active": own["active"] if own else None,
        "delta": player.delta if player and player.outcome else None,
    }


def solo_view(
    session: Session | None, last: LastSolo | None, ref: str, profile: BlackjackProfile, enabled: bool,
) -> dict:
    state = base("solo", profile)
    state["round"] = None
    if session is None:
        if not last or last.ref != ref:
            return state
        result = receipt(None, last.result, profile["balance"], last.delta)
        return {
            **state, **result, "phase": "result", "version": last.revision,
            "actions": ["repeat"] if enabled else [],
        }
    if (session.menu_id or str(session.message_id)) != ref:
        return state
    remaining = max(0, ceil(session.deadline - asyncio.get_running_loop().time()))
    game = session.game
    revision = game.revision if game else hashlib.sha256(session.token.encode()).hexdigest()[:24]
    version = f"{session.message_id}-{revision}"
    state.update(remaining=remaining, version=version)
    ready = remaining and not session.busy
    if not game:
        return {**state, "phase": "lobby", "actions": ["deal"] if ready and enabled else []}
    split = game.split
    hands = [
        {**view_cards(cards), "stake": split.stakes[i] if split else game.stake, "delta": None}
        for i, cards in enumerate(split.hands if split else [game.player_hand])
    ]
    return {
        **state, "phase": "play", "dealer": view_cards(game.dealer_hand[:1]), "hands": hands,
        "active": split.active if split else 0, "actions": moves(game, profile["balance"]) if ready else [],
    }
