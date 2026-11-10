"""Exception hierarchy for the Soulseek Telegram bot.

Every error raised intentionally by this project derives from
:class:`SoulseekBotError`, so callers can catch one base class and let
unexpected errors (bugs) propagate loudly.
"""

from __future__ import annotations


class SoulseekBotError(Exception):
    """Base class for all errors raised by this project."""


class ConfigurationError(SoulseekBotError):
    """Raised when configuration is missing or invalid.

    The message lists every problem found, one per line.
    """


class SoulseekError(SoulseekBotError):
    """Base class for Soulseek client errors."""


class SoulseekConnectionError(SoulseekError):
    """Raised when the Soulseek connection cannot be established or is lost."""


class SoulseekSearchError(SoulseekError):
    """Raised when a Soulseek search fails to start or aborts early."""


class SoulseekDownloadError(SoulseekError):
    """Raised when a Soulseek download cannot be started or aborts early."""


class SearchNotFoundError(SoulseekBotError):
    """Raised when a search session token is unknown or has expired."""
