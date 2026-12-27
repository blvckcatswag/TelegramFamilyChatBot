"""In-memory transitions for a single persisted roulette round."""
import json
import random
from typing import cast

from app.models.roulette import Player, RouletteRow, Round
from app.texts.roulette import ROULETTE_SURVIVE


def _parse_game(row: RouletteRow | Round) -> Round:
    """Decode the three JSON columns without mutating the stored row."""
    if isinstance(row["players"], list):
        return cast(Round, row.copy())
    stored = cast(RouletteRow, row)
    return Round(
        chat_id=row["chat_id"], msg_id=row["msg_id"], phase=row["phase"],
        players=json.loads(stored["players"]), play_order=json.loads(stored["play_order"]),
        results=json.loads(stored["results"]), bullet_pos=row["bullet_pos"],
        shot_count=row["shot_count"], current_idx=row["current_idx"],
        loser_id=row["loser_id"], created_at=row["created_at"],
    )


def _current_player(game: Round) -> Player | None:
    order = game["play_order"]
    if not order:
        return None
    return order[game["current_idx"] % len(order)]


def turn_id(game: Round) -> str:
    # A shot increases shot_count; a missed turn shrinks the order.
    return f"{game['shot_count']}:{len(game['play_order'])}"


def start(game: Round):
    order = game["players"].copy()
    random.shuffle(order)
    game["phase"] = "playing"
    game["play_order"] = order
    game["current_idx"] = 0
    game["shot_count"] = 0
    game["bullet_pos"] = random.randint(1, 6)
    game["results"] = []
    game["loser_id"] = None


def shoot(game: Round, solo: bool = False):
    player = _current_player(game)
    if not player or game["phase"] != "playing":
        raise ValueError("No active turn")
    game["shot_count"] += 1
    name = player["name"]
    if game["shot_count"] == game["bullet_pos"]:
        game["loser_id"] = player["id"]
        game["results"].append({"kind": "death", "name": name, "variant": 0})
        game["phase"] = "finished"
    else:
        variant = ROULETTE_SURVIVE.index(random.choice(ROULETTE_SURVIVE))
        game["results"].append({"kind": "solo" if solo else "survive", "name": name, "variant": variant})
        game["current_idx"] = (game["current_idx"] + 1) % len(game["play_order"])
        if solo:
            game["phase"] = "finished"


def miss_turn(game: Round):
    order = game["play_order"]
    if order:
        idx = game["current_idx"] % len(order)
        player = order.pop(idx)
        game["results"].append({"kind": "miss", "name": player["name"], "variant": 0})
        game["current_idx"] = idx % len(order) if order else 0
    if not order:
        game["phase"] = "finished"
