from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from app.utils.helpers import KYIV_TZ


@dataclass(frozen=True)
class Month:
    year: int
    month: int

    @property
    def first(self) -> date:
        return date(self.year, self.month, 1)

    @property
    def following(self) -> date:
        return date(self.year + self.month // 12, self.month % 12 + 1, 1)

    @property
    def previous(self) -> "Month":
        day = self.first - timedelta(days=1)
        return Month(day.year, day.month)

    def bounds(self, postgres: bool) -> tuple[datetime | str, datetime | str]:
        def midnight(day: date) -> datetime | str:
            local = datetime(day.year, day.month, 1, tzinfo=KYIV_TZ)
            if postgres:
                return local
            # SQLite хранит datetime('now') в UTC.
            return local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        return midnight(self.first), midnight(self.following)


@dataclass(frozen=True)
class Award:
    kind: str
    user_id: int
    value: str
    name: str
