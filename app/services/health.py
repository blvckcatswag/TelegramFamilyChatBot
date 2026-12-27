"""Личная диагностика суперадминистратора без хранения содержимого обновлений."""
from app.i18n import tr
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
                return tr("health.database_status")
    except TimeoutError:
        return tr("health.database_status_2")
    except Exception:
        return tr("health.database_status_3")
    name = "PostgreSQL" if db.is_postgres else "SQLite"
    return tr("health.database_status_4", name=name, elapsed_ms=(monotonic() - started) * 1000)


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
        lines = ["", tr("health.power_lines")]
        if not self.checked:
            late = monotonic() - self.started > LATE_MINUTES * 60
            return lines + [tr(
                "health.power_lines_2",
                late_minutes=LATE_MINUTES,
            ) if late else tr("health.power_lines_3")]
        lines.append(tr("health.power_lines_4", self_checked=self.checked))
        if now_kyiv() - self.checked > timedelta(minutes=LATE_MINUTES):
            lines.append(tr("health.power_lines_5"))
        if self.fresh:
            lines.append(tr("health.power_lines_6", self_fresh=self.fresh))
        if self.report is None:
            lines.append(tr("health.power_lines_7"))
        else:
            lines.extend(self.report.cities)
            if self.report.failures:
                lines.append(tr("health.power_lines_8", failures=self.report.failures))
            elif not self.report.cities:
                lines.append(tr("health.power_lines_9"))
        return lines

    async def status(self) -> str:
        db = await database_status()
        minutes = int((monotonic() - self.started) // 60)
        scheduler = (tr("health.status") if self.scheduler.state == STATE_RUNNING
                     else tr("health.status_2"))
        restarts = int(os.getenv("BOT_LOCK_RESTARTS", "0"))
        revision = os.getenv("RAILWAY_GIT_COMMIT_SHA", "")[:7]
        version = f" · <code>{revision}</code>" if len(revision) == 7 and all(
            char in "0123456789abcdef" for char in revision
        ) else ""
        lines = [
            tr("health.status_3") + version,
            tr("health.status_4", hours=minutes // 60, minutes=minutes % 60),
            db, scheduler, tr("health.status_5", restarts=restarts),
            "", tr("health.status_6"), tr("health.status_7", total=self.total),
        ]
        if self.total:
            lines.append(tr("health.status_8", errors=self.errors, error_rate=self.errors / self.total))
            times = sorted(self.samples)
            p50, p95 = (times[ceil(len(times) * p) - 1] for p in (0.50, 0.95))
            lines.append(tr("health.status_9", p50=p50, p95=p95, samples=len(times)))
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
