from __future__ import annotations

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from musicdownloader import cli
from musicdownloader.core import (
    DownloadedTrack,
    DownloadError,
    DownloadProgress,
    DownloadRequest,
    DownloadResult,
    FailedTrack,
    InvalidUrlError,
    MediaInfo,
    ProgressCallback,
    SearchResult,
    SearchResultItem,
    TrackInfo,
)

runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb"})
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _clean(text: str) -> str:
    return _ANSI_RE.sub("", text)


def test_format_duration() -> None:
    assert cli.format_duration(None) == "—"
    assert cli.format_duration(-1) == "—"
    assert cli.format_duration(65) == "01:05"
    assert cli.format_duration(3665) == "1:01:05"


def test_cli_help_shows_expected_options() -> None:
    result = runner.invoke(cli.app, ["--help"])
    output = _clean(result.stdout)
    assert result.exit_code == 0
    assert "--output" in output
    assert "--quality" in output
    assert "--playlist" in output
    assert "--info" in output
    assert "--no-thumbnail" in output


def test_cli_info_mode_single_video(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeDownloader:
        def fetch_info(self, url: str, *, allow_playlist: bool = False) -> MediaInfo:
            assert allow_playlist is False
            return MediaInfo(
                title="Bohemian Rhapsody",
                url=url,
                is_playlist=False,
                uploader="Queen Official",
                duration_seconds=355,
                tracks=(
                    TrackInfo(
                        video_id="fJ9rUzIMcZQ",
                        title="Bohemian Rhapsody",
                        url=url,
                        uploader="Queen Official",
                        duration_seconds=355,
                    ),
                ),
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        ["https://www.youtube.com/watch?v=fJ9rUzIMcZQ", "--info"],
    )
    assert result.exit_code == 0
    assert "Bohemian Rhapsody" in result.stdout
    assert "Queen Official" in result.stdout
    assert "05:55" in result.stdout


def test_cli_info_mode_playlist(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeDownloader:
        def fetch_info(self, url: str, *, allow_playlist: bool = False) -> MediaInfo:
            assert allow_playlist is True
            return MediaInfo(
                title="Playlist Estudo",
                url=url,
                is_playlist=True,
                uploader="LoFi Beats",
                duration_seconds=300,
                tracks=(
                    TrackInfo(
                        video_id="1",
                        title="Faixa Um",
                        url="https://www.youtube.com/watch?v=1",
                        uploader="Artista 1",
                        duration_seconds=120,
                    ),
                    TrackInfo(
                        video_id="2",
                        title="Faixa Dois",
                        url="https://www.youtube.com/watch?v=2",
                        uploader="Artista 2",
                        duration_seconds=180,
                    ),
                ),
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        ["https://www.youtube.com/playlist?list=PL123", "--playlist", "--info"],
    )
    assert result.exit_code == 0
    assert "Playlist Estudo" in result.stdout
    assert "Faixa Um" in result.stdout
    assert "Faixa Dois" in result.stdout


def test_cli_download_passes_options_and_handles_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_request: list[DownloadRequest] = []

    class FakeDownloader:
        def download(
            self,
            request: DownloadRequest,
            on_progress: ProgressCallback | None = None,
        ) -> DownloadResult:
            captured_request.append(request)
            if on_progress is not None:
                on_progress(
                    DownloadProgress(
                        status="downloading",
                        title="Track Test",
                        downloaded_bytes=512,
                        total_bytes=1024,
                        percent=50.0,
                    )
                )
                on_progress(
                    DownloadProgress(
                        status="postprocessing",
                        title="Track Test",
                        percent=100.0,
                        postprocessor="FFmpegExtractAudio",
                    )
                )
            return DownloadResult(
                tracks=(
                    DownloadedTrack(
                        title="Track Test",
                        filepath=request.output_dir / "Track Test.mp3",
                    ),
                ),
                output_dir=request.output_dir,
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        [
            "https://www.youtube.com/watch?v=abc123",
            "-o",
            str(tmp_path),
            "-q",
            "320",
            "--no-thumbnail",
            "--no-metadata",
        ],
    )

    assert result.exit_code == 0
    assert len(captured_request) == 1
    req = captured_request[0]
    assert req.output_dir == tmp_path
    assert req.audio_quality == "320"
    assert req.embed_thumbnail is False
    assert req.embed_metadata is False
    assert "Track Test" in result.stdout


def test_cli_exits_nonzero_on_domain_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeDownloader:
        def download(
            self,
            request: DownloadRequest,
            on_progress: ProgressCallback | None = None,
        ) -> DownloadResult:
            raise InvalidUrlError("URL inválida de teste.")

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(cli.app, ["https://example.com"])
    assert result.exit_code == 1
    assert "URL inválida de teste." in result.output


def test_cli_exits_nonzero_when_all_playlist_tracks_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeDownloader:
        def download(
            self,
            request: DownloadRequest,
            on_progress: ProgressCallback | None = None,
        ) -> DownloadResult:
            return DownloadResult(
                tracks=(),
                failures=(FailedTrack(title="Faixa #1", reason="Vídeo privado."),),
                output_dir=tmp_path,
                is_playlist=True,
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        ["https://www.youtube.com/playlist?list=PLfail", "-o", str(tmp_path)],
    )
    assert result.exit_code == 1
    assert "Faixa #1" in result.stdout


def test_cli_handles_download_error_in_info_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeDownloader:
        def fetch_info(self, url: str, *, allow_playlist: bool = False) -> MediaInfo:
            raise DownloadError("Sem conexão.")

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        ["https://www.youtube.com/watch?v=abc123", "--info"],
    )
    assert result.exit_code == 1
    assert "Sem conexão." in result.output


def test_cli_respects_env_vars_for_output_and_quality(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[DownloadRequest] = []

    class FakeDownloader:
        def download(
            self,
            request: DownloadRequest,
            on_progress: ProgressCallback | None = None,
        ) -> DownloadResult:
            captured.append(request)
            return DownloadResult(
                tracks=(
                    DownloadedTrack(
                        title="Env Track",
                        filepath=request.output_dir / "Env Track.mp3",
                    ),
                ),
                output_dir=request.output_dir,
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        ["https://www.youtube.com/watch?v=abc123"],
        env={
            "MUSICDOWNLOADER_OUTPUT_DIR": str(tmp_path),
            "MUSICDOWNLOADER_DEFAULT_QUALITY": "256",
        },
    )
    assert result.exit_code == 0
    assert len(captured) == 1
    assert captured[0].output_dir == tmp_path
    assert captured[0].audio_quality == "256"


def test_cli_search_info_lists_results_without_downloading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeDownloader:
        def search(self, query: str, *, limit: int = 5) -> SearchResult:
            assert query == "Philip Bailey Easy Lover"
            assert limit == 3
            return SearchResult(
                query=query,
                items=(
                    SearchResultItem(
                        video_id="JkRKT6T0QLg",
                        title="Easy Lover",
                        url="https://www.youtube.com/watch?v=JkRKT6T0QLg",
                        uploader="Philip Bailey",
                        duration_seconds=287,
                    ),
                ),
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        ["Philip Bailey Easy Lover", "--search", "--limit", "3", "--info"],
    )
    assert result.exit_code == 0
    assert "Easy Lover" in result.stdout
    assert "Philip Bailey" in result.stdout
    assert "JkRKT6T0QLg" in result.stdout


def test_cli_search_pick_downloads_selected_item(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_requests: list[DownloadRequest] = []

    class FakeDownloader:
        def search(self, query: str, *, limit: int = 5) -> SearchResult:
            return SearchResult(
                query=query,
                items=(
                    SearchResultItem(
                        video_id="v1",
                        title="Primeira Opção",
                        url="https://www.youtube.com/watch?v=v1",
                        uploader="Canal 1",
                        duration_seconds=180,
                    ),
                    SearchResultItem(
                        video_id="v2",
                        title="Segunda Opção",
                        url="https://www.youtube.com/watch?v=v2",
                        uploader="Canal 2",
                        duration_seconds=210,
                    ),
                ),
            )

        def download(
            self,
            request: DownloadRequest,
            on_progress: ProgressCallback | None = None,
        ) -> DownloadResult:
            captured_requests.append(request)
            return DownloadResult(
                tracks=(
                    DownloadedTrack(
                        title="Segunda Opção",
                        filepath=request.output_dir / "Segunda Opção.mp3",
                    ),
                ),
                output_dir=request.output_dir,
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        ["Rock", "-s", "--pick", "2", "-o", str(tmp_path)],
    )
    assert result.exit_code == 0
    assert len(captured_requests) == 1
    assert captured_requests[0].url == "https://www.youtube.com/watch?v=v2"
    assert "Segunda Opção" in result.stdout


def test_cli_search_interactive_cancel_and_pick_without_search_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeDownloader:
        def search(self, query: str, *, limit: int = 5) -> SearchResult:
            return SearchResult(
                query=query,
                items=(
                    SearchResultItem(
                        video_id="v1",
                        title="Faixa Interativa",
                        url="https://www.youtube.com/watch?v=v1",
                        uploader="Canal",
                        duration_seconds=120,
                    ),
                ),
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    cancelled = runner.invoke(cli.app, ["Jazz", "-s"], input="0\n")
    assert cancelled.exit_code == 0
    assert "Operação cancelada" in cancelled.stdout

    invalid_flag = runner.invoke(cli.app, ["https://youtu.be/v1", "--pick", "1"])
    assert invalid_flag.exit_code == 1
    assert "--pick" in invalid_flag.output


def test_cli_batch_file_and_multiple_urls_handles_partial_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    batch_txt = tmp_path / "urls.txt"
    batch_txt.write_text(
        "# Minhas musicas\n"
        "\n"
        "https://www.youtube.com/watch?v=ok001\n"
        "https://example.com/invalida\n"
        "https://www.youtube.com/watch?v=ok001\n",
        encoding="utf-8",
    )
    called_urls: list[str] = []

    class FakeDownloader:
        def download(
            self,
            request: DownloadRequest,
            on_progress: ProgressCallback | None = None,
        ) -> DownloadResult:
            called_urls.append(request.url)
            if "example.com" in request.url:
                raise InvalidUrlError("Domínio não suportado.")
            return DownloadResult(
                tracks=(
                    DownloadedTrack(
                        title=f"Track {len(called_urls)}",
                        filepath=request.output_dir / f"track-{len(called_urls)}.mp3",
                    ),
                ),
                output_dir=request.output_dir,
            )

    monkeypatch.setattr(cli, "AudioDownloader", FakeDownloader)

    result = runner.invoke(
        cli.app,
        [
            "https://youtu.be/extra002",
            "--batch-file",
            str(batch_txt),
            "-o",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0
    assert called_urls == [
        "https://youtu.be/extra002",
        "https://www.youtube.com/watch?v=ok001",
        "https://example.com/invalida",
    ]
    assert "Resumo do Lote" in result.stdout
    assert "2/3" in result.stdout


def test_cli_batch_file_missing_and_conflict_with_search(tmp_path: Path) -> None:
    missing = runner.invoke(cli.app, ["-f", str(tmp_path / "nao_existe.txt")])
    assert missing.exit_code == 1
    assert "não encontrado" in missing.output

    conflict = runner.invoke(cli.app, ["Queen", "-s", "-f", str(tmp_path / "a.txt")])
    assert conflict.exit_code == 1
    assert "--batch-file" in conflict.output
