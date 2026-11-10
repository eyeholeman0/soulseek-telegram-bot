"""Tests for domain models: sources, aggregation, sessions and paging."""

from __future__ import annotations

import pytest

from soulseek_bot.models import (
    DownloadProgress,
    DownloadState,
    SearchSession,
    aggregate_sources,
    new_session_token,
    paginate,
)
from tests.fakes import make_source


class TestSource:
    def test_basename_path_and_extension_with_posix_paths(self):
        source = make_source(filename="/music/Album/Disc 1/01 - Song.flac")

        assert source.basename == "01 - Song.flac"
        assert source.path == "/music/Album/Disc 1"
        assert source.extension == "flac"

    def test_handles_windows_separators(self):
        source = make_source(filename=r"C:\share\Music\song.MP3")

        assert source.basename == "song.MP3"
        assert source.path == "C:/share/Music"
        assert source.extension == "mp3"

    def test_bare_filename_has_empty_path_and_no_extension(self):
        source = make_source(filename="README")

        assert source.basename == "README"
        assert source.path == ""
        assert source.extension == ""

    def test_dotted_directory_is_not_an_extension(self):
        source = make_source(filename="v2.0/track")

        assert source.extension == ""


class TestAggregateSources:
    def test_identical_offers_become_one_match(self):
        sources = [
            make_source(user="alice", filename="/a/song.mp3", size=100),
            make_source(user="bob", filename="/a/song.mp3", size=100),
        ]

        matches = aggregate_sources(sources)

        assert len(matches) == 1
        assert matches[0].user_count == 2
        assert {s.user for s in matches[0].sources} == {"alice", "bob"}

    def test_path_case_and_separators_do_not_split_duplicates(self):
        sources = [
            make_source(user="alice", filename="/A/Music/song.mp3", size=100),
            make_source(user="bob", filename=r"\a\music\Song.mp3", size=100),
        ]

        matches = aggregate_sources(sources)

        assert len(matches) == 1
        assert matches[0].user_count == 2

    def test_different_sizes_stay_separate(self):
        sources = [
            make_source(user="alice", filename="/a/song.mp3", size=100),
            make_source(user="bob", filename="/a/song.mp3", size=200),
        ]

        assert len(aggregate_sources(sources)) == 2

    def test_different_directories_stay_separate(self):
        sources = [
            make_source(user="alice", filename="/a/song.mp3", size=100),
            make_source(user="bob", filename="/b/song.mp3", size=100),
        ]

        assert len(aggregate_sources(sources)) == 2

    def test_matches_ranked_by_popularity_then_name(self):
        sources = [
            make_source(user="a", filename="/z/lonely.mp3", size=1),
            make_source(user="a", filename="/m/popular.mp3", size=1),
            make_source(user="b", filename="/m/popular.mp3", size=1),
            make_source(user="c", filename="/m/popular.mp3", size=1),
        ]

        matches = aggregate_sources(sources)

        assert [m.name for m in matches] == ["popular.mp3", "lonely.mp3"]

    def test_best_source_prefers_free_slot_then_short_queue(self):
        sources = [
            make_source(user="busy", filename="/a/song.mp3", size=1, slots_free=0, queue_length=5),
            make_source(user="ready", filename="/a/song.mp3", size=1, slots_free=1, queue_length=3),
            make_source(
                user="waiting", filename="/a/song.mp3", size=1, slots_free=1, queue_length=0
            ),
        ]

        match = aggregate_sources(sources)[0]

        assert match.best_source.user == "waiting"
        assert [s.user for s in match.sources] == ["waiting", "ready", "busy"]

    def test_bitrate_and_duration_come_from_any_source(self):
        """A metadata-less best source must not hide what other sources know."""
        sources = [
            make_source(user="best", filename="/a/song.mp3", size=1, slots_free=1),
            make_source(
                user="meta",
                filename="/a/song.mp3",
                size=1,
                slots_free=0,
                bitrate=320,
                duration=257,
            ),
        ]

        match = aggregate_sources(sources)[0]

        assert match.best_source.user == "best"  # ranking ignores metadata
        assert match.bitrate == 320
        assert match.duration == 257

    def test_bitrate_is_none_when_no_source_reports_it(self):
        match = aggregate_sources([make_source()])[0]

        assert match.bitrate is None
        assert match.duration is None

    def test_empty_input_gives_no_matches(self):
        assert aggregate_sources([]) == []


