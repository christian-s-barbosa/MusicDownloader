"""Configuração por variáveis de ambiente (compartilhada entre CLI e servidor web)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from musicdownloader.core.exceptions import InvalidConfigError
from musicdownloader.core.models import DEFAULT_AUDIO_QUALITY, DEFAULT_OUTPUT_DIR
from musicdownloader.core.validators import validate_audio_quality

ENV_OUTPUT_DIR: str = "MUSICDOWNLOADER_OUTPUT_DIR"
ENV_DEFAULT_QUALITY: str = "MUSICDOWNLOADER_DEFAULT_QUALITY"
ENV_DB_PATH: str = "MUSICDOWNLOADER_DB_PATH"
ENV_HOST: str = "MUSICDOWNLOADER_HOST"
ENV_PORT: str = "MUSICDOWNLOADER_PORT"
ENV_MAX_CONCURRENT_DOWNLOADS: str = "MUSICDOWNLOADER_MAX_CONCURRENT_DOWNLOADS"

DEFAULT_DB_PATH: Path = Path("data/musicdownloader.db")
DEFAULT_HOST: str = "127.0.0.1"
DEFAULT_PORT: int = 8000
DEFAULT_MAX_CONCURRENT_DOWNLOADS: int = 2
MIN_CONCURRENT_DOWNLOADS: int = 1
MAX_CONCURRENT_DOWNLOADS: int = 8


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Configurações padrão da aplicação carregadas do ambiente."""

    output_dir: Path = DEFAULT_OUTPUT_DIR
    default_quality: str = DEFAULT_AUDIO_QUALITY
    db_path: Path = DEFAULT_DB_PATH
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    max_concurrent_downloads: int = DEFAULT_MAX_CONCURRENT_DOWNLOADS


def _parse_bounded_int(
    raw: str,
    *,
    env_name: str,
    minimum: int,
    maximum: int,
) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise InvalidConfigError(
            f"Valor inválido para {env_name}: '{raw}'. Informe um número inteiro."
        ) from exc

    if value < minimum or value > maximum:
        raise InvalidConfigError(
            f"Valor fora do intervalo para {env_name}: {value}. "
            f"Use um valor entre {minimum} e {maximum}."
        )
    return value


def load_settings(env: Mapping[str, str] | None = None) -> AppSettings:
    """Carrega configurações de variáveis de ambiente com fallback seguro para padrões."""
    source = os.environ if env is None else env

    raw_output = source.get(ENV_OUTPUT_DIR, "").strip()
    output_dir = Path(raw_output) if raw_output else DEFAULT_OUTPUT_DIR

    raw_quality = source.get(ENV_DEFAULT_QUALITY, "").strip()
    default_quality = validate_audio_quality(raw_quality) if raw_quality else DEFAULT_AUDIO_QUALITY

    raw_db_path = source.get(ENV_DB_PATH, "").strip()
    db_path = Path(raw_db_path) if raw_db_path else DEFAULT_DB_PATH

    raw_host = source.get(ENV_HOST, "").strip()
    host = raw_host or DEFAULT_HOST

    raw_port = source.get(ENV_PORT, "").strip()
    port = (
        _parse_bounded_int(raw_port, env_name=ENV_PORT, minimum=1, maximum=65535)
        if raw_port
        else DEFAULT_PORT
    )

    raw_concurrency = source.get(ENV_MAX_CONCURRENT_DOWNLOADS, "").strip()
    max_concurrent_downloads = (
        _parse_bounded_int(
            raw_concurrency,
            env_name=ENV_MAX_CONCURRENT_DOWNLOADS,
            minimum=MIN_CONCURRENT_DOWNLOADS,
            maximum=MAX_CONCURRENT_DOWNLOADS,
        )
        if raw_concurrency
        else DEFAULT_MAX_CONCURRENT_DOWNLOADS
    )

    return AppSettings(
        output_dir=output_dir,
        default_quality=default_quality,
        db_path=db_path,
        host=host,
        port=port,
        max_concurrent_downloads=max_concurrent_downloads,
    )
