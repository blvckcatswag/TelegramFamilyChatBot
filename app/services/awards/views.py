from app.i18n import tr
from html import escape

from app.models.awards import Award, Month
from .wording import saved_value

AWARD_TYPES = {
    "cactus_king": "awards.views.award_types",
    "cat_lover": "awards.views.award_types_2",
    "clean_master": "awards.views.award_types_3",
    "duel_master": "awards.views.award_types_4",
    "lucky_survivor": "awards.views.award_types_5",
    "clown": "awards.views.award_types_6",
    "beloved": "awards.views.award_types_7",
    "yasno_master": "awards.views.award_types_8",
    "blackjack_wins": "awards.views.award_types_9",
    "blackjack_profit": "awards.views.award_types_10",
}


def render(month: Month, awards: list[Award], *, preview: bool = False) -> str:
    title = tr("awards.views.render") if preview else tr("awards.views.render_2")
    lines = [tr("awards.views.render_3", title=title, month_month=month.month, month_year=month.year)]
    for award in awards:
        label = tr(AWARD_TYPES[award.kind]) if award.kind in AWARD_TYPES else escape(award.kind)
        lines.append(f"{label} — <b>{escape(award.name)}</b> ({escape(award.value)})")
    if not awards:
        lines.append(tr("awards.views.render_4"))
    elif not preview:
        lines.append(tr("awards.views.render_5"))
    return "\n".join(lines)


def from_rows(rows: list[dict]) -> list[Award]:
    return [Award(r["award_type"], r["user_id"], saved_value(r["award_type"], r["value"] or ""),
                  r.get("first_name") or r.get("username") or "?") for r in rows]
