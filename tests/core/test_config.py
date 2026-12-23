from __future__ import annotations

from pathlib import Path

import pytest

from musicdownloader.core.config import (
    ENV_DEFAULT_QUALITY,
    ENV_OUTPUT_DIR,
    load_settings,
)
from musicdownloader.core.exceptions import InvalidQualityError
from musicdownloader.core.models import DEFAULT_AUDIO_QUALITY, DEFAULT_OUTPUT_DIR


def test_load_settings_uses_defaults_when_env_empty() -> None:
    settings = load_settings({})
    assert settings.output_dir == DEFAULT_OUTPUT_DIR
    assert settings.default_quality == DEFAULT_AUDIO_QUALITY


def test_load_settings_reads_custom_env_values() -> None:
    settings = load_settings(
        {
            ENV_OUTPUT_DIR: "  /downloads  ",
            ENV_DEFAULT_QUALITY: "320k",
        }
    )
    assert settings.output_dir == Path("/downloads")
    assert settings.default_quality == "320"


def test_load_settings_ignores_blank_strings() -> None:
    settings = load_settings(
        {
            ENV_OUTPUT_DIR: "   ",
            ENV_DEFAULT_QUALITY: "",
        }
    )
    assert settings.output_dir == DEFAULT_OUTPUT_DIR
    assert settings.default_quality == DEFAULT_AUDIO_QUALITY


def test_load_settings_rejects_invalid_quality() -> None:
    with pytest.raises(InvalidQualityError):
        load_settings({ENV_DEFAULT_QUALITY: "999"})
