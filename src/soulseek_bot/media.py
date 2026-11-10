"""Reading music tags out of audio files.

Delivered files are uploaded byte-for-byte — every embedded field (artist,
title, album, cover art, lyrics, …) stays inside the file where it is. This
module only ever *reads* those tags, so that:

- the Telegram audio message can mirror them (title / performer / duration /
  cover — the only display fields Telegram offers), and
- tests can prove nothing was lost along the way.

Nothing here ever writes to a file.
"""

from __future__ import annotations

import base64
import io
import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mutagen
from mutagen.flac import Picture
from PIL import Image

logger = logging.getLogger(__name__)

AUDIO_EXTENSIONS = frozenset(
    {
        ".aac",
        ".aiff",
        ".aif",
        ".ape",
        ".flac",
        ".m4a",
        ".m4b",
        ".mp3",
        ".mpc",
        ".oga",
        ".ogg",
        ".opus",
        ".wav",
        ".wma",
        ".wv",
    }
)
"""Extensions delivered as Telegram audio (everything else goes as a document)."""

_THUMBNAIL_MAX_SIZE = (320, 320)
"""Telegram scales audio thumbnails to this; do it ourselves instead."""

_THUMBNAIL_MAX_BYTES = 200_000
"""Telegram rejects thumbnails over 200 KB."""


def is_audio_filename(name: str) -> bool:
    """True when ``name`` looks like a music file (by extension)."""
    return Path(name).suffix.lower() in AUDIO_EXTENSIONS


@dataclass(frozen=True)
class TrackInfo:
    """Everything embedded in one audio file, read out for display.

    ``tags`` holds *every* text field found in the file (normalized keys:
    ``title``, ``artist``, ``album``, ``lyrics``, …). ``thumbnail`` is the
    cover art, re-encoded to Telegram's thumbnail limits — the file's own
    cover is never touched.
    """

    tags: Mapping[str, str] = field(default_factory=dict)
    duration: int | None = None
    thumbnail: bytes | None = None

    @property
    def title(self) -> str | None:
        return self.tags.get("title")

    @property
    def artist(self) -> str | None:
        return self.tags.get("artist") or self.tags.get("albumartist")

    @property
    def lyrics(self) -> str | None:
        return self.tags.get("lyrics")


def read_audio_info(path: str | Path) -> TrackInfo:
    """Read every embedded tag out of the audio file at ``path``.

    Never raises: an unreadable or untagged file simply yields empty
    :class:`TrackInfo`. The file is only ever opened for reading.
    """
    try:
        audio = mutagen.File(str(path))
    except Exception:
        logger.debug("Could not inspect audio metadata in %s", path, exc_info=True)
        return TrackInfo()
    if audio is None:
        return TrackInfo()

    duration: int | None = None
    length = getattr(getattr(audio, "info", None), "length", None)
    if length is not None:
        duration = round(length)

    return TrackInfo(
        tags=_normalize_tags(getattr(audio, "tags", None)),
        duration=duration,
        thumbnail=_thumbnail(_iter_pictures(audio)),
    )


# ---------------------------------------------------------------------------
# tag normalization (ID3 frames / MP4 atoms / Vorbis comments -> plain strings)
# ---------------------------------------------------------------------------

_TAG_NAMES: dict[str, str] = {
    # ID3 frames (mp3, wav, aiff)
    "TIT2": "title",
    "TPE1": "artist",
    "TPE2": "albumartist",
    "TALB": "album",
    "TDRC": "date",
    "TYER": "date",
    "TCON": "genre",
    "TRCK": "tracknumber",
    "TPOS": "discnumber",
    "TCOM": "composer",
    "TPE3": "conductor",
    "TPUB": "publisher",
    "TSRC": "isrc",
    "TCOP": "copyright",
    "TLAN": "language",
    "TMED": "media",
    "TENC": "encodedby",
    "COMM": "comment",
    "USLT": "lyrics",
    "SYLT": "lyrics",
    # MP4 / M4A atoms
    "©nam": "title",
    "©ART": "artist",
    "aART": "albumartist",
    "©alb": "album",
    "©day": "date",
    "©gen": "genre",
    "gnre": "genre",
    "trkn": "tracknumber",
    "disk": "discnumber",
    "©wrt": "composer",
    "©cmt": "comment",
    "©lyr": "lyrics",
    "©pub": "publisher",
    "cprt": "copyright",
    # Vorbis-comment spellings seen in the wild
    "album artist": "albumartist",
    "album_artist": "albumartist",
    "release date": "date",
    "year": "date",
    "unsyncedlyrics": "lyrics",
    "unsynced lyrics": "lyrics",
    "totaltracks": "tracktotal",
    "totaldiscs": "disctotal",
}
"""Field-name normalization across tag formats; anything else keeps its key."""

