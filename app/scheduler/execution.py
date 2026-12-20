"""Attach live dependencies when asyncio creates the task, never in SQL job arguments."""
from contextvars import ContextVar
from dataclasses import dataclass

from aiogram import Bot
from apscheduler.executors.asyncio import AsyncIOExecutor

from app.services.games.roulette.service import RouletteService


@dataclass(frozen=True)
class JobContext:
    bot: Bot
    roulette: RouletteService


current_job = ContextVar[JobContext]("current_job")


class BotExecutor(AsyncIOExecutor):
    def __init__(self, context: JobContext):
        super().__init__()
        self.context = context

    def submit_job(self, job, run_times):
        # AsyncIOExecutor creates a task that inherits this context. Reset the
        # caller immediately so separate schedulers cannot see each other's bot.
        token = current_job.set(self.context)
        try:
            super().submit_job(job, run_times)
        finally:
            current_job.reset(token)
