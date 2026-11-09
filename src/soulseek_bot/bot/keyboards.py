"""Inline keyboards and the callback-data codec.

Telegram limits callback data to 64 bytes, so callbacks are encoded as
``<action>:<token>:<arg>…`` with a short session token and numeric args.
Actions are two letters, which keeps every callback well under the limit
and makes logs readable.
"""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from soulseek_bot.bot.formatting import truncate_middle
from soulseek_bot.models import Page

# action codes (must stay short: callback data is limited to 64 bytes)
ACTION_SELECT = "sr"
ACTION_PAGE = "sp"
ACTION_BACK = "sb"
ACTION_DOWNLOAD = "sd"
ACTION_CLOSE = "sx"
ACTION_NEW_SEARCH = "sn"
ACTION_INFO = "si"

CALLBACK_DATA_LIMIT = 64

_BUTTON_LABEL_LIMIT = 42
"""Max characters for a result button label — keeps mobile layouts sane."""


class CallbackDataError(ValueError):
    """Raised when callback data cannot be decoded."""


def encode_callback(action: str, token: str, *args: int) -> str:
    """Encode a callback payload; raises :class:`CallbackDataError` if too long."""
    data = ":".join((action, token, *(str(a) for a in args)))
    if len(data.encode("utf-8")) > CALLBACK_DATA_LIMIT:
        raise CallbackDataError(f"callback data too long ({len(data)} bytes): {data!r}")
    return data


def decode_callback(data: str) -> tuple[str, str, tuple[int, ...]]:
    """Decode callback data into ``(action, token, args)``.

    Raises:
        CallbackDataError: if the payload is malformed.
    """
    parts = data.split(":")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise CallbackDataError(f"malformed callback data: {data!r}")
    action, token, raw_args = parts[0], parts[1], parts[2:]
    try:
        args = tuple(int(a) for a in raw_args)
    except ValueError:
        raise CallbackDataError(f"non-numeric callback args: {data!r}") from None
    return action, token, args


def results_keyboard(token: str, page: Page) -> InlineKeyboardMarkup:
    """Keyboard listing the results on ``page`` plus navigation and actions."""
    rows: list[list[InlineKeyboardButton]] = []

    for offset, (_, match) in enumerate(page.items):
        index = page.first_number - 1 + offset
        label = truncate_middle(f"{page.first_number + offset}. {match.name}", _BUTTON_LABEL_LIMIT)
        rows.append(
            [
                InlineKeyboardButton(
                    label, callback_data=encode_callback(ACTION_SELECT, token, index)
                )
            ]
        )

    nav: list[InlineKeyboardButton] = []
    if page.has_previous:
        nav.append(
            InlineKeyboardButton(
                "◀️ Prev",
                callback_data=encode_callback(ACTION_PAGE, token, page.page_index - 1),
            )
        )
    nav.append(
        InlineKeyboardButton(
            f"{page.page_index + 1}/{page.total_pages}",
            callback_data=encode_callback(ACTION_INFO, token, page.page_index),
        )
    )
    if page.has_next:
        nav.append(
            InlineKeyboardButton(
                "Next ▶️",
                callback_data=encode_callback(ACTION_PAGE, token, page.page_index + 1),
            )
        )
    rows.append(nav)

    rows.append(
        [
            InlineKeyboardButton(
                "🔄 New search", callback_data=encode_callback(ACTION_NEW_SEARCH, token)
            ),
            InlineKeyboardButton("✖️ Close", callback_data=encode_callback(ACTION_CLOSE, token)),
        ]
    )
    return InlineKeyboardMarkup(rows)


def detail_keyboard(token: str, index: int, page_index: int) -> InlineKeyboardMarkup:
    """Keyboard for a single match: download (soon), back and close."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "⬇️ Download (soon)",
                    callback_data=encode_callback(ACTION_DOWNLOAD, token, index),
                )
            ],
            [
                InlineKeyboardButton(
                    "⬅️ Back to results",
                    callback_data=encode_callback(ACTION_BACK, token, page_index),
                ),
                InlineKeyboardButton("✖️ Close", callback_data=encode_callback(ACTION_CLOSE, token)),
            ],
        ]
    )


def retry_keyboard() -> InlineKeyboardMarkup:
    """Keyboard shown when a search fails or returns nothing."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "🔄 Try again", callback_data=encode_callback(ACTION_NEW_SEARCH, "-")
                )
            ]
        ]
    )