_NON_TEXT_KEYS = frozenset({"covr", "metadata_block_picture", "coverart", "apic"})
"""Picture payloads — captured as thumbnails, not as text fields."""


def _normalize_tags(tags: Any) -> dict[str, str]:
    """Flatten a mutagen tag mapping into ``{field: text}`` for every field."""
    if not tags:
        return {}
    out: dict[str, str] = {}
    try:
        items = tags.items()
    except AttributeError:
        return {}
    for key, value in items:
        raw_key = str(key)
        if raw_key.lower() in _NON_TEXT_KEYS or raw_key.split(":", 1)[0].lower() in _NON_TEXT_KEYS:
            continue
        name = _TAG_NAMES.get(raw_key) or _TAG_NAMES.get(raw_key.split(":", 1)[0])
        name = name or raw_key.lower()
        joiner = "\n" if name == "lyrics" else "; "
        text = _as_text(value, joiner=joiner)
        if text and name not in out:
            out[name] = text
    return out


def _as_text(value: Any, *, joiner: str = "; ") -> str | None:
    """Best-effort text for one tag value (ID3 frames, atom lists, strings)."""
    text = getattr(value, "text", None)  # ID3 frames carry their payload here
    if text is not None:
        value = text
    if isinstance(value, (list, tuple)):
        if value and all(isinstance(item, (list, tuple)) for item in value):
            # MP4 trkn/disk are [(number, total)] pairs
            pairs = [
                f"{item[0]}/{item[1]}" if len(item) > 1 and item[1] else str(item[0])
                for item in value
            ]
            return joiner.join(pairs) or None
        return joiner.join(str(item) for item in value if str(item).strip()) or None
    if isinstance(value, (bytes, bytearray)):
        return None
    text = str(value).strip()
    return text or None


# ---------------------------------------------------------------------------
# cover art -> Telegram thumbnail (JPEG, <= 320px, <= 200 KB)
# ---------------------------------------------------------------------------


def _iter_pictures(audio: Any) -> Iterator[tuple[str, bytes]]:
    """Yield ``(mime, data)`` for every embedded cover picture."""
    for picture in getattr(audio, "pictures", None) or ():
        data = getattr(picture, "data", None) or b""
        if data:
            yield str(getattr(picture, "mime", "") or ""), data

    tags = getattr(audio, "tags", None)
    if tags is None:
        return

    getall = getattr(tags, "getall", None)  # ID3 (mp3, wav)
    if callable(getall):
        for frame in getall("APIC"):
            data = getattr(frame, "data", None) or b""
            if data:
                yield str(getattr(frame, "mime", "") or ""), data

    get = getattr(tags, "get", None)
    if callable(get):
        try:
            covers = get("covr") or ()  # MP4 / M4A
        except Exception:
            covers = ()
        for cover in covers:
            data = bytes(cover)
            if data:
                mime = "image/jpeg" if getattr(cover, "imageformat", None) == 13 else "image/png"
                yield mime, data
        try:
            blocks = get("metadata_block_picture") or ()  # Ogg / Opus
        except Exception:
            blocks = ()
        for block in blocks:
            try:
                picture = Picture(base64.b64decode(block))
            except Exception:
                continue
            if picture.data:
                yield picture.mime, picture.data


def _thumbnail(pictures: Iterator[tuple[str, bytes]]) -> bytes | None:
    """Telegram-ready JPEG of the first usable cover picture, if any."""
    for _mime, data in pictures:
        jpeg = _to_thumbnail_jpeg(data)
        if jpeg:
            return jpeg
    return None


def _to_thumbnail_jpeg(data: bytes) -> bytes | None:
    """Re-encode cover art inside Telegram's thumbnail limits; None on failure."""
    try:
        image = Image.open(io.BytesIO(data))
        image = image.convert("RGB")
        image.thumbnail(_THUMBNAIL_MAX_SIZE)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85)
    except Exception:
        logger.debug("Could not convert embedded cover art to a thumbnail", exc_info=True)
        return None
    blob = buffer.getvalue()
    return blob if 0 < len(blob) <= _THUMBNAIL_MAX_BYTES else None
