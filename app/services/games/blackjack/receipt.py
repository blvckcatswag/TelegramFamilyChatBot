"""Сохраняем сыгранные карты и фактические выплаты без колоды и состояния кнопок."""
from typing import TYPE_CHECKING

from app.models.blackjack_history import Hand, Player, Round

from .engine import BlackjackGame, SplitHands

if TYPE_CHECKING:
    from .table import Seat, Table


def _hands(
    cards: list[str], stake: int, delta: int, doubled: bool, moves: list[str] | None,
    split: SplitHands | None,
) -> list[Hand]:
    if split is None:
        return [Hand(cards=cards, stake=stake, delta=delta, doubled=doubled, moves=moves)]
    result = []
    for index, hand in enumerate(split.hands):
        actions = split.moves[index] if split.moves is not None else None
        result.append(Hand(
            cards=hand, stake=split.stakes[index], delta=split.deltas[index],
            doubled="double" in actions if actions is not None else None, moves=actions,
        ))
    return result


def solo_round(game: BlackjackGame, delta: int) -> Round:
    hands = _hands(game.player_hand, game.stake * (2 if game.doubled else 1),
                   delta, game.doubled, game.moves, game.split)
    return Round(version=1, dealer=game.dealer_hand, players=[Player(name="", hands=hands)], seat=0)


def table_round(table: "Table", player: "Seat") -> Round:
    seats = [
        Player(name=p.name[:24], hands=_hands(p.hands[0], p.stake, p.delta, p.doubled, p.moves, p.split))
        for p in table.players
    ]
    return Round(version=1, dealer=table.dealer, players=seats, seat=table.players.index(player))
