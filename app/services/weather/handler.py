import aiohttp
from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.inline import (
    back_to_menu_kb,
    weather_cities_delete_kb,
    weather_menu_kb,
)
from app.config import settings as cfg
from app.db.repositories import settings as settings_repo
from app.db.repositories import weather as weather_repo
from app.i18n import current, group_language, personal, tr
from app.services.access import AccessPolicy
from app.utils.helpers import accessible_message, safe_edit_reply_markup, safe_edit_text


def _is_valid_city(name: str) -> bool:
    return bool(name) and len(name) <= 50 and '\n' not in name and '\r' not in name

router = Router()


class WeatherAddCity(StatesGroup):
    waiting_city = State()


WEATHER_ICONS = {
    "01": "☀️", "02": "🌤️", "03": "☁️", "04": "☁️",
    "09": "🌧️", "10": "🌦️", "11": "⛈️", "13": "❄️", "50": "🌫️",
}


async def fetch_weather(city: str) -> str | None:
    url = "https://api.openweathermap.org/data/2.5/weather"
    params = {
        "q": city,
        "appid": cfg.OPENWEATHER_API_KEY,
        "units": "metric",
        "lang": current.get(),
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()

        icon_code = data["weather"][0]["icon"][:2]
        icon = WEATHER_ICONS.get(icon_code, "🌡️")
        temp = data["main"]["temp"]
        feels = data["main"]["feels_like"]
        desc = data["weather"][0]["description"]
        humidity = data["main"]["humidity"]
        wind = data["wind"]["speed"]

        return (
            tr(
                "weather.fetch_weather",
                icon=icon,
                city=city,
                temp=temp,
                feels=feels,
                humidity=humidity,
                wind=wind,
                description=desc.capitalize(),
            )
        )
    except Exception:
        return None


async def get_weather_for_chat(chat_id: int) -> str:
    cities = await weather_repo.get_weather_cities(chat_id)
    if not cities:
        return tr("weather.get_weather_for_chat")

    results = []
    for city in cities:
        w = await fetch_weather(city)
        if w:
            results.append(w)
        else:
            results.append(tr("weather.get_weather_for_chat_2", city=city))

    return tr("weather.get_weather_for_chat_3") + "\n\n".join(results)


@router.message(Command("weather"))
async def cmd_weather(message: Message):
    text = await get_weather_for_chat(message.chat.id)
    await message.answer(text, reply_markup=back_to_menu_kb(), parse_mode="HTML")


@router.callback_query(F.data == "weather:now")
@group_language()
async def cb_weather_now(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    text = await get_weather_for_chat(callback.message.chat.id)
    await safe_edit_text(callback.message, text, reply_markup=weather_menu_kb(), parse_mode="HTML")
    await callback.answer()


@router.message(Command("city_add"))
async def cmd_city_add(message: Message):
    if message.text is None:
        return
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(tr("weather.cmd_city_add"))
        return
    city = args[1].strip()
    if "\n" in city or not _is_valid_city(city):
        await message.answer(tr("weather.cmd_city_add_2"))
        return
    ok = await weather_repo.add_weather_city(message.chat.id, city)
    if ok:
        await message.answer(tr("weather.cmd_city_add_3", city=city), parse_mode="HTML")
    else:
        await message.answer(tr("weather.cmd_city_add_4", limit=cfg.MAX_WEATHER_CITIES_PER_CHAT))


@router.message(Command("city_del"))
async def cmd_city_del(message: Message):
    if message.text is None:
        return
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(tr("weather.cmd_city_del"))
        return
    city = args[1].strip()
    await weather_repo.remove_weather_city(message.chat.id, city)
    await message.answer(tr("weather.cmd_city_del_2", city=city), parse_mode="HTML")


@router.message(Command("weather_time"))
async def cmd_weather_time(message: Message, access: AccessPolicy):
    if message.from_user is None or message.text is None:
        return
    chat_id = message.chat.id
    user_id = message.from_user.id

    if not await access.can_manage_chat(user_id, chat_id):
        await message.answer(tr("weather.cmd_weather_time"))
        return

    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(tr("weather.cmd_weather_time_2"))
        return

    time_str = args[1].strip()
    try:
        h, m = map(int, time_str.split(":"))
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError
    except (ValueError, IndexError):
        await message.answer(tr("weather.cmd_weather_time_3"))
        return

    await settings_repo.update_setting(chat_id, "weather_time", time_str)
    await message.answer(tr("weather.cmd_weather_time_4", time_str=time_str), parse_mode="HTML")


@router.callback_query(F.data == "weather:add_city")
@group_language()
async def cb_weather_add_city(callback: CallbackQuery, state: FSMContext):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await state.set_state(WeatherAddCity.waiting_city)
    await safe_edit_text(callback.message, 
        tr("weather.cb_weather_add_city"),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(WeatherAddCity.waiting_city)
async def process_add_city(message: Message, state: FSMContext):
    city = message.text.strip() if message.text else ""
    if not _is_valid_city(city):
        await message.answer(tr("weather.process_add_city"))
        return
    await state.clear()
    ok = await weather_repo.add_weather_city(message.chat.id, city)
    if ok:
        await message.answer(tr("weather.cmd_city_add_3", city=city), parse_mode="HTML",
                             reply_markup=weather_menu_kb())
    else:
        await message.answer(tr("weather.process_add_city_2"), reply_markup=weather_menu_kb())


@router.callback_query(F.data == "weather:del_city")
@group_language()
async def cb_weather_del_city(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    cities = await weather_repo.get_weather_cities(callback.message.chat.id)
    if not cities:
        await safe_edit_text(callback.message, tr("weather.cb_weather_del_city"), reply_markup=weather_menu_kb())
        await callback.answer()
        return
    await safe_edit_text(callback.message, 
        tr("weather.cb_weather_del_city_2"),
        reply_markup=weather_cities_delete_kb(cities),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("weather:remove:"))
@group_language()
async def cb_weather_remove_city(callback: CallbackQuery):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    city = callback.data.split(":", 2)[2]
    await weather_repo.remove_weather_city(callback.message.chat.id, city)
    cities = await weather_repo.get_weather_cities(callback.message.chat.id)
    if not cities:
        await safe_edit_text(callback.message, tr("weather.cb_weather_remove_city"), reply_markup=weather_menu_kb())
    else:
        await safe_edit_reply_markup(callback.message, reply_markup=weather_cities_delete_kb(cities))
    await callback.answer(tr("weather.cb_weather_remove_city_2", city=city, locale=personal.get()))
