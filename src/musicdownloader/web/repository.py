"""Persistência de jobs de download em SQLite (isolada do volume de mídia)."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from musicdownloader.web.schemas import (
    DownloadedTrackResponse,
    FailedTrackResponse,
    JobResponse,
    JobStatus,
)

_ACTIVE_STATUSES: tuple[str, ...] = ("queued", "downloading", "postprocessing")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS download_jobs (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    audio_quality TEXT NOT NULL,
    allow_playlist INTEGER NOT NULL DEFAULT 0,
    embed_thumbnail INTEGER NOT NULL DEFAULT 1,
    embed_metadata INTEGER NOT NULL DEFAULT 1,
    percent REAL NOT NULL DEFAULT 0.0,
    stage TEXT NOT NULL DEFAULT '',
    tracks_json TEXT NOT NULL DEFAULT '[]',
    failures_json TEXT NOT NULL DEFAULT '[]',
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_download_jobs_created_at
    ON download_jobs (created_at DESC);
"""


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class JobRecord:
    """Registro persistido de um job de download."""

    id: str
    url: str
    title: str
    status: JobStatus
    audio_quality: str
    allow_playlist: bool
    embed_thumbnail: bool
    embed_metadata: bool
    percent: float
    stage: str
    tracks: tuple[DownloadedTrackResponse, ...]
    failures: tuple[FailedTrackResponse, ...]
    error_message: str | None
    created_at: str
    updated_at: str
    finished_at: str | None

    def to_response(
        self,
        *,
        downloaded_bytes: int | None = None,
        total_bytes: int | None = None,
        speed_bytes_per_sec: float | None = None,
        eta_seconds: int | None = None,
        track_index: int | None = None,
        track_total: int | None = None,
    ) -> JobResponse:
        return JobResponse(
            id=self.id,
            url=self.url,
            title=self.title,
            status=self.status,
            audio_quality=self.audio_quality,
            allow_playlist=self.allow_playlist,
            embed_thumbnail=self.embed_thumbnail,
            embed_metadata=self.embed_metadata,
            percent=self.percent,
            stage=self.stage,
            downloaded_bytes=downloaded_bytes,
            total_bytes=total_bytes,
            speed_bytes_per_sec=speed_bytes_per_sec,
            eta_seconds=eta_seconds,
            track_index=track_index,
            track_total=track_total,
            tracks=list(self.tracks),
            failures=list(self.failures),
            error_message=self.error_message,
            created_at=self.created_at,
            updated_at=self.updated_at,
            finished_at=self.finished_at,
        )


def _row_to_record(row: sqlite3.Row) -> JobRecord:
    raw_tracks = json.loads(row["tracks_json"] or "[]")
    raw_failures = json.loads(row["failures_json"] or "[]")
    tracks = tuple(DownloadedTrackResponse.model_validate(item) for item in raw_tracks)
    failures = tuple(FailedTrackResponse.model_validate(item) for item in raw_failures)
    status = cast(
        Literal["queued", "downloading", "postprocessing", "completed", "failed", "cancelled"],
        row["status"],
    )
    return JobRecord(
        id=str(row["id"]),
        url=str(row["url"]),
        title=str(row["title"]),
        status=status,
        audio_quality=str(row["audio_quality"]),
        allow_playlist=bool(row["allow_playlist"]),
        embed_thumbnail=bool(row["embed_thumbnail"]),
        embed_metadata=bool(row["embed_metadata"]),
        percent=float(row["percent"]),
        stage=str(row["stage"] or ""),
        tracks=tracks,
        failures=failures,
        error_message=str(row["error_message"]) if row["error_message"] is not None else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        finished_at=str(row["finished_at"]) if row["finished_at"] is not None else None,
    )


