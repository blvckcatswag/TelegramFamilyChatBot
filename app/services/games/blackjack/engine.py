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


def is_pair(cards: list[str]) -> bool:
    return len(cards) == 2 and _card_value(cards[0]) == _card_value(cards[1])


@dataclass
class SplitHands:
    hands: list[list[str]]
    stakes: list[int]
    active: int = 0
    deltas: list[int] = field(default_factory=list)
    moves: list[list[str]] | None = None

    @classmethod
    def deal(cls, cards: list[str], stake: int, deck: list[str]) -> "SplitHands":
        if not is_pair(cards):
            raise ValueError("Expected a pair of equal values")
        pair = cls([[card, deck.pop()] for card in cards], [stake, stake], moves=[[], []])
        if _card_value(cards[0]) == 11:
            pair.active = 2
        pair._skip_complete()
        return pair

    @property
    def done(self) -> bool:
        return self.active == 2

    def _skip_complete(self) -> None:
        while not self.done and _score(self.hands[self.active]) >= 21:
            self.active += 1

    @property
    def can_double(self) -> bool:
        return not self.done and len(self.hands[self.active]) == 2

    def move(self, action: str, deck: list[str]) -> None:
        if self.done or action not in ("hit", "stand", "double", "timeout"):
            raise ValueError("Invalid split action")
        if action == "double":
            if not self.can_double:
                raise ValueError("Cannot double this hand")
            self.stakes[self.active] *= 2
        if self.moves is not None:
            self.moves[self.active].append(action)
        if action not in ("stand", "timeout"):
            self.hands[self.active].append(deck.pop())
        if action != "hit":
            self.active += 1
        self._skip_complete()

    def finish(self, dealer: list[str]) -> Result:
        """Обе руки сравниваются с одним итогом дилера. Выплаты 3:2 здесь нет."""
        self.deltas = []
        for hand, stake in zip(self.hands, self.stakes, strict=True):
            game = BlackjackGame(stake, hand, dealer, _deck=[])
            self.deltas.append(game.payout(game.compare()))
        total = sum(self.deltas)
        return Result.WIN if total > 0 else Result.LOSS if total < 0 else Result.DRAW

    @property
    def outcomes(self) -> tuple[str, ...]:
        return tuple("win" if d > 0 else "loss" if d < 0 else "draw" for d in self.deltas)


@dataclass
class BlackjackGame:
    stake: int
    player_hand: list[str] = field(default_factory=list)
    dealer_hand: list[str] = field(default_factory=list)
    doubled: bool = False
    _deck: list[str] = field(default_factory=new_deck)
    split: SplitHands | None = None
    revision: str = ""
    moves: list[str] | None = None

    @property
    def reserved(self) -> int:
        return sum(self.split.stakes) if self.split else self.stake

    def can_split(self, balance: int) -> bool:
        return not self.split and self.can_double(balance) and is_pair(self.player_hand)

    def _draw(self) -> str:
        return self._deck.pop()

    def deal(self):
        self.moves = []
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
        if self.split:
            return self.split.can_double and balance >= self.reserved + self.split.stakes[self.split.active]
        return not self.doubled and len(self.player_hand) == 2 and balance >= self.stake * 2

    def play(self, action: str, balance: int) -> Result | None:
        if action == "split" or self.split:
            if action == "split":
                if not self.can_split(balance):
                    raise ValueError("Cannot split this hand")
                self.split = SplitHands.deal(self.player_hand, self.stake, self._deck)
            elif self.split:
                if action == "double" and not self.can_double(balance):
                    raise ValueError("Cannot double this hand")
                self.split.move(action, self._deck)
            assert self.split
            if not self.split.done:
                return None
            self.dealer_play()
            return self.split.finish(self.dealer_hand)

        if action == "double":
            if not self.can_double(balance):
                raise ValueError("Cannot double this hand")
            self.doubled = True
        elif action not in ("hit", "stand"):
            raise ValueError("Unknown action")

        if self.moves is not None:
            self.moves.append(action)
        if action != "stand":
            self.hit()
            if _score(self.player_hand) > 21:
                return Result.BUST
            if action == "hit":
                return None

        if _score(self.player_hand) > 21:
            return Result.BUST
        self.dealer_play()
        return self.compare()

    def compare(self) -> Result:
        player, dealer = _score(self.player_hand), _score(self.dealer_hand)
        if player > 21:
            return Result.BUST
        if dealer > 21:
            return Result.DEALER_BUST
        if player == dealer:
            return Result.DRAW
        return Result.WIN if player > dealer else Result.LOSS

    def payout(self, result: Result) -> int:
        if self.split:
            return sum(self.split.deltas)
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
