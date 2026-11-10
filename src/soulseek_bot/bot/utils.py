"""Small helpers for talking to the Telegram API defensively."""

from __future__ import annotations

import logging
from typing import Any

from telegram import InputFile, Message
from telegram.constants import ParseMode
from telegram.error import BadRequest, NetworkError, TelegramError, TimedOut

logger = logging.getLogger(__name__)


async def safe_edit_message(
    message: Any,
    text: str,
    *,
    reply_markup: Any = None,
    parse_mode: str = ParseMode.HTML,
) -> bool:
    """Edit ``message`` (a ``Message`` or ``CallbackQuery``), never raising.

    The two Telegram types spell this method differently (``edit_text`` vs
    ``edit_message_text``), so it is resolved dynamically — which also keeps
    this helper usable with test fakes.

    "Message is not modified" is a normal outcome when re-rendering the same
    view (e.g. tapping the current page button) and is swallowed. Other
    failures are logged and reported as ``False`` so callers can move on —
    a failed status update must never abort a running search.

    Returns:
        True when the edit went through.
    """
    edit = getattr(message, "edit_text", None) or getattr(message, "edit_message_text", None)
    if edit is None:
        logger.warning("Cannot edit message: %r offers no edit method", type(message).__name__)
        return False
    try:
        await edit(text, parse_mode=parse_mode, reply_markup=reply_markup)
        return True
    except BadRequest as exc:
        if "message is not modified" in str(exc).lower():
            logger.debug("Edit skipped: message content is unchanged")
            return False
        logger.warning("Telegram rejected message edit: %s", exc)
        return False
    except (TimedOut, NetworkError) as exc:
        logger.warning("Network problem while editing message: %s", exc)
        return False
    except TelegramError as exc:
        logger.warning("Could not edit message: %s", exc)
        return False


async def safe_answer_callback(
    query: Any, text: str | None = None, *, show_alert: bool = False
) -> None:
    """Answer a callback query, ignoring Telegram errors (e.g. expired queries)."""
    try:
        await query.answer(text, show_alert=show_alert)
    except TelegramError as exc:
        logger.debug("Could not answer callback query: %s", exc)


async def safe_reply(message: Message, text: str, **kwargs: Any) -> Message | None:
    """Reply to ``message``, returning None if Telegram refused."""
    try:
        return await message.reply_text(text, parse_mode=ParseMode.HTML, **kwargs)
    except TelegramError as exc:
        logger.warning("Could not send reply: %s", exc)
        return None


_DOCUMENT_SEND_TIMEOUT = 900.0
"""Seconds allowed for uploading the document (big files on slow uplinks)."""


async def safe_send_document(
    message: Message,
    path: str,
    *,
    filename: str,
    caption: str | None = None,
) -> Message | None:
    """Reply with the file at ``path`` as a document, never raising.

    The upload gets generous timeouts — a multi-hundred-MB file legitimately
    takes a while, and a timeout here must surface as a failed send (``None``),
    not as a crashed download task.
    """
    try:
        with open(path, "rb") as file_handle:
            return await message.reply_document(
                document=InputFile(file_handle, filename=filename),
                caption=caption,
                parse_mode=ParseMode.HTML,
                read_timeout=_DOCUMENT_SEND_TIMEOUT,
                write_timeout=_DOCUMENT_SEND_TIMEOUT,
                connect_timeout=_DOCUMENT_SEND_TIMEOUT,
            )
    except OSError as exc:
        logger.warning("Could not read file %s for upload: %s", path, exc)
        return None
    except (TelegramError, ValueError) as exc:
        logger.warning("Could not send document %s: %s", filename, exc)
        return None
