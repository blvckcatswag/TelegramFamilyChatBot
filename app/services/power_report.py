"""Сводка по уже полученным ответам, без запросов к внешним сервисам."""
from app.i18n import tr
from dataclasses import dataclass
from datetime import datetime, timedelta


POLL_MINUTES = 5


@dataclass(frozen=True)
class PowerReport:
    rows: tuple[tuple[str, str, tuple[str, ...], bool], ...]
    failures: int
    fresh: int

    @property
    def cities(self) -> tuple[str, ...]:
        result = []
        for icon, city, statuses, backup in self.rows:
            label = tr("power_report.summarize") if backup else ""
            name = tr(city) if city.startswith("electricity_catalog.") else city
            result.append(f"{icon} {name} · {', '.join(sorted(map(tr, statuses)))}{label}")
        return tuple(result)


def line_status(data: dict | None, now: datetime) -> str:
    if not data or data.get("demo"):
        return "power_report.line_status"
    try:
        operator = data["operator"]
        age = now - datetime.fromisoformat(operator["updated_at"])
        group = data["group"]
        if operator["stale"] or not timedelta() <= age <= timedelta(minutes=45):
            return "power_report.line_status_2"
        if group.get("class") == "emergency":
            return "power_report.line_status_3"
        if group.get("state") == "unknown" or group.get("plan_status") != "applies":
            return "power_report.line_status_4"
        return "power_report.line_status_5" if group.get("today") else "power_report.line_status_6"
    except (KeyError, TypeError, ValueError, AttributeError):
        return "power_report.line_status"


def summarize(cache: dict, cities: dict, failures: int, now: datetime) -> PowerReport:
    rows = []
    fresh = 0
    for city, operator, _ in cities.values():
        responses = [result[1] for key, result in cache.items()
                     if isinstance(key, tuple) and key[0] == operator]
        statuses = [line_status(data, now) for data in responses]
        if not statuses:
            continue
        fresh += statuses.count("power_report.line_status_5")
        icon = "🟢" if all(s == "power_report.line_status_5" for s in statuses) else "🟡"
        backup = any(data and data.get("source") == "kolybude" for data in responses)
        rows.append((icon, city, tuple(set(statuses)), backup))
    return PowerReport(tuple(rows), failures, fresh)
