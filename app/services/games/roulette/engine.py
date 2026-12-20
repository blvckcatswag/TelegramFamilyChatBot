"""In-memory transitions for a single persisted roulette round."""
import json
import random
from html import escape

from app.texts.roulette import ROULETTE_DEATH, ROULETTE_SURVIVE


def _parse_game(row: dict) -> dict:
    """Parse JSON fields from DB row into Python objects."""
    game = dict(row)
    for key in ("players", "play_order", "results"):
        if isinstance(game[key], str):
            game[key] = json.loads(game[key])
    return game


def _current_player(game: dict) -> dict | None:
    order = game["play_order"]
    if not order:
        return None
    return order[game["current_idx"] % len(order)]


def turn_id(game: dict) -> str:
    # A shot increases shot_count; a missed turn shrinks the order.
    return f"{game['shot_count']}:{len(game['play_order'])}"


def start(game: dict):
    order = game["players"].copy()
    random.shuffle(order)
    game.update(phase="playing", play_order=order, current_idx=0, shot_count=0,
                bullet_pos=random.randint(1, 6), results=[], loser_id=None)


def shoot(game: dict, solo: bool = False):
    player = _current_player(game)
    if not player or game["phase"] != "playing":
        raise ValueError("No active turn")
    game["shot_count"] += 1
    name = escape(player["name"])
    if game["shot_count"] == game["bullet_pos"]:
        game["loser_id"] = player["id"]
        game["results"].append(ROULETTE_DEATH.format(name=name))
        game["phase"] = "finished"
    else:
        line = random.choice(ROULETTE_SURVIVE).format(name=name)
        game["results"].append(line if solo else f"✅ {line}")
        game["current_idx"] = (game["current_idx"] + 1) % len(game["play_order"])
        if solo:
            game["phase"] = "finished"


def miss_turn(game: dict):
    order = game["play_order"]
    if order:
        idx = game["current_idx"] % len(order)
        player = order.pop(idx)
        game["results"].append(f"🐔 {escape(player['name'])} — струсил! Выбывает")
        game["current_idx"] = idx % len(order) if order else 0
    if not order:
        game["phase"] = "finished"
