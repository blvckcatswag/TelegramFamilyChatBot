"""Keep exactly one Telegram poller per bot across overlapping deployments."""
import asyncio
import logging
from contextlib import asynccontextmanager

import asyncpg

logger = logging.getLogger(__name__)
RETRY_DELAYS = (1, 2, 4, 8, 15, 30)
CONNECT_TIMEOUT = 5


class PollingLockLost(Exception):
    """The worker must shut down before starting a new polling session."""


async def _acquire(database_url: str, bot_id: int):
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            conn = await asyncpg.connect(database_url, timeout=CONNECT_TIMEOUT)
            try:
                # A previous deployment may legitimately hold this lock for
                # longer than the connection timeout.
                await conn.execute("SELECT pg_advisory_lock($1::bigint)", bot_id)
                return conn
            except BaseException:
                conn.terminate()
                raise
        except (OSError, asyncpg.PostgresConnectionError, asyncpg.CannotConnectNowError,
                asyncpg.TooManyConnectionsError) as exc:
            if attempt == len(RETRY_DELAYS):
                raise
            delay = RETRY_DELAYS[attempt]
            logger.warning("Polling database unavailable (%s), retrying in %ds",
                           type(exc).__name__, delay)
            await asyncio.sleep(delay)


@asynccontextmanager
async def polling_lock(database_url: str, bot_id: int):
    if not database_url.startswith(("postgresql://", "postgres://")):
        yield
        return

    conn = await _acquire(database_url, bot_id)
    owner = asyncio.current_task()
    reason = object()
    active = True

    def lost_lock(_conn):
        if active and owner is not None and not owner.cancelling():
            logger.warning("Polling lock connection lost, stopping worker")
            owner.cancel(reason)

    try:
        conn.add_termination_listener(lost_lock)
        try:
            yield
        except asyncio.CancelledError as exc:
            if exc.args == (reason,) and owner is not None and owner.cancelling() == 1:
                raise PollingLockLost from None
            raise
    finally:
        active = False
        conn.remove_termination_listener(lost_lock)
        await conn.close(timeout=5)
