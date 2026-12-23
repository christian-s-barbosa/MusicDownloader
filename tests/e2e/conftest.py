"""Infraestrutura offline de servidor local e navegador Playwright para testes E2E."""

from __future__ import annotations

import shutil
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import Browser, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from musicdownloader.core.config import AppSettings
from musicdownloader.core.downloader import AudioDownloader
from musicdownloader.core.exceptions import DownloadCancelledError, DownloadError
from musicdownloader.core.models import (
    DownloadedTrack,
    DownloadProgress,
    DownloadRequest,
    DownloadResult,
    MediaInfo,
    ProgressCallback,
    SearchResult,
    SearchResultItem,
    TrackInfo,
)
from musicdownloader.core.validators import (
    validate_search_limit,
    validate_search_query,
    validate_youtube_url,
)
from musicdownloader.web.app import create_app
from tests.mp3_factory import write_valid_mp3


class E2EAudioDownloader(AudioDownloader):
    """Dublê determinístico para testes E2E gerando arquivos MP3 reais com tags ID3."""

    def __init__(
        self,
        *,
        gate: threading.Event | None = None,
        started_event: threading.Event | None = None,
        should_fail: bool = False,
        track_filename: str = "Easy Lover.mp3",
        id3_title: str = "Easy Lover (ID3 Real)",
        id3_artist: str = "Philip Bailey & Phil Collins",
        duration_seconds: float = 2.0,
    ) -> None:
        super().__init__()
        self.gate = gate
        self.started_event = started_event
        self.should_fail = should_fail
        self.track_filename = track_filename
        self.id3_title = id3_title
        self.id3_artist = id3_artist
        self.duration_seconds = duration_seconds
        self.calls: list[DownloadRequest] = []

    def search(self, query: str, *, limit: int = 8) -> SearchResult:
        clean = validate_search_query(query)
        validate_search_limit(limit)
        if self.should_fail:
            raise DownloadError("Falha simulada ao pesquisar no YouTube.")
        items = (
            SearchResultItem(
                video_id="JkRKT6T0QLg",
                title="Easy Lover (Official)",
                url="https://www.youtube.com/watch?v=JkRKT6T0QLg",
                uploader=self.id3_artist,
                duration_seconds=287,
                thumbnail_url=None,
                view_count=1_200_000,
            ),
            SearchResultItem(
                video_id="live9999999",
                title="Easy Lover (Acústico)",
                url="https://www.youtube.com/watch?v=live9999999",
                uploader="Canal Ao Vivo",
                duration_seconds=245,
                thumbnail_url=None,
                view_count=85_000,
            ),
        )
        return SearchResult(query=clean, items=items[:limit])

    def fetch_info(self, url: str, *, allow_playlist: bool = False) -> MediaInfo:
        clean = validate_youtube_url(url)
        if self.should_fail:
            raise DownloadError("Falha simulada ao consultar YouTube.")

        return MediaInfo(
            title="Easy Lover",
            url=clean,
            is_playlist=False,
            uploader=self.id3_artist,
            duration_seconds=287,
            tracks=(
                TrackInfo(
                    video_id="JkRKT6T0QLg",
                    title="Easy Lover",
                    url=clean,
                    uploader=self.id3_artist,
                    duration_seconds=287,
                ),
            ),
        )

    def download(
        self,
        request: DownloadRequest,
        on_progress: ProgressCallback | None = None,
        *,
        cancel_event: threading.Event | None = None,
    ) -> DownloadResult:
        self.calls.append(request)

        if on_progress is not None:
            on_progress(
                DownloadProgress(
                    status="downloading",
                    title="Easy Lover",
                    downloaded_bytes=512,
                    total_bytes=1024,
                    percent=50.0,
                    speed_bytes_per_sec=4096.0,
                    eta_seconds=2,
                )
            )

        if self.started_event is not None:
            self.started_event.set()

        if self.gate is not None:
            self.gate.wait(timeout=10.0)

        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError("Download cancelado pelo usuário.")

        if self.should_fail:
            raise DownloadError("Falha simulada no download.")

        if on_progress is not None:
            on_progress(
                DownloadProgress(
                    status="postprocessing",
                    title="Easy Lover",
                    percent=100.0,
                    postprocessor="FFmpegExtractAudio",
                )
            )

        filepath = request.output_dir / self.track_filename
        resolved_title = self.id3_title
        if len(self.calls) > 1 and filepath.exists():
            stem = Path(self.track_filename).stem
            filepath = request.output_dir / f"{stem} ({len(self.calls)}).mp3"
            resolved_title = f"{self.id3_title} #{len(self.calls)}"

        write_valid_mp3(
            filepath,
            duration_seconds=self.duration_seconds,
            title=resolved_title if request.embed_metadata else None,
            artist=self.id3_artist if request.embed_metadata else None,
        )

        return DownloadResult(
            tracks=(
                DownloadedTrack(
                    title=resolved_title,
                    filepath=filepath,
                    uploader=self.id3_artist,
                    duration_seconds=int(round(self.duration_seconds)),
                    source_url=request.url,
                ),
            ),
            failures=(),
            output_dir=request.output_dir,
            is_playlist=False,
        )


