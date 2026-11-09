"""Tests for inline keyboards and callback data encoding."""

from __future__ import annotations

import pytest
from tests.fakes import make_source

from soulseek_bot.bot.keyboards import (
    ACTION_PAGE,
    ACTION_SELECT,
    CallbackDataError,
    decode_callback,
    detail_keyboard,
    encode_callback,
    results_keyboard,
    retry_keyboard,
)
from soulseek_bot.models import aggregate_sources, paginate


def _page(match_count: int = 5, page_index: int = 0, page_size: int = 2):
    sources = [
        make_source(user="a", filename=f"/f{i}/song{i}.mp3", size=100 + i)
        for i in range(match_count)
    ]
    return paginate(aggregate_sources(sources), page_index, page_size)


def _button_texts(markup) -> list[str]:
    return [button.text for row in markup.inline_keyboard for button in row]


def _button_data(markup) -> list[str]:
    return [button.callback_data for row in markup.inline_keyboard for button in row]


class TestCallbackCodec:
    def test_round_trip_with_args(self):
        data = encode_callback(ACTION_SELECT, "abc123", 7)

        assert decode_callback(data) == ("sr", "abc123", (7,))

    def test_round_trip_without_args(self):
        data = encode_callback(ACTION_PAGE, "abc123")

        assert decode_callback(data) == ("sp", "abc123", ())

    def test_too_long_data_is_rejected(self):
        with pytest.raises(CallbackDataError, match="too long"):
            encode_callback("sr", "x" * 70, 1)

    @pytest.mark.parametrize("bad", ["", "sr", "sr:", ":abc", "sr:token:x"])
    def test_malformed_data_is_rejected(self, bad):
        with pytest.raises(CallbackDataError):
            decode_callback(bad)


class TestResultsKeyboard:
    def test_rows_are_results_then_nav_then_actions(self):
        markup = results_keyboard("tok", _page(5, page_index=0, page_size=2))
        texts = _button_texts(markup)

        # 2 results + 1 nav row + 1 action row
        assert len(markup.inline_keyboard) == 4
        assert texts[0].startswith("1.")
        assert texts[1].startswith("2.")
        assert "Next ▶️" in texts
        assert "◀️ Prev" not in texts  # first page has no previous
        assert "🔄 New search" in texts
        assert "✖️ Close" in texts

    def test_result_buttons_carry_global_indices(self):
        markup = results_keyboard("tok", _page(5, page_index=1, page_size=2))
        result_callbacks = [decode_callback(data) for data in _button_data(markup)[:2]]

        assert result_callbacks == [("sr", "tok", (2,)), ("sr", "tok", (3,))]

    def test_nav_callbacks_point_at_neighbour_pages(self):
        markup = results_keyboard("tok", _page(5, page_index=1, page_size=2))
        nav_callbacks = [decode_callback(data) for data in _button_data(markup)[2:5]]

        assert nav_callbacks == [("sp", "tok", (0,)), ("si", "tok", (1,)), ("sp", "tok", (2,))]

    def test_last_page_has_no_next_button(self):
        markup = results_keyboard("tok", _page(5, page_index=2, page_size=2))
        texts = _button_texts(markup)

        assert "Next ▶️" not in texts
        assert "◀️ Prev" in texts

    def test_labels_are_truncated(self):
        long_name = "a" * 120 + ".flac"
        sources = [make_source(user="a", filename=f"/f/{long_name}", size=1)]
        markup = results_keyboard("tok", paginate(aggregate_sources(sources), 0, 5))

        label = _button_texts(markup)[0]
        assert len(label) <= 42
        assert "…" in label


class TestDetailKeyboard:
    def test_buttons_carry_index_and_page(self):
        markup = detail_keyboard("tok", 4, 1)
        data = [decode_callback(d) for d in _button_data(markup)]

        assert data[0] == ("sd", "tok", (4,))
        assert data[1] == ("sb", "tok", (1,))
        assert data[2] == ("sx", "tok", ())


class TestRetryKeyboard:
    def test_single_retry_button(self):
        markup = retry_keyboard()

        assert len(_button_texts(markup)) == 1
        assert "Try again" in _button_texts(markup)[0]
