"""Публичная карточка и отдельные меню участников группы."""
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.i18n import tr
from app.services.electricity_catalog import CITIES

PAGE_SIZE = 6
EVENTS = (("changes", "electricity_menu.events"), ("warning", "electricity_menu.events_2"))
MODES = ("electricity_menu.modes", "electricity_menu.modes_2", "electricity_menu.modes_3")


def label(row):
    return f"{tr(CITIES[row['city']][0])} · {row['line']}"


def page_bounds(count, page):
    last = max(0, (count - 1) // PAGE_SIZE)
    return min(page, last), last


def navigation(page, last, prefix):
    kb = InlineKeyboardBuilder()
    if page:
        kb.button(text=tr("electricity_menu.navigation"), callback_data=f"{prefix}:{page-1}")
    if page < last:
        kb.button(text=tr("electricity_menu.navigation_2"), callback_data=f"{prefix}:{page+1}")
    return kb


def card(rows, statuses, page, last, now):
    text = [tr("electricity_menu.card", now=now, page=page + 1, pages=last + 1)]
    kb = InlineKeyboardBuilder()
    if not rows:
        text.append(tr("electricity_menu.card_2"))
    for i, (row, status) in enumerate(zip(rows, statuses), page * PAGE_SIZE + 1):
        text.append(f"{i}. {label(row)} · {status}")
        kb.button(text=tr("electricity_menu.card_3", i=i), callback_data=f"sg:info:{row['version']}")
    kb.adjust(2).attach(navigation(page, last, "sg:page"))
    actions = InlineKeyboardBuilder()
    actions.button(text=tr("electricity_menu.card_4"), callback_data="sg:add")
    actions.button(text=tr("electricity_menu.card_5"), callback_data="sg:manage")
    actions.button(text=tr("electricity_menu.card_6"), callback_data="sg:refresh")
    return "\n".join(text), kb.attach(actions.adjust(1)).as_markup()


def management(rows, user, page):
    page, last = page_bounds(len(rows), page)
    kb = InlineKeyboardBuilder()
    prefix = f"sm:{user}"
    for row in rows[page * PAGE_SIZE:(page+1) * PAGE_SIZE]:
        icon = "📌 " if row["user_id"] else ""
        kb.button(text=icon + label(row), callback_data=f"{prefix}:select:{row['version']}")
    kb.adjust(1).attach(navigation(page, last, f"{prefix}:manage"))
    add = InlineKeyboardBuilder()
    add.button(text=tr("electricity_menu.card_4"), callback_data=f"{prefix}:locations")
    return (tr("electricity_menu.management", page=page + 1, pages=last + 1),
            kb.attach(add).as_markup())


def settings(row, user, owner):
    kb = InlineKeyboardBuilder()
    prefix = f"sm:{user}"
    version = row["version"]
    text = [label(row)]
    if row["user_id"]:
        kb.button(text=tr("electricity_menu.settings"), callback_data=f"{prefix}:unpin:{version}")
        text.append(tr("electricity_menu.settings_2"))
        for field, name in EVENTS:
            mode = row["personal_" + field]
            kb.button(text=tr("electricity_menu.settings_3", name=tr(name), MODES_mode=tr(MODES[mode])),
                      callback_data=f"{prefix}:my{field}{(mode+1)%3}:{version}")
    else:
        kb.button(text=tr("electricity_menu.settings_4"), callback_data=f"{prefix}:join:{version}")
    for field, name in EVENTS:
        enabled = row[field]
        state = tr("electricity_menu.settings_5") if enabled else tr("electricity_menu.modes")
        if owner:
            kb.button(text=tr("electricity_menu.settings_6", name=tr(name), state=state),
                      callback_data=f"{prefix}:{field}{1-enabled}:{version}")
        else:
            text.append(tr("electricity_menu.settings_6", name=tr(name), state=state))
    if owner:
        kb.button(text=tr("electricity_menu.settings_7"), callback_data=f"{prefix}:confirm:{version}")
    kb.button(text=tr("electricity_menu.settings_8"), callback_data=f"{prefix}:manage:0")
    return "\n".join(text), kb.adjust(1).as_markup()


def confirmation(row, user):
    kb = InlineKeyboardBuilder()
    kb.button(text=tr("electricity_menu.confirmation"), callback_data=f"sm:{user}:delete:{row['version']}")
    kb.button(text=tr("electricity_menu.confirmation_2"), callback_data=f"sm:{user}:manage:0")
    return tr("electricity_menu.confirmation_3", label_row=label(row)), kb.as_markup()
