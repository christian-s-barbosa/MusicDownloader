"""Gerenciador de fila de downloads em background com publicação SSE thread-safe."""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from musicdownloader.core.config import AppSettings
from musicdownloader.core.downloader import AudioDownloader
from musicdownloader.core.exceptions import (
    DownloadCancelledError,
    InvalidUrlError,
    MusicDownloaderError,
)
from musicdownloader.core.models import DownloadProgress, DownloadRequest
from musicdownloader.core.validators import (
    is_direct_playlist_url,
    validate_audio_quality,
    validate_youtube_url,
)
from musicdownloader.web.repository import JobRecord, JobRepository
from musicdownloader.web.schemas import (
    MAX_BATCH_URLS,
    BatchDownloadResponse,
    BatchRejectedItem,
    CreateBatchDownloadRequest,
    CreateDownloadRequest,
    DownloadedTrackResponse,
    FailedTrackResponse,
    JobResponse,
    JobStatus,
)
from musicdownloader.web.storage import MediaStorage

_POSTPROCESSOR_LABELS: dict[str, str] = {
    "FFmpegExtractAudio": "Convertendo para MP3 (FFmpeg)...",
    "FFmpegMetadata": "Gravando metadados ID3...",
    "FFmpegThumbnailsConvertor": "Preparando imagem de capa...",
    "EmbedThumbnail": "Embutindo capa no MP3...",
}

_SSE_PROGRESS_MIN_INTERVAL_SEC: float = 0.20
_DB_PROGRESS_MIN_INTERVAL_SEC: float = 0.75


class JobNotFoundError(MusicDownloaderError):
    """Lançada quando o job solicitado não existe no repositório."""


class JobConflictError(MusicDownloaderError):
    """Lançada quando a operação solicitada conflita com o estado atual do job."""


@dataclass(slots=True)
class _LiveMetrics:
    status: JobStatus
    percent: float
    stage: str
    title: str
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed_bytes_per_sec: float | None = None
    eta_seconds: int | None = None
    track_index: int | None = None
    track_total: int | None = None


type SseEvent = tuple[str, dict[str, Any]] | None


def _format_stage_label(event: DownloadProgress) -> str:
    prefix = ""
    if event.track_index is not None and event.track_total:
        prefix = f"[{event.track_index}/{event.track_total}] "

    if event.status == "postprocessing":
        step = _POSTPROCESSOR_LABELS.get(event.postprocessor or "", "Processando áudio...")
        return f"{prefix}{step}"
    if event.status == "finished":
        return f"{prefix}Download concluído, finalizando..."
    return f"{prefix}Baixando áudio..."


