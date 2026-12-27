"""Поддерживаемые операторы и очереди SvitloPulse. Коды сохранённых городов стабильны."""

CITIES = {
    "od": ("electricity_catalog.cities", "dtek-oem", "3.1"),
    "ok": ("electricity_catalog.cities_2", "sumyoblenergo", "5.1"),
    "pl": ("electricity_catalog.cities_3", "poltavaoblenergo", None),
    "ky": ("electricity_catalog.cities_4", "dtek-kem", None),
    "ko": ("electricity_catalog.cities_5", "dtek-krem", None),
    "vn": ("electricity_catalog.cities_6", "vinnytsiaoblenergo", None),
    "dn": ("electricity_catalog.cities_7", "dtek-dnem", None),
    "ce": ("electricity_catalog.cities_8", "cek-dnipro", None),
    "zt": ("electricity_catalog.cities_9", "zhytomyroblenergo", None),
    "zk": ("electricity_catalog.cities_10", "zakarpattiaoblenergo", None),
    "zp": ("electricity_catalog.cities_11", "zaporizhzhiaoblenergo", None),
    "if": ("electricity_catalog.cities_12", "prykarpattiaoblenergo", None),
    "lv": ("electricity_catalog.cities_13", "lvivoblenergo", None),
    "rv": ("electricity_catalog.cities_14", "rivneoblenergo", None),
    "te": ("electricity_catalog.cities_15", "ternopiloblenergo", None),
    "kh": ("electricity_catalog.cities_16", "kharkivoblenergo", None),
    "hm": ("electricity_catalog.cities_17", "khmelnytskoblenergo", None),
    "ck": ("electricity_catalog.cities_18", "cherkasyoblenergo", None),
    "cn": ("electricity_catalog.cities_19", "chernihivoblenergo", None),
}
FAMILY_CITIES = ("od", "ok", "pl")
AREA_LABELS = {"od": "electricity_catalog.area_labels", "ok": "electricity_catalog.area_labels_2", "pl": "electricity_catalog.area_labels_3"}
LINES = [f"{n}.{part}" for n in range(1, 7) for part in (1, 2)]


def available_lines(city: str) -> list[str]:
    if city in ("ky", "dn"):
        return [f"{n}.1" for n in range(1, 61 if city == "ky" else 19)]
    return LINES
