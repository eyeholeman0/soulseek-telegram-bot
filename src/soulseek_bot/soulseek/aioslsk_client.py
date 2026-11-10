"""Concrete :class:`SoulseekClient` built on the ``aioslsk`` library.

This is the only module that knows about ``aioslsk``. It translates between
aioslsk's objects and the domain's :class:`~soulseek_bot.models.Source` model,
and maps library exceptions onto the project's exception hierarchy so callers
never have to import ``aioslsk`` themselves.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

from aioslsk.client import SoulSeekClient
from aioslsk.events import TransferProgressEvent, TransferRemovedEvent
from aioslsk.exceptions import (
    AioSlskException,
    AuthenticationError,
    ConnectionFailedError,
    ListeningConnectionFailedError,
    NetworkError,
)
from aioslsk.protocol.primitives import AttributeKey, FileData
from aioslsk.search.model import SearchResult
from aioslsk.settings import (
    CredentialsSettings,
    ListeningSettings,
    NetworkSettings,
    ServerSettings,
    Settings,
    SharesSettings,
    UpnpSettings,
)
from aioslsk.transfer.state import TransferState

from soulseek_bot.exceptions import (
    SoulseekConnectionError,
    SoulseekDownloadError,
    SoulseekSearchError,
)
from soulseek_bot.models import DownloadProgress, DownloadState, Source

logger = logging.getLogger(__name__)

DEFAULT_SERVER_HOST = "server.slsknet.org"
DEFAULT_SERVER_PORT = 2416
DEFAULT_LISTEN_PORT = 60000
DEFAULT_OBFUSCATED_PORT = 60001

_SEARCH_POLL_INTERVAL = 0.5
"""How often (seconds) newly arrived search results are picked up and yielded."""


class AioSlskClient:
    """An async Soulseek connection with incremental search and download APIs.

    Args:
        username / password: Soulseek account credentials.
        server_host / server_port: Soulseek server to log in to.
        listen_port: TCP port peers connect back to when delivering search
            results and transfers. Both it and ``obfuscated_port`` must be
            reachable from the internet for full result delivery and downloads.
        upnp: ask the router to forward the listening ports automatically.
        download_dir: local directory finished downloads are saved into.
        share_dir: when set, this directory is shared back with Soulseek after
            login (reciprocity — some peers refuse downloaders who share
            nothing). Usually the same directory as ``download_dir``.
        engine_factory: test seam — returns an object shaped like
            ``aioslsk.client.SoulSeekClient``; the real one is built on demand.
    """

    def __init__(
        self,
        *,
        username: str,
        password: str,
        server_host: str = DEFAULT_SERVER_HOST,
        server_port: int = DEFAULT_SERVER_PORT,
        listen_port: int = DEFAULT_LISTEN_PORT,
        obfuscated_port: int = DEFAULT_OBFUSCATED_PORT,
        upnp: bool = False,
        download_dir: str = "downloads",
        share_dir: str | None = None,
        poll_interval: float = _SEARCH_POLL_INTERVAL,
        engine_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._username = username
        self._password = password
        self._server_host = server_host
        self._server_port = server_port
        self._listen_port = listen_port
        self._obfuscated_port = obfuscated_port
        self._upnp = upnp
        self._download_dir = download_dir
        self._share_dir = share_dir
        self._poll_interval = poll_interval
        self._engine_factory = engine_factory
        self._engine: Any | None = None
        self._connected = False

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        """Open the listening ports and log in to the Soulseek server.

        Raises:
            SoulseekConnectionError: on bad credentials, an unreachable
                listening port or network failure.
        """
        if self._connected:
            return

        engine = self._build_engine()
        self._engine = engine
        try:
            await engine.start()
            await engine.login()
        except AuthenticationError as exc:
            await self._safe_stop(engine)
            raise SoulseekConnectionError(
                "Soulseek login failed — check SOULSEEK_USERNAME / SOULSEEK_PASSWORD"
            ) from exc
        except ListeningConnectionFailedError as exc:
            await self._safe_stop(engine)
            raise SoulseekConnectionError(
                f"could not open Soulseek listening port {self._listen_port} — "
                f"is another process using it?"
            ) from exc
        except (ConnectionFailedError, NetworkError, AioSlskException) as exc:
            await self._safe_stop(engine)
            raise SoulseekConnectionError(f"could not reach the Soulseek server: {exc}") from exc
        except Exception:
            await self._safe_stop(engine)
            raise

        self._connected = True
        logger.info(
            "Connected to Soulseek as %s (listening on %d/%d)",
            self._username,
            self._listen_port,
            self._obfuscated_port,
        )
        if self._share_dir is not None:
            await self._setup_sharing(engine)

    async def _setup_sharing(self, engine: Any) -> None:
        """Share ``share_dir`` back with the network (best effort).

        Sharing is reciprocity, not a download prerequisite — a failure here
        must never break the connection.
        """
        try:
            engine.shares.add_shared_directory(self._share_dir)
            await engine.shares.scan()
            dir_count, file_count = engine.shares.get_stats()
            logger.info(
                "Sharing %s with Soulseek: %d file(s) in %d folder(s)",
                self._share_dir,
                file_count,
                dir_count,
            )
        except Exception:
            logger.warning(
                "Could not share %s with Soulseek — continuing unshared",
                self._share_dir,
                exc_info=True,
            )

    async def disconnect(self) -> None:
        """Log out and close all connections. Safe to call twice."""
        engine, self._engine = self._engine, None
        self._connected = False
        if engine is not None:
            await self._safe_stop(engine)

    async def _safe_stop(self, engine: Any) -> None:
        try:
            await engine.stop()
        except Exception:
            logger.debug("Ignoring error while stopping Soulseek client", exc_info=True)

    def _build_engine(self) -> Any:
        if self._engine_factory is not None:
            return self._engine_factory()
        settings = Settings(
            credentials=CredentialsSettings(username=self._username, password=self._password),
            network=NetworkSettings(
                server=ServerSettings(hostname=self._server_host, port=self._server_port),
                listening=ListeningSettings(
                    port=self._listen_port,
                    obfuscated_port=self._obfuscated_port,
                ),
                upnp=UpnpSettings(enabled=self._upnp),
            ),
            shares=SharesSettings(download=self._download_dir),
        )
        return SoulSeekClient(settings)

    async def _ensure_connected(self) -> None:
        """Connect lazily — a failed startup connection must not be fatal."""
        if not self._connected or self._engine is None:
            await self.connect()

    # ------------------------------------------------------------------
    # search
    # ------------------------------------------------------------------

    async def search(self, query: str, *, timeout: float) -> AsyncIterator[list[Source]]:
        """Yield batches of fresh results for ``query`` for up to ``timeout`` seconds."""
        await self._ensure_connected()
        engine = self._engine
        try:
            request = await engine.searches.search(query)
        except AioSlskException as exc:
            raise SoulseekSearchError(f"could not start the search: {exc}") from exc

        logger.info(
            "Soulseek search %r started (ticket %s)", query, getattr(request, "ticket", "?")
        )
        seen = 0
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        try:
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(self._poll_interval, remaining))
                results = request.results
                if len(results) > seen:
                    batch = _flatten_results(results[seen:])
                    seen = len(results)
                    if batch:
                        logger.debug("Search %r: %d new file(s)", query, len(batch))
                        yield batch
        finally:
            # stop accepting results for a finished/aborted search
            try:
                engine.searches.remove_request(request)
            except Exception:
                logger.debug("Could not remove search request", exc_info=True)
            logger.info("Soulseek search %r finished: %d file(s)", query, seen)

    # ------------------------------------------------------------------
    # downloads
    # ------------------------------------------------------------------

    async def download(self, user: str, filename: str) -> AsyncIterator[DownloadProgress]:
        """Download ``filename`` from ``user``, yielding progress reports.

        The iterator ends after the terminal report (COMPLETE / FAILED /
        ABORTED). If the caller stops iterating early (break, task
        cancellation), the transfer is aborted and the partial file removed.
        """
        await self._ensure_connected()
        engine = self._engine
        key = (user, filename)
        queue: asyncio.Queue[DownloadProgress] = asyncio.Queue()

        def _matches(transfer: Any) -> bool:
            return (transfer.username, transfer.remote_path) == key

        def _on_progress(event: Any) -> None:
            for transfer, _previous, snapshot in event.updates:
                if _matches(transfer):
                    queue.put_nowait(_to_download_progress(transfer, snapshot))

        def _on_removed(event: Any) -> None:
            transfer = event.transfer
            if _matches(transfer):
                queue.put_nowait(
                    DownloadProgress(
                        user, filename, DownloadState.ABORTED, error="transfer was removed"
                    )
                )

        engine.events.register(TransferProgressEvent, _on_progress)
        engine.events.register(TransferRemovedEvent, _on_removed)
        transfer: Any | None = None
        try:
            try:
                transfer = await engine.transfers.download(user, filename)
            except AioSlskException as exc:
                raise SoulseekDownloadError(f"could not start the download: {exc}") from exc

            logger.info("Soulseek download started: %r from %r", filename, user)
            yield DownloadProgress(user, filename, DownloadState.QUEUED)
            while True:
                progress = await queue.get()
                yield progress
                if progress.is_terminal:
                    logger.info(
                        "Soulseek download %r finished in state %s", filename, progress.state
                    )
                    return
        finally:
            engine.events.unregister(TransferProgressEvent, _on_progress)
            engine.events.unregister(TransferRemovedEvent, _on_removed)
            if transfer is not None and not _is_finalized(transfer):
                # The consumer stopped listening: kill the transfer without
                # awaiting (the task may itself be getting cancelled).
                _spawn_abort(engine, transfer)


def _is_finalized(transfer: Any) -> bool:
    try:
        return bool(transfer.is_finalized())
    except Exception:  # an unknown transfer state counts as unfinished
        return False


_BACKGROUND_TASKS: set[asyncio.Task[None]] = set()
"""Fire-and-forget abort tasks, kept alive until they finish."""


def _spawn_abort(engine: Any, transfer: Any) -> None:
    """Abort ``transfer`` in the background, swallowing every error."""

    async def _abort() -> None:
        try:
            await engine.transfers.abort(transfer)
        except Exception:
            logger.debug("Ignoring error while aborting transfer", exc_info=True)

    try:
        task = asyncio.create_task(_abort())
    except RuntimeError:  # no running loop (interpreter shutdown)
        logger.debug("Could not abort transfer: no running event loop")
        return
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)


_STATE_MAP: dict[Any, DownloadState] = {
    TransferState.UNSET: DownloadState.QUEUED,
    TransferState.VIRGIN: DownloadState.QUEUED,
    TransferState.QUEUED: DownloadState.QUEUED,
    TransferState.INITIALIZING: DownloadState.QUEUED,
    TransferState.INCOMPLETE: DownloadState.QUEUED,
    TransferState.PAUSED: DownloadState.QUEUED,
    TransferState.DOWNLOADING: DownloadState.TRANSFERRING,
    TransferState.UPLOADING: DownloadState.TRANSFERRING,
    TransferState.COMPLETE: DownloadState.COMPLETE,
    TransferState.FAILED: DownloadState.FAILED,
    TransferState.ABORTED: DownloadState.ABORTED,
}


def _to_download_progress(transfer: Any, snapshot: Any) -> DownloadProgress:
    """Translate an aioslsk transfer + progress snapshot into domain progress."""
    state = _STATE_MAP.get(snapshot.state, DownloadState.QUEUED)
    return DownloadProgress(
        user=transfer.username,
        filename=transfer.remote_path,
        state=state,
        total_bytes=transfer.filesize or 0,
        bytes_transferred=snapshot.bytes_transfered,
        speed_bps=snapshot.speed,
        place_in_queue=transfer.place_in_queue,
        local_path=transfer.local_path if state is DownloadState.COMPLETE else None,
        error=snapshot.fail_reason or snapshot.abort_reason,
    )


def _flatten_results(results: list[SearchResult]) -> list[Source]:
    """Convert freshly received peer replies into domain sources.

    Locked results (visible only to the peer's trusted users) are skipped:
    they cannot be downloaded anyway.
    """
    sources: list[Source] = []
    for result in results:
        for file_data in result.shared_items:
            sources.append(_to_source(result, file_data))
    return sources


def _to_source(result: SearchResult, file_data: FileData) -> Source:
    try:
        attributes = file_data.get_attribute_map()
    except Exception:  # a malformed attribute list must not kill the search
        attributes = {}
    return Source(
        user=result.username,
        filename=file_data.filename,
        size=file_data.filesize,
        queue_length=result.queue_size,
        slots_free=1 if result.has_free_slots else 0,
        bitrate=attributes.get(AttributeKey.BITRATE),
        duration=attributes.get(AttributeKey.DURATION),
        speed=result.avg_speed,
    )
