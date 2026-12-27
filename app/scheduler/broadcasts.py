from app.db.repositories.locales import delivery_locale
from app.i18n import language, tr
import asyncio
import logging
from datetime import timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError

from app.utils.helpers import now_kyiv

from app.db.repositories import birthdays as birthdays_repo
from app.db.repositories import cactus as cactus_repo
from app.db.repositories import cat as cat_repo
from app.db.repositories import chats as chats_repo
from app.db.repositories import duels as duels_repo
from app.db.repositories import settings as settings_repo
from app.db.repositories import weather as weather_repo

logger = logging.getLogger(__name__)


async def broadcast_weather(bot: Bot):
    from app.services.weather.handler import get_weather_for_chat
    from app.services.electricity import morning_summary

    power_cache: dict = {}
    chats = await chats_repo.get_all_active_chats()
    for chat in chats:
        chat_id = chat["chat_id"]
        try:
            settings = await settings_repo.get_settings(chat_id)
            if not settings.get("weather_enabled"):
                continue

            with language((settings.get("locale") or "ru") if chat_id < 0 else await delivery_locale(chat_id)):
                text = ""
                try:
                    if await weather_repo.get_weather_cities(chat_id):
                        text = await asyncio.wait_for(get_weather_for_chat(chat_id), timeout=30)
                except Exception:
                    logger.exception("Weather unavailable for %s", chat_id)
                summary = ""
                try:
                    summary = await asyncio.wait_for(morning_summary(chat_id, power_cache), timeout=20)
                except Exception:
                    logger.exception("Morning electricity summary unavailable for %s", chat_id)
                if not text and not summary:
                    continue
                if summary and len(text) + len(summary) >= 4000:
                    await bot.send_message(chat_id, summary, parse_mode="HTML")
                elif summary:
                    text = "\n\n".join(filter(None, (text, summary)))
                await bot.send_message(chat_id, tr(
                    "scheduler.broadcasts.broadcast_weather",
                    text=text,
                ), parse_mode="HTML")
        except TelegramForbiddenError:
            await chats_repo.set_chat_active(chat_id, False)
        except asyncio.TimeoutError:
            logger.warning("Weather broadcast timed out for chat %s", chat_id)
        except Exception as e:
            logger.error("Weather broadcast failed for %s: %s", chat_id, e)


async def check_birthdays(bot: Bot):
    today = now_kyiv().date()
    tomorrow = today + timedelta(days=1)
    today_str = f"{today.month:02d}-{today.day:02d}"
    tomorrow_str = f"{tomorrow.month:02d}-{tomorrow.day:02d}"

    birthdays = await birthdays_repo.get_all_birthdays()

    for b in birthdays:
        chat_id = b["chat_id"]
        settings = await settings_repo.get_settings(chat_id)
        if not settings.get("birthdays_enabled"):
            continue

        if b["date"] == today_str and b.get("notified_year") != today.year:
            try:
                await bot.send_message(
                    chat_id,
                    tr(
                        "scheduler.broadcasts.check_birthdays",
                        locale=await delivery_locale(chat_id),
                        birthday_name=b['name'],
                    ),
                    parse_mode="HTML",
                )
                await birthdays_repo.update_birthday_notified(b["id"], today.year)
            except Exception as e:
                logger.error(f"Birthday notification failed: {e}")

        elif b["date"] == tomorrow_str:
            try:
                await bot.send_message(
                    chat_id,
                    tr(
                        "scheduler.broadcasts.check_birthdays_2",
                        locale=await delivery_locale(chat_id),
                        birthday_name=b['name'],
                    ),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.error(f"Birthday reminder failed: {e}")


async def monthly_awards_job(bot: Bot):
    from app.db.repositories import awards as repo
    from app.services.awards.service import AwardsService
    from app.services.awards.views import from_rows, render

    service = AwardsService()
    now = now_kyiv()
    for chat in await chats_repo.get_all_active_chats():
        chat_id = chat["chat_id"]
        try:
            await service.recover(chat_id, now)
            delivery = await repo.claim_delivery(chat_id)
            if delivery:
                month, lease = delivery
                rows = await repo.get_awards(chat_id, month.year, month.month)
                with language(await delivery_locale(chat_id)):
                    await bot.send_message(chat_id, render(month, from_rows(rows)), parse_mode="HTML")
                await repo.delivered(chat_id, month, lease)
        except TelegramForbiddenError:
            await chats_repo.set_chat_active(chat_id, False)
        except Exception:
            logger.exception("Monthly awards failed")


async def weekly_stats_job(bot: Bot):
    def fmt_list(items, val_key, unit):
        if not items:
            return tr("scheduler.broadcasts.fmt_list")
        lines = []
        for i, row in enumerate(items, 1):
            name = row.get("first_name") or row.get("username") or "?"
            val = row.get(val_key, 0)
            lines.append(f"  {i}. {name} — {val} {unit}")
        return "\n".join(lines)

    chats = await chats_repo.get_all_active_chats()
    for chat in chats:
        chat_id = chat["chat_id"]
        try:
            cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
            cat_top = await cat_repo.get_cat_top(chat_id, 5)
            duel_top = await duels_repo.get_duel_top(chat_id, 5)

            with language(await delivery_locale(chat_id)):
                text = (
                    tr(
                        "scheduler.broadcasts.weekly_stats_job",
                        cactus_ranking=fmt_list(cactus_top, 'height_cm', 'см'),
                        cat_ranking=fmt_list(cat_top, 'mood_score', tr("core.points")),
                        duel_ranking=fmt_list(duel_top, 'wins', tr("core.wins")),
                    )
                )
                await bot.send_message(chat_id, text, parse_mode="HTML")
        except TelegramForbiddenError:
            await chats_repo.set_chat_active(chat_id, False)
        except Exception as e:
            logger.error(f"Weekly stats failed for {chat_id}: {e}")
