"""Поддерживаемые операторы и очереди SvitloPulse. Коды сохранённых городов стабильны."""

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
