from app.i18n import tr
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


from app.models.content import Birthday, Reminder
from app.models.identity import Settings


def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("inline.main_menu_kb"), callback_data="menu:games"),
         InlineKeyboardButton(text=tr("inline.main_menu_kb_2"), callback_data="menu:reminders")],
        [InlineKeyboardButton(text=tr("inline.main_menu_kb_3"), callback_data="menu:weather")],
        [InlineKeyboardButton(text=tr("inline.main_menu_kb_4"), callback_data="menu:birthdays"),
         InlineKeyboardButton(text=tr("inline.main_menu_kb_5"), callback_data="menu:stats")],
        [InlineKeyboardButton(text=tr("inline.main_menu_kb_6"), callback_data="menu:help"),
         InlineKeyboardButton(text=tr("inline.main_menu_kb_7"), callback_data="menu:settings")],
    ])


def games_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("inline.games_menu_kb"), callback_data="game:cactus"),
         InlineKeyboardButton(text=tr("inline.games_menu_kb_2"), callback_data="game:cat")],
        [InlineKeyboardButton(text=tr("inline.games_menu_kb_3"), callback_data="game:blackjack"),
         InlineKeyboardButton(text=tr("inline.games_menu_kb_4"), callback_data="game:home")],
        [InlineKeyboardButton(text=tr("inline.games_menu_kb_5"), callback_data="game:duel"),
         InlineKeyboardButton(text=tr("inline.games_menu_kb_6"), callback_data="game:roulette")],
        [InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:main")],
    ])


def reminders_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("inline.reminders_menu_kb"), callback_data="remind:create")],
        [InlineKeyboardButton(text=tr("inline.reminders_menu_kb_2"), callback_data="remind:list")],
        [InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:main")],
    ])


def weather_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("inline.weather_menu_kb"), callback_data="weather:now")],
        [InlineKeyboardButton(text=tr("inline.weather_menu_kb_2"), callback_data="weather:add_city"),
         InlineKeyboardButton(text=tr("inline.weather_menu_kb_3"), callback_data="weather:del_city")],
        [InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:main")],
    ])


def stats_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("inline.stats_menu_kb"), callback_data="stats:my")],
        [InlineKeyboardButton(text=tr("inline.stats_menu_kb_2"), callback_data="stats:top")],
        [InlineKeyboardButton(text=tr("inline.stats_menu_kb_3"), callback_data="stats:awards")],
        [InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:main")],
    ])


def settings_kb(settings: Settings, *, owner: bool = False) -> InlineKeyboardMarkup:
    def toggle(key: str, label: str) -> InlineKeyboardButton:
        state = "✅" if settings.get(key) else "❌"
        return InlineKeyboardButton(text=f"{state} {label}", callback_data=f"setting:{key}")

    return InlineKeyboardMarkup(inline_keyboard=[
        *([[InlineKeyboardButton(text=("✅ " if settings.get("locale") == "uk" else "") + tr("language.group") + " · Українська", callback_data="group_language:uk")],
           [InlineKeyboardButton(text=("✅ " if settings.get("locale") != "uk" else "") + tr("language.group") + " · Русский", callback_data="group_language:ru")]]
          if owner and settings.get("chat_id", 0) < 0 else []),
        [toggle("weather_enabled", tr("inline.settings_kb")), toggle("games_enabled", tr("inline.settings_kb_2"))],
        [toggle("translator_enabled", tr("inline.settings_kb_3"))],
        [toggle("birthdays_enabled", tr("inline.settings_kb_4"))],
        [InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:main")],
    ])


def birthdays_menu_kb(is_owner: bool = False) -> InlineKeyboardMarkup:
    buttons = []
    if is_owner:
        buttons.append([InlineKeyboardButton(text=tr("inline.birthdays_menu_kb"), callback_data="birthday:add")])
    buttons.append([InlineKeyboardButton(text=tr("inline.birthdays_menu_kb_2"), callback_data="birthday:list")])
    buttons.append([InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def birthday_delete_kb(birthdays: list[Birthday]) -> InlineKeyboardMarkup:
    buttons = []
    for b in birthdays:
        from app.utils.helpers import format_birthday_date
        buttons.append([InlineKeyboardButton(
            text=f"❌ {b['name']} — {format_birthday_date(b['date'])}",
            callback_data=f"birthday:del:{b['id']}",
        )])
    buttons.append([InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:birthdays")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def back_to_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("inline.back_to_menu_kb"), callback_data="menu:main")],
    ])


def duel_accept_kb(challenger_id: int, mute_minutes: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=tr("inline.duel_accept_kb"),
            callback_data=f"duel:accept:{challenger_id}:{mute_minutes}",
        )],
    ])


def reminder_delete_kb(reminders: list[Reminder]) -> InlineKeyboardMarkup:
    buttons = []
    for r in reminders:
        text_preview = r["text"][:30] + ("..." if len(r["text"]) > 30 else "")
        buttons.append([InlineKeyboardButton(
            text=f"❌ {text_preview} ({r['run_at'][:16]})",
            callback_data=f"remind:del:{r['id']}",
        )])
    buttons.append([InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:reminders")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def weather_cities_delete_kb(cities: list[str]) -> InlineKeyboardMarkup:
    buttons = []
    for city in cities:
        buttons.append([InlineKeyboardButton(
            text=f"❌ {city}",
            callback_data=f"weather:remove:{city}",
        )])
    buttons.append([InlineKeyboardButton(text=tr("inline.games_menu_kb_7"), callback_data="menu:weather")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)
