"""Schemas Pydantic (contratos HTTP e SSE) da API web do MusicDownloader."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from musicdownloader.core.models import MediaInfo, SearchResult, SearchResultItem, TrackInfo

JobStatus = Literal["queued", "downloading", "postprocessing", "completed", "failed", "cancelled"]
MAX_BATCH_URLS: int = 50


class InfoRequest(BaseModel):
    """Payload para consultar metadados de uma URL do YouTube."""

    url: str = Field(..., min_length=1, description="URL de vídeo ou playlist do YouTube.")
    allow_playlist: bool = Field(
        default=False,
        description="Quando verdadeiro, trata URLs de vídeo com parâmetro list= como playlist.",
    )


class TrackInfoResponse(BaseModel):
    """Metadados de uma faixa individual na prévia."""

    video_id: str
    title: str
    url: str
    uploader: str | None = None
    duration_seconds: int | None = None

    @classmethod
    def from_domain(cls, track: TrackInfo) -> TrackInfoResponse:
        return cls(
            video_id=track.video_id,
            title=track.title,
            url=track.url,
            uploader=track.uploader,
            duration_seconds=track.duration_seconds,
        )


class MediaInfoResponse(BaseModel):
    """Resposta da consulta de metadados antes do download."""

    title: str
    url: str
    is_playlist: bool
    track_count: int
    uploader: str | None = None
    duration_seconds: int | None = None
    tracks: list[TrackInfoResponse]

    @classmethod
    def from_domain(cls, info: MediaInfo) -> MediaInfoResponse:
        return cls(
            title=info.title,
            url=info.url,
            is_playlist=info.is_playlist,
            track_count=info.track_count,
            uploader=info.uploader,
            duration_seconds=info.duration_seconds,
            tracks=[TrackInfoResponse.from_domain(t) for t in info.tracks],
        )


class SearchResultItemResponse(BaseModel):
    """Item retornado na busca textual do YouTube."""

    video_id: str
    title: str
    url: str
    uploader: str | None = None
    duration_seconds: int | None = None
    thumbnail_url: str | None = None
    view_count: int | None = None

    @classmethod
    def from_domain(cls, item: SearchResultItem) -> SearchResultItemResponse:
        return cls(
            video_id=item.video_id,
            title=item.title,
            url=item.url,
            uploader=item.uploader,
            duration_seconds=item.duration_seconds,
            thumbnail_url=item.thumbnail_url,
            view_count=item.view_count,
        )


class SearchResponse(BaseModel):
    """Resultado consolidado de uma busca no YouTube."""

    query: str
    count: int
    items: list[SearchResultItemResponse]

    @classmethod
    def from_domain(cls, result: SearchResult) -> SearchResponse:
        return cls(
            query=result.query,
            count=result.count,
            items=[SearchResultItemResponse.from_domain(item) for item in result.items],
        )


class CreateDownloadRequest(BaseModel):
    """Payload para enfileirar um novo download de áudio em MP3."""

    url: str = Field(..., min_length=1, description="URL de vídeo ou playlist do YouTube.")
    audio_quality: str | None = Field(
        default=None,
        description="Qualidade de áudio em kbps (128, 192, 256 ou 320). Padrão do servidor.",
    )
    allow_playlist: bool = False
    embed_thumbnail: bool = True
    embed_metadata: bool = True
    title_hint: str | None = Field(
        default=None,
        max_length=240,
        description="Título opcional (ex.: obtido na prévia) para exibição imediata na fila.",
    )


class CreateBatchDownloadRequest(BaseModel):
    """Payload para enfileirar múltiplas URLs do YouTube de uma só vez."""

    urls: list[str] = Field(
        ...,
        min_length=1,
        description=(
            "Lista de URLs do YouTube (linhas vazias, comentários '#' e duplicadas são ignorados)."
        ),
    )
    audio_quality: str | None = Field(
        default=None,
        description="Qualidade de áudio em kbps (128, 192, 256 ou 320). Padrão do servidor.",
    )
    allow_playlist: bool = False
    embed_thumbnail: bool = True
    embed_metadata: bool = True


class BatchRejectedItem(BaseModel):
    """Item rejeitado durante a validação de um download em lote."""

    url: str
    reason: str


class BatchDownloadResponse(BaseModel):
    """Resultado consolidado do enfileiramento de um download em lote."""

    created_count: int
    rejected_count: int
    jobs: list[JobResponse]
    rejected: list[BatchRejectedItem]


class ExportZipRequest(BaseModel):
    """Payload para exportar uma seleção específica de arquivos MP3 em .zip."""

    relative_paths: list[str] = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Caminhos relativos dos arquivos .mp3 dentro do volume.",
    )
    archive_name: str | None = Field(
        default=None,
        max_length=120,
        description="Nome sugerido para o arquivo .zip baixado.",
    )


class DownloadedTrackResponse(BaseModel):
    """Faixa baixada e salva no volume de saída."""

    title: str
    relative_path: str
    filename: str
    uploader: str | None = None
    duration_seconds: int | None = None
    source_url: str | None = None


class FailedTrackResponse(BaseModel):
    """Faixa que falhou durante o processamento de uma playlist."""

    title: str
    reason: str
    source_url: str | None = None


class JobResponse(BaseModel):
    """Representação completa de um job de download na fila ou histórico."""

    id: str
    url: str
    title: str
    status: JobStatus
    audio_quality: str
    allow_playlist: bool
    embed_thumbnail: bool
    embed_metadata: bool
    percent: float = 0.0
    stage: str = ""
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed_bytes_per_sec: float | None = None
    eta_seconds: int | None = None
    track_index: int | None = None
    track_total: int | None = None
    tracks: list[DownloadedTrackResponse] = Field(default_factory=list)
    failures: list[FailedTrackResponse] = Field(default_factory=list)
    error_message: str | None = None
    created_at: str
    updated_at: str
    finished_at: str | None = None


class JobListResponse(BaseModel):
    """Lista de jobs persistidos com contadores rápidos."""

    total: int
    active: int
    jobs: list[JobResponse]


class ClearHistoryResponse(BaseModel):
    """Resultado da limpeza de jobs finalizados do histórico."""

    deleted_count: int


class FileEntryResponse(BaseModel):
    """Arquivo MP3 disponível no volume compartilhado."""

    relative_path: str
    filename: str
    folder: str
    title: str
    artist: str | None = None
    album: str | None = None
    duration_seconds: int | None = None
    bitrate_kbps: int | None = None
    size_bytes: int
    modified_at: str


class UpdateFileMetadataRequest(BaseModel):
    """Payload para atualizar tags ID3 de um arquivo MP3 na biblioteca."""

    title: str = Field(..., min_length=1, max_length=240, description="Título da faixa (TIT2).")
    artist: str | None = Field(default=None, max_length=240, description="Artista (TPE1).")
    album: str | None = Field(default=None, max_length=240, description="Álbum (TALB).")


class LibraryResponse(BaseModel):
    """Visão consolidada dos arquivos MP3 do volume."""

    output_dir: str
    total_files: int
    total_size_bytes: int
    files: list[FileEntryResponse]


class HealthResponse(BaseModel):
    """Status de saúde do servidor web."""

    status: Literal["ok", "degraded"]
    ffmpeg_available: bool
    navidrome_configured: bool = False
    output_dir: str
    default_quality: str
    max_concurrent_downloads: int
    active_jobs: int
    queued_jobs: int


class NavidromeScanResponse(BaseModel):
    """Resultado do disparo manual de scan no Navidrome."""

    configured: bool
    triggered: bool
    scanning: bool | None = None
    count: int | None = None
    detail: str


class ErrorResponse(BaseModel):
    """Formato padrão de erro da API."""

    detail: str
    error_code: str