@dataclass
class LiveServerHandle:
    """Referência ao servidor FastAPI local rodando em porta efêmera para o teste E2E."""

    base_url: str
    output_dir: Path
    downloader: E2EAudioDownloader
    _server: uvicorn.Server
    _thread: threading.Thread
    _socket: socket.socket

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=5.0)
        self._socket.close()


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    """Inicia o Chromium headless uma única vez por sessão E2E."""
    with sync_playwright() as playwright:
        try:
            launched = playwright.chromium.launch(
                headless=True,
                args=["--autoplay-policy=no-user-gesture-required"],
            )
        except PlaywrightError as exc:
            pytest.fail(
                "Não foi possível iniciar o Chromium do Playwright. "
                "Execute `uv run playwright install chromium` antes de rodar "
                "`uv run pytest -m e2e`.\n"
                f"Detalhes: {exc}"
            )
        try:
            yield launched
        finally:
            launched.close()


@pytest.fixture
def start_live_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[..., LiveServerHandle]]:
    """Fábrica de servidores FastAPI reais em porta efêmera com isolamento completo."""
    handles: list[LiveServerHandle] = []

    def _start(
        *,
        downloader: E2EAudioDownloader | None = None,
        ffmpeg_available: bool = True,
    ) -> LiveServerHandle:
        monkeypatch.setattr(
            shutil,
            "which",
            (lambda _: "/usr/bin/ffmpeg") if ffmpeg_available else (lambda _: None),
        )

        instance_id = len(handles)
        output_dir = tmp_path / f"downloads_{instance_id}"
        db_path = tmp_path / f"data_{instance_id}" / "musicdownloader.db"
        resolved_downloader = downloader or E2EAudioDownloader()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])

        settings = AppSettings(
            output_dir=output_dir,
            default_quality="192",
            db_path=db_path,
            host="127.0.0.1",
            port=port,
            max_concurrent_downloads=2,
        )
        app = create_app(settings=settings, downloader=resolved_downloader)

        config = uvicorn.Config(
            app=app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            timeout_graceful_shutdown=1,
        )
        server = uvicorn.Server(config)
        # Signal handlers não podem ser instalados fora da thread principal.
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

        thread = threading.Thread(
            target=server.run,
            kwargs={"sockets": [sock]},
            daemon=True,
        )
        thread.start()

        deadline = time.monotonic() + 5.0
        while not server.started and time.monotonic() < deadline:
            if not thread.is_alive():
                sock.close()
                raise RuntimeError("Servidor Uvicorn encerrou inesperadamente ao iniciar.")
            time.sleep(0.05)

        if not server.started:
            server.should_exit = True
            thread.join(timeout=2.0)
            sock.close()
            raise TimeoutError("Servidor Uvicorn não iniciou dentro do tempo limite.")

        handle = LiveServerHandle(
            base_url=f"http://127.0.0.1:{port}",
            output_dir=output_dir,
            downloader=resolved_downloader,
            _server=server,
            _thread=thread,
            _socket=sock,
        )
        handles.append(handle)
        return handle

    yield _start

    for handle in reversed(handles):
        handle.stop()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    """Cria um contexto e página isolados por teste E2E."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    tab = context.new_page()
    try:
        yield tab
    finally:
        context.close()
