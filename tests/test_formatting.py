"""Tests for message formatting helpers."""

from __future__ import annotations

import pytest

from soulseek_bot.bot.formatting import (
    esc,
    format_download_complete,
    format_download_failed,
    format_download_progress,
    format_download_queued,
    format_match_detail,
    format_match_summary,
    format_no_results,
    format_results_page,
    format_searching,
    human_duration,
    human_queue,
    human_size,
    truncate_middle,
)
from soulseek_bot.models import (
    DownloadProgress,
    DownloadState,
    SearchSession,
    aggregate_sources,
    paginate,
)
from tests.fakes import make_source


class TestHumanSize:
    @pytest.mark.parametrize(
        ("num_bytes", "expected"),
        [
            (0, "0 B"),
            (512, "512 B"),
            (1023, "1023 B"),
            (1024, "1.0 KB"),
            (1_536, "1.5 KB"),
            (5 * 1024 * 1024, "5.0 MB"),
            (238 * 1024 * 1024, "238.0 MB"),
            (3 * 1024**3, "3.0 GB"),
        ],
    )
    def test_formats(self, num_bytes, expected):
        assert human_size(num_bytes) == expected

    def test_negative_bytes_are_clamped(self):
        assert human_size(-5) == "0 B"


class TestHumanDuration:
    @pytest.mark.parametrize(
        ("seconds", "expected"),
        [(None, "?:??"), (-1, "?:??"), (0, "0:00"), (59, "0:59"), (65, "1:05"), (3661, "1:01:01")],
    )
    def test_formats(self, seconds, expected):
        assert human_duration(seconds) == expected


class TestHumanQueue:
    @pytest.mark.parametrize(
        ("queue", "expected"),
        [(None, "queue unknown"), (0, "queue empty"), (7, "queue 7")],
    )
    def test_formats(self, queue, expected):
        assert human_queue(queue) == expected


class TestTruncateMiddle:
    def test_short_text_unchanged(self):
        assert truncate_middle("hello", 10) == "hello"

    def test_exact_length_unchanged(self):
        assert truncate_middle("hello", 5) == "hello"

    def test_long_text_elides_middle(self):
        result = truncate_middle("abcdefghij", 5)

        assert len(result) == 5
        assert result == "ab…ij"

    def test_max_len_one(self):
        assert truncate_middle("hello", 1) == "…"

    def test_invalid_max_len(self):
        with pytest.raises(ValueError):
            truncate_middle("hello", 0)


class TestEsc:
    def test_escapes_html_specials(self):
        assert esc("<b> & stuff") == "&lt;b&gt; &amp; stuff"


class TestMessages:
    def test_searching_escapes_query(self):
        text = format_searching("a <b> & c", 3)

        assert "a &lt;b&gt; &amp; c" in text
        assert "<b>3</b>" in text

    def test_no_results_escapes_query(self):
        assert "&lt;" in format_no_results("x < y")

    def test_results_page_numbers_matches(self):
        sources = [
            make_source(user="alice", filename="/m/first song.mp3", size=1024),
            make_source(user="alice", filename="/m/second song.mp3", size=2048),
            make_source(user="alice", filename="/m/third song.mp3", size=4096),
        ]
        session = SearchSession(token="t", query="songs", owner_id=1)
        session.add_sources(sources)
        page = paginate(session.matches, page_index=1, page_size=2)

        text = format_results_page(session, page)

        assert "songs" in text
        assert "<b>2</b> unique file(s)" not in text  # total is 3, not the page count
        assert "<b>3</b> unique file(s)" in text
        assert "showing <b>3–3</b>" in text
        assert "<b>3.</b> third song.mp3" in text

    def test_match_summary_includes_bitrate_when_known(self):
        sources = [
            make_source(user="alice", filename="/m/song.mp3", size=1024, slots_free=1),
            make_source(user="bob", filename="/m/song.mp3", size=1024, bitrate=320),
        ]
        match = aggregate_sources(sources)[0]

        text = format_match_summary(1, match)

        assert "320 kbps" in text
        assert "2 users" in text

    def test_match_summary_omits_unknown_bitrate(self):
        match = aggregate_sources([make_source(size=1024)])[0]

        text = format_match_summary(1, match)

        assert "kbps" not in text

    def test_match_detail_shows_format_and_sources(self):
        sources = [
            make_source(
                user="alice",
                filename="/m/Album/song.flac",
                size=238 * 1024 * 1024,
                slots_free=1,
                queue_length=0,
                bitrate=1411,
                duration=2577,
            ),
            make_source(user="bob", filename="/m/Album/song.flac", size=238 * 1024 * 1024),
        ]
        match = aggregate_sources(sources)[0]

        text = format_match_detail(match)

        assert "song.flac" in text
        assert "238.0 MB" in text
        assert "FLAC" in text
        assert "1411 kbps" in text
        assert "42:57" in text
        assert "2 users" in text
        assert "alice" in text
        assert "bob" in text
        assert "/m/Album" in text

    def test_match_detail_tolerates_missing_metadata(self):
        match = aggregate_sources([make_source(filename="/m/bare", size=10)])[0]

        text = format_match_detail(match)

        assert "bare" in text
        assert "1 user" in text
        assert "Format" not in text  # no extension/bitrate info available


class TestDownloadFormatting:
    def test_queued_message(self):
        text = format_download_queued("song.mp3", "alice", 5_000_000)

        assert "Download queued" in text
        assert "song.mp3" in text
        assert "alice" in text

    def test_progress_shows_bar_and_speed(self):
        progress = DownloadProgress(
            "alice",
            "/m/song.mp3",
            DownloadState.TRANSFERRING,
            total_bytes=200,
            bytes_transferred=100,
            speed_bps=50.0,
        )

        text = format_download_progress("song.mp3", progress)

        assert "Downloading" in text
        assert "50%" in text
        assert "▓" in text
        assert "/s" in text

    def test_progress_falls_back_to_expected_size(self):
        progress = DownloadProgress(
            "alice", "/m/song.mp3", DownloadState.TRANSFERRING, bytes_transferred=25
        )

        text = format_download_progress("song.mp3", progress, expected_size=100)

        assert "25%" in text

    def test_queued_progress_shows_queue_position(self):
        progress = DownloadProgress("alice", "/m/song.mp3", DownloadState.QUEUED, place_in_queue=4)

        text = format_download_progress("song.mp3", progress)

        assert "position <b>4</b>" in text

    def test_failed_message_escapes_reason(self):
        text = format_download_failed("song.mp3", "user <b>blocked</b> us")

        assert "Download failed" in text
        assert "&lt;b&gt;blocked&lt;/b&gt;" in text

    def test_complete_message(self):
        text = format_download_complete("song.mp3")

        assert "Done" in text
        assert "song.mp3" in text
