"""Search flow: text queries in, live results and inline navigation out.

The flow in one picture::

    user text ─▶ status message ─▶ (search runs in a background task,
                                    edits the status as results arrive)
                                 └─▶ final results page with buttons
    button taps ─▶ paging / detail view / close  (all via callback data)

The search itself never runs inline in the handler: a 25 second Soulseek
search must not block the whole bot, so it is dispatched with
``application.create_task`` and PTB keeps the task alive.
"""

from __future__ import annotations

import contextlib
import logging
import time

from telegram import Update
from telegram.ext import ContextTypes

from soulseek_bot.bot.formatting import (
    DENIED_TEXT,
    esc,
    format_download_complete,
    format_download_failed,
    format_download_progress,
    format_download_queued,
    format_download_sending,
    format_match_detail,
    format_no_results,
    format_results_page,
    format_search_failed,
    format_searching,
    human_size,
)
from soulseek_bot.bot.keyboards import (
    ACTION_BACK,
    ACTION_CLOSE,
    ACTION_DOWNLOAD,
    ACTION_INFO,
    ACTION_NEW_SEARCH,
    ACTION_PAGE,
    ACTION_SELECT,
    CallbackDataError,
    decode_callback,
    detail_keyboard,
    results_keyboard,
    retry_keyboard,
)
from soulseek_bot.bot.utils import (
    safe_answer_callback,
    safe_edit_message,
    safe_reply,
    safe_send_audio,
    safe_send_document,
)
from soulseek_bot.config import Settings
from soulseek_bot.exceptions import SearchNotFoundError, SoulseekError
from soulseek_bot.media import is_audio_filename, read_audio_info
from soulseek_bot.models import DownloadProgress, DownloadState
from soulseek_bot.services.access import AccessControl
from soulseek_bot.services.search_service import SearchService
from soulseek_bot.services.storage import prune_downloads
from soulseek_bot.soulseek.client import SoulseekClient

logger = logging.getLogger(__name__)

_STATUS_EDIT_INTERVAL = 3.0
"""Minimum seconds between live edits of the status message."""

_EXPIRED_TEXT = "This search has expired — please search again."


