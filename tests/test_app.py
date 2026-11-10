"""Tests for application wiring (no network, no polling)."""

from __future__ import annotations

from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler

from soulseek_bot.app import build_application, configure_logging
from tests.fakes import FakeSoulseekClient


def test_build_application_registers_all_handlers(settings, access):
    app = build_application(settings, FakeSoulseekClient(), access)

    handlers = app.handlers[0]  # default handler group
    command_handlers = [h for h in handlers if isinstance(h, CommandHandler)]
    message_handlers = [h for h in handlers if isinstance(h, MessageHandler)]
    callback_handlers = [h for h in handlers if isinstance(h, CallbackQueryHandler)]

    assert sorted(c for h in command_handlers for c in h.commands) == ["admin", "help", "start"]
    assert len(message_handlers) == 2  # text queries + unknown-command fallback
    assert len(callback_handlers) == 1
    # the unknown-command fallback must come last
    assert isinstance(handlers[-1], MessageHandler)


def test_build_application_registers_error_handler(settings, access):
    app = build_application(settings, FakeSoulseekClient(), access)

    assert len(app.error_handlers) == 1


def test_configure_logging_accepts_known_level():
    configure_logging("DEBUG")  # must not raise
