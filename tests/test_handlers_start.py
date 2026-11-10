"""Tests for /start, /help and unknown commands (incl. allowlist gating)."""

from __future__ import annotations

from soulseek_bot.bot.formatting import DENIED_TEXT
from soulseek_bot.bot.handlers.start import (
    HELP_TEXT,
    UNKNOWN_COMMAND_TEXT,
    WELCOME_TEXT,
    StartHandlers,
)
from soulseek_bot.services.access import AccessControl
from tests.fakes import FakeMessage, FakeUpdate


async def test_start_replies_with_welcome(context, access):
    message = FakeMessage(text="/start")
    update = FakeUpdate(message=message)

    await StartHandlers(access).on_start(update, context)

    assert message.last_reply_text == WELCOME_TEXT


async def test_help_replies_with_instructions(context, access):
    message = FakeMessage(text="/help")
    update = FakeUpdate(message=message)

    await StartHandlers(access).on_help(update, context)

    assert message.last_reply_text == HELP_TEXT
    assert "how to use" in message.last_reply_text.lower()


async def test_unknown_command_points_to_help(context, access):
    message = FakeMessage(text="/frobnicate")
    update = FakeUpdate(message=message)

    await StartHandlers(access).on_unknown(update, context)

    assert message.last_reply_text == UNKNOWN_COMMAND_TEXT


async def test_handlers_tolerate_missing_message(context, access):
    handlers = StartHandlers(access)
    await handlers.on_start(FakeUpdate(message=None), context)
    await handlers.on_help(FakeUpdate(message=None), context)
    await handlers.on_unknown(FakeUpdate(message=None), context)


async def test_disallowed_user_gets_denied_text_not_welcome(context):
    """Users off the allowlist must not see the /start message (or anything else)."""
    handlers = StartHandlers(AccessControl(admin_id=999, allowed={999}))

    for handle in (handlers.on_start, handlers.on_help, handlers.on_unknown):
        message = FakeMessage(text="/start")
        await handle(FakeUpdate(message=message, user_id=1), context)
        assert message.last_reply_text == DENIED_TEXT
        assert message.last_reply_text != WELCOME_TEXT
