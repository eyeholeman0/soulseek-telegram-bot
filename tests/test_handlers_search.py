"""Tests for the search flow: queries, live results and button callbacks."""

from __future__ import annotations

from telegram.error import BadRequest

from soulseek_bot.bot.handlers.search import SearchHandlers
from soulseek_bot.bot.keyboards import decode_callback
from soulseek_bot.config import Settings
from soulseek_bot.exceptions import SoulseekConnectionError
from soulseek_bot.media import read_audio_info
from soulseek_bot.models import DownloadProgress, DownloadState
from soulseek_bot.services.access import AccessControl
from soulseek_bot.services.search_service import SearchService
from tests.fakes import (
    FakeContext,
    FakeMessage,
    FakeSoulseekClient,
    make_callback_update,
    make_source,
    make_text_update,
)
from tests.test_media import cover_png, make_tagged_wav


def unique_sources(count: int) -> list:
    return [
        make_source(user=f"user{i}", filename=f"/f{i}/song{i}.mp3", size=100 + i)
        for i in range(count)
    ]


async def start_search(
    handlers, client: FakeSoulseekClient, context: FakeContext, query="daft punk"
):
    """Run a full search through the handler and return the status message."""
    update, message = make_text_update(query)
    await handlers.on_text(update, context)
    await context.application.run_pending()
    return message


def session_token_from(markup) -> str:
    """Extract the session token from the first button of a rendered keyboard."""
    first_button = markup.inline_keyboard[0][0]
    _, token, _ = decode_callback(first_button.callback_data)
    return token


async def searched(handlers, fake_client: FakeSoulseekClient, context, count=5, sources=None):
    """Run a full search and return ``(status_message, session_token)``."""
    fake_client.batches = [sources if sources is not None else unique_sources(count)]
    message = await start_search(handlers, fake_client, context)
    status = message.replies[-1]
    markup = status.edits[-1][1]["reply_markup"]
    return status, session_token_from(markup)


class TestTextQueries:
    async def test_query_renders_live_results_and_keyboard(self, handlers, fake_client, context):
        fake_client.batches = [unique_sources(2), unique_sources(1)[0:1]]

        message = await start_search(handlers, fake_client, context, "daft punk")

        # a status message was posted right away...
        assert "Searching" in message.last_reply_text
        # ...and later edited into results
        status = message.replies[-1]
        text, kwargs = status.edits[-1]
        assert "Results" in text
        assert "song0.mp3" in text
        assert kwargs["reply_markup"] is not None
        assert fake_client.searches == [("daft punk", 0.5)]  # timeout plumbed through

    async def test_search_runs_in_background_task(self, handlers, fake_client, context):
        fake_client.batches = [unique_sources(1)]

        await start_search(handlers, fake_client, context)

        assert len(context.application.tasks) == 1
        assert context.application.tasks[0].done()

    async def test_connection_error_shows_failure_message(self, handlers, fake_client, context):
        fake_client.error = SoulseekConnectionError("server refused the login")

        message = await start_search(handlers, fake_client, context)

        text = message.replies[-1].edits[-1][0]
        assert "Search failed" in text
        assert "server refused the login" in text

    async def test_unexpected_error_is_reported_generically(self, handlers, fake_client, context):
        fake_client.error = RuntimeError("kaboom")

        message = await start_search(handlers, fake_client, context)

        text = message.replies[-1].edits[-1][0]
        assert "Search failed" in text
        assert "kaboom" not in text  # internals never leak to the user

    async def test_no_results_message(self, handlers, fake_client, context):
        fake_client.batches = []

        message = await start_search(handlers, fake_client, context)

        text, kwargs = message.replies[-1].edits[-1]
        assert "No results" in text
        assert kwargs["reply_markup"] is not None  # retry button offered

    async def test_query_too_short_is_rejected(self, handlers, fake_client, context):
        update, message = make_text_update("hi")

        await handlers.on_text(update, context)

        assert "at least 3 characters" in message.last_reply_text
        assert fake_client.searches == []

    async def test_query_too_long_is_rejected(self, handlers, fake_client, context):
        update, message = make_text_update("x" * 300)

        await handlers.on_text(update, context)

        assert "limited to 100 characters" in message.last_reply_text
        assert fake_client.searches == []

    async def test_user_not_on_allowlist_is_rejected(self, settings, service, fake_client, context):
        handlers = SearchHandlers(
            settings, service, fake_client, AccessControl(admin_id=999, allowed={999})
        )
        update, message = make_text_update("daft punk", user_id=1)

        await handlers.on_text(update, context)

        assert "private" in message.last_reply_text
        assert fake_client.searches == []
        assert context.application.tasks == []

    async def test_search_shows_results_early_at_max_results(
        self, settings, store, fake_client, context, access
    ):
        """Reaching MAX_RESULTS must stop the search now, not at the timeout."""
        service = SearchService(store, results_per_page=2, max_results=1)
        handlers = SearchHandlers(settings, service, fake_client, access)
        fake_client.batches = [unique_sources(3), unique_sources(3), unique_sources(3)]

        message = await start_search(handlers, fake_client, context)

        assert len(fake_client.yielded) == 1  # later batches never consumed
        status = message.replies[-1]
        text, kwargs = status.edits[-1]
        assert "Results" in text
        assert kwargs["reply_markup"] is not None


