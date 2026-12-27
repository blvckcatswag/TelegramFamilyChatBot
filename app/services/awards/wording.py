from app.i18n import CATALOGS, plural, tr

UNITS = {
    "cactus_king": ("awards.wording.units",) * 3,
    "cat_lover": ("awards.wording.units_2", "awards.wording.units_3", "awards.wording.units_4"),
    "clean_master": ("awards.wording.units_5", "awards.wording.units_6", "awards.wording.units_7"),
    "duel_master": ("awards.wording.units_8", "awards.wording.units_9", "awards.wording.units_10"),
    "lucky_survivor": ("awards.wording.units_11", "awards.wording.units_12", "awards.wording.units_13"),
    "clown": ("🤡",) * 3,
    "beloved": ("awards.wording.units_14", "awards.wording.units_15", "awards.wording.units_16"),
    "yasno_master": ("awards.wording.units_17", "awards.wording.units_18", "awards.wording.units_19"),
    "blackjack_wins": ("awards.wording.units_8", "awards.wording.units_9", "awards.wording.units_10"),
    "blackjack_profit": ("awards.wording.units_20", "awards.wording.units_21", "awards.wording.units_22"),
}


def format_value(kind: str, points: int) -> str:
    index = {"one": 0, "few": 1, "many": 2}[plural(points)]
    unit = "🤡" if kind == "clown" else tr(UNITS[kind][index])
    return f"{points} {unit}"


def saved_value(kind: str, value: str) -> str:
    """Исправляем только знакомые форматы без перезаписи истории."""
    number, _, unit = value.partition(" ")
    known = {catalog.get(key, key) for key in UNITS.get(kind, ()) for catalog in CATALOGS.values()}
    if unit in known or (kind == "cat_lover" and unit == "очк. настроения"):
        try:
            return format_value(kind, int(number))
        except ValueError:
            pass
    return value
