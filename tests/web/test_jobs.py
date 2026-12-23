from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

import pytest

from musicdownloader.core.config import AppSettings
from musicdownloader.core.downloader import AudioDownloader
from musicdownloader.core.exceptions import DownloadCancelledError, DownloadError
from musicdownloader.core.models import (
    DownloadedTrack,
    DownloadProgress,
    DownloadRequest,
    DownloadResult,
    FailedTrack,
    ProgressCallback,
)
from musicdownloader.web.jobs import JobConflictError, JobManager, JobNotFoundError
from musicdownloader.web.repository import JobRepository
from musicdownloader.web.schemas import CreateDownloadRequest
from musicdownloader.web.storage import MediaStorage


class ControlledDownloader(AudioDownloader):
    """Dublê sincronizável para testar concorrência, progresso SSE e cenários de playlist."""

    def __init__(
        self,
        *,
        gate: threading.Event | None = None,
        started_event: threading.Event | None = None,
        mode: str = "single",
    ) -> None:
        super().__init__()
        self._gate = gate
        self._started_event = started_event
        self._mode = mode
        self._lock = threading.Lock()
        self.active_now = 0
        self.max_parallel = 0

    def download(
        self,
        request: DownloadRequest,
        on_progress: ProgressCallback | None = None,
        *,
        cancel_event: threading.Event | None = None,
    ) -> DownloadResult:
        with self._lock:
            self.active_now += 1
            self.max_parallel = max(self.max_parallel, self.active_now)

        if self._started_event is not None:
            self._started_event.set()

        try:
            if self._gate is not None:
                self._gate.wait(timeout=3.0)

            if cancel_event is not None and cancel_event.is_set():
                raise DownloadCancelledError("Download cancelado pelo usuário.")

            if self._mode == "error":
                raise DownloadError("Erro de rede simulado.")

            if on_progress is not None:
                on_progress(
                    DownloadProgress(
                        status="downloading",
                        title="Faixa SSE",
                        downloaded_bytes=256,
                        total_bytes=1024,
                        percent=25.0,
                        speed_bytes_per_sec=1024.0,
                        eta_seconds=3,
                    )
                )
                on_progress(
                    DownloadProgress(
                        status="postprocessing",
                        title="Faixa SSE",
                        percent=100.0,
                        postprocessor="EmbedThumbnail",
                    )
                )

            request.output_dir.mkdir(parents=True, exist_ok=True)

            if self._mode == "playlist_all_failed":
                return DownloadResult(
                    tracks=(),
                    failures=(
                        FailedTrack(title="Faixa #1", reason="Vídeo privado."),
                        FailedTrack(title="Faixa #2", reason="Vídeo removido."),
                    ),
                    output_dir=request.output_dir,
                    is_playlist=True,
                )

            if self._mode == "playlist_partial":
                pl_dir = request.output_dir / "Mix Parcial"
                pl_dir.mkdir(parents=True, exist_ok=True)
                track_file = pl_dir / "01 - Faixa OK.mp3"
                track_file.write_bytes(b"mp3-ok")
                return DownloadResult(
                    tracks=(
                        DownloadedTrack(
                            title="Faixa OK",
                            filepath=track_file,
                            uploader="Canal Mix",
                            duration_seconds=200,
                            source_url=request.url,
                        ),
                    ),
                    failures=(FailedTrack(title="Faixa #2", reason="Indisponível no país."),),
                    output_dir=request.output_dir,
                    is_playlist=True,
                )

            out_file = request.output_dir / f"track-{time.time_ns()}.mp3"
            out_file.write_bytes(b"mp3-single")
            return DownloadResult(
                tracks=(
                    DownloadedTrack(
                        title="Faixa SSE",
                        filepath=out_file,
                        uploader="Artista",
                        duration_seconds=180,
                        source_url=request.url,
                    ),
                ),
                failures=(),
                output_dir=request.output_dir,
                is_playlist=False,
            )
        finally:
            with self._lock:
                self.active_now -= 1


