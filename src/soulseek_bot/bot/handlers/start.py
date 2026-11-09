"""``/start``, ``/help`` and unknown-command handlers."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

from soulseek_bot.bot.utils import safe_reply

logger = logging.getLogger(__name__)

WELCOME_TEXT = """\
👋 <b>Welcome to the Soulseek Search Bot!</b>

Send me anything you are looking for — a song, an album, an audiobook, a \
sample pack — and I will search Soulseek for it.

<b>Example:</b> <code>daft punk discovery flac</code>

Results appear in a live-updating message with buttons to browse them. \
Tap a result for details.

Type /help for tips."""

HELP_TEXT = """\
ℹ️ <b>How to use this bot</b>

<b>1.</b> Send a search query as a normal message.
<b>2.</b> Wait a few seconds — the message updates live while I search.
<b>3.</b> Tap a result button to see its details (size, format, sources).
<b>4.</b> Use <b>◀️ Prev</b> / <b>Next ▶️</b> to page through the results.

<b>Tips for better results</b>
• Include the artist and album: <code>portugal the man woodland flac</code>
• Add quality hints: <code>flac</code>, <code>320</code>, <code>vinyl</code>
• Short queries give more results; specific queries give better ones
• No results? Try alternate spellings or just the artist name

<b>Commands</b>
/start — introduce the bot
/help — this message

<em>Coming soon: one-tap downloads of the selected file right here in chat.</em>"""

UNKNOWN_COMMAND_TEXT = """\
🤷 Unknown command. Try /help — or just type what you are looking for!"""


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle ``/start``."""
    message = update.effective_message
    if message is None:
        return
    logger.info(" /start from user %s", update.effective_user.id if update.effective_user else "?")
    await safe_reply(message, WELCOME_TEXT)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle ``/help``."""
    message = update.effective_message
    if message is None:
        return
    await safe_reply(message, HELP_TEXT)


async def cmd_unknown(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle any other ``/command``."""
    message = update.effective_message
    if message is None:
        return
    await safe_reply(message, UNKNOWN_COMMAND_TEXT)
