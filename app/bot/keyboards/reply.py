from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup, ReplyParameters

from app.i18n import tr

from . import labels


def group_menu_hint(message: Message, text: str) -> str:
    if message.chat.type in ("group", "supergroup"):
        return f"{text}\n\n💡 {tr('menu.group_hint')}"
    return text


async def answer_menu(message: Message, text: str, *, reply_markup: ReplyKeyboardMarkup,
                      parse_mode: str | None = "HTML") -> None:
    """В группе Telegram адресует selective-клавиатуру автору исходного сообщения."""
    if message.chat.type in ("group", "supergroup"):
        # Telegram также адресует клавиатуру всем упомянутым в тексте пользователям.
        if message.sender_chat or not message.from_user or "@" in text or "tg://user" in text:
            await message.answer(text, parse_mode=parse_mode)
            return
        await message.answer(
            text, parse_mode=parse_mode,
            reply_markup=reply_markup.model_copy(update={"selective": True}),
            reply_parameters=ReplyParameters(message_id=message.message_id, allow_sending_without_reply=False),
        )
        return
    await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)


def _keyboard(placeholder: str, *rows: tuple[str, ...]) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=labels.display(text)) for text in row] for row in rows],
        resize_keyboard=True,
        one_time_keyboard=False,
        input_field_placeholder=placeholder,
    )


def kb_start() -> ReplyKeyboardMarkup:
    return _keyboard(
        tr("placeholder.kb_start"),
        (labels.MENU,),
        (labels.GAMES, labels.REMINDERS_MENU),
        (labels.WEATHER_MENU, labels.ELECTRICITY),
        (labels.HELP_MENU,),
    )


def kb_menu() -> ReplyKeyboardMarkup:
    return _keyboard(
        tr("placeholder.kb_menu"),
        (labels.GAMES, labels.REMINDERS_MENU),
        (labels.WEATHER_MENU, labels.ELECTRICITY),
        (labels.STATS_MENU, labels.SETTINGS),
        (labels.HELP_MENU, labels.FEEDBACK),
        (labels.DONATE,),
        (labels.BACK_TO_START,),
    )


def kb_games() -> ReplyKeyboardMarkup:
    return _keyboard(
        tr("placeholder.kb_games"),
        (labels.CACTUS, labels.CAT),
        (labels.DUEL, labels.ROULETTE),
        (labels.HOME, labels.BLACKJACK),
        (labels.TOP_GAMES,),
        (labels.BACK_TO_MENU,),
    )


def kb_cat() -> ReplyKeyboardMarkup:
    return _keyboard(
        tr("placeholder.kb_cat"),
        (labels.CAT_FEED,),
        (labels.CAT_PET, labels.CAT_PLAY),
        (labels.BACK_TO_GAMES,),
    )


def kb_home() -> ReplyKeyboardMarkup:
    actions = list(labels.HOME_LABELS)
    return _keyboard(
        tr("placeholder.kb_home"),
        *(tuple(actions[i:i + 2]) for i in range(0, len(actions), 2)),
        (labels.BACK_TO_GAMES,),
    )


def kb_reminders() -> ReplyKeyboardMarkup:
    return _keyboard(
        tr("placeholder.kb_reminders"),
        (labels.CREATE_REMINDER,),
        (labels.MY_REMINDERS,),
        (labels.BACK_TO_MENU,),
    )


def kb_weather() -> ReplyKeyboardMarkup:
    return _keyboard(
        tr("placeholder.kb_weather"),
        (labels.WEATHER_NOW,),
        (labels.ADD_CITY, labels.DEL_CITY),
        (labels.BACK_TO_MENU,),
    )


def kb_stats() -> ReplyKeyboardMarkup:
    return _keyboard(
        tr("placeholder.kb_stats"),
        (labels.MY_PROFILE,),
        (labels.LEADERBOARD,),
        (labels.MY_AWARDS,),
        (labels.BACK_TO_MENU,),
    )


def kb_help() -> ReplyKeyboardMarkup:
    return _keyboard(
        tr("placeholder.kb_help"),
        (labels.FULL_HELP,),
        (labels.GAMES_HELP,),
        (labels.COMMANDS_HELP,),
        (labels.BACK_TO_MENU,),
    )
