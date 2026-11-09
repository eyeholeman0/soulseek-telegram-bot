"""Global error handler: log everything, tell the user something readable."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

_GENERIC_USER_TEXT = "⚠️ Something went wrong on my side. Please try again in a moment."


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log the exception and notify the user, if there is anyone to notify.

    Never raises: failing to report a failure is fine, failing to *handle*
    a failure is not.
    """
    error = context.error
    if error is not None:
        logger.error("Unhandled exception while processing update", exc_info=error)
    else:  # pragma: no cover - context.error is always set by PTB
        logger.error("Unhandled exception while processing update (no error object)")

    if not isinstance(update, Update):
        return

    try:
        if update.callback_query is not None:
            await update.callback_query.answer(
                "Something went wrong — please try again.", show_alert=True
            )
        elif update.effective_message is not None:
            await update.effective_message.reply_text(_GENERIC_USER_TEXT)
    except Exception:
        logger.exception("Could not notify the user about the error")
