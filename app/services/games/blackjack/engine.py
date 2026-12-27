"""Blackjack rules. No Telegram, storage or timers."""
import random
from dataclasses import dataclass, field
from enum import Enum

SUITS = ["♠", "♥", "♦", "♣"]
RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
STAKES = [50, 100, 250, 500]


def valid_stake(stake: int) -> bool:
    return 2 <= stake <= 10_000_000 and stake % 2 == 0


class Result(Enum):
    NATURAL = "win", "natural"
    PUSH = "draw", "natural"
    WIN = "win", "points"
    LOSS = "loss", "points"
    DRAW = "draw", "points"
    BUST = "loss", "bust"
    DEALER_BUST = "win", "bust"

    @property
    def outcome(self) -> str:
        return self.value[0]


def new_deck() -> list[str]:
    deck = [f"{rank}{suit}" for suit in SUITS for rank in RANKS] * 6
    random.shuffle(deck)
    return deck


@dataclass
class BlackjackGame:
    stake: int
    player_hand: list[str] = field(default_factory=list)
    dealer_hand: list[str] = field(default_factory=list)
    doubled: bool = False
    _deck: list[str] = field(default_factory=new_deck)
    revision: str = ""

    def _draw(self) -> str:
        return self._deck.pop()

    def deal(self):
        self.player_hand = [self._draw(), self._draw()]
        self.dealer_hand = [self._draw(), self._draw()]

    def hit(self):
        self.player_hand.append(self._draw())

    def dealer_play(self):
        while _score(self.dealer_hand) < 17:
            self.dealer_hand.append(self._draw())

    def natural(self) -> Result | None:
        if len(self.player_hand) == 2 and _score(self.player_hand) == 21:
            return Result.PUSH if len(self.dealer_hand) == 2 and _score(self.dealer_hand) == 21 else Result.NATURAL
        return Result.LOSS if len(self.dealer_hand) == 2 and _score(self.dealer_hand) == 21 else None

    def can_double(self, balance: int) -> bool:
        return not self.doubled and len(self.player_hand) == 2 and balance >= self.stake * 2

    def play(self, action: str, balance: int) -> Result | None:
        if action == "double":
            if not self.can_double(balance):
                raise ValueError("Cannot double this hand")
            self.doubled = True
        elif action not in ("hit", "stand"):
            raise ValueError("Unknown action")

        if action != "stand":
            self.hit()
            if _score(self.player_hand) > 21:
                return Result.BUST
            if action == "hit":
                return None

        if _score(self.player_hand) > 21:
            return Result.BUST
        self.dealer_play()
        player, dealer = _score(self.player_hand), _score(self.dealer_hand)
        if dealer > 21:
            return Result.DEALER_BUST
        if player == dealer:
            return Result.DRAW
        return Result.WIN if player > dealer else Result.LOSS

    def payout(self, result: Result) -> int:
        amount = self.stake * (2 if self.doubled else 1)
        if result is Result.NATURAL:
            return amount * 3 // 2
        return {"win": amount, "loss": -amount, "draw": 0}[result.outcome]


def _card_value(card: str) -> int:
    rank = card[:-1]
    if rank in ("J", "Q", "K"):
        return 10
    if rank == "A":
        return 11
    return int(rank)


def _score(hand: list[str]) -> int:
    total = sum(_card_value(c) for c in hand)
    aces = sum(1 for c in hand if c[:-1] == "A")
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total
