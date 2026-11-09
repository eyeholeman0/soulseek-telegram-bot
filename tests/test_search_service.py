"""Tests for the search service: sessions, aggregation and paging."""

from __future__ import annotations

import pytest
from tests.fakes import make_sources

from soulseek_bot.exceptions import SearchNotFoundError
from soulseek_bot.services.search_service import SearchService
from soulseek_bot.services.store import SessionStore


@pytest.fixture
def service() -> SearchService:
    return SearchService(SessionStore(), results_per_page=2, max_results=3)


class TestCreateSession:
    def test_creates_stored_session_with_query_and_owner(self, service):
        session = service.create_session("pink floyd", 42)

        assert session.query == "pink floyd"
        assert session.owner_id == 42
        assert len(session.token) == 8
        assert service.get_session(session.token) is session

    def test_sessions_get_unique_tokens(self, service):
        tokens = {service.create_session("q", 1).token for _ in range(5)}

        assert len(tokens) == 5

    def test_rejects_invalid_paging_config(self):
        with pytest.raises(ValueError, match="results_per_page"):
            SearchService(SessionStore(), results_per_page=0)
        with pytest.raises(ValueError, match="max_results"):
            SearchService(SessionStore(), max_results=0)


class TestAddSources:
    def test_adds_and_aggregates(self, service):
        session = service.create_session("q", 1)
        sources = make_sources(
            ("alice", "/a/song.mp3", 100),
            ("bob", "/a/song.mp3", 100),
            ("alice", "/b/other.mp3", 200),
        )

        result = service.add_sources(session.token, sources)

        assert result is session
        assert len(session.matches) == 2
        assert session.matches[0].user_count == 2  # ranked by popularity

    def test_unknown_token_raises(self, service):
        with pytest.raises(SearchNotFoundError):
            service.add_sources("nope", make_sources(("alice", "/a/x.mp3", 1)))


class TestGetPage:
    def test_returns_clamped_page(self):
        # a service without the tiny max_results cap of the shared fixture
        service = SearchService(SessionStore(), results_per_page=2, max_results=10)
        session = service.create_session("q", 1)
        service.add_sources(
            session.token,
            make_sources(*[(f"u{i}", f"/f{i}/song{i}.mp3", 100 + i) for i in range(5)]),
        )

        _, page = service.get_page(session.token, 99)

        # 5 items at 2 per page -> 3 pages; index 99 clamps to the last page
        assert page.total_pages == 3
        assert page.page_index == 2

    def test_first_page_indices(self, service):
        session = service.create_session("q", 1)
        service.add_sources(
            session.token,
            make_sources(*[(f"u{i}", f"/f{i}/song{i}.mp3", 100 + i) for i in range(5)]),
        )

        _, page = service.get_page(session.token, 0)

        assert [idx for idx, _ in page.items] == [0, 1]
        assert page.first_number == 1

    def test_unknown_token_raises(self, service):
        with pytest.raises(SearchNotFoundError):
            service.get_page("nope", 0)


class TestGetMatch:
    def test_returns_match_by_global_index(self, service):
        session = service.create_session("q", 1)
        service.add_sources(
            session.token,
            make_sources(*[(f"u{i}", f"/f{i}/song{i}.mp3", 100 + i) for i in range(3)]),
        )

        found_session, match = service.get_match(session.token, 1)

        assert found_session is session
        assert match.name == session.matches[1].name

    def test_out_of_range_index_raises(self, service):
        session = service.create_session("q", 1)
        service.add_sources(session.token, make_sources(("alice", "/a/x.mp3", 1)))

        with pytest.raises(SearchNotFoundError, match="no longer exists"):
            service.get_match(session.token, 5)

    def test_unknown_token_raises(self, service):
        with pytest.raises(SearchNotFoundError):
            service.get_match("nope", 0)


class TestCloseSession:
    def test_close_removes_session(self, service):
        session = service.create_session("q", 1)

        service.close_session(session.token)

        with pytest.raises(SearchNotFoundError):
            service.get_session(session.token)

    def test_close_unknown_token_is_silent(self, service):
        service.close_session("nope")  # must not raise
