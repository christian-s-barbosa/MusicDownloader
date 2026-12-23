from __future__ import annotations

from pathlib import Path

from musicdownloader.web.repository import JobRepository
from musicdownloader.web.schemas import DownloadedTrackResponse, FailedTrackResponse


def test_repository_create_update_and_complete(tmp_path: Path) -> None:
    repo = JobRepository(tmp_path / "data" / "jobs.db")
    repo.initialize()

    created = repo.create_job(
        job_id="job001",
        url="https://www.youtube.com/watch?v=abc123",
        title="Faixa Teste",
        audio_quality="192",
        allow_playlist=False,
        embed_thumbnail=True,
        embed_metadata=True,
    )
    assert created.status == "queued"
    assert created.percent == 0.0

    updated = repo.update_status(
        "job001",
        status="downloading",
        stage="Baixando áudio...",
        percent=45.5,
    )
    assert updated is not None
    assert updated.status == "downloading"
    assert updated.percent == 45.5

    completed = repo.mark_completed(
        "job001",
        title="Faixa Final",
        tracks=[
            DownloadedTrackResponse(
                title="Faixa Final",
                relative_path="Faixa Final.mp3",
                filename="Faixa Final.mp3",
                uploader="Canal",
                duration_seconds=180,
                source_url="https://www.youtube.com/watch?v=abc123",
            )
        ],
        failures=[
            FailedTrackResponse(title="Faixa #2", reason="Privado"),
        ],
    )
    assert completed is not None
    assert completed.status == "completed"
    assert completed.percent == 100.0
    assert completed.finished_at is not None
    assert len(completed.tracks) == 1
    assert len(completed.failures) == 1
    assert completed.stage == "Concluído com avisos"


def test_repository_marks_interrupted_jobs_as_failed_on_startup(tmp_path: Path) -> None:
    repo = JobRepository(tmp_path / "jobs.db")
    repo.initialize()

    repo.create_job(
        job_id="active1",
        url="https://youtu.be/111",
        title="Ativo",
        audio_quality="192",
        allow_playlist=False,
        embed_thumbnail=True,
        embed_metadata=True,
    )
    repo.create_job(
        job_id="done1",
        url="https://youtu.be/222",
        title="Pronto",
        audio_quality="192",
        allow_playlist=False,
        embed_thumbnail=True,
        embed_metadata=True,
    )
    repo.mark_completed("done1", title="Pronto", tracks=[], failures=[])

    recovered = repo.mark_interrupted_as_failed()
    assert recovered == 1

    active_after = repo.get_job("active1")
    done_after = repo.get_job("done1")
    assert active_after is not None
    assert active_after.status == "failed"
    assert "reiniciar" in (active_after.error_message or "").lower()
    assert done_after is not None
    assert done_after.status == "completed"


def test_repository_delete_and_clear_only_finished_jobs(tmp_path: Path) -> None:
    repo = JobRepository(tmp_path / "jobs.db")
    repo.initialize()

    repo.create_job(
        job_id="running1",
        url="https://youtu.be/111",
        title="Rodando",
        audio_quality="192",
        allow_playlist=False,
        embed_thumbnail=True,
        embed_metadata=True,
    )
    repo.create_job(
        job_id="failed1",
        url="https://youtu.be/222",
        title="Erro",
        audio_quality="192",
        allow_playlist=False,
        embed_thumbnail=True,
        embed_metadata=True,
    )
    repo.mark_failed("failed1", error_message="Falhou")

    assert repo.delete_job("running1") is False
    assert repo.get_job("running1") is not None

    cleared = repo.clear_finished_jobs()
    assert cleared == 1
    assert repo.get_job("failed1") is None
    assert repo.get_job("running1") is not None


def test_repository_marks_cancelled_and_allows_cleanup(tmp_path: Path) -> None:
    repo = JobRepository(tmp_path / "jobs.db")
    repo.initialize()

    repo.create_job(
        job_id="cancel1",
        url="https://youtu.be/333",
        title="Para Cancelar",
        audio_quality="192",
        allow_playlist=False,
        embed_thumbnail=True,
        embed_metadata=True,
    )
    cancelled = repo.mark_cancelled("cancel1")
    assert cancelled is not None
    assert cancelled.status == "cancelled"
    assert cancelled.stage == "Cancelado"
    assert cancelled.finished_at is not None

    assert repo.delete_job("cancel1") is True
    assert repo.get_job("cancel1") is None


def test_repository_update_status_does_not_overwrite_terminal_job(tmp_path: Path) -> None:
    repo = JobRepository(tmp_path / "jobs.db")
    repo.initialize()

    repo.create_job(
        job_id="term1",
        url="https://youtu.be/444",
        title="Finalizado",
        audio_quality="192",
        allow_playlist=False,
        embed_thumbnail=True,
        embed_metadata=True,
    )
    repo.mark_cancelled("term1")

    after = repo.update_status(
        "term1",
        status="downloading",
        stage="Cancelando...",
        percent=50.0,
    )
    assert after is not None
    assert after.status == "cancelled"
    assert after.stage == "Cancelado"
