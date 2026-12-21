"""Поддерживаемые операторы и очереди SvitloPulse. Коды сохранённых городов стабильны."""
from aiogram.utils.keyboard import InlineKeyboardBuilder

CITIES = {
    "od": ("Одесса", "dtek-oem", "3.1"),
    "ok": ("Ахтырка", "sumyoblenergo", "5.1"),
    "pl": ("Полтава", "poltavaoblenergo", None),
    "ky": ("Киев", "dtek-kem", None),
    "ko": ("Киевская обл.", "dtek-krem", None),
    "vn": ("Винницкая обл.", "vinnytsiaoblenergo", None),
    "dn": ("Днепр · ДТЭК", "dtek-dnem", None),
    "ce": ("Днепр · ЦЭК", "cek-dnipro", None),
    "zt": ("Житомирская обл.", "zhytomyroblenergo", None),
    "zk": ("Закарпатская обл.", "zakarpattiaoblenergo", None),
    "zp": ("Запорожская обл.", "zaporizhzhiaoblenergo", None),
    "if": ("Ивано-Франковская обл.", "prykarpattiaoblenergo", None),
    "lv": ("Львовская обл.", "lvivoblenergo", None),
    "rv": ("Ровенская обл.", "rivneoblenergo", None),
    "te": ("Тернопольская обл.", "ternopiloblenergo", None),
    "kh": ("Харьковская обл.", "kharkivoblenergo", None),
    "hm": ("Хмельницкая обл.", "khmelnytskoblenergo", None),
    "ck": ("Черкасская обл.", "cherkasyoblenergo", None),
    "cn": ("Черниговская обл.", "chernihivoblenergo", None),
}
FAMILY_CITIES = ("od", "ok", "pl")
AREA_LABELS = {"od": "Одесса и область", "ok": "Ахтырка · Сумская обл.", "pl": "Полтава и область"}
LINES = [f"{n}.{part}" for n in range(1, 7) for part in (1, 2)]


def available_lines(city: str) -> list[str]:
    if city in ("ky", "dn"):
        return [f"{n}.1" for n in range(1, 61 if city == "ky" else 19)]
    return LINES


def location_menu(*, back: bool = False):
    kb = InlineKeyboardBuilder()
    for key, (name, _, _) in CITIES.items():
        kb.button(text=AREA_LABELS.get(key, name), callback_data=f"sv:{key}")
    if back:
        kb.button(text="Назад", callback_data="sv:refresh")
    return kb.adjust(2).as_markup()


def line_menu(city: str):
    kb = InlineKeyboardBuilder()
    for line in available_lines(city):
        kb.button(text=line, callback_data=f"sv:{city}:{line}")
    kb.adjust(5 if city == "ky" else 4)
    back = InlineKeyboardBuilder()
    back.button(text="К выбору города", callback_data="sv:locations")
    back.button(text="К графику", callback_data="sv:refresh")
    return kb.attach(back).as_markup()
