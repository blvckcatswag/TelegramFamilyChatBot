import logging

from app.db.repositories import cat as cat_repo
from app.db.repositories import home as home_repo
from app.db.repositories import messages as messages_repo

logger = logging.getLogger(__name__)


async def cleanup_message_authors():
    deleted = await messages_repo.cleanup_old_message_authors()
    logger.info(f"MessageAuthor cleanup: removed {deleted} old records")


async def decay_cat_affinity_job():
    count = await cat_repo.decay_cat_affinity()
    logger.info(f"Cat affinity decay: affected {count} cats")


async def home_decay_job():
    """Nightly order decay: -20 to -60 points, runs Tue-Sun."""

    await home_repo.decay_home_orders(min_decay=20, max_decay=60)
    logger.info("Home order: nightly decay applied")


async def home_weekly_reset_job():
    """Monday reset: set all home orders to 20 (weekend mess)."""

    await home_repo.reset_home_orders(score=20)
    logger.info("Home order: weekly reset to 20")
