import json
from collections import Counter
from datetime import datetime

from app.db.repositories import awards as repo
from app.models.awards import Award, Month
from app.utils.helpers import KYIV_TZ


UNITS = {
    "cactus_king": "см прироста",
    "cat_lover": "очк. настроения",
    "clean_master": "дел",
    "duel_master": "побед",
    "lucky_survivor": "выживаний",
    "clown": "🤡",
    "beloved": "реакций",
    "yasno_master": "срабатываний",
    "blackjack_wins": "побед",
    "blackjack_profit": "кредитов прибыли",
}


def survivors(games: list[dict]) -> Counter[int]:
    counts: Counter[int] = Counter()
    for game in games:
        try:
            players = json.loads(game["participants"])
        except (ValueError, TypeError):
            continue
        if isinstance(players, list):
            counts.update({uid for uid in players if type(uid) is int and uid != game["loser_id"]})
    return counts


class AwardsService:
    async def preview(self, chat_id: int, month: Month) -> list[Award]:
        rows, games = await repo.scores(chat_id, month)
        rows.extend({"kind": "lucky_survivor", "user_id": uid, "points": count}
                    for uid, count in survivors(games).items())
        if not rows:
            return []
        names = await repo.names(chat_id)
        result = []
        for kind, unit in UNITS.items():
            candidates = [r for r in rows if r["kind"] == kind and r["user_id"] in names]
            if candidates:
                # При равенстве баллов выбор не зависит от порядка строк в БД.
                best = min(candidates, key=lambda r: (-r["points"], r["user_id"]))
                uid = best["user_id"]
                result.append(Award(kind, uid, f"{best['points']} {unit}", names[uid]))
        return result

    async def recover(self, chat_id: int, now: datetime) -> None:
        local = now.astimezone(KYIV_TZ)
        last = Month(local.year, local.month).previous
        if local.day == 1 and local.hour < 9:
            return
        closed = await repo.last_closed(chat_id)
        # При первом запуске восстанавливаем последний месяц без рассылки старых итогов.
        day = Month(closed.year, closed.month).following if closed else last.first
        while day <= last.first:
            month = Month(day.year, day.month)
            winners = await self.preview(chat_id, month)
            announce = month == last and (closed is not None or local.day == 1)
            await repo.save_month(chat_id, month, winners, announce=announce)
            day = month.following
