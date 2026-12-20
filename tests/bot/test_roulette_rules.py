from datetime import timedelta

from app.config import settings as cfg
from app.utils.helpers import now_kyiv
from app.services.games.roulette.engine import _parse_game, _current_player
from app.services.games.roulette.service import _check_cooldown_sync

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


def test_roulette_parse_game():
    row = {
        "chat_id": CHAT_ID, "msg_id": 1, "phase": "collecting",
        "players": '[{"id": 111, "name": "Alice"}]',
        "play_order": "[]", "bullet_pos": 0, "shot_count": 0,
        "current_idx": 0, "results": "[]", "loser_id": None,
        "created_at": "2026-03-10T12:00:00",
    }
    g = _parse_game(row)
    assert isinstance(g["players"], list)
    assert g["players"][0]["name"] == "Alice"


def test_roulette_current_player_empty_order():
    game = {"play_order": [], "current_idx": 0}
    assert _current_player(game) is None


def test_roulette_current_player_wraps():
    order = [{"id": USER_ID_1, "name": "Alice"}, {"id": USER_ID_2, "name": "Bob"}]
    game = {"play_order": order, "current_idx": 0}
    assert _current_player(game)["id"] == USER_ID_1
    game["current_idx"] = 2  # 2 % 2 == 0
    assert _current_player(game)["id"] == USER_ID_1
    game["current_idx"] = 3  # 3 % 2 == 1
    assert _current_player(game)["id"] == USER_ID_2


def test_roulette_cooldown_no_history():
    assert _check_cooldown_sync(None) is None


def test_roulette_cooldown_active():
    last = (now_kyiv() - timedelta(minutes=2)).isoformat()
    remaining = _check_cooldown_sync(last)
    assert remaining is not None
    assert remaining >= 1


def test_roulette_cooldown_expired():
    last = (now_kyiv() - timedelta(minutes=cfg.ROULETTE_COOLDOWN_MINUTES + 1)).isoformat()
    assert _check_cooldown_sync(last) is None
