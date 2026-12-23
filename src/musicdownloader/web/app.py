"""Fábrica da aplicação FastAPI do MusicDownloader (Fase 2)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from musicdownloader.core.config import AppSettings, load_settings
from musicdownloader.core.downloader import AudioDownloader
from musicdownloader.core.exceptions import (
    DownloadError,
    FfmpegNotFoundError,
    InvalidConfigError,
    InvalidQualityError,
    InvalidSearchQueryError,
    InvalidUrlError,
)
from musicdownloader.web.jobs import JobConflictError, JobManager, JobNotFoundError
from musicdownloader.web.navidrome import NavidromeClient
from musicdownloader.web.repository import JobRepository
from musicdownloader.web.routes.api import router as api_router
from musicdownloader.web.routes.ui import STATIC_DIR
from musicdownloader.web.routes.ui import router as ui_router
from musicdownloader.web.storage import (
    InvalidMediaPathError,
    MediaFileNotFoundError,
    MediaMetadataError,
    MediaStorage,
)


def _error_response(status_code: int, detail: str, error_code: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"detail": detail, "error_code": error_code},
    )


def create_app(
    *,
    settings: AppSettings | None = None,
    downloader: AudioDownloader | None = None,
    navidrome_client: NavidromeClient | None = None,
) -> FastAPI:
    """Cria e configura a instância FastAPI com injeção de dependências."""
    resolved_settings = settings or load_settings()
    resolved_downloader = downloader or AudioDownloader()
    resolved_navidrome = navidrome_client or NavidromeClient.from_settings(resolved_settings)
    repository = JobRepository(resolved_settings.db_path)
    storage = MediaStorage(resolved_settings.output_dir)
    job_manager = JobManager(
        settings=resolved_settings,
        repository=repository,
        storage=storage,
        downloader=resolved_downloader,
        on_library_changed=resolved_navidrome.trigger_scan_async,
    )

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved_settings.output_dir.mkdir(parents=True, exist_ok=True)
        loop = asyncio.get_running_loop()
        job_manager.start(loop)
        try:
            yield
        finally:
            job_manager.shutdown()

    app = FastAPI(
        title="MusicDownloader",
        description="Servidor local para baixar áudio do YouTube em MP3 com metadados e capa.",
        version="1.0.0",
        lifespan=_lifespan,
    )

    app.state.settings = resolved_settings
    app.state.downloader = resolved_downloader
    app.state.navidrome = resolved_navidrome
    app.state.repository = repository
    app.state.storage = storage
    app.state.job_manager = job_manager

    @app.exception_handler(InvalidUrlError)
    async def _handle_invalid_url(_: Request, exc: InvalidUrlError) -> JSONResponse:
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            str(exc),
            "invalid_url",
        )

    @app.exception_handler(InvalidQualityError)
    async def _handle_invalid_quality(_: Request, exc: InvalidQualityError) -> JSONResponse:
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            str(exc),
            "invalid_quality",
        )

    @app.exception_handler(InvalidSearchQueryError)
    async def _handle_invalid_search_query(
        _: Request,
        exc: InvalidSearchQueryError,
    ) -> JSONResponse:
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            str(exc),
            "invalid_search_query",
        )

    @app.exception_handler(InvalidConfigError)
    async def _handle_invalid_config(_: Request, exc: InvalidConfigError) -> JSONResponse:
        return _error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            str(exc),
            "invalid_config",
        )

    @app.exception_handler(FfmpegNotFoundError)
    async def _handle_missing_ffmpeg(_: Request, exc: FfmpegNotFoundError) -> JSONResponse:
        return _error_response(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            str(exc),
            "ffmpeg_not_found",
        )

    @app.exception_handler(DownloadError)
    async def _handle_download_error(_: Request, exc: DownloadError) -> JSONResponse:
        return _error_response(
            status.HTTP_502_BAD_GATEWAY,
            str(exc),
            "download_error",
        )

    @app.exception_handler(JobNotFoundError)
    async def _handle_job_not_found(_: Request, exc: JobNotFoundError) -> JSONResponse:
        return _error_response(
            status.HTTP_404_NOT_FOUND,
            str(exc),
            "job_not_found",
        )

    @app.exception_handler(JobConflictError)
    async def _handle_job_conflict(_: Request, exc: JobConflictError) -> JSONResponse:
        return _error_response(
            status.HTTP_409_CONFLICT,
            str(exc),
            "job_conflict",
        )

    @app.exception_handler(InvalidMediaPathError)
    async def _handle_invalid_media_path(_: Request, exc: InvalidMediaPathError) -> JSONResponse:
        return _error_response(
            status.HTTP_400_BAD_REQUEST,
            str(exc),
            "invalid_media_path",
        )

    @app.exception_handler(MediaFileNotFoundError)
    async def _handle_media_not_found(_: Request, exc: MediaFileNotFoundError) -> JSONResponse:
        return _error_response(
            status.HTTP_404_NOT_FOUND,
            str(exc),
            "media_file_not_found",
        )

    @app.exception_handler(MediaMetadataError)
    async def _handle_media_metadata_error(_: Request, exc: MediaMetadataError) -> JSONResponse:
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            str(exc),
            "media_metadata_error",
        )

    app.include_router(api_router)
    app.include_router(ui_router)
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    return app
