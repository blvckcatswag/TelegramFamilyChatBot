import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
import sentry_sdk
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter, TelegramServerError
from aiogram.methods import EditMessageText, GetUpdates
from sentry_sdk.integrations.logging import EventHandler

from app.bot import error_handler
from main import sanitize_event


@pytest.mark.asyncio
async def test_handler_reports_one_sanitized_exception(monkeypatch, caplog):
    events = []
    monkeypatch.setattr(error_handler.cfg, "SUPERADMIN_ID", 0)
    client = sentry_sdk.Client(
        dsn="https://public@example.invalid/1", transport=events.append,
        before_send=sanitize_event, include_local_variables=False,
        default_integrations=False,
    )
    with sentry_sdk.isolation_scope() as scope:
        scope.set_client(client)
        try:
            raise TelegramRetryAfter(
                method=EditMessageText(chat_id=987654321, message_id=42, text="private-text"),
                message="private-error", retry_after=12,
            )
        except TelegramRetryAfter as exc:
            await error_handler.global_error_handler(MagicMock(exception=exc), AsyncMock())
    client.close()
    assert len(events) == 1
    event = events[0]
    error = event["exception"]["values"][-1]
    assert error["type"] == "TelegramRetryAfter"
    assert error["stacktrace"]["frames"][-1]["function"] == "test_handler_reports_one_sanitized_exception"
    assert event["tags"]["telegram.method"] == "EditMessageText"
    assert event["extra"]["retry_after_seconds"] == 12
    for secret in ("private-text", "private-error", "987654321"):
        assert secret not in str(event)
        assert secret not in caplog.text


def test_stack_keeps_application_location_only():
    frame = dict(module="app.services.games.blackjack.handlers", function="cmd_blackjack",
                 lineno=67, vars={"token": "secret"}, abs_path="/secret")
    event = sanitize_event({"exception": {"values": [
        {"type": "ValueError", "value": "secret", "stacktrace": {"frames": [
            frame, {"module": "aiogram.client", "function": "request"},
        ]}},
    ]}}, {})
    assert "secret" not in str(event)
    assert event["culprit"] == "app.services.games.blackjack.handlers.cmd_blackjack"
    assert event["exception"]["values"][0]["stacktrace"]["frames"][0]["in_app"]


def test_plain_error_log_groups_by_call_site_without_message():
    record = logging.LogRecord("app.scheduler.broadcasts", logging.ERROR, "/secret", 42,
                               "secret %s", ("secret",), None, func="weekly_stats_job")
    result = sanitize_event({"message": "secret"}, {"log_record": record})
    assert "secret" not in str(result)
    assert result["fingerprint"] == ["bot-log", "app.scheduler.broadcasts.weekly_stats_job:42"]


def test_polling_log_keeps_only_safe_diagnostics():
    events = []
    client = sentry_sdk.Client(
        dsn="https://public@example.invalid/1", transport=events.append,
        before_send=sanitize_event, default_integrations=False,
    )
    method = GetUpdates(offset=987654321)
    with sentry_sdk.isolation_scope() as scope:
        scope.set_client(client)
        for error in (
            TelegramServerError(method=method, message="Bad Gateway"),
            TelegramNetworkError(method=method, message="private-text"),
            RuntimeError("private-text"),
        ):
            record = logging.LogRecord(
                "aiogram.dispatcher", logging.ERROR, "/private-path", 291,
                "Failed to fetch updates - %s: %s", (type(error).__name__, error),
                None, func="_listen_updates",
            )
            EventHandler().handle(record)
    client.close()
    assert len(events) == 3
    for event, kind in zip(events, ["TelegramServerError", "TelegramNetworkError", "Unknown"]):
        assert event["tags"]["telegram.method"] == "GetUpdates"
        assert event["fingerprint"] == ["telegram-polling", kind]
        assert kind in event["message"]
        for secret in ("private-text", "private-path", "987654321", "RuntimeError"):
            assert secret not in str(event)
    assert "Bad Gateway" in events[0]["message"]


def test_other_dispatcher_logs_remain_private():
    record = logging.LogRecord("aiogram.dispatcher", logging.ERROR, "/secret", 42,
                               "secret %s", ("secret",), None)
    result = sanitize_event({"message": "secret"}, {"log_record": record})
    assert "secret" not in str(result)
    assert "telegram.method" not in result.get("tags", {})
