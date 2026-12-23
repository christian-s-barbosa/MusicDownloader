"""Configuração por variáveis de ambiente (compartilhada entre CLI e futuro servidor web)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from musicdownloader.core.models import DEFAULT_AUDIO_QUALITY, DEFAULT_OUTPUT_DIR
from musicdownloader.core.validators import validate_audio_quality

ENV_OUTPUT_DIR: str = "MUSICDOWNLOADER_OUTPUT_DIR"
ENV_DEFAULT_QUALITY: str = "MUSICDOWNLOADER_DEFAULT_QUALITY"


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Configurações padrão da aplicação carregadas do ambiente."""

    output_dir: Path = DEFAULT_OUTPUT_DIR
    default_quality: str = DEFAULT_AUDIO_QUALITY


def load_settings(env: Mapping[str, str] | None = None) -> AppSettings:
    """Carrega configurações de variáveis de ambiente com fallback seguro para padrões."""
    source = os.environ if env is None else env

    raw_output = source.get(ENV_OUTPUT_DIR, "").strip()
    output_dir = Path(raw_output) if raw_output else DEFAULT_OUTPUT_DIR

    raw_quality = source.get(ENV_DEFAULT_QUALITY, "").strip()
    default_quality = validate_audio_quality(raw_quality) if raw_quality else DEFAULT_AUDIO_QUALITY

    return AppSettings(
        output_dir=output_dir,
        default_quality=default_quality,
    )
