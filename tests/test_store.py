"""Tests for the bounded session store."""

from __future__ import annotations

import pytest

from soulseek_bot.exceptions import SearchNotFoundError
from soulseek_bot.models import SearchSession
from soulseek_bot.services.store import SessionStore


def _session(token: str) -> SearchSession:
    return SearchSession(token=token, query="q", owner_id=1)


class TestSessionStore:
    def test_add_and_get(self):
        store = SessionStore()
        store.add(_session("aaa"))

        assert store.get("aaa").token == "aaa"
        assert "aaa" in store
        assert len(store) == 1

    def test_unknown_token_raises(self):
        store = SessionStore()

        with pytest.raises(SearchNotFoundError, match="nope"):
            store.get("nope")

    def test_evicts_least_recently_used_when_full(self):
        store = SessionStore(max_sessions=2)
        store.add(_session("one"))
        store.add(_session("two"))
        store.get("one")  # touch: "two" is now the oldest
        store.add(_session("three"))

        assert "one" in store
        assert "three" in store
        assert "two" not in store
        assert len(store) == 2

    def test_remove_is_idempotent(self):
        store = SessionStore()
        store.add(_session("aaa"))
        store.remove("aaa")
        store.remove("aaa")

        assert "aaa" not in store
        assert len(store) == 0

    def test_rejects_zero_capacity(self):
        with pytest.raises(ValueError, match="max_sessions"):
            SessionStore(max_sessions=0)
