"""Application configuration loaded from ``.env`` and the process environment.

Usage::

    settings = load_settings()
    settings.telegram_bot_token  # validated str

All validation problems are collected and reported together in a single
:class:`~soulseek_bot.exceptions.ConfigurationError`, so operators can fix
their ``.env`` in one pass instead of playing whack-a-mole.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from soulseek_bot.exceptions import ConfigurationError

logger = logging.getLogger(__name__)

DEFAULT_ENV_FILE = ".env"

VALID_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"})

DEFAULT_SEARCH_TIMEOUT = 25.0
DEFAULT_RESULTS_PER_PAGE = 5
DEFAULT_MAX_RESULTS = 200
DEFAULT_SEARCH_MIN_LENGTH = 3
DEFAULT_SEARCH_MAX_LENGTH = 100
DEFAULT_SOULSEEK_HOST = "server.slsknet.org"
DEFAULT_SOULSEEK_PORT = 2416
DEFAULT_SOULSEEK_LISTEN_PORT = 60000
DEFAULT_SOULSEEK_OBFUSCATED_PORT = 60001


@dataclass(frozen=True, slots=True)
class Settings:
    """Immutable, validated application settings."""

    telegram_bot_token: str
    soulseek_username: str
    soulseek_password: str
    soulseek_host: str = DEFAULT_SOULSEEK_HOST
    soulseek_port: int = DEFAULT_SOULSEEK_PORT
    soulseek_listen_port: int = DEFAULT_SOULSEEK_LISTEN_PORT
    soulseek_obfuscated_port: int = DEFAULT_SOULSEEK_OBFUSCATED_PORT
    soulseek_upnp: bool = False
    search_timeout: float = DEFAULT_SEARCH_TIMEOUT
    results_per_page: int = DEFAULT_RESULTS_PER_PAGE
    max_results: int = DEFAULT_MAX_RESULTS
    search_min_length: int = DEFAULT_SEARCH_MIN_LENGTH
    search_max_length: int = DEFAULT_SEARCH_MAX_LENGTH
    allowed_user_ids: frozenset[int] = field(default_factory=frozenset)
    log_level: str = "INFO"

    @property
    def is_restricted(self) -> bool:
        """True when the bot only serves an allowlist of users."""
        return bool(self.allowed_user_ids)

    def is_allowed(self, user_id: int) -> bool:
        """Return whether ``user_id`` may use the bot."""
        return not self.is_restricted or user_id in self.allowed_user_ids


def load_settings(env_file: str | Path = DEFAULT_ENV_FILE) -> Settings:
    """Load settings from ``env_file`` (if present) and the process environment.

    Args:
        env_file: Path to a dotenv file. Missing files are ignored; values
            already present in the real environment take precedence.

    Returns:
        A validated :class:`Settings` instance.

    Raises:
        ConfigurationError: if any required value is missing or invalid. The
            message contains one bullet per problem.
    """
    path = Path(env_file)
    if path.is_file():
        load_dotenv(path, override=False)
    else:
        logger.debug("Env file %s not found; using process environment only", path)

    errors: list[str] = []

    token = _require("TELEGRAM_BOT_TOKEN", errors, hint="create a bot with @BotFather")
    if token and ":" not in token:
        errors.append(
            "TELEGRAM_BOT_TOKEN looks invalid: expected '<numeric id>:<secret>' from @BotFather."
        )

    _require("SOULSEEK_USERNAME", errors, hint="register at https://www.slsknet.org")
    _require("SOULSEEK_PASSWORD", errors, hint="register at https://www.slsknet.org")

    search_timeout = _parse_float(
        "SEARCH_TIMEOUT", DEFAULT_SEARCH_TIMEOUT, errors, minimum=1.0, maximum=300.0
    )
    results_per_page = _parse_int(
        "RESULTS_PER_PAGE", DEFAULT_RESULTS_PER_PAGE, errors, minimum=1, maximum=10
    )
    max_results = _parse_int("MAX_RESULTS", DEFAULT_MAX_RESULTS, errors, minimum=10, maximum=1000)
    search_min_length = _parse_int(
        "SEARCH_MIN_LENGTH", DEFAULT_SEARCH_MIN_LENGTH, errors, minimum=1, maximum=20
    )
    search_max_length = _parse_int(
        "SEARCH_MAX_LENGTH", DEFAULT_SEARCH_MAX_LENGTH, errors, minimum=10, maximum=200
    )
    if search_min_length > search_max_length:
        errors.append(
            f"SEARCH_MIN_LENGTH ({search_min_length}) must not exceed "
            f"SEARCH_MAX_LENGTH ({search_max_length})."
        )

    soulseek_port = _parse_int(
        "SOULSEEK_PORT", DEFAULT_SOULSEEK_PORT, errors, minimum=1, maximum=65535
    )
    listen_port = _parse_int(
        "SOULSEEK_LISTEN_PORT", DEFAULT_SOULSEEK_LISTEN_PORT, errors, minimum=1, maximum=65535
    )
    obfuscated_port = _parse_int(
        "SOULSEEK_OBFUSCATED_PORT",
        DEFAULT_SOULSEEK_OBFUSCATED_PORT,
        errors,
        minimum=1,
        maximum=65535,
    )
    soulseek_upnp = _parse_bool("SOULSEEK_UPNP", False, errors)

    allowed_user_ids = _parse_user_ids(os.environ.get("TELEGRAM_ALLOWED_USER_IDS", ""), errors)

    log_level = os.environ.get("LOG_LEVEL", "INFO").strip().upper() or "INFO"
    if log_level not in VALID_LOG_LEVELS:
        errors.append(f"LOG_LEVEL must be one of {sorted(VALID_LOG_LEVELS)}, got {log_level!r}.")

    if errors:
        raise ConfigurationError("\n".join(f"- {e}" for e in errors))

    return Settings(
        telegram_bot_token=token,
        soulseek_username=os.environ.get("SOULSEEK_USERNAME", "").strip(),
        soulseek_password=os.environ.get("SOULSEEK_PASSWORD", ""),
        soulseek_host=os.environ.get("SOULSEEK_HOST", DEFAULT_SOULSEEK_HOST).strip()
        or DEFAULT_SOULSEEK_HOST,
        soulseek_port=soulseek_port,
        soulseek_listen_port=listen_port,
        soulseek_obfuscated_port=obfuscated_port,
        soulseek_upnp=soulseek_upnp,
        search_timeout=search_timeout,
        results_per_page=results_per_page,
        max_results=max_results,
        search_min_length=search_min_length,
        search_max_length=search_max_length,
        allowed_user_ids=allowed_user_ids,
        log_level=log_level,
    )


# ---------------------------------------------------------------------------
# parsing helpers (they append to ``errors`` instead of raising immediately)
# ---------------------------------------------------------------------------


def _require(name: str, errors: list[str], *, hint: str = "") -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        suffix = f" ({hint})" if hint else ""
        errors.append(f"{name} is required{suffix}.")
    return value


def _parse_float(
    name: str,
    default: float,
    errors: list[str],
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        errors.append(f"{name} must be a number, got {raw!r}.")
        return default
    if minimum is not None and value < minimum:
        errors.append(f"{name} must be >= {minimum}, got {value}.")
    if maximum is not None and value > maximum:
        errors.append(f"{name} must be <= {maximum}, got {value}.")
    return value


def _parse_int(
    name: str,
    default: int,
    errors: list[str],
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        errors.append(f"{name} must be an integer, got {raw!r}.")
        return default
    if minimum is not None and value < minimum:
        errors.append(f"{name} must be >= {minimum}, got {value}.")
    if maximum is not None and value > maximum:
        errors.append(f"{name} must be <= {maximum}, got {value}.")
    return value


def _parse_bool(name: str, default: bool, errors: list[str]) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    errors.append(f"{name} must be a boolean (true/false/1/0/yes/no/on/off), got {raw!r}.")
    return default


def _parse_user_ids(raw: str, errors: list[str]) -> frozenset[int]:
    """Parse ``"123, 456"`` into a frozenset of ints, collecting bad entries."""
    if not raw.strip():
        return frozenset()
    ids: set[int] = set()
    for chunk in raw.split(","):
        piece = chunk.strip()
        if not piece:
            continue
        try:
            ids.add(int(piece))
        except ValueError:
            errors.append(
                f"TELEGRAM_ALLOWED_USER_IDS entries must be numeric user IDs, got {piece!r}."
            )
    return frozenset(ids)
