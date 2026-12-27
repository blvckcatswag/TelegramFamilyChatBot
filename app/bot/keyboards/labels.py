"""Reply buttons send their label as message text. Use these values in filters too."""
from app.i18n import RU, UK, UK_GAMES, current, tr
from app.texts.home import HOME_ACTIONS

MENU = RU["label.menu"]
BACK_TO_START = RU["label.back_to_start"]
BACK_TO_MENU = RU["label.back_to_menu"]
GAMES = RU["label.games"]
REMINDERS_MENU = RU["label.reminders_menu"]
WEATHER_MENU = RU["label.weather_menu"]
STATS_MENU = RU["label.stats_menu"]
HELP_MENU = RU["label.help_menu"]
FEEDBACK = RU["label.feedback"]
DONATE = RU["label.donate"]
SETTINGS = RU["label.settings"]
CACTUS = RU["label.cactus"]
CAT = RU["label.cat"]
CAT_FEED = RU["label.cat_feed"]
CAT_PET = RU["label.cat_pet"]
CAT_PLAY = RU["label.cat_play"]
BACK_TO_GAMES = RU["label.back_to_games"]
DUEL = RU["label.duel"]
ROULETTE = RU["label.roulette"]
BLACKJACK = RU["label.blackjack"]
HOME = RU["label.home"]
TOP_GAMES = RU["label.top_games"]
CREATE_REMINDER = RU["label.create_reminder"]
MY_REMINDERS = RU["label.my_reminders"]
WEATHER_NOW = RU["label.weather_now"]
ADD_CITY = RU["label.add_city"]
DEL_CITY = RU["label.del_city"]
MY_PROFILE = RU["label.my_profile"]
LEADERBOARD = RU["label.leaderboard"]
MY_AWARDS = RU["label.my_awards"]
FULL_HELP = RU["label.full_help"]
GAMES_HELP = RU["label.games_help"]
COMMANDS_HELP = RU["label.commands_help"]
ELECTRICITY = RU["label.electricity"]

LABEL_KEYS = {value: key for key, value in RU.items() if key.startswith("label.")}
HOME_LABELS = {f"{emoji} {label}": key for key, (emoji, label) in HOME_ACTIONS.items()}
HOME_UK = {f"{emoji} {label}": f"{emoji} {UK_GAMES.get(label, label)}" for emoji, label in HOME_ACTIONS.values()}
HOME_BY_LABEL = {**HOME_LABELS, **{HOME_UK[label]: key for label, key in HOME_LABELS.items()}}


def variants(label: str) -> set[str]:
    return {label, UK[LABEL_KEYS[label]]}


def display(label: str) -> str:
    if label in HOME_LABELS:
        return HOME_UK[label] if current.get() == "uk" else label
    return tr(LABEL_KEYS[label])
