from html import escape

from app.models.awards import Award, Month
from .wording import saved_value

AWARD_TYPES = {
    "cactus_king": "🌵 Колючий садовод",
    "cat_lover": "🐈 Любимец кота",
    "clean_master": "🧹 Чистюля",
    "duel_master": "⚔️ Дуэлянт",
    "lucky_survivor": "🔫 Везунчик",
    "clown": "🤡 Клоун месяца",
    "beloved": "❤️ Любимчик",
    "yasno_master": "🗣️ Мастер ясно",
    "blackjack_wins": "🃏 Мастер блэкджека",
    "blackjack_profit": "💰 Лучший выигрыш за месяц",
}


def render(month: Month, awards: list[Award], *, preview: bool = False) -> str:
    title = "Предпросмотр наград" if preview else "Награды месяца"
    lines = [f"🏆 <b>{title} за {month.month:02d}.{month.year}</b>"]
    for award in awards:
        label = AWARD_TYPES.get(award.kind, escape(award.kind))
        lines.append(f"{label} — <b>{escape(award.name)}</b> ({escape(award.value)})")
    if not awards:
        lines.append("Пока нет результатов.")
    elif not preview:
        lines.append("\n🎉 Поздравляем победителей!")
    return "\n".join(lines)


def from_rows(rows: list[dict]) -> list[Award]:
    return [Award(r["award_type"], r["user_id"], saved_value(r["award_type"], r["value"] or ""),
                  r.get("first_name") or r.get("username") or "?") for r in rows]