class JobRepository:
    """Repositório thread-safe em SQLite para histórico e estado de downloads."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def initialize(self) -> None:
        """Cria o banco SQLite e o schema caso ainda não existam."""
        with self._lock, self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)

    def create_job(
        self,
        *,
        job_id: str,
        url: str,
        title: str,
        audio_quality: str,
        allow_playlist: bool,
        embed_thumbnail: bool,
        embed_metadata: bool,
    ) -> JobRecord:
        now = _utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO download_jobs (
                    id, url, title, status, audio_quality,
                    allow_playlist, embed_thumbnail, embed_metadata,
                    percent, stage, tracks_json, failures_json,
                    error_message, created_at, updated_at, finished_at
                ) VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, 0.0, ?, '[]', '[]', NULL, ?, ?, NULL)
                """,
                (
                    job_id,
                    url,
                    title,
                    audio_quality,
                    int(allow_playlist),
                    int(embed_thumbnail),
                    int(embed_metadata),
                    "Na fila",
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
        assert row is not None
        return _row_to_record(row)

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_record(row) if row is not None else None

    def list_jobs(self, *, limit: int = 100) -> list[JobRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM download_jobs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row_to_record(row) for row in rows]

    def update_status(
        self,
        job_id: str,
        *,
        status: JobStatus,
        stage: str,
        percent: float | None = None,
        title: str | None = None,
    ) -> JobRecord | None:
        now = _utc_now_iso()
        placeholders = ", ".join("?" for _ in _ACTIVE_STATUSES)
        with self._lock, self._connect() as conn:
            fields: list[str] = ["status = ?", "stage = ?", "updated_at = ?"]
            params: list[Any] = [status, stage, now]
            if percent is not None:
                fields.append("percent = ?")
                params.append(round(max(0.0, min(100.0, percent)), 2))
            if title:
                fields.append("title = ?")
                params.append(title)
            params.append(job_id)
            params.extend(_ACTIVE_STATUSES)

            conn.execute(
                f"UPDATE download_jobs SET {', '.join(fields)} "
                f"WHERE id = ? AND status IN ({placeholders})",
                params,
            )
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_record(row) if row is not None else None

    def mark_completed(
        self,
        job_id: str,
        *,
        title: str,
        tracks: list[DownloadedTrackResponse],
        failures: list[FailedTrackResponse],
    ) -> JobRecord | None:
        now = _utc_now_iso()
        stage = "Concluído com avisos" if failures else "Concluído"
        tracks_json = json.dumps([t.model_dump() for t in tracks], ensure_ascii=False)
        failures_json = json.dumps([f.model_dump() for f in failures], ensure_ascii=False)

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE download_jobs
                SET title = ?,
                    status = 'completed',
                    percent = 100.0,
                    stage = ?,
                    tracks_json = ?,
                    failures_json = ?,
                    error_message = NULL,
                    updated_at = ?,
                    finished_at = ?
                WHERE id = ?
                """,
                (title, stage, tracks_json, failures_json, now, now, job_id),
            )
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_record(row) if row is not None else None

    def mark_failed(
        self,
        job_id: str,
        *,
        error_message: str,
        failures: list[FailedTrackResponse] | None = None,
    ) -> JobRecord | None:
        now = _utc_now_iso()
        failures_json = (
            json.dumps([f.model_dump() for f in failures], ensure_ascii=False)
            if failures is not None
            else None
        )
        with self._lock, self._connect() as conn:
            if failures_json is not None:
                conn.execute(
                    """
                    UPDATE download_jobs
                    SET status = 'failed',
                        stage = 'Falhou',
                        failures_json = ?,
                        error_message = ?,
                        updated_at = ?,
                        finished_at = ?
                    WHERE id = ?
                    """,
                    (failures_json, error_message, now, now, job_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE download_jobs
                    SET status = 'failed',
                        stage = 'Falhou',
                        error_message = ?,
                        updated_at = ?,
                        finished_at = ?
                    WHERE id = ?
                    """,
                    (error_message, now, now, job_id),
                )
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_record(row) if row is not None else None

    def mark_cancelled(self, job_id: str) -> JobRecord | None:
        now = _utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE download_jobs
                SET status = 'cancelled',
                    stage = 'Cancelado',
                    error_message = NULL,
                    updated_at = ?,
                    finished_at = ?
                WHERE id = ?
                """,
                (now, now, job_id),
            )
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_record(row) if row is not None else None

    def mark_interrupted_as_failed(self) -> int:
        """Marca jobs que ficaram ativos após queda/reinício do servidor como falhos."""
        now = _utc_now_iso()
        placeholders = ", ".join("?" for _ in _ACTIVE_STATUSES)
        message = (
            "Interrompido ao reiniciar o servidor. "
            "Use 'Tentar novamente' para reenfileirar este download."
        )
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                f"""
                UPDATE download_jobs
                SET status = 'failed',
                    stage = 'Interrompido',
                    error_message = ?,
                    updated_at = ?,
                    finished_at = ?
                WHERE status IN ({placeholders})
                """,
                (message, now, now, *_ACTIVE_STATUSES),
            )
            return cursor.rowcount

    def delete_job(self, job_id: str) -> bool:
        """Remove um job finalizado do histórico. Retorna True se removido."""
        placeholders = ", ".join("?" for _ in _ACTIVE_STATUSES)
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                f"DELETE FROM download_jobs WHERE id = ? AND status NOT IN ({placeholders})",
                (job_id, *_ACTIVE_STATUSES),
            )
            return cursor.rowcount > 0

    def clear_finished_jobs(self) -> int:
        """Remove todos os jobs concluídos ou falhos do histórico."""
        placeholders = ", ".join("?" for _ in _ACTIVE_STATUSES)
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                f"DELETE FROM download_jobs WHERE status NOT IN ({placeholders})",
                _ACTIVE_STATUSES,
            )
            return cursor.rowcount
