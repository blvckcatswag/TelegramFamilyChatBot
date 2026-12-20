"""Dated public queue schedule for Sumy oblast, without address lookups."""
import re
from datetime import datetime, timedelta


def parse_sumy(html, line, now):
    day = now.date().isoformat()
    if f'"queue":"{line}"' not in html or '"region":"sumy"' not in html:
        return None
    section = re.search(
        rf'<time datetime="{day}">Сегодня[^<]*</time></h2>\s*<p[^>]*>([^<]+)</p>', html)
    checked = re.search(r'Проверено (\d\d):(\d\d)', html)
    if not section or not checked:
        return None
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    stamp = midnight.replace(hour=int(checked[1]), minute=int(checked[2]))
    if not 0 <= now.timestamp() - stamp.timestamp() <= 2700:
        return None
    # An absent or partially parsed schedule must never imply a full day of power.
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
    group = dict(key=f"sumyoblenergo:{line}", state=state, today=slots,
                 tomorrow=[], plan_status="applies")
    if next_at and next_at.date() == now.date():
        group.update(next_at=next_at.isoformat(), next_state="off" if state == "on" else "on")
    return dict(operator=dict(updated_at=stamp.isoformat(), stale=False), group=group)


async def sumy_schedule(session, line, now):
    url = "https://kolybude.com/ru/sumy/cherha-" + line.replace(".", "-")
    async with session.get(url) as response:
        response.raise_for_status()
        return parse_sumy(await response.text(), line, now)
