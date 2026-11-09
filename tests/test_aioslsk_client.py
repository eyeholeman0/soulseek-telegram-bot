"""Tests for the aioslsk adapter: lifecycle, mapping and error translation.

The fake engine mimics ``aioslsk.client.SoulSeekClient``'s surface, while the
data objects (SearchRequest/SearchResult/FileData) are the real aioslsk models,
so the mapping code is exercised against the real types.
"""

from __future__ import annotations

import asyncio

import pytest
from aioslsk.exceptions import (
    AioSlskException,
    AuthenticationError,
    ConnectionFailedError,
    ListeningConnectionFailedError,
)
from aioslsk.protocol.primitives import Attribute, AttributeKey, FileData
from aioslsk.search.model import SearchRequest, SearchResult

from soulseek_bot.exceptions import SoulseekConnectionError, SoulseekSearchError
from soulseek_bot.soulseek.aioslsk_client import AioSlskClient, _to_source


def make_file(filename: str = "/music/song.mp3", size: int = 5_000_000, **attrs) -> FileData:
    attributes = [
        Attribute(key=getattr(AttributeKey, key), value=value) for key, value in attrs.items()
    ]
    return FileData(
        unknown=0, filename=filename, filesize=size, extension="mp3", attributes=attributes
    )


def make_result(
    username: str = "alice",
    files: list[FileData] | None = None,
    *,
    locked: list[FileData] | None = None,
    free_slots: bool = True,
    queue: int = 0,
    speed: int = 100_000,
) -> SearchResult:
    return SearchResult(
        ticket=1,
        username=username,
        has_free_slots=free_slots,
        avg_speed=speed,
        queue_size=queue,
        shared_items=files or [],
        locked_results=locked or [],
    )


class FakeSearchManager:
    def __init__(self) -> None:
        self.request = SearchRequest(ticket=42, query="")
        self.searched_queries: list[str] = []
        self.removed: list[SearchRequest] = []
        self.search_error: Exception | None = None

    async def search(self, query: str) -> SearchRequest:
        if self.search_error is not None:
            raise self.search_error
        self.searched_queries.append(query)
        self.request.query = query
        return self.request

    def remove_request(self, request: SearchRequest | int) -> None:
        self.removed.append(request)


class FakeEngine:
    def __init__(self) -> None:
        self.searches = FakeSearchManager()
        self.start_error: Exception | None = None
        self.login_error: Exception | None = None
        self.started = False
        self.logged_in = False
        self.stopped = False

    async def start(self) -> None:
        if self.start_error is not None:
            raise self.start_error
        self.started = True

    async def login(self) -> None:
        if self.login_error is not None:
            raise self.login_error
        self.logged_in = True

    async def stop(self) -> None:
        self.stopped = True


class EngineFactory:
    """Builds engines and counts how many were requested."""

    def __init__(self, *engines: FakeEngine) -> None:
        self._engines = list(engines) or [FakeEngine()]
        self.calls = 0

    def __call__(self) -> FakeEngine:
        engine = self._engines[min(self.calls, len(self._engines) - 1)]
        self.calls += 1
        return engine


def make_client(engine: FakeEngine | None = None, **kwargs) -> tuple[AioSlskClient, FakeEngine]:
    engine = engine or FakeEngine()
    factory = EngineFactory(engine)
    client = AioSlskClient(
        username="tester",
        password="secret",
        poll_interval=0.01,
        engine_factory=factory,
        **kwargs,
    )
    return client, engine


class TestLifecycle:
    async def test_connect_starts_and_logs_in(self):
        client, engine = make_client()

        await client.connect()

        assert engine.started and engine.logged_in
        assert client.connected

    async def test_disconnect_stops_and_is_idempotent(self):
        client, engine = make_client()
        await client.connect()

        await client.disconnect()
        await client.disconnect()

        assert engine.stopped
        assert not client.connected

    async def test_connect_is_idempotent(self):
        engine = FakeEngine()
        factory = EngineFactory(engine)
        client = AioSlskClient(
            username="u", password="p", poll_interval=0.01, engine_factory=factory
        )

        await client.connect()
        await client.connect()

        assert factory.calls == 1

    async def test_authentication_error_is_translated_and_engine_stopped(self):
        engine = FakeEngine()
        engine.login_error = AuthenticationError("invalid_credentials", "nope")
        client, _ = make_client(engine)

        with pytest.raises(SoulseekConnectionError, match="login failed"):
            await client.connect()

        assert engine.stopped
        assert not client.connected

    async def test_listening_error_is_translated(self):
        engine = FakeEngine()
        engine.start_error = ListeningConnectionFailedError("port busy")
        client, _ = make_client(engine)

        with pytest.raises(SoulseekConnectionError, match="listening port"):
            await client.connect()

    async def test_network_error_is_translated(self):
        engine = FakeEngine()
        engine.login_error = ConnectionFailedError("down")
        client, _ = make_client(engine)

        with pytest.raises(SoulseekConnectionError, match="could not reach"):
            await client.connect()


