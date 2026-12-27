from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.i18n import tr
from app.services.electricity_catalog import AREA_LABELS, CITIES, available_lines


def location_menu(*, back: bool = False, prefix='sv'):
    kb = InlineKeyboardBuilder()
    for key, (name, _, _) in CITIES.items():
        kb.button(text=tr(AREA_LABELS.get(key, name)), callback_data=f"{prefix}:{key}")
    if back:
        kb.button(text=tr("electricity_locations.location_menu"), callback_data="sv:refresh")
    return kb.adjust(2).as_markup()


def line_menu(city: str, prefix="sv"):
    kb = InlineKeyboardBuilder()
    for line in available_lines(city):
        kb.button(text=line, callback_data=f"{prefix}:{city}:{line}")
    kb.adjust(5 if city == "ky" else 4)
    back = InlineKeyboardBuilder()
    back.button(text=tr("electricity_locations.line_menu"), callback_data=f"{prefix}:locations")
    if prefix == "sv":
        back.button(text=tr("electricity_locations.line_menu_2"), callback_data="sv:refresh")
    return kb.attach(back).as_markup()
