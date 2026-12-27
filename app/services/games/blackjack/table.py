"""Правила общего стола. Все изменения применяются к копии из транзакции."""
from dataclasses import dataclass, field

from app.i18n import tr

from .engine import BlackjackGame, SplitHands, _score, new_deck, valid_stake
from .service import InvalidMove


@dataclass
class Seat:
    uid: int
    name: str
    stake: int
    hands: list[list[str]] = field(default_factory=list)
    done: bool = False
    doubled: bool = False
    delta: int = 0
    outcome: str = ""
    split: SplitHands | None = None
    moves: list[str] | None = None

    def play(self, action: str, deck: list[str]) -> None:
        if action not in ("split", "hit", "stand", "double", "timeout"):
            raise InvalidMove(tr("games.blackjack.table.move_4"))
        if self.split or action == "split":
            try:
                if self.split:
                    self.split.move(action, deck)
                else:
                    self.split = SplitHands.deal(self.hands[0], self.stake, deck)
                    self.hands = self.split.hands
            except ValueError as error:
                if action == "double":
                    raise InvalidMove(tr("games.blackjack.table.move_5")) from error
                raise InvalidMove(tr("games.blackjack.split.unavailable")) from error
            self.stake = sum(self.split.stakes)
            self.done = self.split.done
            return
        if action == "double":
            if len(self.hands[0]) != 2:
                raise InvalidMove(tr("games.blackjack.table.move_5"))
            self.doubled = True
            self.stake *= 2
        if self.moves is not None:
            self.moves.append(action)
        if action in ("hit", "double"):
            self.hands[0].append(deck.pop())
        self.done = action != "hit" or _score(self.hands[0]) >= 21


@dataclass
class Table:
    mid: int
    host: int
    deadline: int
    version: int = 0
    phase: str = "lobby"
    players: list[Seat] = field(default_factory=list)
    deck: list[str] = field(default_factory=list)
    dealer: list[str] = field(default_factory=list)
    totals: dict[str, int] = field(default_factory=dict)
    rounds: int = 0
    names: dict[str, str] = field(default_factory=dict)
    wins: dict[str, int] = field(default_factory=dict)
    fresh_lobby: bool = False

    @property
    def display_window(self) -> int:
        if self.phase == "play":
            return 30
        if self.phase == "result" or self.fresh_lobby:
            return 60
        return 0

    @property
    def turn(self):
        return next((p for p in self.players if not p.done), None)

    def move(self, action: str, uid: int, name: str, now: int, stake: int = 0, *, games_enabled: bool = True):
        player = next((p for p in self.players if p.uid == uid), None)
        if action == "timeout" and now < self.deadline:
            raise InvalidMove(tr("games.blackjack.table.move"))
        if self.phase == "lobby":
            if action == "timeout" and not games_enabled:
                self.phase = "closed"
            elif action == "start" and not games_enabled:
                raise InvalidMove(tr("games.blackjack.table.move_2"))
            else:
                self.lobby(action, uid, name, player, stake)
        elif self.phase == "play":
            current = self.turn
            if action != "timeout" and current is not player:
                raise InvalidMove(tr("games.blackjack.table.move_3"))
            current.play(action, self.deck)
        elif self.phase == "result" and action == "again" and player:
            self.players = []
            self.dealer = []
            self.host = uid
            self.phase = "lobby"
        elif self.phase == "result" and action == "timeout":
            self.phase = "closed"
        else:
            raise InvalidMove(tr("games.blackjack.table.move_6"))

        if self.phase == "play" and not self.turn:
            self.finish()
        self.fresh_lobby = action == "again"
        if self.display_window:
            self.deadline = now + self.display_window
        if self.phase == "closed":
            self.deadline = 0
        self.version += 1

    def lobby(self, action, uid, name, player, stake):
        if action == "bet" and valid_stake(stake):
            if player:
                player.stake = stake
            elif len(self.players) < 6:
                self.players.append(Seat(uid, name, stake))
            else:
                raise InvalidMove(tr("games.blackjack.table.lobby"))
        elif action == "leave" and (player or uid == self.host):
            if player:
                self.players.remove(player)
            if uid == self.host:
                if self.players:
                    self.host = self.players[0].uid
                else:
                    self.phase = "closed"
        elif action == "timeout" and len(self.players) < 2:
            self.phase = "closed"
        elif action == "timeout" or (action == "start" and uid == self.host):
            if len(self.players) < 2:
                raise InvalidMove(tr("games.blackjack.table.lobby_2"))
            # До двух рук на место плюс дилер. Даже с тузами рука не длиннее 21 карты.
            if len(self.deck) <= max(78, 21 * (2 * len(self.players) + 1)):
                self.deck = new_deck()
            self.phase = "play"
            self.rounds += 1
            self.dealer = [self.deck.pop(), self.deck.pop()]
            for p in self.players:
                p.moves = []
                p.hands = [[self.deck.pop(), self.deck.pop()]]
                p.done = _score(p.hands[0]) == 21 or _score(self.dealer) == 21
        else:
            raise InvalidMove(tr("games.blackjack.table.lobby_3"))

    def finish(self):
        dealer = BlackjackGame(0, dealer_hand=self.dealer, _deck=self.deck)
        dealer.dealer_play()
        for p in self.players:
            if p.split:
                result = p.split.finish(self.dealer)
                p.delta = sum(p.split.deltas)
            else:
                game = BlackjackGame(p.stake, p.hands[0], self.dealer, _deck=self.deck)
                result = game.natural() or game.compare()
                p.delta = game.payout(result)
            p.outcome = result.outcome
            key = str(p.uid)
            self.names[key] = p.name
            self.totals[key] = self.totals.get(key, 0) + p.delta
        self.phase = "result"