class JobManager:
    """Coordena fila de downloads, persistência SQLite e transmissão SSE."""

    def __init__(
        self,
        *,
        settings: AppSettings,
        repository: JobRepository,
        storage: MediaStorage,
        downloader: AudioDownloader,
        on_library_changed: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        self._repository = repository
        self._storage = storage
        self._downloader = downloader
        self._on_library_changed = on_library_changed
        self._executor: ThreadPoolExecutor | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.RLock()
        self._live_metrics: dict[str, _LiveMetrics] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._futures: dict[str, Future[None]] = {}
        self._subscribers: set[asyncio.Queue[SseEvent]] = set()
        self._shutting_down = False

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        """Inicializa o banco, recupera jobs interrompidos e cria o pool de workers."""
        with self._lock:
            self._shutting_down = False
            self._loop = loop
            self._repository.initialize()
            self._repository.mark_interrupted_as_failed()
            self._executor = ThreadPoolExecutor(
                max_workers=self._settings.max_concurrent_downloads,
                thread_name_prefix="musicdl-worker",
            )

    def shutdown(self) -> None:
        """Encerra subscribers SSE e finaliza o pool de workers."""
        with self._lock:
            self._shutting_down = True
            subscribers = list(self._subscribers)
            self._subscribers.clear()
            cancel_events = list(self._cancel_events.values())
            executor = self._executor
            self._executor = None

        for event in cancel_events:
            event.set()

        for queue in subscribers:
            self._put_queue_nowait(queue, None)

        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def subscribe(self) -> asyncio.Queue[SseEvent]:
        """Registra um novo ouvinte SSE e retorna sua fila assíncrona."""
        queue: asyncio.Queue[SseEvent] = asyncio.Queue(maxsize=128)
        with self._lock:
            if self._shutting_down:
                queue.put_nowait(None)
            else:
                self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[SseEvent]) -> None:
        """Remove um ouvinte SSE encerrado."""
        with self._lock:
            self._subscribers.discard(queue)

    def _put_queue_nowait(self, queue: asyncio.Queue[SseEvent], item: SseEvent) -> None:
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            # Remove o evento mais antigo para não bloquear nem descartar estados terminais
            try:
                queue.get_nowait()
                queue.put_nowait(item)
            except asyncio.QueueEmpty, asyncio.QueueFull:
                pass

    def publish_event(self, event_name: str, payload: dict[str, Any]) -> None:
        """Publica um evento SSE para todos os clientes conectados (thread-safe)."""
        with self._lock:
            loop = self._loop
            subscribers = list(self._subscribers)

        if not subscribers:
            return

        def _dispatch() -> None:
            for queue in subscribers:
                self._put_queue_nowait(queue, (event_name, payload))

        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(_dispatch)
            except RuntimeError:
                pass

    def _record_to_response(self, record: JobRecord) -> JobResponse:
        with self._lock:
            live = self._live_metrics.get(record.id)

        if live is not None and record.status in {"queued", "downloading", "postprocessing"}:
            return JobResponse(
                id=record.id,
                url=record.url,
                title=live.title or record.title,
                status=live.status,
                audio_quality=record.audio_quality,
                allow_playlist=record.allow_playlist,
                embed_thumbnail=record.embed_thumbnail,
                embed_metadata=record.embed_metadata,
                percent=live.percent,
                stage=live.stage,
                downloaded_bytes=live.downloaded_bytes,
                total_bytes=live.total_bytes,
                speed_bytes_per_sec=live.speed_bytes_per_sec,
                eta_seconds=live.eta_seconds,
                track_index=live.track_index,
                track_total=live.track_total,
                tracks=list(record.tracks),
                failures=list(record.failures),
                error_message=record.error_message,
                created_at=record.created_at,
                updated_at=record.updated_at,
                finished_at=record.finished_at,
            )
        return record.to_response()

    def get_counts(self) -> tuple[int, int]:
        """Retorna (active_running_count, queued_count)."""
        with self._lock:
            active = sum(
                1
                for m in self._live_metrics.values()
                if m.status in {"downloading", "postprocessing"}
            )
            queued = sum(1 for m in self._live_metrics.values() if m.status == "queued")
        return active, queued

    def list_jobs(self, *, limit: int = 100) -> list[JobResponse]:
        records = self._repository.list_jobs(limit=limit)
        return [self._record_to_response(record) for record in records]

    def get_job(self, job_id: str) -> JobResponse:
        record = self._repository.get_job(job_id)
        if record is None:
            raise JobNotFoundError(f"Download '{job_id}' não encontrado.")
        return self._record_to_response(record)

    def enqueue(self, payload: CreateDownloadRequest) -> JobResponse:
        """Valida, persiste no SQLite e enfileira o download para execução assíncrona."""
        clean_url = validate_youtube_url(payload.url)
        raw_quality = payload.audio_quality or self._settings.default_quality
        validated_quality = validate_audio_quality(raw_quality)
        effective_playlist = payload.allow_playlist or is_direct_playlist_url(clean_url)

        initial_title = (payload.title_hint or "").strip() or (
            "Playlist do YouTube" if effective_playlist else clean_url
        )
        job_id = uuid.uuid4().hex[:12]

        record = self._repository.create_job(
            job_id=job_id,
            url=clean_url,
            title=initial_title,
            audio_quality=validated_quality,
            allow_playlist=effective_playlist,
            embed_thumbnail=payload.embed_thumbnail,
            embed_metadata=payload.embed_metadata,
        )

        cancel_event = threading.Event()
        with self._lock:
            self._live_metrics[job_id] = _LiveMetrics(
                status="queued",
                percent=0.0,
                stage="Na fila",
                title=initial_title,
            )
            self._cancel_events[job_id] = cancel_event
            executor = self._executor

        response = self._record_to_response(record)
        self.publish_event("job_created", response.model_dump())

        if executor is None:
            # Permite uso defensivo caso enqueue seja chamado sem start() explícito
            self._run_job(job_id)
            return self.get_job(job_id)

        future = executor.submit(self._run_job, job_id)
        with self._lock:
            self._futures[job_id] = future
        return response

    def enqueue_batch(self, payload: CreateBatchDownloadRequest) -> BatchDownloadResponse:
        """Valida e enfileira múltiplas URLs como jobs independentes na fila."""
        raw_quality = payload.audio_quality or self._settings.default_quality
        validated_quality = validate_audio_quality(raw_quality)

        normalized_urls: list[str] = []
        seen: set[str] = set()
        for raw_entry in payload.urls:
            cleaned = raw_entry.strip()
            if not cleaned or cleaned.startswith("#"):
                continue
            if cleaned in seen:
                continue
            seen.add(cleaned)
            normalized_urls.append(cleaned)

        if not normalized_urls:
            raise InvalidUrlError("Informe ao menos uma URL do YouTube para o download em lote.")

        if len(normalized_urls) > MAX_BATCH_URLS:
            raise InvalidUrlError(
                f"O lote permite no máximo {MAX_BATCH_URLS} URLs por envio "
                f"(recebidas: {len(normalized_urls)})."
            )

        jobs: list[JobResponse] = []
        rejected: list[BatchRejectedItem] = []

        for candidate_url in normalized_urls:
            try:
                job = self.enqueue(
                    CreateDownloadRequest(
                        url=candidate_url,
                        audio_quality=validated_quality,
                        allow_playlist=payload.allow_playlist,
                        embed_thumbnail=payload.embed_thumbnail,
                        embed_metadata=payload.embed_metadata,
                    )
                )
                jobs.append(job)
            except InvalidUrlError as exc:
                rejected.append(BatchRejectedItem(url=candidate_url, reason=str(exc)))

        if not jobs:
            first_reason = rejected[0].reason if rejected else "Nenhuma URL válida informada."
            raise InvalidUrlError(
                f"Nenhuma URL válida do YouTube encontrada no lote. Exemplo: {first_reason}"
            )

        return BatchDownloadResponse(
            created_count=len(jobs),
            rejected_count=len(rejected),
            jobs=jobs,
            rejected=rejected,
        )

    def cancel_job(self, job_id: str) -> JobResponse:
        """Cancela um download na fila (imediato) ou sinaliza parada limpa se em execução."""
        existing = self._repository.get_job(job_id)
        if existing is None:
            raise JobNotFoundError(f"Download '{job_id}' não encontrado.")
        if existing.status not in {"queued", "downloading", "postprocessing"}:
            raise JobConflictError("Apenas downloads na fila ou em andamento podem ser cancelados.")

        with self._lock:
            cancel_event = self._cancel_events.get(job_id)
            if cancel_event is None:
                cancel_event = threading.Event()
                self._cancel_events[job_id] = cancel_event
            future = self._futures.get(job_id)

        # Se ainda não iniciou no pool de threads, cancela imediatamente
        if future is not None and future.cancel():
            cancel_event.set()
            with self._lock:
                self._live_metrics.pop(job_id, None)
                self._cancel_events.pop(job_id, None)
                self._futures.pop(job_id, None)
            cancelled = self._repository.mark_cancelled(job_id)
            assert cancelled is not None
            response = cancelled.to_response()
            self.publish_event("job_cancelled", response.model_dump())
            return response

        # Se já está em execução, registra e publica "Cancelando..." ANTES de acordar o worker,
        # evitando que este update sobrescreva o estado final 'cancelled' publicado pelo worker.
        with self._lock:
            live = self._live_metrics.get(job_id)
            active_status = live.status if live is not None else existing.status
            if live is not None:
                live.stage = "Cancelando..."
        updated = self._repository.update_status(
            job_id,
            status=active_status,
            stage="Cancelando...",
        )
        assert updated is not None
        response = self._record_to_response(updated)
        if updated.status in {"queued", "downloading", "postprocessing"}:
            self.publish_event("job_progress", response.model_dump())

        cancel_event.set()
        return response

    def retry_job(self, job_id: str) -> JobResponse:
        """Cria uma nova tentativa na fila a partir de um job falho ou cancelado."""
        existing = self._repository.get_job(job_id)
        if existing is None:
            raise JobNotFoundError(f"Download '{job_id}' não encontrado.")
        if existing.status not in {"failed", "cancelled"}:
            raise JobConflictError(
                "Apenas downloads com status 'failed' ou 'cancelled' podem ser reexecutados."
            )

        title_hint = existing.title if existing.title != existing.url else None
        return self.enqueue(
            CreateDownloadRequest(
                url=existing.url,
                audio_quality=existing.audio_quality,
                allow_playlist=existing.allow_playlist,
                embed_thumbnail=existing.embed_thumbnail,
                embed_metadata=existing.embed_metadata,
                title_hint=title_hint,
            )
        )

    def delete_job(self, job_id: str) -> None:
        """Remove um job finalizado do histórico."""
        existing = self._repository.get_job(job_id)
        if existing is None:
            raise JobNotFoundError(f"Download '{job_id}' não encontrado.")
        if existing.status in {"queued", "downloading", "postprocessing"}:
            raise JobConflictError("Não é possível remover um download em andamento.")

        self._repository.delete_job(job_id)
        self.publish_event("job_deleted", {"id": job_id})

    def clear_finished_jobs(self) -> int:
        """Remove todos os jobs concluídos ou falhos do histórico."""
        deleted = self._repository.clear_finished_jobs()
        if deleted:
            self.publish_event("jobs_cleared", {"deleted_count": deleted})
        return deleted

    def _finalize_cancelled(self, job_id: str) -> None:
        with self._lock:
            self._live_metrics.pop(job_id, None)
            self._cancel_events.pop(job_id, None)
            self._futures.pop(job_id, None)
        cancelled = self._repository.mark_cancelled(job_id)
        if cancelled is not None:
            self.publish_event("job_cancelled", cancelled.to_response().model_dump())

    def _run_job(self, job_id: str) -> None:
        record = self._repository.get_job(job_id)
        if record is None:
            return

        with self._lock:
            cancel_event = self._cancel_events.setdefault(job_id, threading.Event())

        if cancel_event.is_set():
            self._finalize_cancelled(job_id)
            return

        last_sse_ts = 0.0
        last_db_ts = 0.0
        last_status: JobStatus = "downloading"
        last_stage = "Iniciando download..."

        with self._lock:
            self._live_metrics[job_id] = _LiveMetrics(
                status="downloading",
                percent=0.0,
                stage=last_stage,
                title=record.title,
            )

        updated = self._repository.update_status(
            job_id,
            status="downloading",
            stage=last_stage,
            percent=0.0,
        )
        if updated is not None:
            self.publish_event("job_progress", self._record_to_response(updated).model_dump())

        def _on_progress(event: DownloadProgress) -> None:
            nonlocal last_sse_ts, last_db_ts, last_status, last_stage

            if cancel_event.is_set():
                raise DownloadCancelledError("Download cancelado pelo usuário.")

            now = time.monotonic()
            mapped_status: JobStatus = (
                "postprocessing" if event.status == "postprocessing" else "downloading"
            )
            stage_label = _format_stage_label(event)
            percent = float(event.percent) if event.percent is not None else 0.0
            resolved_title = event.title if event.title and event.title != "Áudio" else record.title

            with self._lock:
                self._live_metrics[job_id] = _LiveMetrics(
                    status=mapped_status,
                    percent=round(percent, 1),
                    stage=stage_label,
                    title=resolved_title,
                    downloaded_bytes=event.downloaded_bytes,
                    total_bytes=event.total_bytes,
                    speed_bytes_per_sec=event.speed_bytes_per_sec,
                    eta_seconds=event.eta_seconds,
                    track_index=event.track_index,
                    track_total=event.track_total,
                )

            state_changed = mapped_status != last_status or stage_label != last_stage
            is_complete_step = percent >= 100.0

            if (
                state_changed
                or is_complete_step
                or (now - last_db_ts) >= _DB_PROGRESS_MIN_INTERVAL_SEC
            ):
                self._repository.update_status(
                    job_id,
                    status=mapped_status,
                    stage=stage_label,
                    percent=percent,
                    title=resolved_title,
                )
                last_db_ts = now

            if (
                state_changed
                or is_complete_step
                or (now - last_sse_ts) >= _SSE_PROGRESS_MIN_INTERVAL_SEC
            ):
                current = self._repository.get_job(job_id)
                if current is not None:
                    self.publish_event(
                        "job_progress",
                        self._record_to_response(current).model_dump(),
                    )
                last_sse_ts = now
                last_status = mapped_status
                last_stage = stage_label

        request = DownloadRequest(
            url=record.url,
            output_dir=self._settings.output_dir,
            audio_quality=record.audio_quality,
            allow_playlist=record.allow_playlist,
            embed_thumbnail=record.embed_thumbnail,
            embed_metadata=record.embed_metadata,
        )

        try:
            result = self._downloader.download(
                request,
                on_progress=_on_progress,
                cancel_event=cancel_event,
            )
            if cancel_event.is_set():
                self._finalize_cancelled(job_id)
                return
        except DownloadCancelledError:
            self._finalize_cancelled(job_id)
            return
        except MusicDownloaderError as exc:
            with self._lock:
                self._live_metrics.pop(job_id, None)
                self._cancel_events.pop(job_id, None)
                self._futures.pop(job_id, None)
            failed = self._repository.mark_failed(job_id, error_message=str(exc))
            if failed is not None:
                self.publish_event("job_failed", failed.to_response().model_dump())
            return
        except Exception as exc:  # pragma: no cover - rede de segurança de thread
            with self._lock:
                self._live_metrics.pop(job_id, None)
                self._cancel_events.pop(job_id, None)
                self._futures.pop(job_id, None)
            failed = self._repository.mark_failed(
                job_id,
                error_message=f"Erro inesperado durante o download: {exc}",
            )
            if failed is not None:
                self.publish_event("job_failed", failed.to_response().model_dump())
            return

        tracks_response = [
            DownloadedTrackResponse(
                title=track.title,
                relative_path=self._storage.to_relative_posix(track.filepath),
                filename=track.filepath.name,
                uploader=track.uploader,
                duration_seconds=track.duration_seconds,
                source_url=track.source_url,
            )
            for track in result.tracks
        ]
        failures_response = [
            FailedTrackResponse(
                title=failure.title,
                reason=failure.reason,
                source_url=failure.source_url,
            )
            for failure in result.failures
        ]

        with self._lock:
            live = self._live_metrics.pop(job_id, None)
            self._cancel_events.pop(job_id, None)
            self._futures.pop(job_id, None)

        if not tracks_response and failures_response:
            reason = failures_response[0].reason
            failed = self._repository.mark_failed(
                job_id,
                error_message=f"Nenhuma faixa pôde ser baixada ({reason}).",
                failures=failures_response,
            )
            if failed is not None:
                self.publish_event("job_failed", failed.to_response().model_dump())
            return

        if len(tracks_response) == 1 and not result.is_playlist:
            final_title = tracks_response[0].title
        elif live is not None and live.title and live.title != record.url:
            final_title = live.title
        else:
            final_title = record.title

        completed = self._repository.mark_completed(
            job_id,
            title=final_title,
            tracks=tracks_response,
            failures=failures_response,
        )
        if completed is not None:
            self.publish_event("job_completed", completed.to_response().model_dump())
            if tracks_response and self._on_library_changed is not None:
                try:
                    self._on_library_changed()
                except Exception:  # pragma: no cover - proteção best-effort
                    pass
