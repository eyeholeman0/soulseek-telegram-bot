"""Tests for the search flow: queries, live results and button callbacks."""

from __future__ import annotations

from tests.fakes import (
    FakeContext,
    FakeSoulseekClient,
    make_callback_update,
    make_source,
    make_text_update,
)

from soulseek_bot.bot.handlers.search import SearchHandlers
from soulseek_bot.bot.keyboards import decode_callback
from soulseek_bot.config import Settings
from soulseek_bot.exceptions import SoulseekConnectionError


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

    async def test_user_not_on_allowlist_is_rejected(self, service, fake_client, context):
        restricted = Settings(
            telegram_bot_token="1:x",
            soulseek_username="u",
            soulseek_password="p",
            allowed_user_ids=frozenset({999}),
            results_per_page=2,
            max_results=10,
        )
        handlers = SearchHandlers(restricted, service, fake_client)
        update, message = make_text_update("daft punk", user_id=1)

        await handlers.on_text(update, context)

        assert "private" in message.last_reply_text
        assert fake_client.searches == []
        assert context.application.tasks == []


class TestCallbacks:
    async def _searched(self, handlers, fake_client, context, count=5):
        fake_client.batches = [unique_sources(count)]
        message = await start_search(handlers, fake_client, context)
        status = message.replies[-1]
        markup = status.edits[-1][1]["reply_markup"]
        return status, session_token_from(markup)

    async def test_page_button_shows_requested_page(self, handlers, fake_client, context):
        _, token = await self._searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sp:{token}:1")
        await handlers.on_callback(update, context)

        text = query.edits[-1][0]
        assert "showing <b>3–4</b>" in text
        assert query.answers  # spinner dismissed

    async def test_select_button_shows_detail_card(self, handlers, fake_client, context):
        _, token = await self._searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sr:{token}:0")
        await handlers.on_callback(update, context)

        text = query.edits[-1][0]
        assert "📄" in text
        assert "Best source" in text
        assert "user" in text

    async def test_back_button_returns_to_results(self, handlers, fake_client, context):
        _, token = await self._searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sb:{token}:0")
        await handlers.on_callback(update, context)

        assert "Results" in query.edits[-1][0]

    async def test_download_button_says_coming_soon(self, handlers, fake_client, context):
        _, token = await self._searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sd:{token}:0")
        await handlers.on_callback(update, context)

        text, kwargs = query.answers[-1]
        assert "coming" in text.lower()
        assert kwargs.get("show_alert") is True
        assert query.edits == []

    async def test_close_button_strips_the_conversation(self, handlers, fake_client, context):
        _, token = await self._searched(handlers, fake_client, context)

        update, query = make_callback_update(f"sx:{token}")
        await handlers.on_callback(update, context)

        assert "Search closed" in query.edits[-1][0]

    async def test_new_search_button_prompts_for_query(self, handlers, fake_client, context):
        _, token = await self._searched(handlers, fake_client, context)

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
        _, token = await self._searched(handlers, fake_client, context, count=2)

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

    async def test_disallowed_user_cannot_use_buttons(self, service, fake_client, context):
        restricted = Settings(
            telegram_bot_token="1:x",
            soulseek_username="u",
            soulseek_password="p",
            allowed_user_ids=frozenset({999}),
            results_per_page=2,
            max_results=10,
        )
        handlers = SearchHandlers(restricted, service, fake_client)
        update, query = make_callback_update("sr:sometoken:0", user_id=1)

        await handlers.on_callback(update, context)

        text, _ = query.answers[-1]
        assert "private" in text
