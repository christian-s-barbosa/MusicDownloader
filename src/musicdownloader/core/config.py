"""Configuração por variáveis de ambiente (compartilhada entre CLI e servidor web)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from musicdownloader.core.exceptions import InvalidConfigError
from musicdownloader.core.models import DEFAULT_AUDIO_QUALITY, DEFAULT_OUTPUT_DIR
from musicdownloader.core.validators import validate_audio_quality

ENV_OUTPUT_DIR: str = "MUSICDOWNLOADER_OUTPUT_DIR"
ENV_DEFAULT_QUALITY: str = "MUSICDOWNLOADER_DEFAULT_QUALITY"
ENV_DB_PATH: str = "MUSICDOWNLOADER_DB_PATH"
ENV_HOST: str = "MUSICDOWNLOADER_HOST"
ENV_PORT: str = "MUSICDOWNLOADER_PORT"
ENV_MAX_CONCURRENT_DOWNLOADS: str = "MUSICDOWNLOADER_MAX_CONCURRENT_DOWNLOADS"
ENV_NAVIDROME_URL: str = "MUSICDOWNLOADER_NAVIDROME_URL"
ENV_NAVIDROME_USER: str = "MUSICDOWNLOADER_NAVIDROME_USER"
ENV_NAVIDROME_PASSWORD: str = "MUSICDOWNLOADER_NAVIDROME_PASSWORD"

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
    navidrome_url: str | None = None
    navidrome_user: str | None = None
    navidrome_password: str | None = None

    @property
    def navidrome_configured(self) -> bool:
        return bool(self.navidrome_url and self.navidrome_user and self.navidrome_password)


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

    raw_navidrome_url = source.get(ENV_NAVIDROME_URL, "").strip().rstrip("/")
    raw_navidrome_user = source.get(ENV_NAVIDROME_USER, "").strip()
    raw_navidrome_password = source.get(ENV_NAVIDROME_PASSWORD, "").strip()

    navidrome_fields = (raw_navidrome_url, raw_navidrome_user, raw_navidrome_password)
    if any(navidrome_fields) and not all(navidrome_fields):
        raise InvalidConfigError(
            "Configuração incompleta do Navidrome. Defina "
            f"{ENV_NAVIDROME_URL}, {ENV_NAVIDROME_USER} e {ENV_NAVIDROME_PASSWORD} juntos "
            "(ou deixe os três vazios para desativar)."
        )

    if raw_navidrome_url:
        parsed_nd = urlparse(raw_navidrome_url)
        if parsed_nd.scheme not in {"http", "https"} or not parsed_nd.netloc:
            raise InvalidConfigError(
                f"URL inválida para {ENV_NAVIDROME_URL}: '{raw_navidrome_url}'. "
                "Use um endereço completo como http://navidrome:4533."
            )

    return AppSettings(
        output_dir=output_dir,
        default_quality=default_quality,
        db_path=db_path,
        host=host,
        port=port,
        max_concurrent_downloads=max_concurrent_downloads,
        navidrome_url=raw_navidrome_url or None,
        navidrome_user=raw_navidrome_user or None,
        navidrome_password=raw_navidrome_password or None,
    )
