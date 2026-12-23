from __future__ import annotations

import asyncio
import io
import shutil
import threading
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from musicdownloader.core.config import AppSettings
from musicdownloader.core.downloader import AudioDownloader
from musicdownloader.core.exceptions import DownloadCancelledError, DownloadError
from musicdownloader.core.models import (
    DownloadedTrack,
    DownloadProgress,
    DownloadRequest,
    DownloadResult,
    FailedTrack,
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
from musicdownloader.web.navidrome import NavidromeClient, NavidromeScanResult
from musicdownloader.web.repository import JobRepository
from tests.mp3_factory import write_valid_mp3


class FakeAudioDownloader(AudioDownloader):
    """Dublê offline de AudioDownloader cobrindo vídeos, playlists e falhas."""

    def __init__(
        self,
        *,
        should_fail: bool = False,
        playlist_partial_failure: bool = False,
        gate: threading.Event | None = None,
        started_event: threading.Event | None = None,
    ) -> None:
        super().__init__()
        self.should_fail = should_fail
        self.playlist_partial_failure = playlist_partial_failure
        self.gate = gate
        self.started_event = started_event
        self.calls: list[DownloadRequest] = []

    def search(self, query: str, *, limit: int = 8) -> SearchResult:
        clean = validate_search_query(query)
        validate_search_limit(limit)
        if self.should_fail:
            raise DownloadError("Falha simulada ao pesquisar no YouTube.")
        items = (
            SearchResultItem(
                video_id="JkRKT6T0QLg",
                title="Easy Lover",
                url="https://www.youtube.com/watch?v=JkRKT6T0QLg",
                uploader="Philip Bailey",
                duration_seconds=287,
                thumbnail_url="https://i.ytimg.com/vi/JkRKT6T0QLg/hqdefault.jpg",
                view_count=1500000,
            ),
            SearchResultItem(
                video_id="abc123XYZ",
                title="Easy Lover (Live)",
                url="https://www.youtube.com/watch?v=abc123XYZ",
                uploader="Phil Collins",
                duration_seconds=312,
                thumbnail_url=None,
                view_count=42000,
            ),
        )
        return SearchResult(query=clean, items=items[:limit])

    def fetch_info(self, url: str, *, allow_playlist: bool = False) -> MediaInfo:
        clean = validate_youtube_url(url)
        if self.should_fail:
            raise DownloadError("Falha simulada ao consultar YouTube.")
        if allow_playlist or "/playlist" in clean:
            return MediaInfo(
                title="Playlist Teste",
                url=clean,
                is_playlist=True,
                uploader="Canal Playlist",
                duration_seconds=300,
                tracks=(
                    TrackInfo(
                        video_id="vid1",
                        title="Track 1",
                        url="https://www.youtube.com/watch?v=vid1",
                        uploader="Canal Playlist",
                        duration_seconds=120,
                    ),
                    TrackInfo(
                        video_id="vid2",
                        title="Track 2",
                        url="https://www.youtube.com/watch?v=vid2",
                        uploader="Canal Playlist",
                        duration_seconds=180,
                    ),
                ),
            )
        return MediaInfo(
            title="Easy Lover",
            url=clean,
            is_playlist=False,
            uploader="Philip Bailey",
            duration_seconds=287,
            tracks=(
                TrackInfo(
                    video_id="JkRKT6T0QLg",
                    title="Easy Lover",
                    url=clean,
                    uploader="Philip Bailey",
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
        if self.started_event is not None:
            self.started_event.set()
        if self.gate is not None:
            self.gate.wait(timeout=3.0)

        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError("Download cancelado pelo usuário.")

        if self.should_fail:
            raise DownloadError("Erro simulado no download.")

        if on_progress is not None:
            on_progress(
                DownloadProgress(
                    status="downloading",
                    title="Easy Lover",
                    downloaded_bytes=512,
                    total_bytes=1024,
                    percent=50.0,
                    speed_bytes_per_sec=2048.0,
                    eta_seconds=2,
                )
            )
            on_progress(
                DownloadProgress(
                    status="postprocessing",
                    title="Easy Lover",
                    percent=100.0,
                    postprocessor="FFmpegExtractAudio",
                )
            )

        request.output_dir.mkdir(parents=True, exist_ok=True)

        if request.allow_playlist:
            pl_dir = request.output_dir / "Playlist Teste"
            pl_dir.mkdir(parents=True, exist_ok=True)
            track1 = pl_dir / "01 - Música Um.mp3"
            track2 = pl_dir / "02 - Música Dois.mp3"
            track1.write_bytes(b"0123456789abcdefghij")
            track2.write_bytes(b"zyxwvutsrqponmlkjihg")

            failures = (
                (FailedTrack(title="Faixa #3", reason="Vídeo indisponível."),)
                if self.playlist_partial_failure
                else ()
            )
            return DownloadResult(
                tracks=(
                    DownloadedTrack(
                        title="Música Um",
                        filepath=track1,
                        uploader="Canal Playlist",
                        duration_seconds=120,
                        source_url=request.url,
                    ),
                    DownloadedTrack(
                        title="Música Dois",
                        filepath=track2,
                        uploader="Canal Playlist",
                        duration_seconds=180,
                        source_url=request.url,
                    ),
                ),
                failures=failures,
                output_dir=request.output_dir,
                is_playlist=True,
            )

        filepath = request.output_dir / "Easy Lover.mp3"
        filepath.write_bytes(b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")

        return DownloadResult(
            tracks=(
                DownloadedTrack(
                    title="Easy Lover",
                    filepath=filepath,
                    uploader="Philip Bailey",
                    duration_seconds=287,
                    source_url=request.url,
                ),
            ),
            failures=(),
            output_dir=request.output_dir,
            is_playlist=False,
        )


def _make_settings(tmp_path: Path) -> AppSettings:
    return AppSettings(
        output_dir=tmp_path / "downloads",
        default_quality="192",
        db_path=tmp_path / "data" / "musicdownloader.db",
        host="127.0.0.1",
        port=8000,
        max_concurrent_downloads=2,
    )


def _wait_for_job_terminal(client: TestClient, job_id: str, timeout: float = 3.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/downloads/{job_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in {"completed", "failed", "cancelled"}:
            return data
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} não finalizou em {timeout}s")


def test_action_open_ui_and_static_assets(tmp_path: Path) -> None:
    app = create_app(settings=_make_settings(tmp_path), downloader=FakeAudioDownloader())
    with TestClient(app) as client:
        index_resp = client.get("/")
        assert index_resp.status_code == 200
        assert "MusicDownloader" in index_resp.text

        css_resp = client.get("/static/styles.css")
        assert css_resp.status_code == 200
        assert "--accent: #8b5cf6" in css_resp.text

        js_resp = client.get("/static/app.js")
        assert js_resp.status_code == 200
        assert "/api/events" in js_resp.text


def test_action_check_health_with_and_without_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(settings=_make_settings(tmp_path), downloader=FakeAudioDownloader())
    with TestClient(app) as client:
        monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/ffmpeg")
        ok_resp = client.get("/api/health")
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["status"] == "ok"
        assert body["ffmpeg_available"] is True
        assert body["default_quality"] == "192"
        assert body["max_concurrent_downloads"] == 2

        monkeypatch.setattr(shutil, "which", lambda _: None)
        degraded_resp = client.get("/api/health")
        assert degraded_resp.status_code == 200
        assert degraded_resp.json()["status"] == "degraded"
        assert degraded_resp.json()["ffmpeg_available"] is False


def test_action_inspect_single_video_playlist_and_errors(tmp_path: Path) -> None:
    downloader = FakeAudioDownloader()
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)
    with TestClient(app) as client:
        # 1. Consultar vídeo único
        video_resp = client.post(
            "/api/info",
            json={"url": "https://www.youtube.com/watch?v=JkRKT6T0QLg", "allow_playlist": False},
        )
        assert video_resp.status_code == 200
        video_data = video_resp.json()
        assert video_data["title"] == "Easy Lover"
        assert video_data["is_playlist"] is False
        assert video_data["track_count"] == 1

        # 2. Consultar playlist
        pl_resp = client.post(
            "/api/info",
            json={"url": "https://www.youtube.com/playlist?list=PLDemo123"},
        )
        assert pl_resp.status_code == 200
        pl_data = pl_resp.json()
        assert pl_data["title"] == "Playlist Teste"
        assert pl_data["is_playlist"] is True
        assert pl_data["track_count"] == 2
        assert len(pl_data["tracks"]) == 2

        # 3. URL inválida retorna 422
        bad = client.post("/api/info", json={"url": "https://example.com/video"})
        assert bad.status_code == 422
        assert bad.json()["error_code"] == "invalid_url"

        # 4. Erro de rede/YouTube retorna 502
        downloader.should_fail = True
        upstream_err = client.post(
            "/api/info",
            json={"url": "https://www.youtube.com/watch?v=JkRKT6T0QLg"},
        )
        assert upstream_err.status_code == 502
        assert upstream_err.json()["error_code"] == "download_error"


def test_action_create_download_rejects_invalid_input_without_persisting(tmp_path: Path) -> None:
    app = create_app(settings=_make_settings(tmp_path), downloader=FakeAudioDownloader())
    with TestClient(app) as client:
        bad_url = client.post("/api/downloads", json={"url": "https://vimeo.com/123"})
        assert bad_url.status_code == 422
        assert bad_url.json()["error_code"] == "invalid_url"

        bad_quality = client.post(
            "/api/downloads",
            json={
                "url": "https://www.youtube.com/watch?v=JkRKT6T0QLg",
                "audio_quality": "999",
            },
        )
        assert bad_quality.status_code == 422
        assert bad_quality.json()["error_code"] == "invalid_quality"

        # Nenhum job inválido deve ter sido salvo no histórico SQLite
        assert client.get("/api/downloads").json()["total"] == 0


def test_action_download_single_video_with_custom_options(tmp_path: Path) -> None:
    downloader = FakeAudioDownloader()
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)

    with TestClient(app) as client:
        create_resp = client.post(
            "/api/downloads",
            json={
                "url": "https://www.youtube.com/watch?v=JkRKT6T0QLg",
                "audio_quality": "320",
                "allow_playlist": False,
                "embed_thumbnail": False,
                "embed_metadata": False,
                "title_hint": "Easy Lover (Prévia)",
            },
        )
        assert create_resp.status_code == 202
        created = create_resp.json()
        assert created["title"] == "Easy Lover (Prévia)"

        final_job = _wait_for_job_terminal(client, created["id"])
        assert final_job["status"] == "completed"
        assert final_job["title"] == "Easy Lover"
        assert final_job["audio_quality"] == "320"
        assert final_job["embed_thumbnail"] is False
        assert final_job["embed_metadata"] is False
        assert final_job["tracks"][0]["relative_path"] == "Easy Lover.mp3"

        # Garante que as opções chegaram exatamente ao núcleo AudioDownloader
        assert len(downloader.calls) == 1
        req = downloader.calls[0]
        assert req.audio_quality == "320"
        assert req.embed_thumbnail is False
        assert req.embed_metadata is False


def test_action_download_playlist_with_partial_failures_and_nested_files(tmp_path: Path) -> None:
    downloader = FakeAudioDownloader(playlist_partial_failure=True)
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)

    with TestClient(app) as client:
        resp = client.post(
            "/api/downloads",
            json={
                "url": "https://www.youtube.com/playlist?list=PLDemo123",
                "allow_playlist": True,
                "audio_quality": "256",
            },
        )
        assert resp.status_code == 202
        final_job = _wait_for_job_terminal(client, resp.json()["id"])

        assert final_job["status"] == "completed"
        assert final_job["stage"] == "Concluído com avisos"
        assert len(final_job["tracks"]) == 2
        assert len(final_job["failures"]) == 1
        assert final_job["failures"][0]["title"] == "Faixa #3"

        # Arquivos dentro da subpasta de playlist aparecem na biblioteca
        files_data = client.get("/api/files").json()
        assert files_data["total_files"] == 2
        rel_paths = {item["relative_path"] for item in files_data["files"]}
        assert rel_paths == {
            "Playlist Teste/01 - Música Um.mp3",
            "Playlist Teste/02 - Música Dois.mp3",
        }

        # Streaming de arquivo em subpasta com acentos e espaços funciona
        nested = client.get("/api/files/Playlist%20Teste/01%20-%20M%C3%BAsica%20Um.mp3")
        assert nested.status_code == 200
        assert nested.content == b"0123456789abcdefghij"


def test_action_play_stream_range_download_and_delete_file_from_volume(tmp_path: Path) -> None:
    app = create_app(settings=_make_settings(tmp_path), downloader=FakeAudioDownloader())

    with TestClient(app) as client:
        resp = client.post(
            "/api/downloads",
            json={"url": "https://www.youtube.com/watch?v=JkRKT6T0QLg"},
        )
        _wait_for_job_terminal(client, resp.json()["id"])

        # 1. Pré-escuta no player com suporte a HTTP Range (seek)
        range_resp = client.get(
            "/api/files/Easy%20Lover.mp3",
            headers={"Range": "bytes=0-9"},
        )
        assert range_resp.status_code == 206
        assert range_resp.headers["content-type"].startswith("audio/mpeg")
        assert range_resp.headers["content-range"].startswith("bytes 0-9/")
        assert range_resp.content == b"0123456789"

        # 2. Download como anexo (?download=1)
        dl_resp = client.get("/api/files/Easy%20Lover.mp3?download=1")
        assert dl_resp.status_code == 200
        assert "attachment" in dl_resp.headers["content-disposition"]
        assert dl_resp.content == b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

        # 3. Bloqueio de extensão inválida e arquivo ausente
        assert client.get("/api/files/secret.txt").status_code == 400
        assert client.get("/api/files/inexistente.mp3").status_code == 404

        # 4. Exclusão do volume publica evento files_changed e remove o arquivo
        queue = app.state.job_manager.subscribe()
        try:
            del_resp = client.delete("/api/files/Easy%20Lover.mp3")
            assert del_resp.status_code == 204
            assert client.get("/api/files").json()["total_files"] == 0

            # Confirma que o evento SSE de atualização da biblioteca foi publicado
            event = asyncio.run(asyncio.wait_for(queue.get(), timeout=1.0))
            assert event is not None
            assert event[0] == "files_changed"
            assert event[1]["relative_path"] == "Easy Lover.mp3"
        finally:
            app.state.job_manager.unsubscribe(queue)


def test_action_retry_failed_job_and_handle_conflicts_and_not_found(tmp_path: Path) -> None:
    downloader = FakeAudioDownloader(should_fail=True)
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)

    with TestClient(app) as client:
        resp = client.post(
            "/api/downloads",
            json={"url": "https://www.youtube.com/watch?v=JkRKT6T0QLg"},
        )
        failed_job = _wait_for_job_terminal(client, resp.json()["id"])
        assert failed_job["status"] == "failed"
        assert "Erro simulado" in failed_job["error_message"]

        # Retry após corrigir a falha
        downloader.should_fail = False
        retry_resp = client.post(f"/api/downloads/{failed_job['id']}/retry")
        assert retry_resp.status_code == 202
        retried_job = _wait_for_job_terminal(client, retry_resp.json()["id"])
        assert retried_job["status"] == "completed"

        # Retry em job concluído -> 409 Conflict
        conflict = client.post(f"/api/downloads/{retried_job['id']}/retry")
        assert conflict.status_code == 409
        assert conflict.json()["error_code"] == "job_conflict"

        # Retry ou consulta em ID inexistente -> 404 Not Found
        assert client.get("/api/downloads/nao-existe").status_code == 404
        assert client.post("/api/downloads/nao-existe/retry").status_code == 404


def test_action_delete_single_job_and_clear_history_keeps_active_jobs(tmp_path: Path) -> None:
    gate = threading.Event()
    downloader = FakeAudioDownloader(gate=gate)
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)

    with TestClient(app) as client:
        # Cria primeiro job e libera para concluir
        gate.set()
        done_resp = client.post(
            "/api/downloads",
            json={"url": "https://www.youtube.com/watch?v=JkRKT6T0QLg"},
        )
        done_id = done_resp.json()["id"]
        _wait_for_job_terminal(client, done_id)

        # Cria segundo job finalizado para testar delete individual
        done_resp2 = client.post(
            "/api/downloads",
            json={"url": "https://youtu.be/JkRKT6T0QLg"},
        )
        done_id2 = done_resp2.json()["id"]
        _wait_for_job_terminal(client, done_id2)

        assert client.delete(f"/api/downloads/{done_id2}").status_code == 204
        assert client.get(f"/api/downloads/{done_id2}").status_code == 404

        # Agora trava o gate para manter um job ativo enquanto limpa o histórico finalizado
        gate.clear()
        active_resp = client.post(
            "/api/downloads",
            json={"url": "https://www.youtube.com/watch?v=activeJob01"},
        )
        active_id = active_resp.json()["id"]

        # Deletar o job ativo deve falhar com 409 Conflict
        assert client.delete(f"/api/downloads/{active_id}").status_code == 409

        # Limpar finalizados remove apenas done_id e preserva active_id
        clear_resp = client.delete("/api/downloads")
        assert clear_resp.status_code == 200
        assert clear_resp.json()["deleted_count"] == 1

        remaining_ids = [j["id"] for j in client.get("/api/downloads").json()["jobs"]]
        assert remaining_ids == [active_id]

        gate.set()
        assert _wait_for_job_terminal(client, active_id)["status"] == "completed"


def test_action_recover_interrupted_jobs_after_server_restart(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)

    # Simula estado deixado no SQLite por uma instância anterior que caiu no meio do download
    repo = JobRepository(settings.db_path)
    repo.initialize()
    repo.create_job(
        job_id="interrupted01",
        url="https://www.youtube.com/watch?v=JkRKT6T0QLg",
        title="Faixa Interrompida",
        audio_quality="192",
        allow_playlist=False,
        embed_thumbnail=True,
        embed_metadata=True,
    )

    # Nova instância do servidor sobe apontando para o mesmo banco
    app = create_app(settings=settings, downloader=FakeAudioDownloader())
    with TestClient(app) as client:
        job = client.get("/api/downloads/interrupted01").json()
        assert job["status"] == "failed"
        assert "reiniciar" in job["error_message"].lower()

        # Usuário consegue clicar em "Tentar novamente" e concluir
        retry_resp = client.post("/api/downloads/interrupted01/retry")
        assert retry_resp.status_code == 202
        completed = _wait_for_job_terminal(client, retry_resp.json()["id"])
        assert completed["status"] == "completed"


def test_action_sse_stream_connects_with_proper_headers(tmp_path: Path) -> None:
    app = create_app(settings=_make_settings(tmp_path), downloader=FakeAudioDownloader())
    with TestClient(app) as client:
        with client.stream("GET", "/api/events") as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            assert response.headers["cache-control"] == "no-cache"
            lines = []
            for line in response.iter_lines():
                lines.append(line)
                if len(lines) >= 2:
                    break
            assert lines[0] == "event: connected"
            assert '"ok"' in lines[1]


def test_action_cancel_running_download_and_retry(tmp_path: Path) -> None:
    gate = threading.Event()
    started = threading.Event()
    downloader = FakeAudioDownloader(gate=gate, started_event=started)
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)

    with TestClient(app) as client:
        create_resp = client.post(
            "/api/downloads",
            json={"url": "https://www.youtube.com/watch?v=JkRKT6T0QLg"},
        )
        assert create_resp.status_code == 202
        job_id = create_resp.json()["id"]
        assert started.wait(timeout=2.0)

        # Cancela enquanto está em andamento
        cancel_resp = client.post(f"/api/downloads/{job_id}/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["stage"] == "Cancelando..."

        # Libera o worker para concluir o cancelamento
        gate.set()
        final_job = _wait_for_job_terminal(client, job_id)
        assert final_job["status"] == "cancelled"
        assert final_job["stage"] == "Cancelado"

        # Cancelar novamente job já finalizado -> 409 Conflict
        again = client.post(f"/api/downloads/{job_id}/cancel")
        assert again.status_code == 409
        assert again.json()["error_code"] == "job_conflict"

        # Cancelar job inexistente -> 404 Not Found
        missing = client.post("/api/downloads/inexistente/cancel")
        assert missing.status_code == 404

        # Retry a partir de job cancelado -> 202 e conclui com sucesso
        retry_resp = client.post(f"/api/downloads/{job_id}/retry")
        assert retry_resp.status_code == 202
        retried = _wait_for_job_terminal(client, retry_resp.json()["id"])
        assert retried["status"] == "completed"


def test_action_search_youtube_and_validate_errors(tmp_path: Path) -> None:
    downloader = FakeAudioDownloader()
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)

    with TestClient(app) as client:
        ok_resp = client.get("/api/search", params={"q": "Easy Lover", "limit": 2})
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["query"] == "Easy Lover"
        assert body["count"] == 2
        assert body["items"][0]["video_id"] == "JkRKT6T0QLg"
        assert body["items"][0]["title"] == "Easy Lover"
        assert body["items"][0]["view_count"] == 1500000

        empty_resp = client.get("/api/search", params={"q": "   "})
        assert empty_resp.status_code == 422
        assert empty_resp.json()["error_code"] == "invalid_search_query"

        bad_limit = client.get("/api/search", params={"q": "Easy Lover", "limit": 99})
        assert bad_limit.status_code == 422
        assert bad_limit.json()["error_code"] == "invalid_search_query"

        downloader.should_fail = True
        upstream = client.get("/api/search", params={"q": "Easy Lover"})
        assert upstream.status_code == 502
        assert upstream.json()["error_code"] == "download_error"


