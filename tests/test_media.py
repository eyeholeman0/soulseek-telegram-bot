"""Tests for music metadata extraction — every embedded field, nothing dropped."""

from __future__ import annotations

import io
import wave
from pathlib import Path

from mutagen.id3 import APIC, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, USLT
from mutagen.wave import WAVE
from PIL import Image

from soulseek_bot.media import (
    TrackInfo,
    _normalize_tags,
    is_audio_filename,
    read_audio_info,
)


def cover_png(size: tuple[int, int] = (50, 50)) -> bytes:
    """A tiny valid PNG (or a big one, for thumbnail-limit tests)."""
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format="PNG")
    return buffer.getvalue()


def make_tagged_wav(
    path: Path,
    *,
    cover: bytes | None = None,
    cover_mime: str = "image/png",
    lyrics: str | None = None,
) -> Path:
    """Write a one-second WAV carrying a full ID3 tag set (as music files do)."""
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * 8000)
    audio = WAVE(str(path))
    audio.add_tags()
    audio.tags.add(TIT2(encoding=3, text=["One More Time"]))
    audio.tags.add(TPE1(encoding=3, text=["Daft Punk"]))
    audio.tags.add(TPE2(encoding=3, text=["Daft Punk"]))
    audio.tags.add(TALB(encoding=3, text=["Discovery"]))
    audio.tags.add(TCON(encoding=3, text=["House"]))
    audio.tags.add(TDRC(encoding=3, text=["2001"]))
    audio.tags.add(TRCK(encoding=3, text=["1/14"]))
    if cover is not None:
        audio.tags.add(APIC(encoding=3, mime=cover_mime, type=3, desc="Cover", data=cover))
    if lyrics is not None:
        audio.tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
    audio.save()
    return path


class TestReadAudioInfo:
    def test_gets_every_field_including_embedded_lyrics(self, tmp_path):
        path = make_tagged_wav(tmp_path / "track.wav", cover=cover_png(), lyrics="Around the world")

        info = read_audio_info(path)

        assert info.title == "One More Time"
        assert info.artist == "Daft Punk"
        assert info.tags["albumartist"] == "Daft Punk"
        assert info.tags["album"] == "Discovery"
        assert info.tags["genre"] == "House"
        assert info.tags["date"] == "2001"
        assert info.tags["tracknumber"] == "1/14"
        assert info.lyrics == "Around the world"
        assert info.duration == 1

    def test_cover_art_becomes_a_telegram_thumbnail(self, tmp_path):
        path = make_tagged_wav(tmp_path / "track.wav", cover=cover_png())

        info = read_audio_info(path)

        assert info.thumbnail is not None
        assert info.thumbnail.startswith(b"\xff\xd8")  # JPEG
        thumb = Image.open(io.BytesIO(info.thumbnail))
        assert max(thumb.size) <= 320

    def test_large_cover_is_shrunk_under_telegrams_limit(self, tmp_path):
        path = make_tagged_wav(tmp_path / "track.wav", cover=cover_png((1000, 1000)))

        info = read_audio_info(path)

        assert info.thumbnail is not None
        assert len(info.thumbnail) <= 200_000

    def test_untagged_file_keeps_duration_but_no_tags(self, tmp_path):
        path = tmp_path / "plain.wav"
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            handle.writeframes(b"\x00\x00" * 8000)

        info = read_audio_info(path)

        assert info.tags == {}
        assert info.duration == 1
        assert info.thumbnail is None

    def test_garbage_and_missing_files_never_raise(self, tmp_path):
        garbage = tmp_path / "broken.mp3"
        garbage.write_bytes(b"music-bytes")

        assert read_audio_info(garbage) == TrackInfo()
        assert read_audio_info(tmp_path / "nope.flac") == TrackInfo()

    def test_reading_never_touches_the_file(self, tmp_path):
        path = make_tagged_wav(tmp_path / "track.wav", cover=cover_png(), lyrics="la la la")
        before = path.read_bytes()

        read_audio_info(path)

        assert path.read_bytes() == before


class TestNormalizeTags:
    def test_vorbis_style_keys_and_lyrics_are_normalized(self):
        tags = _normalize_tags(
            {
                "TITLE": ["One More Time"],
                "album artist": ["Daft Punk"],
                "ALBUMARTIST": ["Daft Punk"],
                "LYRICS": ["line one", "line two"],
                "release date": ["2001"],
            }
        )

        assert tags["title"] == "One More Time"
        assert tags["albumartist"] == "Daft Punk"
        assert tags["lyrics"] == "line one\nline two"
        assert "album artist" not in tags

    def test_mp4_pair_values_become_fractions(self):
        tags = _normalize_tags({"trkn": [(3, 14)], "disk": [(1, 2)]})

        assert tags["tracknumber"] == "3/14"
        assert tags["discnumber"] == "1/2"

    def test_picture_payloads_are_not_text_fields(self):
        tags = _normalize_tags(
            {"covr": [b"\xff\xd8"], "metadata_block_picture": ["AAAA"], "title": ["x"]}
        )

        assert tags == {"title": "x"}


class TestIsAudioFilename:
    def test_music_extensions_count_as_audio(self):
        assert is_audio_filename("song.mp3")
        assert is_audio_filename("track.FLAC")
        assert is_audio_filename("voice.m4a")

    def test_other_files_do_not(self):
        assert not is_audio_filename("book.epub")
        assert not is_audio_filename("cover.jpg")
        assert not is_audio_filename("song.mp3.nfo")
