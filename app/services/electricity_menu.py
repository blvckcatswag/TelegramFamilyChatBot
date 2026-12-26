"""Публичная карточка и отдельные меню участников группы."""
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.services.electricity_catalog import CITIES

PAGE_SIZE = 6
EVENTS = (("changes", "Изменения"), ("warning", "За 30 минут"))
MODES = ("выкл.", "всегда", "если в группе выкл.")


def label(row):
    return f"{CITIES[row['city']][0]} · {row['line']}"


def page_bounds(count, page):
    last = max(0, (count - 1) // PAGE_SIZE)
    return min(page, last), last


def navigation(page, last, prefix):
    kb = InlineKeyboardBuilder()
    if page:
        kb.button(text="← Назад", callback_data=f"{prefix}:{page-1}")
    if page < last:
        kb.button(text="Далее →", callback_data=f"{prefix}:{page+1}")
    return kb


def card(rows, statuses, page, last, now):
    text = [f"⚡ График отключений · {now:%d.%m %H:%M} (Киев) · {page+1}/{last+1}"]
    kb = InlineKeyboardBuilder()
    if not rows:
        text.append("Линий пока нет. Нажмите «Добавить».")
    for i, (row, status) in enumerate(zip(rows, statuses), page * PAGE_SIZE + 1):
        text.append(f"{i}. {label(row)} · {status}")
        kb.button(text=f"Подробнее · {i}", callback_data=f"sg:info:{row['version']}")
    kb.adjust(2).attach(navigation(page, last, "sg:page"))
    actions = InlineKeyboardBuilder()
    actions.button(text="➕ Добавить линию", callback_data="sg:add")
    actions.button(text="⚙️ Управление линиями", callback_data="sg:manage")
    actions.button(text="🔄 Обновить", callback_data="sg:refresh")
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
    add.button(text="➕ Добавить линию", callback_data=f"{prefix}:locations")
    return (f"⚙️ Линии группы · {page+1}/{last+1}\n📌 — ваши. Выберите линию для настройки.",
            kb.attach(add).as_markup())


def settings(row, user, owner):
    kb = InlineKeyboardBuilder()
    prefix = f"sm:{user}"
    version = row["version"]
    text = [label(row)]
    if row["user_id"]:
        kb.button(text="Снять мою привязку", callback_data=f"{prefix}:unpin:{version}")
        text.append("Личные оповещения · /start в личке, затем нажмите для смены режима.")
        for field, name in EVENTS:
            mode = row["personal_" + field]
            kb.button(text=f"Лично · {name} · {MODES[mode]}",
                      callback_data=f"{prefix}:my{field}{(mode+1)%3}:{version}")
    else:
        kb.button(text="📌 Закрепить за собой", callback_data=f"{prefix}:join:{version}")
    for field, name in EVENTS:
        enabled = row[field]
        state = "вкл." if enabled else "выкл."
        if owner:
            kb.button(text=f"Группа · {name} · {state}",
                      callback_data=f"{prefix}:{field}{1-enabled}:{version}")
        else:
            text.append(f"Группа · {name} · {state}")
    if owner:
        kb.button(text="Удалить для всех", callback_data=f"{prefix}:confirm:{version}")
    kb.button(text="К списку", callback_data=f"{prefix}:manage:0")
    return "\n".join(text), kb.adjust(1).as_markup()


def confirmation(row, user):
    kb = InlineKeyboardBuilder()
    kb.button(text="Да, удалить", callback_data=f"sm:{user}:delete:{row['version']}")
    kb.button(text="Отмена", callback_data=f"sm:{user}:manage:0")
    return f"Удалить {label(row)} и все привязки участников?", kb.as_markup()
