"""Modelos de dados (contratos) do núcleo MusicDownloader."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

VALID_AUDIO_QUALITIES: tuple[str, ...] = ("128", "192", "256", "320")
DEFAULT_AUDIO_QUALITY: str = "192"
DEFAULT_OUTPUT_DIR: Path = Path("downloads")
DEFAULT_SEARCH_LIMIT: int = 8
MIN_SEARCH_LIMIT: int = 1
MAX_SEARCH_LIMIT: int = 20
MAX_SEARCH_QUERY_LENGTH: int = 200

ProgressStatus = Literal["downloading", "postprocessing", "finished"]


@dataclass(frozen=True, slots=True)
class DownloadRequest:
    """Parâmetros de entrada para solicitar um download de áudio em MP3."""

    url: str
    output_dir: Path = DEFAULT_OUTPUT_DIR
    audio_quality: str = DEFAULT_AUDIO_QUALITY
    allow_playlist: bool = False
    embed_thumbnail: bool = True
    embed_metadata: bool = True


@dataclass(frozen=True, slots=True)
class TrackInfo:
    """Metadados de uma faixa individual obtidos antes do download."""

    video_id: str
    title: str
    url: str
    uploader: str | None = None
    duration_seconds: int | None = None


@dataclass(frozen=True, slots=True)
class MediaInfo:
    """Resultado da consulta de metadados (vídeo único ou playlist)."""

    title: str
    url: str
    is_playlist: bool
    tracks: tuple[TrackInfo, ...]
    uploader: str | None = None
    duration_seconds: int | None = None

    @property
    def track_count(self) -> int:
        return len(self.tracks)


@dataclass(frozen=True, slots=True)
class SearchResultItem:
    """Item retornado por uma busca textual no YouTube."""

    video_id: str
    title: str
    url: str
    uploader: str | None = None
    duration_seconds: int | None = None
    thumbnail_url: str | None = None
    view_count: int | None = None


@dataclass(frozen=True, slots=True)
class SearchResult:
    """Resultado consolidado de uma pesquisa textual no YouTube."""

    query: str
    items: tuple[SearchResultItem, ...]

    @property
    def count(self) -> int:
        return len(self.items)


@dataclass(frozen=True, slots=True)
class DownloadProgress:
    """Evento tipado de progresso emitido durante o download e pós-processamento."""

    status: ProgressStatus
    title: str
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    percent: float | None = None
    speed_bytes_per_sec: float | None = None
    eta_seconds: int | None = None
    track_index: int | None = None
    track_total: int | None = None
    postprocessor: str | None = None


type ProgressCallback = Callable[[DownloadProgress], None]


@dataclass(frozen=True, slots=True)
class DownloadedTrack:
    """Representa uma faixa baixada e convertida com sucesso."""

    title: str
    filepath: Path
    uploader: str | None = None
    duration_seconds: int | None = None
    source_url: str | None = None


@dataclass(frozen=True, slots=True)
class FailedTrack:
    """Representa uma faixa que falhou durante um download (ex.: item indisponível em playlist)."""

    title: str
    reason: str
    source_url: str | None = None


@dataclass(frozen=True, slots=True)
class DownloadResult:
    """Resultado consolidado de uma operação de download."""

    tracks: tuple[DownloadedTrack, ...]
    failures: tuple[FailedTrack, ...] = ()
    output_dir: Path = DEFAULT_OUTPUT_DIR
    is_playlist: bool = False

    @property
    def succeeded_count(self) -> int:
        return len(self.tracks)

    @property
    def failed_count(self) -> int:
        return len(self.failures)

    @property
    def has_failures(self) -> bool:
        return bool(self.failures)
