"""One-shot timers. Only stable function references and plain arguments are persisted."""
from datetime import datetime, timedelta

from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.utils.helpers import now_kyiv


class Timers:
    def __init__(self, scheduler: AsyncIOScheduler):
        self.scheduler = scheduler

    def _remove(self, job_id: str):
        try:
            self.scheduler.remove_job(job_id)
        except JobLookupError:
            pass  # Already fired or cancelled.

    def clear_for_restore(self):
        """While paused, discard old timers before rebuilding from authoritative DB rows."""
        self._remove("quote_of_day")  # Старая задача хранится в SQLAlchemyJobStore.
        turns = {}
        for job in self.scheduler.get_jobs():
            if job.id.startswith("roulette_turn_") and job.next_run_time:
                token = job.args[1] if len(job.args) > 1 else None
                turns[job.args[0]] = (job.next_run_time, token)
            if job.id.startswith(("reminder_", "roulette_collect_", "roulette_turn_")):
                self._remove(job.id)
        return turns

    async def schedule_reminder(self, reminder_id: int, chat_id: int, text: str, run_at: datetime):
        # A one-shot timer can come due while startup is still restoring other jobs.
        self.scheduler.add_job(
            "app.scheduler.jobs:deliver_reminder", "date", run_date=run_at,
            args=[chat_id, reminder_id, text], id=f"reminder_{reminder_id}",
            replace_existing=True, misfire_grace_time=None,
        )

    def remove_reminder_job(self, reminder_id: int):
        self._remove(f"reminder_{reminder_id}")

    def _roulette(self, kind: str, chat_id: int, seconds: int, token: str | None = None):
        self.scheduler.add_job(
            f"app.scheduler.jobs:roulette_{kind}_timeout", "date",
            run_date=now_kyiv() + timedelta(seconds=seconds),
            args=[chat_id, token] if token is not None else [chat_id],
            id=f"roulette_{kind}_{chat_id}", replace_existing=True, misfire_grace_time=None,
        )

    def schedule_roulette_collect(self, chat_id: int, seconds: int):
        self._roulette("collect", chat_id, seconds)

    def schedule_roulette_turn(self, chat_id: int, seconds: int, token: str):
        self._roulette("turn", chat_id, seconds, token)

    def cancel_roulette_job(self, chat_id: int, kind: str):
        self._remove(f"roulette_{kind}_{chat_id}")
