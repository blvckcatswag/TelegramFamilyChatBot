"""Сводка по уже полученным ответам, без запросов к внешним сервисам."""
from dataclasses import dataclass
from datetime import datetime, timedelta


POLL_MINUTES = 5


@dataclass(frozen=True)
class PowerReport:
    cities: tuple[str, ...]
    failures: int
    fresh: int


def line_status(data: dict | None, now: datetime) -> str:
    if not data or data.get("demo"):
        return "нет данных"
    try:
        operator = data["operator"]
        age = now - datetime.fromisoformat(operator["updated_at"])
        group = data["group"]
        if operator["stale"] or not timedelta() <= age <= timedelta(minutes=45):
            return "устарело"
        if group.get("class") == "emergency":
            return "аварийный режим"
        if group.get("state") == "unknown" or group.get("plan_status") != "applies":
            return "нет подтверждения"
        return "актуально" if group.get("today") else "пустой график"
    except (KeyError, TypeError, ValueError, AttributeError):
        return "нет данных"


def summarize(cache: dict, cities: dict, failures: int, now: datetime) -> PowerReport:
    rows = []
    fresh = 0
    for city, operator, _ in cities.values():
        responses = [result[1] for key, result in cache.items()
                     if isinstance(key, tuple) and key[0] == operator]
        statuses = [line_status(data, now) for data in responses]
        if not statuses:
            continue
        fresh += statuses.count("актуально")
        icon = "🟢" if all(s == "актуально" for s in statuses) else "🟡"
        backup = any(data and data.get("source") == "kolybude" for data in responses)
        label = " · резерв Коли буде" if backup else ""
        rows.append(f"{icon} {city} · {', '.join(sorted(set(statuses)))}{label}")
    return PowerReport(tuple(rows), failures, fresh)