def _build_manager(
    tmp_path: Path,
    downloader: AudioDownloader,
    *,
    max_concurrent: int = 2,
) -> JobManager:
    settings = AppSettings(
        output_dir=tmp_path / "downloads",
        default_quality="192",
        db_path=tmp_path / "data" / "jobs.db",
        max_concurrent_downloads=max_concurrent,
    )
    return JobManager(
        settings=settings,
        repository=JobRepository(settings.db_path),
        storage=MediaStorage(settings.output_dir),
        downloader=downloader,
    )


def test_job_manager_emits_full_sse_event_sequence(tmp_path: Path) -> None:
    async def _scenario() -> list[tuple[str, dict[str, object]]]:
        manager = _build_manager(tmp_path, ControlledDownloader(mode="single"))
        manager.start(asyncio.get_running_loop())
        queue = manager.subscribe()
        events: list[tuple[str, dict[str, object]]] = []
        try:
            manager.enqueue(
                CreateDownloadRequest(
                    url="https://www.youtube.com/watch?v=JkRKT6T0QLg",
                    title_hint="Prévia SSE",
                )
            )
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                item = await asyncio.wait_for(queue.get(), timeout=2.0)
                assert item is not None
                events.append(item)
                if item[0] == "job_completed":
                    break
        finally:
            manager.unsubscribe(queue)
            manager.shutdown()
        return events

    events = asyncio.run(_scenario())
    names = [name for name, _ in events]
    assert names[0] == "job_created"
    assert "job_progress" in names
    assert names[-1] == "job_completed"

    progress_stages = [payload["stage"] for name, payload in events if name == "job_progress"]
    assert any("Baixando áudio" in str(stage) for stage in progress_stages)
    assert any("Embutindo capa" in str(stage) for stage in progress_stages)


def test_job_manager_respects_max_concurrent_downloads_limit(tmp_path: Path) -> None:
    async def _scenario() -> int:
        gate = threading.Event()
        downloader = ControlledDownloader(gate=gate, mode="single")
        manager = _build_manager(tmp_path, downloader, max_concurrent=1)
        manager.start(asyncio.get_running_loop())
        try:
            job_a = manager.enqueue(
                CreateDownloadRequest(url="https://www.youtube.com/watch?v=videoA00001")
            )
            job_b = manager.enqueue(
                CreateDownloadRequest(url="https://www.youtube.com/watch?v=videoB00002")
            )
            await asyncio.sleep(0.15)
            active, queued = manager.get_counts()
            assert active == 1
            assert queued == 1

            # Não pode excluir um job enquanto está ativo/enfileirado
            with pytest.raises(JobConflictError):
                manager.delete_job(job_a.id)

            gate.set()

            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                st_a = manager.get_job(job_a.id).status
                st_b = manager.get_job(job_b.id).status
                if st_a == "completed" and st_b == "completed":
                    break
                await asyncio.sleep(0.05)

            assert manager.get_job(job_a.id).status == "completed"
            assert manager.get_job(job_b.id).status == "completed"
            return downloader.max_parallel
        finally:
            manager.shutdown()

    assert asyncio.run(_scenario()) == 1


def test_job_manager_marks_playlist_with_partial_failures_completed_with_warnings(
    tmp_path: Path,
) -> None:
    async def _scenario() -> None:
        manager = _build_manager(tmp_path, ControlledDownloader(mode="playlist_partial"))
        manager.start(asyncio.get_running_loop())
        try:
            job = manager.enqueue(
                CreateDownloadRequest(
                    url="https://www.youtube.com/playlist?list=PLParcial123",
                    allow_playlist=True,
                )
            )
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                current = manager.get_job(job.id)
                if current.status in {"completed", "failed"}:
                    break
                await asyncio.sleep(0.05)

            final = manager.get_job(job.id)
            assert final.status == "completed"
            assert final.stage == "Concluído com avisos"
            assert len(final.tracks) == 1
            assert final.tracks[0].relative_path == "Mix Parcial/01 - Faixa OK.mp3"
            assert len(final.failures) == 1
            assert "Indisponível" in final.failures[0].reason
        finally:
            manager.shutdown()

    asyncio.run(_scenario())