class TestSearch:
    async def test_search_maps_results_to_sources(self):
        client, engine = make_client()
        await client.connect()
        engine.searches.request.results.append(
            make_result(
                "alice",
                [make_file("/m/song.mp3", 1234, BITRATE=320, DURATION=200)],
                locked=[make_file("/m/secret.mp3", 1)],
                free_slots=True,
                queue=0,
                speed=42,
            )
        )

        batches = [batch async for batch in client.search("song", timeout=0.1)]

        assert engine.searches.searched_queries == ["song"]
        assert len(batches) == 1
        source = batches[0][0]
        assert len(batches[0]) == 1  # locked file excluded
        assert source.user == "alice"
        assert source.filename == "/m/song.mp3"
        assert source.size == 1234
        assert source.bitrate == 320
        assert source.duration == 200
        assert source.queue_length == 0
        assert source.slots_free == 1
        assert source.speed == 42

    async def test_search_yields_incremental_batches(self):
        client, engine = make_client()
        await client.connect()
        request = engine.searches.request

        async def producer() -> None:
            request.results.append(make_result("a", [make_file("/m/1.mp3", 1)]))
            await asyncio.sleep(0.05)
            request.results.append(make_result("b", [make_file("/m/2.mp3", 2)]))
            await asyncio.sleep(0.05)
            request.results.append(make_result("c", [make_file("/m/3.mp3", 3)]))

        task = asyncio.create_task(producer())
        batches = [batch async for batch in client.search("q", timeout=1.0)]
        await task

        assert len(batches) >= 2
        files = [source.filename for batch in batches for source in batch]
        assert files == ["/m/1.mp3", "/m/2.mp3", "/m/3.mp3"]

    async def test_search_stops_at_timeout(self):
        client, _engine = make_client()
        await client.connect()

        start = asyncio.get_running_loop().time()
        batches = [batch async for batch in client.search("q", timeout=0.15)]
        elapsed = asyncio.get_running_loop().time() - start

        assert batches == []
        assert 0.1 <= elapsed < 1.0

    async def test_search_removes_request_when_finished(self):
        client, engine = make_client()
        await client.connect()

        [batch async for batch in client.search("q", timeout=0.05)]

        assert engine.searches.removed == [engine.searches.request]

    async def test_search_removes_request_when_aborted_early(self):
        client, engine = make_client()
        await client.connect()

        generator = client.search("q", timeout=5.0)
        async for _ in generator:
            break
        await generator.aclose()

        assert engine.searches.removed == [engine.searches.request]

    async def test_search_connects_lazily(self):
        client, engine = make_client()

        batches = [batch async for batch in client.search("q", timeout=0.05)]

        assert engine.started and engine.logged_in
        assert batches == []

    async def test_search_start_error_is_translated(self):
        client, engine = make_client()
        await client.connect()
        engine.searches.search_error = AioSlskException("boom")

        with pytest.raises(SoulseekSearchError, match="could not start"):
            async for _ in client.search("q", timeout=0.05):
                pass


class TestMapping:
    def test_adapters_satisfy_the_client_protocol(self):
        from soulseek_bot.soulseek.client import SoulseekClient
        from tests.fakes import FakeSoulseekClient

        client, _engine = make_client()

        assert isinstance(client, SoulseekClient)
        assert isinstance(FakeSoulseekClient(), SoulseekClient)

    def test_to_source_handles_unknown_attributes(self):
        class BrokenFile:
            filename = "/m/x.mp3"
            filesize = 7

            def get_attribute_map(self):
                raise ValueError("corrupt attributes")

        source = _to_source(make_result("bob"), BrokenFile())

        assert source.user == "bob"
        assert source.bitrate is None
        assert source.duration is None

    def test_to_source_reads_vbr_as_bitrate_absent(self):
        file = make_file("/m/x.mp3", 7, VBR=1)
        source = _to_source(make_result("bob", free_slots=False, queue=9), file)

        assert source.bitrate is None
        assert source.slots_free == 0
        assert source.queue_length == 9
