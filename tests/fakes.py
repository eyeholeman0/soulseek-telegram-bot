"""Hand-rolled fakes for tests: no network, no Telegram, no Soulseek.

They implement only the surface our code touches, which keeps tests fast and
makes accidental API creep visible immediately.
"""

from __future__ import annotations

import asyncio
from typing import Any

from soulseek_bot.models import DownloadProgress, Source

# ---------------------------------------------------------------------------
# domain helpers
# ---------------------------------------------------------------------------


def make_source(
    user: str = "alice",
    filename: str = "/music/artist/album/01 - song.mp3",
    size: int = 5_000_000,
    **kwargs: Any,
) -> Source:
    return Source(user=user, filename=filename, size=size, **kwargs)


def make_sources(*specs: tuple[str, str, int]) -> list[Source]:
    """Build sources from ``(user, filename, size)`` triples."""
    return [make_source(user=u, filename=f, size=s) for u, f, s in specs]


# ---------------------------------------------------------------------------
# soulseek
# ---------------------------------------------------------------------------


class FakeSoulseekClient:
    """A :class:`SoulseekClient` that replays canned result batches and downloads."""

    def __init__(
        self,
        batches: list[list[Source]] | None = None,
        error: Exception | None = None,
        download_progress: list[DownloadProgress] | None = None,
    ) -> None:
        self.batches = batches or []
        self.error = error
        self.download_progress = download_progress or []
        self.searches: list[tuple[str, float]] = []
        self.yielded: list[list[Source]] = []
        """Batches actually handed to the consumer (early exit yields fewer)."""
        self.downloads: list[tuple[str, str]] = []
        self.connect_calls = 0
        self.disconnect_calls = 0
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        self.connect_calls += 1
        self._connected = True

    async def disconnect(self) -> None:
        self.disconnect_calls += 1
        self._connected = False

    async def search(self, query: str, *, timeout: float):
        self.searches.append((query, timeout))
        if self.error is not None:
            raise self.error
        for batch in self.batches:
            self.yielded.append(batch)
            yield batch

    async def download(self, user: str, filename: str):
        self.downloads.append((user, filename))
        if self.error is not None:
            raise self.error
        for progress in self.download_progress:
            yield progress


# ---------------------------------------------------------------------------
# telegram
# ---------------------------------------------------------------------------


class FakeUser:
    def __init__(self, user_id: int = 1, first_name: str = "Tester") -> None:
        self.id = user_id
        self.first_name = first_name


class FakeMessage:
    """Records replies and edits instead of calling the Telegram API."""

    audio_error: Exception | None = None
    """When set (by a test), ``reply_audio`` raises it — for fallback tests."""

    def __init__(self, text: str = "", chat_id: int = 100) -> None:
        self.text = text
        self.chat_id = chat_id
        self.replies: list[FakeMessage] = []
        self.edits: list[tuple[str, dict[str, Any]]] = []

    async def reply_text(self, text: str, **kwargs: Any) -> FakeMessage:
        message = FakeMessage(text=text, chat_id=self.chat_id)
        self.replies.append(message)
        return message

    async def reply_document(self, document: Any = None, **kwargs: Any) -> FakeMessage:
        message = FakeMessage(text="[document]", chat_id=self.chat_id)
        message.document = document
        message.document_bytes = getattr(document, "input_file_content", None)
        message.document_kwargs = kwargs
        self.replies.append(message)
        return message

    async def reply_audio(self, audio: Any = None, **kwargs: Any) -> FakeMessage:
        if FakeMessage.audio_error is not None:
            raise FakeMessage.audio_error
        message = FakeMessage(text="[audio]", chat_id=self.chat_id)
        message.audio = audio
        message.audio_bytes = getattr(audio, "input_file_content", None)
        message.audio_kwargs = kwargs
        self.replies.append(message)
        return message

    async def edit_text(self, text: str, **kwargs: Any) -> None:
        self.edits.append((text, kwargs))

    @property
    def last_reply_text(self) -> str:
        return self.replies[-1].text if self.replies else ""

    @property
    def last_edit_text(self) -> str:
        return self.edits[-1][0] if self.edits else ""


class FakeCallbackQuery:
    def __init__(self, data: str, message: FakeMessage | None = None) -> None:
        self.data = data
        self.message = message or FakeMessage()
        self.answers: list[tuple[str | None, dict[str, Any]]] = []
        self.edits: list[tuple[str, dict[str, Any]]] = []

    async def answer(self, text: str | None = None, **kwargs: Any) -> None:
        self.answers.append((text, kwargs))

    async def edit_message_text(self, text: str, **kwargs: Any) -> None:
        self.edits.append((text, kwargs))

    @property
    def last_edit_text(self) -> str:
        return self.edits[-1][0] if self.edits else ""


class FakeUpdate:
    def __init__(
        self,
        *,
        message: FakeMessage | None = None,
        callback_query: FakeCallbackQuery | None = None,
        user_id: int = 1,
    ) -> None:
        self.message = message
        self.callback_query = callback_query
        self.effective_user = FakeUser(user_id)
        self.effective_message = (
            message if message is not None else (callback_query.message if callback_query else None)
        )


class FakeApplication:
    """Collects background tasks so tests can await them deterministically."""

    def __init__(self) -> None:
        self.tasks: list[asyncio.Task[Any]] = []

    def create_task(self, coroutine, name: str | None = None) -> asyncio.Task[Any]:
        task = asyncio.create_task(coroutine, name=name)
        self.tasks.append(task)
        return task

    async def run_pending(self) -> None:
        if self.tasks:
            await asyncio.gather(*self.tasks)


class FakeContext:
    def __init__(self) -> None:
        self.application = FakeApplication()
        self.bot: Any = None


class FakeBot:
    """Minimal stand-in for ``telegram.Bot``: resolves @usernames via a table."""

    def __init__(self, chats: dict[str, int] | None = None) -> None:
        self.chats = chats or {}

    async def get_chat(self, chat_id: str | int) -> FakeUser:
        try:
            return FakeUser(self.chats[str(chat_id)])
        except KeyError:
            raise LookupError(f"no chat {chat_id!r}") from None


def make_text_update(text: str, user_id: int = 1) -> tuple[FakeUpdate, FakeMessage]:
    message = FakeMessage(text=text)
    return FakeUpdate(message=message, user_id=user_id), message


def make_callback_update(data: str, user_id: int = 1) -> tuple[FakeUpdate, FakeCallbackQuery]:
    query = FakeCallbackQuery(data=data)
    return FakeUpdate(callback_query=query, user_id=user_id), query
