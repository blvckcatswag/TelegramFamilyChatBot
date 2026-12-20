import pytest

from app.services.games.blackjack.engine import BlackjackGame, Result, _score


@pytest.mark.parametrize("dealer, expected", [
    (["K♠", "A♥"], Result.PUSH),
    (["K♠", "9♥"], Result.NATURAL),
])
def test_natural(dealer, expected):
    game = BlackjackGame(100, ["A♣", "Q♥"], dealer)
    assert game.natural() is expected
    assert game.payout(expected) == (0 if expected is Result.PUSH else 100)


@pytest.mark.parametrize("action, deck, expected, delta", [
    ("hit", ["2♥"], None, None),
    ("hit", ["Q♥"], Result.BUST, -100),
    ("stand", ["K♥"], Result.DEALER_BUST, 100),
    ("stand", ["2♥"], Result.LOSS, -100),
    ("double", ["3♣", "7♠"], Result.WIN, 200),
    ("double", ["3♣", "2♠"], Result.LOSS, -200),
    ("double", ["3♣", "5♠"], Result.DRAW, 0),
    ("double", ["K♣", "3♠"], Result.DEALER_BUST, 200),
    ("double", ["K♠"], Result.BUST, -200),
])
def test_round_outcomes(action, deck, expected, delta):
    game = BlackjackGame(100, ["10♣", "4♥"], ["J♦", "6♥"], _deck=deck)
    result = game.play(action, 200)
    assert result is expected
    if result:
        assert game.payout(result) == delta
    if action == "double":
        assert len(game.player_hand) == 3
        assert not game.can_double(10000)


def test_card_score():
    """Счёт простой руки без тузов."""
    hand = ["10♠", "7♥"]
    assert _score(hand) == 17

    hand2 = ["K♦", "Q♣"]
    assert _score(hand2) == 20

    hand3 = ["5♠", "6♥", "9♣"]
    assert _score(hand3) == 20


def test_card_score_ace_adjustment():
    """Туз переключается с 11 на 1 при переборе."""
    # A + K = 21
    hand = ["A♠", "K♥"]
    assert _score(hand) == 21

    # A + K + 5 = 16 (A считается как 1)
    hand2 = ["A♠", "K♥", "5♦"]
    assert _score(hand2) == 16

    # A + A = 12 (один туз = 11, второй = 1)
    hand3 = ["A♠", "A♥"]
    assert _score(hand3) == 12


def test_blackjack_deal():
    """deal раздаёт по 2 карты игроку и дилеру."""
    game = BlackjackGame(100)
    game.deal()
    assert len(game.player_hand) == 2
    assert len(game.dealer_hand) == 2


def test_blackjack_hit():
    """hit добавляет 1 карту игроку."""
    game = BlackjackGame(100)
    game.deal()
    game.hit()
    assert len(game.player_hand) == 3


def test_blackjack_dealer_play_stops_at_17():
    """Дилер добирает до 17+."""
    game = BlackjackGame(100)
    game.dealer_hand = ["2♠", "3♥"]  # 5
    game._deck = ["K♠", "5♦", "4♣"]  # добирает 4+5+K=19... нет, дилер добирает по одной
    game.dealer_play()
    assert _score(game.dealer_hand) >= 17


def test_blackjack_double_flag():
    """doubled flag работает корректно."""
    game = BlackjackGame(100)
    assert game.doubled is False
    game.doubled = True
    assert game.doubled is True


def test_blackjack_deck_52_cards():
    """Колода содержит 52 карты."""
    game = BlackjackGame(100)
    assert len(game._deck) == 52
    assert len(set(game._deck)) == 52


def test_blackjack_score_blackjack():
    """Натуральный блэкджек: A + 10/J/Q/K = 21."""
    assert _score(["A♠", "10♥"]) == 21
    assert _score(["A♠", "J♥"]) == 21
    assert _score(["A♠", "Q♥"]) == 21
    assert _score(["A♠", "K♥"]) == 21


def test_blackjack_score_multiple_aces():
    """Три туза = 13 (11 + 1 + 1)."""
    assert _score(["A♠", "A♥", "A♦"]) == 13


def test_blackjack_score_bust():
    """Перебор корректно считается."""
    assert _score(["K♠", "Q♥", "5♦"]) == 25


@pytest.mark.parametrize("balance, allowed", [(999, False), (1000, True)])
def test_double_requires_twice_the_stake(balance, allowed):
    game = BlackjackGame(500, ["3♣", "6♠"])
    assert game.can_double(balance) is allowed