class SearchHandlers:
    """Holds the settings/services the search handlers need (dependency injection)."""

    def __init__(
        self,
        settings: Settings,
        service: SearchService,
        client: SoulseekClient,
        access: AccessControl,
    ) -> None:
        self._settings = settings
        self._service = service
        self._client = client
        self._access = access
        self._active_downloads: set[tuple[int, str, str]] = set()
        """In-flight downloads keyed by ``(owner_id, remote user, filename)``."""

    # ------------------------------------------------------------------
    # entry point: any text message is a search query
    # ------------------------------------------------------------------

    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Turn a text message into a new Soulseek search."""
        message = update.effective_message
        user = update.effective_user
        if message is None or user is None:
            return

        if not self._access.is_allowed(user.id):
            logger.info("Rejected user %s (not in allowlist)", user.id)
            await safe_reply(message, DENIED_TEXT)
            return

        query = (message.text or "").strip()
        if len(query) < self._settings.search_min_length:
            await safe_reply(
                message,
                f"Please type at least {self._settings.search_min_length} characters — "
                f"for example: <code>daft punk discovery flac</code>",
            )
            return
        if len(query) > self._settings.search_max_length:
            await safe_reply(
                message,
                f"Queries are limited to {self._settings.search_max_length} characters. "
                f"Try a shorter, more focused search.",
            )
            return

        session = self._service.create_session(query, user.id)
        status = await safe_reply(message, format_searching(query, 0))
        if status is None:  # Telegram refused the reply; nothing to update later
            return

        logger.info("Search %r (%s) started for user %s", query, session.token, user.id)
        context.application.create_task(
            self._run_search(session.token, status),
            name=f"search:{session.token}",
        )

    # ------------------------------------------------------------------
    # the background search
    # ------------------------------------------------------------------

    async def _run_search(self, token: str, status_message) -> None:
        """Collect Soulseek results, keeping the status message up to date.

        Collection stops as soon as the ``max_results`` unique-file cap is
        reached — the user then sees the results immediately instead of
        waiting out the search timeout. Closing the generator (``aclosing``)
        tells the client to stop the underlying Soulseek search.
        """
        session = self._service.get_session(token)
        query = session.query
        last_edit = time.monotonic()
        try:
            async with contextlib.aclosing(
                self._client.search(query, timeout=self._settings.search_timeout)
            ) as batches:
                async for batch in batches:
                    self._service.add_sources(token, batch)
                    if session.is_full:
                        logger.info(
                            "Search %r reached the %d-result limit — stopping early",
                            token,
                            session.max_results,
                        )
                        break
                    now = time.monotonic()
                    if now - last_edit >= _STATUS_EDIT_INTERVAL:
                        last_edit = now
                        await safe_edit_message(
                            status_message, format_searching(query, len(session.matches))
                        )
        except SoulseekError as exc:
            logger.warning("Search %r failed: %s", token, exc)
            await safe_edit_message(status_message, format_search_failed(query, str(exc)))
            return
        except Exception:
            logger.exception("Search %r crashed", token)
            await safe_edit_message(status_message, format_search_failed(query))
            return

        if session.is_empty:
            await safe_edit_message(
                status_message,
                format_no_results(query),
                reply_markup=retry_keyboard(),
            )
            return

        _, page = self._service.get_page(token, 0)
        await safe_edit_message(
            status_message,
            format_results_page(session, page),
            reply_markup=results_keyboard(token, page),
        )

    # ------------------------------------------------------------------
    # button taps
    # ------------------------------------------------------------------

    async def on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Route every inline-button tap to its action."""
        query = update.callback_query
        if query is None:
            return

        try:
            action, token, args = decode_callback(query.data or "")
        except CallbackDataError:
            logger.warning("Ignoring malformed callback data: %r", query.data)
            await safe_answer_callback(query, "That button is invalid.", show_alert=True)
            return

        if update.effective_user is None or not self._access.is_allowed(update.effective_user.id):
            await safe_answer_callback(query, "This bot is private.", show_alert=True)
            return
        owner_id = update.effective_user.id

        try:
            if action == ACTION_SELECT:
                await self._show_detail(query, token, args)
            elif action in (ACTION_PAGE, ACTION_BACK):
                await self._show_page(query, token, args)
            elif action == ACTION_INFO:
                await self._show_page_info(query, token, args)
            elif action == ACTION_DOWNLOAD:
                await self._start_download(query, token, args, context, owner_id)
            elif action == ACTION_NEW_SEARCH:
                await self._prompt_new_search(query)
            elif action == ACTION_CLOSE:
                await self._close(query)
            else:
                await safe_answer_callback(query, "Unknown action.", show_alert=True)
        except SearchNotFoundError:
            await safe_answer_callback(query, _EXPIRED_TEXT, show_alert=True)
        except Exception:
            logger.exception("Failed to handle callback %r", query.data)
            await safe_answer_callback(
                query, "Something went wrong — please try again.", show_alert=True
            )

    async def _show_detail(self, query, token: str, args: tuple[int, ...]) -> None:
        if not args:
            raise SearchNotFoundError("missing result index")
        _, match = self._service.get_match(token, args[0])
        page_index = args[1] if len(args) > 1 else 0
        await safe_edit_message(
            query,
            format_match_detail(match),
            reply_markup=detail_keyboard(token, args[0], page_index),
        )
        await safe_answer_callback(query)

    async def _show_page(self, query, token: str, args: tuple[int, ...]) -> None:
        session, page = self._service.get_page(token, args[0] if args else 0)
        await safe_edit_message(
            query,
            format_results_page(session, page),
            reply_markup=results_keyboard(token, page),
        )
        await safe_answer_callback(query)

    async def _show_page_info(self, query, token: str, args: tuple[int, ...]) -> None:
        _, page = self._service.get_page(token, args[0] if args else 0)
        await safe_answer_callback(query, f"Page {page.page_index + 1} of {page.total_pages}")

    # ------------------------------------------------------------------
    # downloads
    # ------------------------------------------------------------------

    async def _start_download(
        self,
        query,
        token: str,
        args: tuple[int, ...],
        context: ContextTypes.DEFAULT_TYPE,
        owner_id: int,
    ) -> None:
        """Validate the tap and kick off the download in the background."""
        if not args:
            raise SearchNotFoundError("missing result index")
        _, match = self._service.get_match(token, args[0])
        source = match.best_source

        if match.size > self._settings.max_upload_bytes:
            # Alerts are plain text — no HTML formatter here.
            await safe_answer_callback(
                query,
                f"{match.name} is {human_size(match.size)} — over the "
                f"{human_size(self._settings.max_upload_bytes)} send limit.",
                show_alert=True,
            )
            return

        key = (owner_id, source.user, source.filename)
        if key in self._active_downloads:
            await safe_answer_callback(
                query, "This file is already being downloaded.", show_alert=True
            )
            return

        message = query.message
        status = None
        if message is not None:
            status = await safe_reply(
                message, format_download_queued(match.name, source.user, match.size)
            )
        await safe_answer_callback(query, "⬇️ Download started")

        self._active_downloads.add(key)
        context.application.create_task(
            self._run_download(match, source, status, key),
            name=f"download:{token}:{args[0]}",
        )

    async def _run_download(self, match, source, status_message, key) -> None:
        """Follow the Soulseek transfer, then hand the file to Telegram."""
        name = match.name

        async def update_status(text: str) -> None:
            if status_message is not None:
                await safe_edit_message(status_message, text)

        last_edit = time.monotonic()
        final: DownloadProgress | None = None
        try:
            async for progress in self._client.download(source.user, source.filename):
                final = progress
                if progress.is_terminal:
                    break
                now = time.monotonic()
                if now - last_edit >= _STATUS_EDIT_INTERVAL:
                    last_edit = now
                    await update_status(
                        format_download_progress(name, progress, expected_size=match.size)
                    )
        except SoulseekError as exc:
            logger.warning("Download %r failed: %s", name, exc)
            await update_status(format_download_failed(name, str(exc)))
            return
        except Exception:
            logger.exception("Download %r crashed", name)
            await update_status(format_download_failed(name))
            return
        finally:
            self._active_downloads.discard(key)

        if final is not None and final.state is DownloadState.COMPLETE and final.local_path:
            await self._deliver_file(match, final, status_message, update_status)
            return

        reason = final.error if final else None
        if final is not None and final.state is DownloadState.ABORTED:
            reason = reason or "the download was cancelled"
        await update_status(format_download_failed(name, reason))

    async def _deliver_file(
        self, match, final: DownloadProgress, status_message, update_status
    ) -> None:
        """Hand the finished file to Telegram and tidy up.

        Music goes out as a Telegram **audio** message so players show title,
        artist, cover and duration — mirrored from the tags inside the file,
        which is uploaded byte-for-byte with every embedded field (including
        lyrics) preserved. Anything else goes as a document.
        """
        name = match.name
        await update_status(format_download_sending(name))

        sent = None
        if status_message is not None:
            caption = f"⬇️ <b>{esc(name)}</b> • {human_size(match.size)}"
            if is_audio_filename(name):
                sent = await safe_send_audio(
                    status_message,
                    final.local_path,
                    filename=match.name,
                    caption=caption,
                    track=read_audio_info(final.local_path),
                )
            else:
                sent = await safe_send_document(
                    status_message,
                    final.local_path,
                    filename=match.name,
                    caption=caption,
                )

        if sent is None:
            await update_status(format_download_failed(name, "Telegram refused the file upload"))
            return

        await update_status(format_download_complete(name))
        # Free disk budget; deleted files also leave the Soulseek share.
        prune_downloads(self._settings.downloads_dir, self._settings.download_retention_bytes)

    async def _prompt_new_search(self, query) -> None:
        await safe_edit_message(
            query,
            "🔎 <b>Ready for a new search.</b>\n\nJust type what you are looking for, "
            "e.g. <code>radiohead in rainbows flac</code>.",
        )
        await safe_answer_callback(query)

    async def _close(self, query) -> None:
        await safe_edit_message(query, "✖️ <b>Search closed.</b> Send a message to search again.")
        await safe_answer_callback(query)