def test_job_manager_marks_playlist_with_all_failures_as_failed(tmp_path: Path) -> None:
    async def _scenario() -> None:
        manager = _build_manager(tmp_path, ControlledDownloader(mode="playlist_all_failed"))
        manager.start(asyncio.get_running_loop())
        try:
            job = manager.enqueue(
                CreateDownloadRequest(
                    url="https://www.youtube.com/playlist?list=PLTodasFalham",
                    allow_playlist=True,
                )
            )
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                current = manager.get_job(job.id)
                if current.status in {"completed", "failed"}:
                    break
                await asyncio.sleep(0.05)

            final = manager.get_job(job.id)
            assert final.status == "failed"
            assert len(final.tracks) == 0
            assert len(final.failures) == 2
            assert "Nenhuma faixa pôde ser baixada" in (final.error_message or "")
        finally:
            manager.shutdown()

    asyncio.run(_scenario())


def test_job_manager_missing_job_raises_not_found(tmp_path: Path) -> None:
    manager = _build_manager(tmp_path, ControlledDownloader())
    manager._repository.initialize()
    with pytest.raises(JobNotFoundError):
        manager.get_job("inexistente")
    with pytest.raises(JobNotFoundError):
        manager.retry_job("inexistente")
    with pytest.raises(JobNotFoundError):
        manager.cancel_job("inexistente")
    with pytest.raises(JobNotFoundError):
        manager.delete_job("inexistente")


def test_job_manager_cancels_queued_and_running_jobs_and_emits_sse(tmp_path: Path) -> None:
    async def _scenario() -> list[tuple[str, dict[str, object]]]:
        gate = threading.Event()
        started = threading.Event()
        downloader = ControlledDownloader(gate=gate, started_event=started, mode="single")
        manager = _build_manager(tmp_path, downloader, max_concurrent=1)
        manager.start(asyncio.get_running_loop())
        queue = manager.subscribe()
        events: list[tuple[str, dict[str, object]]] = []
        try:
            job_running = manager.enqueue(
                CreateDownloadRequest(url="https://www.youtube.com/watch?v=running0001")
            )
            assert started.wait(timeout=2.0)

            job_queued = manager.enqueue(
                CreateDownloadRequest(url="https://www.youtube.com/watch?v=queued00002")
            )

            # 1. Cancelamento de job ainda na fila deve ser imediato
            cancelled_queued = manager.cancel_job(job_queued.id)
            assert cancelled_queued.status == "cancelled"
            assert cancelled_queued.stage == "Cancelado"

            # 2. Cancelamento de job em execução sinaliza "Cancelando..." e encerra limpo
            cancelling = manager.cancel_job(job_running.id)
            assert cancelling.stage == "Cancelando..."
            gate.set()

            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if manager.get_job(job_running.id).status == "cancelled":
                    break
                await asyncio.sleep(0.05)

            assert manager.get_job(job_running.id).status == "cancelled"

            # Drena eventos SSE publicados
            await asyncio.sleep(0.05)
            while not queue.empty():
                item = queue.get_nowait()
                if item is not None:
                    events.append(item)

            # Retry em job cancelado deve funcionar e concluir
            retried = manager.retry_job(job_running.id)
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if manager.get_job(retried.id).status == "completed":
                    break
                await asyncio.sleep(0.05)
            assert manager.get_job(retried.id).status == "completed"
        finally:
            manager.unsubscribe(queue)
            manager.shutdown()
        return events

    events = asyncio.run(_scenario())
    cancelled_ids = {payload["id"] for name, payload in events if name == "job_cancelled"}
    assert len(cancelled_ids) == 2
