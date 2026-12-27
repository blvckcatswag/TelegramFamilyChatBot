"""Blackjack Telegram routes."""
from aiogram import Router

from . import accounts, handlers, history, loans, table_handlers

router = Router(name="blackjack")
router.include_routers(handlers.router, table_handlers.router, loans.router, accounts.router, history.router)