def test_action_batch_download_enqueues_valid_and_reports_rejected(tmp_path: Path) -> None:
    downloader = FakeAudioDownloader()
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)

    with TestClient(app) as client:
        resp = client.post(
            "/api/downloads/batch",
            json={
                "urls": [
                    "https://www.youtube.com/watch?v=videoOne001",
                    "# comentário ignorado",
                    "   ",
                    "https://vimeo.com/invalida",
                    "https://youtu.be/videoTwo002",
                    "https://www.youtube.com/watch?v=videoOne001",  # duplicada
                ],
                "audio_quality": "256",
            },
        )
        assert resp.status_code == 202
        body = resp.json()
        assert body["created_count"] == 2
        assert body["rejected_count"] == 1
        assert body["rejected"][0]["url"] == "https://vimeo.com/invalida"

        for job in body["jobs"]:
            final = _wait_for_job_terminal(client, job["id"])
            assert final["status"] == "completed"
            assert final["audio_quality"] == "256"

        # Lote sem nenhuma URL válida -> 422
        all_bad = client.post(
            "/api/downloads/batch",
            json={"urls": ["https://vimeo.com/123", "nao-e-url"]},
        )
        assert all_bad.status_code == 422
        assert all_bad.json()["error_code"] == "invalid_url"


def test_action_export_zip_folder_library_selected_and_errors(tmp_path: Path) -> None:
    downloader = FakeAudioDownloader()
    app = create_app(settings=_make_settings(tmp_path), downloader=downloader)

    with TestClient(app) as client:
        # Biblioteca vazia -> 404
        assert client.get("/api/export/zip").status_code == 404

        # Baixa uma playlist (cria 2 MP3s em "Playlist Teste/") e um vídeo avulso
        pl_resp = client.post(
            "/api/downloads",
            json={
                "url": "https://www.youtube.com/playlist?list=PLZipDemo",
                "allow_playlist": True,
            },
        )
        pl_job = _wait_for_job_terminal(client, pl_resp.json()["id"])
        assert pl_job["status"] == "completed"

        single_resp = client.post(
            "/api/downloads",
            json={"url": "https://www.youtube.com/watch?v=JkRKT6T0QLg"},
        )
        _wait_for_job_terminal(client, single_resp.json()["id"])

        # 1. GET /api/export/zip?folder=Playlist Teste
        folder_zip = client.get("/api/export/zip", params={"folder": "Playlist Teste"})
        assert folder_zip.status_code == 200
        assert folder_zip.headers["content-type"] == "application/zip"
        assert "Playlist Teste.zip" in unquote(folder_zip.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(folder_zip.content), "r") as zf:
            assert sorted(zf.namelist()) == ["01 - Música Um.mp3", "02 - Música Dois.mp3"]

        # 2. GET /api/export/zip (biblioteca inteira)
        all_zip = client.get("/api/export/zip")
        assert all_zip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(all_zip.content), "r") as zf:
            assert sorted(zf.namelist()) == [
                "Easy Lover.mp3",
                "Playlist Teste/01 - Música Um.mp3",
                "Playlist Teste/02 - Música Dois.mp3",
            ]

        # 3. POST /api/export/zip (seleção específica)
        sel_zip = client.post(
            "/api/export/zip",
            json={
                "relative_paths": ["Easy Lover.mp3", "Playlist Teste/01 - Música Um.mp3"],
                "archive_name": "Meu Mix",
            },
        )
        assert sel_zip.status_code == 200
        assert "Meu Mix.zip" in unquote(sel_zip.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(sel_zip.content), "r") as zf:
            assert sorted(zf.namelist()) == [
                "Easy Lover.mp3",
                "Playlist Teste/01 - Música Um.mp3",
            ]

        # 4. Path traversal bloqueado -> 400
        bad_zip = client.get("/api/export/zip", params={"folder": "../segredo"})
        assert bad_zip.status_code == 400
        assert bad_zip.json()["error_code"] == "invalid_media_path"


