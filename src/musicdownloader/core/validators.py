"""Validação e normalização de entradas do domínio."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from musicdownloader.core.exceptions import (
    InvalidQualityError,
    InvalidSearchQueryError,
    InvalidUrlError,
)
from musicdownloader.core.models import (
    MAX_SEARCH_LIMIT,
    MAX_SEARCH_QUERY_LENGTH,
    MIN_SEARCH_LIMIT,
    VALID_AUDIO_QUALITIES,
)

_YOUTUBE_STANDARD_HOSTS: frozenset[str] = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
    }
)
_YOUTUBE_SHORT_HOSTS: frozenset[str] = frozenset({"youtu.be", "www.youtu.be"})
_ALLOWED_YOUTUBE_PREFIXES: tuple[str, ...] = ("/shorts/", "/live/", "/embed/")


def validate_youtube_url(url: str) -> str:
    """Valida se a string é uma URL suportada do YouTube e retorna o valor normalizado."""
    cleaned = url.strip()
    if not cleaned:
        raise InvalidUrlError("A URL não pode estar vazia.")

    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise InvalidUrlError(f"URL inválida: '{cleaned}'. Informe um link completo (https://...).")

    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    query = parse_qs(parsed.query)

    if host in _YOUTUBE_SHORT_HOSTS:
        video_id = path.strip("/")
        if not video_id or "/" in video_id:
            raise InvalidUrlError(f"URL curta do YouTube incompleta: '{cleaned}'.")
        return cleaned

    if host in _YOUTUBE_STANDARD_HOSTS:
        if path == "/watch" and query.get("v"):
            return cleaned
        if path == "/playlist" and query.get("list"):
            return cleaned
        for prefix in _ALLOWED_YOUTUBE_PREFIXES:
            if path.startswith(prefix) and path.removeprefix(prefix).strip("/"):
                return cleaned
        raise InvalidUrlError(
            f"URL do YouTube não suportada: '{cleaned}'. "
            "Use um link de vídeo (/watch, /shorts, youtu.be) ou playlist (/playlist)."
        )

    raise InvalidUrlError(f"Domínio não suportado: '{host}'. Apenas links do YouTube são aceitos.")


def is_direct_playlist_url(url: str) -> bool:
    """Indica se a URL aponta diretamente para uma página de playlist (/playlist?list=...)."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    query = parse_qs(parsed.query)
    return (
        host in _YOUTUBE_STANDARD_HOSTS and parsed.path == "/playlist" and bool(query.get("list"))
    )


def validate_audio_quality(quality: str) -> str:
    """Normaliza e valida o bitrate de áudio solicitado para MP3."""
    normalized = quality.strip().lower()
    for suffix in ("kbps", "k"):
        if normalized.endswith(suffix):
            normalized = normalized.removesuffix(suffix).strip()
            break

    if normalized not in VALID_AUDIO_QUALITIES:
        valid_list = ", ".join(VALID_AUDIO_QUALITIES)
        raise InvalidQualityError(
            f"Qualidade de áudio inválida: '{quality}'. Valores aceitos: {valid_list} (kbps)."
        )
    return normalized


def validate_search_query(query: str) -> str:
    """Normaliza e valida um termo de busca textual para o YouTube."""
    cleaned = " ".join(query.split())
    if not cleaned:
        raise InvalidSearchQueryError("Informe um termo de busca para pesquisar no YouTube.")
    if len(cleaned) > MAX_SEARCH_QUERY_LENGTH:
        raise InvalidSearchQueryError(
            f"Termo de busca muito longo (máximo de {MAX_SEARCH_QUERY_LENGTH} caracteres)."
        )
    return cleaned


def validate_search_limit(limit: int) -> int:
    """Valida a quantidade máxima de resultados solicitada em uma busca."""
    if not (MIN_SEARCH_LIMIT <= limit <= MAX_SEARCH_LIMIT):
        raise InvalidSearchQueryError(
            f"Limite de resultados inválido: {limit}. "
            f"Informe um valor entre {MIN_SEARCH_LIMIT} e {MAX_SEARCH_LIMIT}."
        )
    return limit
