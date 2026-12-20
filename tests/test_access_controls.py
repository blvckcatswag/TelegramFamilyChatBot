"""Offline checks with synthetic Telegram identities and a mock database."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.types import Message, Chat, User
from app.bot import middleware
from app.services.reminders import handler as reminders

from app.db import database, repositories as repo
from app.services.admin import handler as admin
from app.services.feedback import export
from app.services.feedback import handler as feedback

pytestmark = pytest.mark.asyncio


@pytest.fixture
def member(monkeypatch):
    monkeypatch.setattr(admin, "SUPERADMIN_ID", 100)
    monkeypatch.setattr(export.cfg, "SUPERADMIN_ID", 100)
    monkeypatch.setattr(database, "get_db", AsyncMock(side_effect=AssertionError("Unexpected DB access")))
    return SimpleNamespace(
        from_user=SimpleNamespace(id=200), chat=SimpleNamespace(id=-10, type="group"),
        answer=AsyncMock(), answer_document=AsyncMock(),
        reply_to_message=SimpleNamespace(from_user=SimpleNamespace(id=300)),
    )


async def test_member_cannot_read_global_stats(member):
    await admin.cmd_admin_stats(member)
    member.answer.assert_not_awaited()


async def test_member_cannot_export_feedback(member, monkeypatch):
    fetch = AsyncMock(return_value=[])
    monkeypatch.setattr(repo.feedback, "get_all_feedback", fetch)
    await export.cmd_export_bugs(member)
    fetch.assert_not_awaited()
    member.answer_document.assert_not_awaited()


async def test_transfer_checks_role_in_current_chat(member, monkeypatch):
    role = AsyncMock(return_value="user")
    change = AsyncMock()
    monkeypatch.setattr(repo.users, "get_user_role", role)
    monkeypatch.setattr(repo.users, "assign_owner", change)
    await admin.cmd_transfer_owner(member)
    role.assert_awaited_once_with(200, -10)
    change.assert_not_awaited()
    member.answer.assert_awaited_once()


async def test_reminder_text_is_bound_separately(monkeypatch):
    db = AsyncMock()
    db.fetchval.return_value = 0
    monkeypatch.setattr(database, "get_db", AsyncMock(return_value=db))
    text = "O'Brien & семья"
    await repo.create_reminder(-10, 200, text, "2030-01-01T10:00:00")
    sql, *params = db.execute.await_args.args
    assert text not in sql
    assert params[:3] == [-10, 200, text]
    assert "$3" in sql


@pytest.mark.parametrize("private", [True, False])
async def test_superadmin_export_only_in_private(member, monkeypatch, private):
    member.from_user.id = 100
    member.text = "/export_bugs"
    if private:
        member.chat = SimpleNamespace(id=100, type="private")
    fetch = AsyncMock(return_value=[])
    monkeypatch.setattr(repo.feedback, "get_all_feedback", fetch)
    await export.cmd_export_bugs(member)
    assert fetch.await_count == int(private)
    assert member.answer_document.await_count == int(private)


async def test_feedback_backlog_requires_private_chat(member, monkeypatch):
    member.from_user.id = 100
    show = AsyncMock()
    close = AsyncMock()
    monkeypatch.setattr(feedback, "_show_backlog", show)
    monkeypatch.setattr(repo.feedback, "close_feedback", close)
    await feedback.cmd_backlog(member)
    member.message = SimpleNamespace(chat=member.chat)
    member.data = "backlog:page:1"
    await feedback.cb_backlog_page(member)
    member.data = "backlog:close:7"
    await feedback.cb_backlog_close(member)
    show.assert_not_awaited()
    close.assert_not_awaited()
    member.chat = SimpleNamespace(id=100, type="private")
    await feedback.cmd_backlog(member)
    show.assert_awaited_once_with(member)


async def test_denied_delete_preserves_job(member, monkeypatch):
    remove = Mock()
    monkeypatch.setattr("app.scheduler.jobs.remove_reminder_job", remove)
    delete = AsyncMock(return_value=False)
    monkeypatch.setattr(repo.reminders, "delete_reminder", delete)
    member.message = SimpleNamespace(chat=member.chat)
    member.data = "remind:del:7"
    from app.scheduler import jobs
    service = reminders.ReminderService(repo.reminders, jobs)
    await reminders.cb_remind_delete(member, service)
    delete.assert_awaited_once_with(7, -10, 200)
    remove.assert_not_called()
    member.answer.assert_awaited_once()


async def test_limiter_shares_window_and_recovers(member, monkeypatch):
    clock = Mock(return_value=1)
    monkeypatch.setattr(middleware, "monotonic", clock)
    limiter = middleware.RateLimitMiddleware(limit=1, window=5, capacity=2)
    handler = AsyncMock()
    await limiter(handler, member, {})
    await limiter(handler, SimpleNamespace(user=member.from_user), {})
    handler.assert_awaited_once()
    await limiter(handler, SimpleNamespace(user=SimpleNamespace(id=400)), {})
    assert handler.await_count == 2
    clock.return_value = 6
    await limiter(handler, member, {})
    assert handler.await_count == 3
    await limiter(handler, SimpleNamespace(user=SimpleNamespace(id=500)), {})
    assert len(limiter.requests) == 2


@pytest.mark.parametrize("kind,enabled,text,expected", [
    ("private", True, "private", None), ("group", False, "secret", None),
    ("group", True, "/help", None), ("supergroup", True, "quote", "quote"),
])
async def test_message_cache(monkeypatch, kind, enabled, text, expected):
    monkeypatch.setattr(middleware.cfg, "CACHE_GROUP_QUOTE_TEXT", enabled)
    for module, name in [
        (repo.chats, "is_chat_banned"),
        (repo.chats, "get_or_create_chat"),
        (repo.users, "get_or_create_user"),
        (repo.messages, "save_message_author"),
    ]:
        monkeypatch.setattr(module, name, AsyncMock(return_value=False))
    event = Message(message_id=1, date=123456, chat=Chat(id=-10, type=kind, title="Test"),
                    from_user=User(id=200, is_bot=False, first_name="Member"), text=text)
    await middleware.RegisterMiddleware()(AsyncMock(), event, {})
    repo.messages.save_message_author.assert_awaited_once_with(-10, 1, 200, expected, None)
    assert len(repo.chats.get_or_create_chat.await_args.args) == 2


async def test_sentry_discards_sensitive_fields(monkeypatch):
    monkeypatch.setattr(middleware.cfg, "SENTRY_DSN", "")
    from main import sanitize_event
    event = {"user": {"id": "secret"}, "tags": {"chat": "secret"}, "message": "secret",
             "breadcrumbs": ["secret"], "exception": {"values": [
                 {"type": "ValueError", "value": "secret", "stacktrace": {
                     "frames": [{"lineno": 4, "vars": {"text": "secret"}}]}}]}}
    result = sanitize_event(event, {})
    assert "secret" not in str(result)
    assert result["exception"]["values"][0]["stacktrace"]["frames"] == [{"lineno": 4}]


async def test_unknown_setting_is_ignored(monkeypatch):
    db = AsyncMock()
    monkeypatch.setattr(database, "get_db", AsyncMock(return_value=db))
    await repo.update_setting(-10, "unknown_column", True)
    db.execute.assert_not_awaited()
