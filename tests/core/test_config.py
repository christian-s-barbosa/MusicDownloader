from __future__ import annotations

from pathlib import Path

import pytest

from musicdownloader.core.config import (
    DEFAULT_DB_PATH,
    DEFAULT_HOST,
    DEFAULT_MAX_CONCURRENT_DOWNLOADS,
    DEFAULT_PORT,
    ENV_DB_PATH,
    ENV_DEFAULT_QUALITY,
    ENV_HOST,
    ENV_MAX_CONCURRENT_DOWNLOADS,
    ENV_NAVIDROME_PASSWORD,
    ENV_NAVIDROME_URL,
    ENV_NAVIDROME_USER,
    ENV_OUTPUT_DIR,
    ENV_PORT,
    load_settings,
)
from musicdownloader.core.exceptions import InvalidConfigError, InvalidQualityError
from musicdownloader.core.models import DEFAULT_AUDIO_QUALITY, DEFAULT_OUTPUT_DIR


def test_load_settings_uses_defaults_when_env_empty() -> None:
    settings = load_settings({})
    assert settings.output_dir == DEFAULT_OUTPUT_DIR
    assert settings.default_quality == DEFAULT_AUDIO_QUALITY
    assert settings.db_path == DEFAULT_DB_PATH
    assert settings.host == DEFAULT_HOST
    assert settings.port == DEFAULT_PORT
    assert settings.max_concurrent_downloads == DEFAULT_MAX_CONCURRENT_DOWNLOADS


def test_load_settings_reads_custom_env_values() -> None:
    settings = load_settings(
        {
            ENV_OUTPUT_DIR: "  /downloads  ",
            ENV_DEFAULT_QUALITY: "320k",
            ENV_DB_PATH: "  /data/app.db ",
            ENV_HOST: " 0.0.0.0 ",
            ENV_PORT: "9000",
            ENV_MAX_CONCURRENT_DOWNLOADS: "4",
        }
    )
    assert settings.output_dir == Path("/downloads")
    assert settings.default_quality == "320"
    assert settings.db_path == Path("/data/app.db")
    assert settings.host == "0.0.0.0"
    assert settings.port == 9000
    assert settings.max_concurrent_downloads == 4


def test_load_settings_ignores_blank_strings() -> None:
    settings = load_settings(
        {
            ENV_OUTPUT_DIR: "   ",
            ENV_DEFAULT_QUALITY: "",
            ENV_DB_PATH: " ",
            ENV_HOST: "",
            ENV_PORT: "  ",
            ENV_MAX_CONCURRENT_DOWNLOADS: "",
        }
    )
    assert settings.output_dir == DEFAULT_OUTPUT_DIR
    assert settings.default_quality == DEFAULT_AUDIO_QUALITY
    assert settings.db_path == DEFAULT_DB_PATH
    assert settings.host == DEFAULT_HOST
    assert settings.port == DEFAULT_PORT
    assert settings.max_concurrent_downloads == DEFAULT_MAX_CONCURRENT_DOWNLOADS


def test_load_settings_rejects_invalid_quality() -> None:
    with pytest.raises(InvalidQualityError):
        load_settings({ENV_DEFAULT_QUALITY: "999"})


@pytest.mark.parametrize("raw_port", ["abc", "0", "70000"])
def test_load_settings_rejects_invalid_port(raw_port: str) -> None:
    with pytest.raises(InvalidConfigError):
        load_settings({ENV_PORT: raw_port})


@pytest.mark.parametrize("raw_concurrency", ["0", "9", "dois"])
def test_load_settings_rejects_invalid_concurrency(raw_concurrency: str) -> None:
    with pytest.raises(InvalidConfigError):
        load_settings({ENV_MAX_CONCURRENT_DOWNLOADS: raw_concurrency})


def test_load_settings_reads_valid_navidrome_config_and_strips_trailing_slash() -> None:
    settings = load_settings(
        {
            ENV_NAVIDROME_URL: " http://navidrome:4533/ ",
            ENV_NAVIDROME_USER: " admin ",
            ENV_NAVIDROME_PASSWORD: " secret123 ",
        }
    )
    assert settings.navidrome_configured is True
    assert settings.navidrome_url == "http://navidrome:4533"
    assert settings.navidrome_user == "admin"
    assert settings.navidrome_password == "secret123"


def test_load_settings_rejects_partial_or_invalid_navidrome_config() -> None:
    with pytest.raises(InvalidConfigError):
        load_settings({ENV_NAVIDROME_URL: "http://navidrome:4533"})

    with pytest.raises(InvalidConfigError):
        load_settings({ENV_NAVIDROME_USER: "admin", ENV_NAVIDROME_PASSWORD: "secret"})

    with pytest.raises(InvalidConfigError):
        load_settings(
            {
                ENV_NAVIDROME_URL: "navidrome:4533",
                ENV_NAVIDROME_USER: "admin",
                ENV_NAVIDROME_PASSWORD: "secret",
            }
        )