class TestCallbacks:
    async def test_page_button_shows_requested_page(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sp:{token}:1")
        await handlers.on_callback(update, context)

        text = query.edits[-1][0]
        assert "showing <b>3–4</b>" in text
        assert query.answers  # spinner dismissed

    async def test_select_button_shows_detail_card(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sr:{token}:0")
        await handlers.on_callback(update, context)

        text = query.edits[-1][0]
        assert "📄" in text
        assert "Best source" in text
        assert "user" in text

    async def test_back_button_returns_to_results(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sb:{token}:0")
        await handlers.on_callback(update, context)

        assert "Results" in query.edits[-1][0]

    async def test_close_button_strips_the_conversation(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sx:{token}")
        await handlers.on_callback(update, context)

        assert "Search closed" in query.edits[-1][0]

    async def test_new_search_button_prompts_for_query(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sn:{token}")
        await handlers.on_callback(update, context)

        assert "Ready for a new search" in query.edits[-1][0]

    async def test_expired_session_gets_an_alert(self, handlers, context):
        update, query = make_callback_update("sr:deadbeef:0")

        await handlers.on_callback(update, context)

        text, kwargs = query.answers[-1]
        assert "expired" in text
        assert kwargs.get("show_alert") is True
        assert query.edits == []

    async def test_out_of_range_result_gets_an_alert(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context, count=2)

        update, query = make_callback_update(f"sr:{token}:99")
        await handlers.on_callback(update, context)

        text, _ = query.answers[-1]
        assert "expired" in text

    async def test_malformed_callback_data_gets_an_alert(self, handlers, context):
        update, query = make_callback_update("this-is-not-callback-data")

        await handlers.on_callback(update, context)

        text, kwargs = query.answers[-1]
        assert "invalid" in text.lower()
        assert kwargs.get("show_alert") is True

    async def test_unknown_action_gets_an_alert(self, handlers, context):
        update, query = make_callback_update("zz:token:0")

        await handlers.on_callback(update, context)

        text, _ = query.answers[-1]
        assert "Unknown action" in text

    async def test_disallowed_user_cannot_use_buttons(
        self, settings, service, fake_client, context
    ):
        handlers = SearchHandlers(
            settings, service, fake_client, AccessControl(admin_id=999, allowed={999})
        )
        update, query = make_callback_update("sr:sometoken:0", user_id=1)

        await handlers.on_callback(update, context)

        text, _ = query.answers[-1]
        assert "private" in text


def download_settings(tmp_path, **overrides) -> Settings:
    return Settings(
        telegram_bot_token="1:x",
        soulseek_username="u",
        soulseek_password="p",
        admin_user_id=1,
        search_timeout=0.5,
        results_per_page=2,
        max_results=10,
        downloads_dir=str(tmp_path / "downloads"),
        **overrides,
    )


class TestDownloads:
    """The download button: fetch from the peer, deliver the file to Telegram."""

    async def test_download_sends_music_as_audio_and_completes(
        self, service, fake_client, context, access, tmp_path
    ):
        handlers = SearchHandlers(download_settings(tmp_path), service, fake_client, access)
        _, token = await searched(handlers, fake_client, context)
        payload = tmp_path / "song0.mp3"
        payload.write_bytes(b"music-bytes")
        fake_client.download_progress = [
            DownloadProgress(
                "user0",
                "/f0/song0.mp3",
                DownloadState.TRANSFERRING,
                total_bytes=11,
                bytes_transferred=5,
                speed_bps=10.0,
            ),
            DownloadProgress(
                "user0",
                "/f0/song0.mp3",
                DownloadState.COMPLETE,
                total_bytes=11,
                bytes_transferred=11,
                local_path=str(payload),
            ),
        ]

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)
        await context.application.run_pending()

        assert fake_client.downloads == [("user0", "/f0/song0.mp3")]
        text, _kwargs = query.answers[-1]
        assert "Download started" in text

        status = query.message.replies[-1]
        assert "Download queued" in status.text
        assert "Download complete" in status.edits[0][0]
        assert "Done" in status.last_edit_text

        audio_reply = status.replies[-1]
        assert audio_reply.text == "[audio]"
        assert audio_reply.audio.filename == "song0.mp3"
        # untagged file: display title falls back to the filename stem
        assert audio_reply.audio_kwargs["title"] == "song0"
        assert audio_reply.audio_kwargs["performer"] is None
        assert "song0.mp3" in audio_reply.audio_kwargs["caption"]

    async def test_download_mirrors_the_files_own_tags_and_preserves_them(
        self, service, fake_client, context, access, tmp_path
    ):
        handlers = SearchHandlers(download_settings(tmp_path), service, fake_client, access)
        _, token = await searched(
            handlers,
            fake_client,
            context,
            sources=[make_source(user="user0", filename="/f0/track.wav", size=100)],
        )
        payload = make_tagged_wav(
            tmp_path / "track.wav", cover=cover_png(), lyrics="Around the world"
        )
        fake_client.download_progress = [
            DownloadProgress(
                "user0",
                "/f0/track.wav",
                DownloadState.COMPLETE,
                total_bytes=100,
                bytes_transferred=100,
                local_path=str(payload),
            ),
        ]

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)
        await context.application.run_pending()

        status = query.message.replies[-1]
        audio_reply = status.replies[-1]
        kwargs = audio_reply.audio_kwargs
        # the display fields are read out of the file's own embedded tags
        assert kwargs["title"] == "One More Time"
        assert kwargs["performer"] == "Daft Punk"
        assert kwargs["duration"] == 1
        assert kwargs["thumbnail"] is not None
        # and the file goes out byte-for-byte: every tag stays inside it
        assert audio_reply.audio_bytes == payload.read_bytes()
        again = read_audio_info(payload)
        assert again.tags["album"] == "Discovery"
        assert again.lyrics == "Around the world"

    async def test_download_falls_back_to_a_document_when_audio_is_refused(
        self, service, fake_client, context, access, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(FakeMessage, "audio_error", BadRequest("wrong file type"))
        handlers = SearchHandlers(download_settings(tmp_path), service, fake_client, access)
        _, token = await searched(handlers, fake_client, context)
        payload = tmp_path / "song0.mp3"
        payload.write_bytes(b"music-bytes")
        fake_client.download_progress = [
            DownloadProgress(
                "user0",
                "/f0/song0.mp3",
                DownloadState.COMPLETE,
                total_bytes=11,
                bytes_transferred=11,
                local_path=str(payload),
            ),
        ]

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)
        await context.application.run_pending()

        status = query.message.replies[-1]
        document_reply = status.replies[-1]
        assert document_reply.text == "[document]"
        assert document_reply.document.filename == "song0.mp3"
        assert "Done" in status.last_edit_text

    async def test_download_sends_non_music_as_a_document(
        self, service, fake_client, context, access, tmp_path
    ):
        handlers = SearchHandlers(download_settings(tmp_path), service, fake_client, access)
        _, token = await searched(
            handlers,
            fake_client,
            context,
            sources=[make_source(user="user0", filename="/f0/book.epub", size=100)],
        )
        payload = tmp_path / "book.epub"
        payload.write_bytes(b"ebook-bytes")
        fake_client.download_progress = [
            DownloadProgress(
                "user0",
                "/f0/book.epub",
                DownloadState.COMPLETE,
                total_bytes=11,
                bytes_transferred=11,
                local_path=str(payload),
            ),
        ]

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)
        await context.application.run_pending()

        status = query.message.replies[-1]
        document_reply = status.replies[-1]
        assert document_reply.text == "[document]"
        assert document_reply.document.filename == "book.epub"
        assert document_reply.document_bytes == b"ebook-bytes"

    async def test_oversized_download_is_refused(self, service, fake_client, context, access):
        settings = Settings(
            telegram_bot_token="1:x",
            soulseek_username="u",
            soulseek_password="p",
            admin_user_id=1,
            search_timeout=0.5,
            results_per_page=2,
            max_results=10,
            max_upload_mb=0,  # every file is over the limit
        )
        handlers = SearchHandlers(settings, service, fake_client, access)
        _, token = await searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)

        text, kwargs = query.answers[-1]
        assert "over the" in text
        assert kwargs.get("show_alert") is True
        assert fake_client.downloads == []

    async def test_duplicate_download_is_refused(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)
        fake_client.download_progress = [
            DownloadProgress("user0", "/f0/song0.mp3", DownloadState.QUEUED),
        ]

        update, _query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)
        update2, query2 = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update2, context)

        text, kwargs = query2.answers[-1]
        assert "already" in text.lower()
        assert kwargs.get("show_alert") is True
        await context.application.run_pending()

    async def test_failed_download_shows_reason(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)
        fake_client.download_progress = [
            DownloadProgress(
                "user0", "/f0/song0.mp3", DownloadState.FAILED, error="File not shared."
            ),
        ]

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)
        await context.application.run_pending()

        status = query.message.replies[-1]
        assert "Download failed" in status.last_edit_text
        assert "File not shared." in status.last_edit_text
        assert status.replies == []  # nothing was sent

    async def test_aborted_download_says_cancelled(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)
        fake_client.download_progress = [
            DownloadProgress("user0", "/f0/song0.mp3", DownloadState.ABORTED),
        ]

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)
        await context.application.run_pending()

        status = query.message.replies[-1]
        assert "Download failed" in status.last_edit_text
        assert "cancelled" in status.last_edit_text

    async def test_download_error_is_reported(self, handlers, fake_client, context):
        _, token = await searched(handlers, fake_client, context)
        fake_client.error = SoulseekConnectionError("the peer vanished")

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)
        await context.application.run_pending()

        status = query.message.replies[-1]
        assert "Download failed" in status.last_edit_text
        assert "the peer vanished" in status.last_edit_text
