"""Application factory and entry point.

``build_application`` wires the bot together from already-constructed
dependencies, which keeps it fully testable without network access.
``main`` is the real entry point used by ``python -m soulseek_bot``.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from telegram.constants import UpdateType
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from soulseek_bot.bot.handlers import errors as error_handlers
from soulseek_bot.bot.handlers.search import SearchHandlers
from soulseek_bot.bot.handlers.start import cmd_help, cmd_start, cmd_unknown
from soulseek_bot.config import Settings, load_settings
from soulseek_bot.exceptions import ConfigurationError, SoulseekError
from soulseek_bot.services.search_service import SearchService
from soulseek_bot.services.store import SessionStore
from soulseek_bot.soulseek.aioslsk_client import AioSlskClient
from soulseek_bot.soulseek.client import SoulseekClient

logger = logging.getLogger(__name__)

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"


def build_application(settings: Settings, client: SoulseekClient) -> Application:
    """Build the fully wired Telegram ``Application`` (no network I/O here)."""
    service = SearchService(
        SessionStore(),
        results_per_page=settings.results_per_page,
        max_results=settings.max_results,
    )
    search_handlers = SearchHandlers(settings, service, client)

    builder = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .post_init(_post_init(client))
        .post_shutdown(_post_shutdown(client))
    )
    if settings.telegram_api_base_url:
        # Local Bot API server: lifts the upload limit to 2000 MB.
        builder.base_url(settings.telegram_api_base_url)
    app = builder.build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, search_handlers.on_text))
    app.add_handler(CallbackQueryHandler(search_handlers.on_callback))
    app.add_handler(MessageHandler(filters.COMMAND, cmd_unknown))
    app.add_error_handler(error_handlers.on_error)
    return app


def _post_init(client: SoulseekClient):
    """Connect to Soulseek when the bot starts; degrade gracefully if it can't."""

    async def post_init(application: Application) -> None:
        logger.info("Connecting to Soulseek…")
        try:
            await client.connect()
            logger.info("Connected to Soulseek")
        except SoulseekError as exc:
            # Not fatal: the bot runs and reconnects lazily before each search.
            logger.warning(
                "Could not connect to Soulseek at startup (%s) — will retry before each search",
                exc,
            )

    return post_init


def _post_shutdown(client: SoulseekClient):
    """Disconnect from Soulseek when the bot stops."""

    async def post_shutdown(application: Application) -> None:
        logger.info("Disconnecting from Soulseek…")
        try:
            await client.disconnect()
        except Exception:
            logger.exception("Error while disconnecting from Soulseek")

    return post_shutdown


def configure_logging(level: str) -> None:
    """Set up sane, single-line logging for console / container output."""
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format=LOG_FORMAT,
        stream=sys.stdout,
    )
    # PTB is chatty at DEBUG; keep our logs readable unless asked otherwise.
    if level != "DEBUG":
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("apscheduler").setLevel(logging.WARNING)


def main() -> None:
    """Load configuration, build the bot and run it with long polling."""
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"Invalid configuration:\n{exc}", file=sys.stderr)
        print("\nSee .env.example for the full list of settings.", file=sys.stderr)
        raise SystemExit(2) from exc

    configure_logging(settings.log_level)
    logger.info("Log level: %s", settings.log_level)

    Path(settings.downloads_dir).mkdir(parents=True, exist_ok=True)
    logger.info("Downloads directory: %s", settings.downloads_dir)

    client = AioSlskClient(
        username=settings.soulseek_username,
        password=settings.soulseek_password,
        server_host=settings.soulseek_host,
        server_port=settings.soulseek_port,
        listen_port=settings.soulseek_listen_port,
        obfuscated_port=settings.soulseek_obfuscated_port,
        upnp=settings.soulseek_upnp,
        download_dir=settings.downloads_dir,
        share_dir=settings.downloads_dir if settings.share_downloads else None,
    )
    app = build_application(settings, client)

    logger.info("Starting bot (long polling)…")
    app.run_polling(
        allowed_updates=[UpdateType.MESSAGE, UpdateType.CALLBACK_QUERY],
        drop_pending_updates=False,
    )
