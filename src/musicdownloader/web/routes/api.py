"""Rotas da API REST e stream SSE do MusicDownloader."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask

from musicdownloader.core.config import AppSettings
from musicdownloader.core.downloader import AudioDownloader
from musicdownloader.core.models import DEFAULT_SEARCH_LIMIT
from musicdownloader.web.jobs import JobManager
from musicdownloader.web.navidrome import NavidromeClient
from musicdownloader.web.schemas import (
    BatchDownloadResponse,
    ClearHistoryResponse,
    CreateBatchDownloadRequest,
    CreateDownloadRequest,
    ExportZipRequest,
    FileEntryResponse,
    HealthResponse,
    InfoRequest,
    JobListResponse,
    JobResponse,
    LibraryResponse,
    MediaInfoResponse,
    NavidromeScanResponse,
    SearchResponse,
    UpdateFileMetadataRequest,
)
from musicdownloader.web.storage import MediaStorage

router = APIRouter(prefix="/api", tags=["api"])


def _get_settings(request: Request) -> AppSettings:
    return request.app.state.settings


def _get_downloader(request: Request) -> AudioDownloader:
    return request.app.state.downloader


def _get_job_manager(request: Request) -> JobManager:
    return request.app.state.job_manager


def _get_storage(request: Request) -> MediaStorage:
    return request.app.state.storage


def _get_navidrome(request: Request) -> NavidromeClient:
    return request.app.state.navidrome


def _cleanup_temp_file(path: Path) -> None:
    path.unlink(missing_ok=True)


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    """Retorna o estado operacional do servidor e disponibilidade do FFmpeg."""
    settings = _get_settings(request)
    manager = _get_job_manager(request)
    navidrome = _get_navidrome(request)
    ffmpeg_available = shutil.which("ffmpeg") is not None
    active_jobs, queued_jobs = manager.get_counts()

    return HealthResponse(
        status="ok" if ffmpeg_available else "degraded",
        ffmpeg_available=ffmpeg_available,
        navidrome_configured=navidrome.is_configured,
        output_dir=str(settings.output_dir),
        default_quality=settings.default_quality,
        max_concurrent_downloads=settings.max_concurrent_downloads,
        active_jobs=active_jobs,
        queued_jobs=queued_jobs,
    )


@router.post("/navidrome/scan", response_model=NavidromeScanResponse)
async def trigger_navidrome_scan(
    request: Request,
    full_scan: bool = Query(default=False, description="Solicita varredura completa no Navidrome."),
) -> NavidromeScanResponse:
    """Dispara manualmente uma varredura da biblioteca no Navidrome (se configurado)."""
    navidrome = _get_navidrome(request)
    result = await asyncio.to_thread(navidrome.trigger_scan, full_scan=full_scan)
    return NavidromeScanResponse(
        configured=result.configured,
        triggered=result.triggered,
        scanning=result.scanning,
        count=result.count,
        detail=result.detail,
    )


@router.post("/info", response_model=MediaInfoResponse)
async def fetch_media_info(payload: InfoRequest, request: Request) -> MediaInfoResponse:
    """Consulta metadados de um vídeo ou playlist sem realizar download."""
    downloader = _get_downloader(request)
    media = await asyncio.to_thread(
        downloader.fetch_info,
        payload.url,
        allow_playlist=payload.allow_playlist,
    )
    return MediaInfoResponse.from_domain(media)


@router.get("/search", response_model=SearchResponse)
async def search_youtube(
    request: Request,
    q: str = Query(default="", description="Termo de busca (música, artista ou título)."),
    limit: int = Query(
        default=DEFAULT_SEARCH_LIMIT,
        description="Quantidade máxima de resultados (1 a 20).",
    ),
) -> SearchResponse:
    """Pesquisa vídeos no YouTube por texto/artista sem realizar download."""
    downloader = _get_downloader(request)
    result = await asyncio.to_thread(downloader.search, q, limit=limit)
    return SearchResponse.from_domain(result)


@router.post("/downloads", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_download(payload: CreateDownloadRequest, request: Request) -> JobResponse:
    """Valida a requisição e enfileira o download em background."""
    manager = _get_job_manager(request)
    return manager.enqueue(payload)


@router.post(
    "/downloads/batch",
    response_model=BatchDownloadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_batch_download(
    payload: CreateBatchDownloadRequest,
    request: Request,
) -> BatchDownloadResponse:
    """Valida e enfileira múltiplas URLs do YouTube em lote."""
    manager = _get_job_manager(request)
    return manager.enqueue_batch(payload)


@router.get("/downloads", response_model=JobListResponse)
async def list_downloads(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
) -> JobListResponse:
    """Lista jobs de download (ativos e histórico persistido)."""
    manager = _get_job_manager(request)
    jobs = manager.list_jobs(limit=limit)
    active = sum(1 for job in jobs if job.status in {"queued", "downloading", "postprocessing"})
    return JobListResponse(total=len(jobs), active=active, jobs=jobs)


@router.get("/downloads/{job_id}", response_model=JobResponse)
async def get_download(job_id: str, request: Request) -> JobResponse:
    """Retorna o estado atual e detalhes de um job específico."""
    manager = _get_job_manager(request)
    return manager.get_job(job_id)


@router.post(
    "/downloads/{job_id}/cancel",
    response_model=JobResponse,
    status_code=status.HTTP_200_OK,
)
async def cancel_download(job_id: str, request: Request) -> JobResponse:
    """Cancela um download na fila ou em andamento."""
    manager = _get_job_manager(request)
    return manager.cancel_job(job_id)


@router.post(
    "/downloads/{job_id}/retry",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_download(job_id: str, request: Request) -> JobResponse:
    """Reenfileira um download que falhou ou foi cancelado."""
    manager = _get_job_manager(request)
    return manager.retry_job(job_id)


@router.delete("/downloads/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_download(job_id: str, request: Request) -> Response:
    """Remove um job finalizado do histórico."""
    manager = _get_job_manager(request)
    manager.delete_job(job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/downloads", response_model=ClearHistoryResponse)
async def clear_download_history(request: Request) -> ClearHistoryResponse:
    """Limpa todos os jobs concluídos ou falhos do histórico."""
    manager = _get_job_manager(request)
    deleted = manager.clear_finished_jobs()
    return ClearHistoryResponse(deleted_count=deleted)


@router.get("/events")
async def stream_events(request: Request) -> StreamingResponse:
    """Stream SSE unificado com eventos de fila, progresso e alterações na biblioteca."""
    manager = _get_job_manager(request)
    queue = manager.subscribe()

    async def _event_generator() -> AsyncIterator[str]:
        try:
            yield 'event: connected\ndata: {"status": "ok"}\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue

                if item is None:
                    break

                event_name, payload = item
                serialized = json.dumps(payload, ensure_ascii=False)
                yield f"event: {event_name}\ndata: {serialized}\n\n"
        finally:
            manager.unsubscribe(queue)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/files", response_model=LibraryResponse)
async def list_files(request: Request) -> LibraryResponse:
    """Lista os arquivos MP3 disponíveis no volume compartilhado."""
    storage = _get_storage(request)
    files = await asyncio.to_thread(storage.list_files)
    total_size = sum(item.size_bytes for item in files)
    return LibraryResponse(
        output_dir=str(storage.output_dir),
        total_files=len(files),
        total_size_bytes=total_size,
        files=[item.to_response() for item in files],
    )


@router.patch("/files/{relative_path:path}/metadata", response_model=FileEntryResponse)
async def update_file_metadata(
    relative_path: str,
    payload: UpdateFileMetadataRequest,
    request: Request,
) -> FileEntryResponse:
    """Atualiza tags ID3 (título, artista e álbum) de um MP3 no volume compartilhado."""
    storage = _get_storage(request)
    manager = _get_job_manager(request)
    navidrome = _get_navidrome(request)
    updated = await asyncio.to_thread(
        storage.update_metadata,
        relative_path,
        title=payload.title,
        artist=payload.artist,
        album=payload.album,
    )
    manager.publish_event(
        "files_changed",
        {"action": "metadata_updated", "relative_path": updated.relative_path},
    )
    navidrome.trigger_scan_async()
    return updated.to_response()


@router.get("/files/{relative_path:path}")
async def get_file(
    relative_path: str,
    request: Request,
    download: bool = Query(default=False, description="Força download como anexo."),
) -> FileResponse:
    """Faz streaming (Range/audio) ou download seguro de um MP3 do volume."""
    storage = _get_storage(request)
    target = storage.resolve_safe_path(relative_path)
    if download:
        return FileResponse(
            path=target,
            media_type="audio/mpeg",
            filename=target.name,
            content_disposition_type="attachment",
        )
    return FileResponse(path=target, media_type="audio/mpeg")


@router.delete("/files/{relative_path:path}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(relative_path: str, request: Request) -> Response:
    """Exclui um arquivo MP3 do volume compartilhado."""
    storage = _get_storage(request)
    manager = _get_job_manager(request)
    navidrome = _get_navidrome(request)
    deleted_path = await asyncio.to_thread(storage.delete_file, relative_path)
    manager.publish_event("files_changed", {"action": "deleted", "relative_path": deleted_path})
    navidrome.trigger_scan_async()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/export/zip")
async def export_folder_zip(
    request: Request,
    folder: str | None = Query(
        default=None,
        description="Subpasta de playlist no volume (omita para exportar toda a biblioteca).",
    ),
) -> FileResponse:
    """Empacota e entrega arquivos MP3 da biblioteca ou de uma pasta de playlist em .zip."""
    storage = _get_storage(request)
    archive_name, entries = await asyncio.to_thread(storage.resolve_folder_files, folder)
    zip_path = await asyncio.to_thread(storage.create_zip_archive, entries)
    return FileResponse(
        path=zip_path,
        media_type="application/zip",
        filename=archive_name,
        content_disposition_type="attachment",
        background=BackgroundTask(_cleanup_temp_file, zip_path),
    )


@router.post("/export/zip")
async def export_selected_zip(
    payload: ExportZipRequest,
    request: Request,
) -> FileResponse:
    """Empacota e entrega uma seleção específica de arquivos MP3 em .zip."""
    storage = _get_storage(request)
    archive_name, entries = await asyncio.to_thread(
        storage.resolve_many_paths,
        payload.relative_paths,
        archive_name=payload.archive_name,
    )
    zip_path = await asyncio.to_thread(storage.create_zip_archive, entries)
    return FileResponse(
        path=zip_path,
        media_type="application/zip",
        filename=archive_name,
        content_disposition_type="attachment",
        background=BackgroundTask(_cleanup_temp_file, zip_path),
    )
