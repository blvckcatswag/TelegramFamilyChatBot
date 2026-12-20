"""Reply buttons send their label as message text. Use these values in filters too."""
from app.texts.home import HOME_ACTIONS

MENU = "📋 Меню"
BACK_TO_START = "◀️ На главную"
BACK_TO_MENU = "◀️ Назад"
GAMES = "🎮 Игры"
REMINDERS_MENU = "📅 Напоминания"
WEATHER_MENU = "🌤️ Погода"
QUOTES_MENU = "💬 Цитаты"
STATS_MENU = "📊 Статистика"
HELP_MENU = "ℹ️ Справка"
FEEDBACK = "📣 Фидбек"
DONATE = "💝 Поддержать"
SETTINGS = "⚙️ Настройки"
CACTUS = "🌵 Полить кактус"
CAT = "🐈 Кот"
CAT_FEED = "🍗 Покормить"
CAT_PET = "🐾 Погладить"
CAT_PLAY = "🧶 Поиграть"
BACK_TO_GAMES = "◀️ К играм"
DUEL = "⚔️ Дуэль"
ROULETTE = "🔫 Рулетка"
BLACKJACK = "🃏 Блэкджек"
HOME = "🧹 Порядок"
TOP_GAMES = "🏆 Топ"
CREATE_REMINDER = "➕ Создать напоминание"
MY_REMINDERS = "📋 Мои напоминания"
WEATHER_NOW = "🌡️ Текущая погода"
ADD_CITY = "➕ Добавить город"
DEL_CITY = "➖ Удалить город"
QUOTE_TOP_AUTHORS = "📊 Топ авторов"
MY_PROFILE = "👤 Мой профиль"
LEADERBOARD = "🏆 Таблица лидеров"
MY_AWARDS = "🎖️ Мои награды"
FULL_HELP = "📖 Полная справка"
GAMES_HELP = "🎮 О играх"
COMMANDS_HELP = "📋 О командах"
ELECTRICITY = "⚡ Свет"

QUOTE_CATEGORIES = {
    "👑 Золотой фонд": "⭐",
    "🌚 Тёмная лошадка": "🌚",
    "🤔 Со смыслом": "🤔",
    "🗿 А чо а всмысле": "🗿",
    "🤡 Юрий Гальцев": "🤡",
}

HOME_BY_LABEL = {f"{emoji} {label}": key for key, (emoji, label) in HOME_ACTIONS.items()}
