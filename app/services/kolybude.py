"""Графики «Коли буде» по очередям без поиска по адресу."""
import re
from datetime import timedelta

REGIONS = {"dtek-oem": "odesa", "sumyoblenergo": "sumy"}


def parse_queue(html, operator, line, now):
    try:
        return _parse(html, operator, line, now)
    except (ValueError, KeyError):
        return None


def _parse(html, operator, line, now):
    region = REGIONS[operator]
    day = now.date().isoformat()
    if not re.fullmatch(r"[1-6][.][12]", line):
        return None
    if not re.search(rf'"region":"{region}"[^{{}}<>]*"queue":"{re.escape(line)}"', html):
        return None
    section = re.search(
        rf'<time datetime="{day}">Сегодня[^<]*</time></h2>\s*<p[^>]*>([^<]+)</p>', html)
    checked = re.search(r'Проверено (?:(\d\d\.\d\d) )?(\d\d):(\d\d)', html)
    if not section or not checked:
        return None
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    stamp = midnight.replace(hour=int(checked[2]), minute=int(checked[3]))
    if checked[1] and stamp.strftime("%d.%m") != checked[1]:
        stamp -= timedelta(days=1)
        if stamp.strftime("%d.%m") != checked[1]:
            return None
    if not 0 <= now.timestamp() - stamp.timestamp() <= 2700:
        return None
    # Только явная отмена даёт интервал со светом на весь день.
    if section[1] == "Отключений не предусмотрено.":
        slot = dict(kind="on", start=midnight.isoformat(), end=(midnight + timedelta(days=1)).isoformat())
        return dict(operator=dict(updated_at=stamp.isoformat(), stale=False),
                    group=dict(key=f"{operator}:{line}", state="on", today=[slot],
                               tomorrow=[], plan_status="applies"))
    match = re.fullmatch(r'Плановые отключения ([\d:–, \-]+)\. Всего без света по графику .+', section[1])
    if not match:
        return None

    def clock(value):
        h, m = map(int, value.split(":"))
        if (h, m) == (24, 0):
            return midnight + timedelta(days=1)
        return midnight.replace(hour=h, minute=m)

    slots = []
    state = "on"
    next_at = None
    last = midnight
    for pair in match[1].split(","):
        a, b = re.split("[–-]", pair.strip())
        start = clock(a)
        end = clock("24:00" if b == "00:00" else b)
        if not last <= start < end:
            return None
        last = end
        slots.append(dict(kind="off", start=start.isoformat(), end=end.isoformat()))
        if start <= now < end:
            state = "off"
            next_at = end
        elif now < start and not next_at:
            next_at = start
    group = dict(key=f"{operator}:{line}", state=state, today=slots,
                 tomorrow=[], plan_status="applies")
    if next_at and next_at.date() == now.date():
        group.update(next_at=next_at.isoformat(), next_state="off" if state == "on" else "on")
    return dict(operator=dict(updated_at=stamp.isoformat(), stale=False), group=group)


async def queue_schedule(session, operator, line, now):
    if not re.fullmatch(r"[1-6][.][12]", line):
        return None
    url = f"https://kolybude.com/ru/{REGIONS[operator]}/cherha-{line.replace('.', '-')}"
    async with session.get(url) as response:
        response.raise_for_status()
        return parse_queue(await response.text(), operator, line, now)
