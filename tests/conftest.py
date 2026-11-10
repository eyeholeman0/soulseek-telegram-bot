"""Shared fixtures for the whole test suite."""

from __future__ import annotations

import pytest

from soulseek_bot.bot.handlers.search import SearchHandlers
from soulseek_bot.config import Settings
from soulseek_bot.services.access import AccessControl
from soulseek_bot.services.search_service import SearchService
from soulseek_bot.services.store import SessionStore
from tests.fakes import FakeContext, FakeSoulseekClient


@pytest.fixture
def context() -> FakeContext:
    return FakeContext()


@pytest.fixture
def settings() -> Settings:
    """Valid settings with deliberately tiny pages (easy pagination math)."""
    return Settings(
        telegram_bot_token="123456:TEST-TOKEN",
        soulseek_username="tester",
        soulseek_password="secret",
        admin_user_id=1,
        search_timeout=0.5,
        results_per_page=2,
        max_results=10,
        allowed_user_ids=frozenset({1}),
    )


@pytest.fixture
def access() -> AccessControl:
    """In-memory access control: user 1 is both admin and allowed."""
    return AccessControl(admin_id=1, allowed={1})


@pytest.fixture
def store() -> SessionStore:
    return SessionStore(max_sessions=50)


@pytest.fixture
def service(store: SessionStore) -> SearchService:
    return SearchService(store, results_per_page=2, max_results=10)


@pytest.fixture
def fake_client() -> FakeSoulseekClient:
    return FakeSoulseekClient()


@pytest.fixture
def handlers(
    settings: Settings,
    service: SearchService,
    fake_client: FakeSoulseekClient,
    access: AccessControl,
):
    return SearchHandlers(settings, service, fake_client, access)
