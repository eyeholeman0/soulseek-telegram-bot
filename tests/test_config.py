"""Tests for configuration loading and validation."""

from __future__ import annotations

import pytest

from soulseek_bot.config import Settings, load_settings
from soulseek_bot.exceptions import ConfigurationError

NO_ENV = "no-such-env-file.env"


def _set_required(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:abc-DEF")
    monkeypatch.setenv("SOULSEEK_USERNAME", "tester")
    monkeypatch.setenv("SOULSEEK_PASSWORD", "hunter2")
    monkeypatch.setenv("TELEGRAM_ADMIN_ID", "999001")
    monkeypatch.delenv("TELEGRAM_ALLOWED_USER_IDS", raising=False)
    monkeypatch.delenv("ACCESS_FILE", raising=False)


def test_loads_valid_settings(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("SEARCH_TIMEOUT", "12.5")
    monkeypatch.setenv("RESULTS_PER_PAGE", "3")
    monkeypatch.setenv("LOG_LEVEL", "debug")

    settings = load_settings(env_file=NO_ENV)

    assert settings.telegram_bot_token == "123456:abc-DEF"
    assert settings.soulseek_username == "tester"
    assert settings.search_timeout == 12.5
    assert settings.results_per_page == 3
    assert settings.log_level == "DEBUG"


def test_defaults_apply_when_optional_values_absent(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.delenv("SEARCH_TIMEOUT", raising=False)
    monkeypatch.delenv("MAX_RESULTS", raising=False)

    settings = load_settings(env_file=NO_ENV)

    assert settings.search_timeout == 25.0
    assert settings.max_results == 200
    assert settings.results_per_page == 5
    assert settings.allowed_user_ids == frozenset()


def test_missing_required_values_are_all_reported(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ADMIN_ID", "999001")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("SOULSEEK_USERNAME", raising=False)
    monkeypatch.delenv("SOULSEEK_PASSWORD", raising=False)

    with pytest.raises(ConfigurationError) as excinfo:
        load_settings(env_file=NO_ENV)

    message = str(excinfo.value)
    assert "TELEGRAM_BOT_TOKEN" in message
    assert "SOULSEEK_USERNAME" in message
    assert "SOULSEEK_PASSWORD" in message
    assert message.count("\n") == 2  # one bullet per problem


def test_token_without_colon_is_rejected(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "not-a-real-token")

    with pytest.raises(ConfigurationError, match="TELEGRAM_BOT_TOKEN looks invalid"):
        load_settings(env_file=NO_ENV)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("SEARCH_TIMEOUT", "soon"),
        ("RESULTS_PER_PAGE", "many"),
        ("MAX_RESULTS", "1.5"),
        ("SOULSEEK_PORT", "http"),
    ],
)
def test_non_numeric_values_are_rejected(monkeypatch, name, value):
    _set_required(monkeypatch)
    monkeypatch.setenv(name, value)

    with pytest.raises(ConfigurationError, match=f"{name} must be"):
        load_settings(env_file=NO_ENV)


def test_out_of_range_values_are_rejected(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("SEARCH_TIMEOUT", "0.5")  # below minimum 1.0
    monkeypatch.setenv("RESULTS_PER_PAGE", "99")  # above maximum 10

    with pytest.raises(ConfigurationError) as excinfo:
        load_settings(env_file=NO_ENV)

    message = str(excinfo.value)
    assert "SEARCH_TIMEOUT must be >= 1.0" in message
    assert "RESULTS_PER_PAGE must be <= 10" in message


def test_min_length_must_not_exceed_max_length(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("SEARCH_MIN_LENGTH", "50")
    monkeypatch.setenv("SEARCH_MAX_LENGTH", "20")

    with pytest.raises(ConfigurationError, match="must not exceed"):
        load_settings(env_file=NO_ENV)


def test_invalid_log_level_is_rejected(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("LOG_LEVEL", "LOUD")

    with pytest.raises(ConfigurationError, match="LOG_LEVEL must be one of"):
        load_settings(env_file=NO_ENV)


def test_allowlist_parses_comma_separated_ids(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", " 123, 456 ,,789 ")

    settings = load_settings(env_file=NO_ENV)

    assert settings.allowed_user_ids == frozenset({123, 456, 789})
    assert settings.admin_user_id == 999001


def test_allowlist_rejects_non_numeric_entries(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "123,abc")

    with pytest.raises(ConfigurationError, match="numeric user IDs"):
        load_settings(env_file=NO_ENV)


def test_single_allowlist_entry_becomes_the_admin(monkeypatch):
    """The common deployment: one allowed id in .env is the bot admin."""
    _set_required(monkeypatch)
    monkeypatch.delenv("TELEGRAM_ADMIN_ID", raising=False)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "424242")

    settings = load_settings(env_file=NO_ENV)

    assert settings.admin_user_id == 424242
    assert settings.allowed_user_ids == frozenset({424242})


def test_explicit_admin_wins_over_allowlist(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("TELEGRAM_ADMIN_ID", "555")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "1,2")

    settings = load_settings(env_file=NO_ENV)

    assert settings.admin_user_id == 555


def test_admin_is_required_with_ambiguous_allowlist(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.delenv("TELEGRAM_ADMIN_ID", raising=False)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "1,2")

    with pytest.raises(ConfigurationError, match="TELEGRAM_ADMIN_ID is required"):
        load_settings(env_file=NO_ENV)


def test_admin_is_required_with_empty_allowlist(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.delenv("TELEGRAM_ADMIN_ID", raising=False)

    with pytest.raises(ConfigurationError, match="TELEGRAM_ADMIN_ID is required"):
        load_settings(env_file=NO_ENV)


def test_admin_must_be_numeric(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("TELEGRAM_ADMIN_ID", "boss")

    with pytest.raises(ConfigurationError, match="TELEGRAM_ADMIN_ID must be a numeric"):
        load_settings(env_file=NO_ENV)


def test_access_file_defaults_and_overrides(monkeypatch):
    _set_required(monkeypatch)
    settings = load_settings(env_file=NO_ENV)
    assert settings.access_file == "data/access.json"

    monkeypatch.setenv("ACCESS_FILE", "/data/state/access.json")
    settings = load_settings(env_file=NO_ENV)
    assert settings.access_file == "/data/state/access.json"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ("YES", True),
        ("1", True),
        ("on", True),
        ("false", False),
        ("Off", False),
        ("0", False),
        ("no", False),
        ("", False),
    ],
)
def test_upnp_bool_parsing(monkeypatch, value, expected):
    _set_required(monkeypatch)
    monkeypatch.setenv("SOULSEEK_UPNP", value)

    settings = load_settings(env_file=NO_ENV)

    assert settings.soulseek_upnp is expected


def test_invalid_bool_is_rejected(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("SOULSEEK_UPNP", "maybe")

    with pytest.raises(ConfigurationError, match="SOULSEEK_UPNP must be a boolean"):
        load_settings(env_file=NO_ENV)


def test_settings_are_immutable():
    settings = Settings(
        telegram_bot_token="1:x",
        soulseek_username="u",
        soulseek_password="p",
        admin_user_id=1,
    )
    with pytest.raises(AttributeError):
        settings.search_timeout = 99.0  # type: ignore[misc]


def test_download_settings_defaults(monkeypatch):
    _set_required(monkeypatch)
    for name in ("DOWNLOADS_DIR", "MAX_UPLOAD_MB", "DOWNLOAD_RETENTION_MB", "SHARE_DOWNLOADS"):
        monkeypatch.delenv(name, raising=False)

    settings = load_settings(env_file=NO_ENV)

    assert settings.downloads_dir == "downloads"
    assert settings.max_upload_mb == 50
    assert settings.max_upload_bytes == 50 * 1024 * 1024
    assert settings.download_retention_mb == 10_240
    assert settings.share_downloads is True
    assert settings.telegram_api_base_url == ""


def test_download_settings_are_loaded(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("DOWNLOADS_DIR", "/data/downloads")
    monkeypatch.setenv("MAX_UPLOAD_MB", "2000")
    monkeypatch.setenv("DOWNLOAD_RETENTION_MB", "500")
    monkeypatch.setenv("SHARE_DOWNLOADS", "false")
    monkeypatch.setenv("TELEGRAM_API_BASE_URL", "http://telegram-bot-api:8081/bot")

    settings = load_settings(env_file=NO_ENV)

    assert settings.downloads_dir == "/data/downloads"
    assert settings.max_upload_bytes == 2000 * 1024 * 1024
    assert settings.download_retention_bytes == 500 * 1024 * 1024
    assert settings.share_downloads is False
    assert settings.telegram_api_base_url == "http://telegram-bot-api:8081/bot"


@pytest.mark.parametrize("value", ["0", "2001", "-1"])
def test_max_upload_mb_out_of_range_is_rejected(monkeypatch, value):
    _set_required(monkeypatch)
    monkeypatch.setenv("MAX_UPLOAD_MB", value)

    with pytest.raises(ConfigurationError, match="MAX_UPLOAD_MB"):
        load_settings(env_file=NO_ENV)