class TestSearchSession:
    def test_add_sources_reaggregates_and_caps(self):
        session = SearchSession(token="t", query="q", owner_id=1, max_results=2)
        sources = [
            make_source(user="a", filename=f"/f{i}/song{i}.mp3", size=100 + i) for i in range(5)
        ]

        session.add_sources(sources)

        assert len(session.matches) == 2
        assert len(session.sources) == 5  # raw offers are kept as-is

    def test_batches_accumulate(self):
        session = SearchSession(token="t", query="q", owner_id=1)
        session.add_sources([make_source(user="a", filename="/a/x.mp3", size=1)])
        session.add_sources([make_source(user="b", filename="/a/x.mp3", size=1)])

        assert len(session.matches) == 1
        assert session.matches[0].user_count == 2

    def test_is_empty(self):
        session = SearchSession(token="t", query="q", owner_id=1)
        assert session.is_empty
        session.add_sources([make_source()])
        assert not session.is_empty

    def test_is_full_tracks_max_results(self):
        session = SearchSession(token="t", query="q", owner_id=1, max_results=2)
        assert not session.is_full

        session.add_sources(
            [make_source(user="a", filename=f"/f{i}/s{i}.mp3", size=i) for i in range(2)]
        )
        assert session.is_full


class TestToken:
    def test_token_is_short_and_unique(self):
        tokens = {new_session_token() for _ in range(100)}

        assert len(tokens) == 100
        assert all(len(t) == 8 for t in tokens)


class TestPaginate:
    def _matches(self, count: int):
        return aggregate_sources(
            [
                make_source(user="a", filename=f"/f{i}/song{i}.mp3", size=100 + i)
                for i in range(count)
            ]
        )

    def test_pages_slice_with_global_indices(self):
        page = paginate(self._matches(5), page_index=1, page_size=2)

        assert page.total_items == 5
        assert page.total_pages == 3
        assert page.page_index == 1
        assert [idx for idx, _ in page.items] == [2, 3]
        assert page.first_number == 3
        assert page.last_number == 4

    def test_page_index_is_clamped(self):
        assert paginate(self._matches(5), page_index=99, page_size=2).page_index == 2
        assert paginate(self._matches(5), page_index=-3, page_size=2).page_index == 0

    def test_empty_list_still_has_one_page(self):
        page = paginate([], page_index=0, page_size=2)

        assert page.total_pages == 1
        assert page.items == ()
        assert not page.has_previous
        assert not page.has_next

    def test_navigation_flags(self):
        matches = self._matches(4)
        first = paginate(matches, 0, 2)
        last = paginate(matches, 1, 2)

        assert not first.has_previous and first.has_next
        assert last.has_previous and not last.has_next

    def test_invalid_page_size_is_rejected(self):
        with pytest.raises(ValueError, match="page_size"):
            paginate([], 0, 0)


class TestDownloadProgress:
    def test_terminal_states(self):
        terminal = (DownloadState.COMPLETE, DownloadState.FAILED, DownloadState.ABORTED)
        for state in DownloadState:
            assert state.is_terminal is (state in terminal)
            progress = DownloadProgress("alice", "/m/x.mp3", state)
            assert progress.is_terminal is (state in terminal)

    def test_fraction_is_none_when_size_unknown(self):
        progress = DownloadProgress("alice", "/m/x.mp3", DownloadState.TRANSFERRING)

        assert progress.fraction is None

    def test_fraction_is_clamped(self):
        progress = DownloadProgress(
            "alice",
            "/m/x.mp3",
            DownloadState.TRANSFERRING,
            total_bytes=100,
            bytes_transferred=250,
        )

        assert progress.fraction == 1.0

    def test_fraction_computes_progress(self):
        progress = DownloadProgress(
            "alice",
            "/m/x.mp3",
            DownloadState.TRANSFERRING,
            total_bytes=200,
            bytes_transferred=50,
        )

        assert progress.fraction == 0.25
