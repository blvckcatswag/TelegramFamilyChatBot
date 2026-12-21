UNITS = {
    "cactus_king": ("см прироста",) * 3,
    "cat_lover": ("очко настроения", "очка настроения", "очков настроения"),
    "clean_master": ("дело", "дела", "дел"),
    "duel_master": ("победа", "победы", "побед"),
    "lucky_survivor": ("выживание", "выживания", "выживаний"),
    "clown": ("🤡",) * 3,
    "beloved": ("реакция", "реакции", "реакций"),
    "yasno_master": ("срабатывание", "срабатывания", "срабатываний"),
    "blackjack_wins": ("победа", "победы", "побед"),
    "blackjack_profit": ("кредит прибыли", "кредита прибыли", "кредитов прибыли"),
}


def format_value(kind: str, points: int) -> str:
    one, few, many = UNITS[kind]
    n = abs(points)
    unit = many
    if not 11 <= n % 100 <= 14:
        if n % 10 == 1:
            unit = one
        elif 2 <= n % 10 <= 4:
            unit = few
    return f"{points} {unit}"


def saved_value(kind: str, value: str) -> str:
    """Исправляем только знакомые форматы без перезаписи истории."""
    number, _, unit = value.partition(" ")
    if unit in UNITS.get(kind, ()) or (kind == "cat_lover" and unit == "очк. настроения"):
        try:
            return format_value(kind, int(number))
        except ValueError:
            pass
    return value
