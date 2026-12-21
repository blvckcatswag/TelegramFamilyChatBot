import pytest

from app.services.awards.wording import format_value, saved_value


@pytest.mark.parametrize("number,word", [
    (0, "побед"), (1, "победа"), (2, "победы"), (5, "побед"), (11, "побед"),
    (14, "побед"), (21, "победа"), (22, "победы"), (111, "побед"),
])
def test_award_forms(number, word):
    assert format_value("duel_master", number) == f"{number} {word}"
    assert saved_value("blackjack_wins", f"{number} побед") == f"{number} {word}"


def test_saved_award_units():
    assert saved_value("beloved", "2 реакций") == "2 реакции"
    assert saved_value("lucky_survivor", "1 выживаний") == "1 выживание"
    assert saved_value("yasno_master", "1 срабатываний") == "1 срабатывание"
    assert saved_value("cactus_king", "50 см") == "50 см"
