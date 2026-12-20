from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

from . import labels


def _keyboard(placeholder: str, *rows: tuple[str, ...]) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=text) for text in row] for row in rows],
        resize_keyboard=True,
        one_time_keyboard=False,
        input_field_placeholder=placeholder,
    )


def kb_start() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Выбери действие или напиши команду...",
        (labels.MENU,),
        (labels.GAMES, labels.REMINDERS_MENU),
        (labels.WEATHER_MENU, labels.ELECTRICITY, labels.QUOTES_MENU),
        (labels.HELP_MENU,),
    )


def kb_menu() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Выбери раздел...",
        (labels.GAMES, labels.REMINDERS_MENU),
        (labels.WEATHER_MENU, labels.ELECTRICITY, labels.QUOTES_MENU),
        (labels.STATS_MENU, labels.SETTINGS),
        (labels.HELP_MENU, labels.FEEDBACK),
        (labels.DONATE,),
        (labels.BACK_TO_START,),
    )


def kb_games() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Выбери игру...",
        (labels.CACTUS, labels.CAT),
        (labels.DUEL, labels.ROULETTE),
        (labels.HOME, labels.BLACKJACK),
        (labels.TOP_GAMES,),
        (labels.BACK_TO_MENU,),
    )


def kb_cat() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Что сделать с котом?",
        (labels.CAT_FEED,),
        (labels.CAT_PET, labels.CAT_PLAY),
        (labels.BACK_TO_GAMES,),
    )


def kb_home() -> ReplyKeyboardMarkup:
    actions = list(labels.HOME_BY_LABEL)
    return _keyboard(
        "Что убрать?",
        *(tuple(actions[i:i + 2]) for i in range(0, len(actions), 2)),
        (labels.BACK_TO_GAMES,),
    )


def kb_reminders() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Управление напоминаниями...",
        (labels.CREATE_REMINDER,),
        (labels.MY_REMINDERS,),
        (labels.BACK_TO_MENU,),
    )


def kb_weather() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Управление погодой...",
        (labels.WEATHER_NOW,),
        (labels.ADD_CITY, labels.DEL_CITY),
        (labels.BACK_TO_MENU,),
    )


def kb_quotes() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Выбери раздел цитат...",
        *((label,) for label in labels.QUOTE_CATEGORIES),
        (labels.QUOTE_TOP_AUTHORS,),
        (labels.BACK_TO_MENU,),
    )


def kb_stats() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Выбери статистику...",
        (labels.MY_PROFILE,),
        (labels.LEADERBOARD,),
        (labels.MY_AWARDS,),
        (labels.BACK_TO_MENU,),
    )


def kb_help() -> ReplyKeyboardMarkup:
    return _keyboard(
        "Выбери раздел справки...",
        (labels.FULL_HELP,),
        (labels.GAMES_HELP,),
        (labels.COMMANDS_HELP,),
        (labels.BACK_TO_MENU,),
    )
