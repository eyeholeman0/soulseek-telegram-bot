"""Tests for /start, /help and unknown commands."""

from __future__ import annotations

from tests.fakes import FakeMessage, FakeUpdate

from soulseek_bot.bot.handlers.start import (
    HELP_TEXT,
    UNKNOWN_COMMAND_TEXT,
    WELCOME_TEXT,
    cmd_help,
    cmd_start,
    cmd_unknown,
)


async def test_start_replies_with_welcome(context):
    message = FakeMessage(text="/start")
    update = FakeUpdate(message=message)

    await cmd_start(update, context)

    assert message.last_reply_text == WELCOME_TEXT


async def test_help_replies_with_instructions(context):
    message = FakeMessage(text="/help")
    update = FakeUpdate(message=message)

    await cmd_help(update, context)

    assert message.last_reply_text == HELP_TEXT
    assert "how to use" in message.last_reply_text.lower()


async def test_unknown_command_points_to_help(context):
    message = FakeMessage(text="/frobnicate")
    update = FakeUpdate(message=message)

    await cmd_unknown(update, context)

    assert message.last_reply_text == UNKNOWN_COMMAND_TEXT


async def test_handlers_tolerate_missing_message(context):
    await cmd_start(FakeUpdate(message=None), context)
    await cmd_help(FakeUpdate(message=None), context)
    await cmd_unknown(FakeUpdate(message=None), context)
