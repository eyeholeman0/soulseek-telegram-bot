"""Domain models: search sources, aggregated matches, sessions and paging.

These models are deliberately transport-agnostic — they know nothing about
Telegram or the Soulseek wire protocol, which makes them easy to unit-test.
"""

from __future__ import annotations

import enum
import math
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Source:
    """One file offered by a single Soulseek user."""

    user: str
    filename: str
    """Full remote path exactly as advertised by the peer (separators vary)."""
    size: int
    queue_length: int | None = None
    slots_free: int | None = None
    bitrate: int | None = None
    duration: int | None = None
    speed: int | None = None

    @property
    def normalized_path(self) -> str:
        """Full path with normalized separators and case, for grouping."""
        return self.filename.replace("\\", "/").strip().lower()

    @property
    def path(self) -> str:
        """Directory part of the remote path (``""`` for a bare filename)."""
        parent, sep, _ = self.filename.replace("\\", "/").rpartition("/")
        return parent if sep else ""

    @property
    def basename(self) -> str:
        """Filename without directories."""
        return self.filename.replace("\\", "/").rsplit("/", 1)[-1]

    @property
    def extension(self) -> str:
        """Lowercased file extension without the dot (``""`` if none)."""
        name = self.basename
        if "." not in name[1:]:
            return ""
        return name.rsplit(".", 1)[-1].lower()


@dataclass(frozen=True, slots=True)
class FileMatch:
    """A unique file aggregated from one or more :class:`Source` offers."""

    name: str
    path: str
    size: int
    sources: tuple[Source, ...]

    @property
    def user_count(self) -> int:
        return len(self.sources)

    @property
    def best_source(self) -> Source:
        """The most promising source: free slot first, then shortest queue."""
        return min(self.sources, key=_source_rank)

    @property
    def extension(self) -> str:
        return self.sources[0].extension if self.sources else ""

    @property
    def bitrate(self) -> int | None:
        """Bitrate advertised by any source (best source first), or ``None``.

        Peers send wildly different metadata for the same file — one client
        reports the bitrate while another sends no attributes at all — so the
        value is looked up across all sources, not just the best one.
        """
        return next((s.bitrate for s in self.sources if s.bitrate), None)

    @property
    def duration(self) -> int | None:
        """Play duration advertised by any source (best source first)."""
        return next((s.duration for s in self.sources if s.duration is not None), None)


def _source_rank(source: Source) -> tuple[int, int, int]:
    """Sort key putting the most attractive source first."""
    no_free_slot = 0 if source.slots_free else 1
    queue = source.queue_length if source.queue_length is not None else 1_000_000
    speed = source.speed or 0
    return (no_free_slot, queue, -speed)


class DownloadState(enum.Enum):
    """Coarse lifecycle of one file download, as shown to the user."""

    QUEUED = "queued"
    """Waiting for the remote user to start sending (their queue / slots)."""
    TRANSFERRING = "transferring"
    """Bytes are actively flowing."""
    COMPLETE = "complete"
    """The file is fully on disk."""
    FAILED = "failed"
    """The download could not be completed (see the progress error text)."""
    ABORTED = "aborted"
    """The download was cancelled before it finished."""

    @property
    def is_terminal(self) -> bool:
        """True for states after which no further progress will arrive."""
        return self in (DownloadState.COMPLETE, DownloadState.FAILED, DownloadState.ABORTED)


@dataclass(frozen=True, slots=True)
class DownloadProgress:
    """One progress report for a single file download."""

    user: str
    filename: str
    state: DownloadState
    total_bytes: int = 0
    bytes_transferred: int = 0
    speed_bps: float = 0.0
    place_in_queue: int | None = None
    local_path: str | None = None
    error: str | None = None

    @property
    def is_terminal(self) -> bool:
        return self.state.is_terminal

    @property
    def fraction(self) -> float | None:
        """Completion in ``[0.0, 1.0]``, or ``None`` when the size is unknown."""
        if self.total_bytes <= 0:
            return None
        return min(self.bytes_transferred / self.total_bytes, 1.0)


def aggregate_sources(sources: Iterable[Source]) -> list[FileMatch]:
    """Group duplicate offers of the same file and rank the resulting matches.

    Offers match when their basename, size and directory path all agree
    (compared case-insensitively with normalized separators). Matches are
    ranked by number of users sharing them, then by name.
    """
    groups: dict[tuple[str, int, str], list[Source]] = {}
    for source in sources:
        key = (source.basename.lower(), source.size, source.path.replace("\\", "/").lower())
        groups.setdefault(key, []).append(source)

    matches = [
        FileMatch(
            name=items[0].basename,
            path=items[0].path,
            size=size,
            sources=tuple(sorted(items, key=_source_rank)),
        )
        for (_, size, _), items in groups.items()
    ]
    matches.sort(key=lambda m: (-m.user_count, m.name.lower(), m.size))
    return matches


def new_session_token() -> str:
    """Return a short, URL-safe token used in Telegram callback data."""
    return uuid.uuid4().hex[:8]


@dataclass(slots=True)
class SearchSession:
    """State of one user's search: query, collected sources and matches."""

    token: str
    query: str
    owner_id: int
    max_results: int = 200
    sources: list[Source] = field(default_factory=list)
    matches: list[FileMatch] = field(default_factory=list)
    created_at: float = field(default_factory=time.monotonic)

    def add_sources(self, sources: Iterable[Source]) -> None:
        """Add new offers and re-aggregate; keeps at most ``max_results`` matches."""
        self.sources.extend(sources)
        self.matches = aggregate_sources(self.sources)[: self.max_results]

    @property
    def is_empty(self) -> bool:
        return not self.matches

    @property
    def is_full(self) -> bool:
        """True once the ``max_results`` unique-file cap has been reached.

        Search consumers check this to stop collecting early instead of
        waiting for the search timeout.
        """
        return len(self.matches) >= self.max_results


@dataclass(frozen=True, slots=True)
class Page:
    """One page of matches, carrying global 0-based indices for callbacks."""

    items: tuple[tuple[int, FileMatch], ...]
    page_index: int
    page_size: int
    total_items: int

    @property
    def total_pages(self) -> int:
        return max(1, math.ceil(self.total_items / self.page_size))

    @property
    def first_number(self) -> int:
        """1-based display number of the first item on this page."""
        return self.page_index * self.page_size + 1

    @property
    def last_number(self) -> int:
        """1-based display number of the last item on this page."""
        return self.first_number + len(self.items) - 1

    @property
    def has_previous(self) -> bool:
        return self.page_index > 0

    @property
    def has_next(self) -> bool:
        return self.page_index < self.total_pages - 1


def paginate(matches: Iterable[FileMatch], page_index: int, page_size: int) -> Page:
    """Build a :class:`Page` for ``page_index``, clamping it into range."""
    if page_size < 1:
        raise ValueError("page_size must be >= 1")
    items = list(matches)
    total_pages = max(1, math.ceil(len(items) / page_size))
    index = min(max(page_index, 0), total_pages - 1)
    window = items[index * page_size : (index + 1) * page_size]
    offset = index * page_size
    return Page(
        items=tuple((offset + i, match) for i, match in enumerate(window)),
        page_index=index,
        page_size=page_size,
        total_items=len(items),
    )