def test_action_update_file_metadata_in_root_and_playlist_folder(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, downloader=FakeAudioDownloader())

    write_valid_mp3(
        settings.output_dir / "Playlist Teste" / "01 - Faixa Suja.mp3",
        duration_seconds=2.0,
        title="Faixa (Official Video)",
        artist="Canal X",
    )
    (settings.output_dir / "corrompido.mp3").write_bytes(b"invalid-bytes")

    with TestClient(app) as client:
        queue = app.state.job_manager.subscribe()
        try:
            resp = client.patch(
                "/api/files/Playlist%20Teste/01%20-%20Faixa%20Suja.mp3/metadata",
                json={
                    "title": "Faixa Limpa",
                    "artist": "Banda Oficial",
                    "album": "Disco Ao Vivo",
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["title"] == "Faixa Limpa"
            assert body["artist"] == "Banda Oficial"
            assert body["album"] == "Disco Ao Vivo"
            assert body["relative_path"] == "Playlist Teste/01 - Faixa Suja.mp3"

            event = asyncio.run(asyncio.wait_for(queue.get(), timeout=1.0))
            assert event is not None
            assert event[0] == "files_changed"
            assert event[1]["action"] == "metadata_updated"
        finally:
            app.state.job_manager.unsubscribe(queue)

        # MP3 corrompido -> 422 media_metadata_error
        corrupted = client.patch(
            "/api/files/corrompido.mp3/metadata",
            json={"title": "Tentativa"},
        )
        assert corrupted.status_code == 422
        assert corrupted.json()["error_code"] == "media_metadata_error"

        # Arquivo ausente -> 404; extensão inválida -> 400
        assert (
            client.patch("/api/files/nao-existe.mp3/metadata", json={"title": "A"}).status_code
            == 404
        )
        assert client.patch("/api/files/notas.txt/metadata", json={"title": "A"}).status_code == 400


def test_action_navidrome_auto_scan_triggers_on_download_edit_delete_and_manual(
    tmp_path: Path,
) -> None:
    class SpyNavidromeClient(NavidromeClient):
        def __init__(self) -> None:
            super().__init__(
                base_url="http://navidrome:4533",
                username="chris",
                password="secret",
            )
            self.async_triggers = 0
            self.manual_calls: list[bool] = []

        def trigger_scan_async(self, *, full_scan: bool = False) -> None:
            self.async_triggers += 1

        def trigger_scan(self, *, full_scan: bool = False) -> NavidromeScanResult:
            self.manual_calls.append(full_scan)
            return NavidromeScanResult(
                configured=True,
                triggered=True,
                scanning=True,
                count=12,
                detail="Scan iniciado.",
            )

    spy = SpyNavidromeClient()
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        downloader=FakeAudioDownloader(),
        navidrome_client=spy,
    )
    write_valid_mp3(
        settings.output_dir / "Manual.mp3",
        duration_seconds=1.0,
        title="Manual",
    )

    with TestClient(app) as client:
        # 1. /api/health reporta navidrome_configured=True
        assert client.get("/api/health").json()["navidrome_configured"] is True

        # 2. Download concluído dispara scan assíncrono (1)
        dl = client.post(
            "/api/downloads",
            json={"url": "https://www.youtube.com/watch?v=JkRKT6T0QLg"},
        )
        assert _wait_for_job_terminal(client, dl.json()["id"])["status"] == "completed"
        assert spy.async_triggers == 1

        # 3. Edição de tags ID3 dispara scan assíncrono (2)
        patch = client.patch(
            "/api/files/Manual.mp3/metadata",
            json={"title": "Manual Editado", "artist": "Artista", "album": "Disco"},
        )
        assert patch.status_code == 200
        assert spy.async_triggers == 2

        # 4. Exclusão de arquivo dispara scan assíncrono (3)
        assert client.delete("/api/files/Manual.mp3").status_code == 204
        assert spy.async_triggers == 3

        # 5. Disparo manual via POST /api/navidrome/scan
        scan_resp = client.post("/api/navidrome/scan", params={"full_scan": True})
        assert scan_resp.status_code == 200
        scan_body = scan_resp.json()
        assert scan_body["configured"] is True
        assert scan_body["triggered"] is True
        assert scan_body["count"] == 12
        assert spy.manual_calls == [True]
