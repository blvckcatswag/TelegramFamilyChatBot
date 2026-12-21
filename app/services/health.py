"""Личная диагностика суперадминистратора без хранения содержимого обновлений."""
import asyncio
import os
from collections import deque
from datetime import datetime, timedelta
from math import ceil
from time import monotonic

from aiogram import Dispatcher
from aiogram.filters import Command
from aiogram.types import Message
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
from apscheduler.schedulers.base import STATE_RUNNING

from app.db.database import get_db
from app.services.access import AccessPolicy
from app.services.power_report import POLL_MINUTES, PowerReport
from app.diagnostics import measure_action, timing_lines
from app.utils.helpers import now_kyiv

LATE_MINUTES = 2 * POLL_MINUTES
DB_TIMEOUT = 2.0


async def database_status() -> str:
    started = monotonic()
    try:
        async with asyncio.timeout(DB_TIMEOUT):
            db = await get_db()
            if await db.fetchval("SELECT 1") != 1:
                return "🔴 БД · неожиданный ответ"
    except TimeoutError:
        return "🔴 БД · превышено время ожидания"
    except Exception:
        return "🔴 БД · недоступна"
    name = "PostgreSQL" if db.is_postgres else "SQLite"
    return f"🟢 {name} · {(monotonic() - started) * 1000:.0f} мс"


class Health:
    def __init__(self, scheduler):
        self.scheduler = scheduler
        self.started = monotonic()
        self.total = self.errors = 0
        self.samples: deque[float] = deque(maxlen=1000)
        self.checked: datetime | None = None
        self.fresh: datetime | None = None
        self.report: PowerReport | None = None

    async def measure(self, handler, event, data):
        started = monotonic()
        try:
            return await handler(event, data)
        except Exception:
            self.errors += 1
            raise
        finally:
            self.total += 1
            self.samples.append((monotonic() - started) * 1000)

    def on_job(self, event):
        if event.job_id != "electricity_refresh":
            return
        self.checked = now_kyiv()
        self.report = event.retval if event.code == EVENT_JOB_EXECUTED else None
        if self.report and self.report.fresh:
            self.fresh = self.checked

    def power_lines(self) -> list[str]:
        lines = ["", "⚡ Графики света · Киев"]
        if not self.checked:
            late = monotonic() - self.started > LATE_MINUTES * 60
            return lines + [f"🟡 Нет опроса более {LATE_MINUTES} мин" if late else "Первый опрос ещё не завершён"]
        lines.append(f"Последняя проверка · {self.checked:%d.%m %H:%M}")
        if now_kyiv() - self.checked > timedelta(minutes=LATE_MINUTES):
            lines.append("🟡 Опрос задерживается")
        if self.fresh:
            lines.append(f"Последний свежий ответ · {self.fresh:%d.%m %H:%M}")
        if self.report is None:
            lines.append("🔴 Задание пропущено или завершилось ошибкой")
        else:
            lines.extend(self.report.cities)
            if self.report.failures:
                lines.append(f"🔴 Ошибок обновления карточек · {self.report.failures}")
            elif not self.report.cities:
                lines.append("Нет активных линий для проверки")
        return lines

    async def status(self) -> str:
        db = await database_status()
        minutes = int((monotonic() - self.started) // 60)
        scheduler = ("🟢 Планировщик работает" if self.scheduler.state == STATE_RUNNING
                     else "🔴 Планировщик остановлен или на паузе")
        restarts = int(os.getenv("BOT_LOCK_RESTARTS", "0"))
        revision = os.getenv("RAILWAY_GIT_COMMIT_SHA", "")[:7]
        version = f" · <code>{revision}</code>" if len(revision) == 7 and all(
            char in "0123456789abcdef" for char in revision
        ) else ""
        lines = [
            "🩺 <b>Состояние бота</b>" + version,
            f"Время работы · {minutes // 60} ч {minutes % 60} мин",
            db, scheduler, f"Перезапусков из-за потери блокировки · {restarts}",
            "", "<b>С запуска процесса</b>", f"Обновлений Telegram · {self.total}",
        ]
        if self.total:
            lines.append(f"Ошибок обработки · {self.errors} ({self.errors / self.total:.2%})")
            times = sorted(self.samples)
            p50, p95 = (times[ceil(len(times) * p) - 1] for p in (0.50, 0.95))
            lines.append(f"Обработка p50 / p95 · {p50:.0f} / {p95:.0f} мс (последние {len(times)})")
        return "\n".join(lines + timing_lines() + self.power_lines())

    async def command(self, message: Message, access: AccessPolicy):
        if message.from_user and access.is_private_superadmin(message.from_user.id, message.chat):
            await message.answer(await self.status())


def install_health(dp: Dispatcher, scheduler) -> Health:
    health = Health(scheduler)
    scheduler.add_listener(health.on_job, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED)
    dp.update.middleware(health.measure)
    dp.message.middleware(measure_action)
    dp.callback_query.middleware(measure_action)
    dp.message.register(health.command, Command("health"), flags={"health_probe": True})
    return health
