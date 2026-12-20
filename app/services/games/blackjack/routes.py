"""Blackjack Telegram routes."""
from aiogram import Router

from . import accounts, handlers, loans

router = Router(name="blackjack")
router.include_routers(handlers.router, loans.router, accounts.router)
