from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Any

import pytest
from yt_dlp.utils import DownloadError as YtDlpDownloadError

from musicdownloader.core.downloader import (
    AudioDownloader,
    build_ydl_options,
    ensure_ffmpeg_available,
)
from musicdownloader.core.exceptions import (
    DownloadCancelledError,
    DownloadError,
    FfmpegNotFoundError,
    InvalidQualityError,
    InvalidSearchQueryError,
    InvalidUrlError,
)
from musicdownloader.core.models import DownloadProgress, DownloadRequest


class FakeYoutubeDL:
    """Stub offline para yt_dlp.YoutubeDL usado nos testes unitários."""

    def __init__(
        self,
        opts: dict[str, Any],
        *,
        info_response: dict[str, Any] | None = None,
        error: Exception | None = None,
        progress_events: list[dict[str, Any]] | None = None,
        postprocessor_events: list[dict[str, Any]] | None = None,
        prepared_filename: str = "downloads/Fallback Song.webm",
    ) -> None:
        self.opts = opts
        self._info_response = info_response
        self._error = error
        self._progress_events = progress_events or []
        self._postprocessor_events = postprocessor_events or []
        self._prepared_filename = prepared_filename
        self.extracted_calls: list[tuple[str, bool]] = []

    def __enter__(self) -> FakeYoutubeDL:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def extract_info(self, url: str, download: bool = True) -> dict[str, Any] | None:
        self.extracted_calls.append((url, download))
        if self._error is not None:
            raise self._error

        if download:
            for hook in self.opts.get("progress_hooks", []):
                for event in self._progress_events:
                    hook(event)
            for hook in self.opts.get("postprocessor_hooks", []):
                for event in self._postprocessor_events:
                    hook(event)

        return self._info_response

    def prepare_filename(self, entry: dict[str, Any]) -> str:
        return self._prepared_filename


def test_ensure_ffmpeg_available_returns_path_when_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "C:/tools/ffmpeg.exe")
    assert ensure_ffmpeg_available() == Path("C:/tools/ffmpeg.exe")


def test_ensure_ffmpeg_available_raises_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(FfmpegNotFoundError):
        ensure_ffmpeg_available()


def test_build_ydl_options_single_with_metadata_and_thumbnail(tmp_path: Path) -> None:
    request = DownloadRequest(
        url="https://www.youtube.com/watch?v=abc123",
        output_dir=tmp_path,
        audio_quality="320",
        embed_metadata=True,
        embed_thumbnail=True,
    )
    opts = build_ydl_options(request, effective_playlist=False, validated_quality="320")

    assert opts["format"] == "bestaudio/best"
    assert opts["windowsfilenames"] is True
    assert opts["noplaylist"] is True
    assert opts["ignoreerrors"] is False
    assert opts["writethumbnail"] is True
    assert opts["outtmpl"] == str(tmp_path / "%(title)s.%(ext)s")

    pp_keys = [pp["key"] for pp in opts["postprocessors"]]
    assert pp_keys == [
        "FFmpegExtractAudio",
        "FFmpegMetadata",
        "FFmpegThumbnailsConvertor",
        "EmbedThumbnail",
    ]
    assert opts["postprocessors"][0]["preferredquality"] == "320"


def test_build_ydl_options_playlist_without_optional_postprocessors(tmp_path: Path) -> None:
    request = DownloadRequest(
        url="https://www.youtube.com/playlist?list=PL123",
        output_dir=tmp_path,
        audio_quality="128",
        allow_playlist=True,
        embed_metadata=False,
        embed_thumbnail=False,
    )
    opts = build_ydl_options(request, effective_playlist=True, validated_quality="128")

    assert opts["noplaylist"] is False
    assert opts["ignoreerrors"] is True
    assert opts["writethumbnail"] is False
    assert "%(playlist_title|Playlist)s" in opts["outtmpl"]
    assert [pp["key"] for pp in opts["postprocessors"]] == ["FFmpegExtractAudio"]


def test_fetch_info_single_video_returns_media_info() -> None:
    captured_opts: dict[str, Any] = {}

    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        captured_opts.update(opts)
        return FakeYoutubeDL(
            opts,
            info_response={
                "id": "abc123",
                "title": "Música Teste",
                "uploader": "Canal Exemplo",
                "duration": 215,
                "webpage_url": "https://www.youtube.com/watch?v=abc123",
            },
        )

    downloader = AudioDownloader(ydl_factory=factory)
    media = downloader.fetch_info("https://www.youtube.com/watch?v=abc123")

    assert captured_opts["noplaylist"] is True
    assert captured_opts["skip_download"] is True
    assert media.is_playlist is False
    assert media.title == "Música Teste"
    assert media.uploader == "Canal Exemplo"
    assert media.duration_seconds == 215
    assert media.track_count == 1
    assert media.tracks[0].video_id == "abc123"


def test_fetch_info_direct_playlist_auto_enables_playlist_and_skips_none_entries() -> None:
    captured_opts: dict[str, Any] = {}

    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        captured_opts.update(opts)
        return FakeYoutubeDL(
            opts,
            info_response={
                "_type": "playlist",
                "title": "Minha Playlist",
                "uploader": "Curador",
                "entries": [
                    {"id": "v1", "title": "Faixa 1", "duration": 100, "uploader": "Artista A"},
                    None,
                    {"id": "v2", "title": "Faixa 2", "duration": 150, "channel": "Artista B"},
                ],
            },
        )

    downloader = AudioDownloader(ydl_factory=factory)
    media = downloader.fetch_info("https://www.youtube.com/playlist?list=PL999")

    assert captured_opts["noplaylist"] is False
    assert captured_opts["extract_flat"] == "in_playlist"
    assert media.is_playlist is True
    assert media.title == "Minha Playlist"
    assert media.track_count == 2
    assert media.duration_seconds == 250
    assert media.tracks[0].url == "https://www.youtube.com/watch?v=v1"
    assert media.tracks[1].uploader == "Artista B"


def test_fetch_info_wraps_yt_dlp_error() -> None:
    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        return FakeYoutubeDL(opts, error=YtDlpDownloadError("Video unavailable"))

    downloader = AudioDownloader(ydl_factory=factory)
    with pytest.raises(DownloadError, match="Falha ao consultar"):
        downloader.fetch_info("https://www.youtube.com/watch?v=abc123")


def test_download_single_video_emits_progress_and_returns_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "C:/tools/ffmpeg.exe")
    output_dir = tmp_path / "musicas"
    expected_file = output_dir / "Minha Musica.mp3"

    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        return FakeYoutubeDL(
            opts,
            info_response={
                "id": "abc123",
                "title": "Minha Musica",
                "uploader": "Artista X",
                "duration": 180,
                "webpage_url": "https://www.youtube.com/watch?v=abc123",
                "requested_downloads": [{"filepath": str(expected_file)}],
            },
            progress_events=[
                {
                    "status": "downloading",
                    "downloaded_bytes": 500,
                    "total_bytes": 1000,
                    "speed": 250.0,
                    "eta": 2,
                    "info_dict": {"title": "Minha Musica"},
                },
                {
                    "status": "finished",
                    "downloaded_bytes": 1000,
                    "total_bytes": 1000,
                    "info_dict": {"title": "Minha Musica"},
                },
            ],
            postprocessor_events=[
                {
                    "status": "started",
                    "postprocessor": "FFmpegExtractAudio",
                    "info_dict": {"title": "Minha Musica"},
                },
                {
                    "status": "finished",
                    "postprocessor": "FFmpegExtractAudio",
                    "info_dict": {"title": "Minha Musica"},
                },
            ],
        )

    events: list[DownloadProgress] = []
    downloader = AudioDownloader(ydl_factory=factory)
    result = downloader.download(
        DownloadRequest(
            url="https://www.youtube.com/watch?v=abc123",
            output_dir=output_dir,
            audio_quality="320k",
        ),
        on_progress=events.append,
    )

    assert output_dir.exists()
    assert result.is_playlist is False
    assert result.succeeded_count == 1
    assert result.has_failures is False
    assert result.tracks[0].filepath == expected_file
    assert result.tracks[0].title == "Minha Musica"

    assert [e.status for e in events] == ["downloading", "finished", "postprocessing"]
    assert events[0].percent == pytest.approx(50.0)
    assert events[2].postprocessor == "FFmpegExtractAudio"


def test_download_playlist_records_unavailable_entries_as_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "C:/tools/ffmpeg.exe")

    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        return FakeYoutubeDL(
            opts,
            info_response={
                "_type": "playlist",
                "title": "Rock Classics",
                "entries": [
                    {
                        "title": "Track One",
                        "uploader": "Band A",
                        "duration": 200,
                        "requested_downloads": [{"filepath": str(tmp_path / "01 - Track One.mp3")}],
                    },
                    None,
                    {
                        "title": "Track Three",
                        "uploader": "Band C",
                        "duration": 240,
                    },
                ],
            },
            prepared_filename=str(tmp_path / "03 - Track Three.webm"),
        )

    downloader = AudioDownloader(ydl_factory=factory)
    result = downloader.download(
        DownloadRequest(
            url="https://www.youtube.com/playlist?list=PLrock",
            output_dir=tmp_path,
        )
    )

    assert result.is_playlist is True
    assert result.succeeded_count == 2
    assert result.failed_count == 1
    assert result.tracks[0].filepath == tmp_path / "01 - Track One.mp3"
    assert result.tracks[1].filepath == tmp_path / "03 - Track Three.mp3"
    assert result.failures[0].title == "Faixa #2"


def test_download_validates_inputs_and_ffmpeg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    downloader = AudioDownloader()

    with pytest.raises(InvalidUrlError):
        downloader.download(DownloadRequest(url="https://example.com/video", output_dir=tmp_path))

    with pytest.raises(InvalidQualityError):
        downloader.download(
            DownloadRequest(
                url="https://www.youtube.com/watch?v=abc123",
                output_dir=tmp_path,
                audio_quality="999",
            )
        )

    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(FfmpegNotFoundError):
        downloader.download(
            DownloadRequest(
                url="https://www.youtube.com/watch?v=abc123",
                output_dir=tmp_path,
            )
        )


def test_download_wraps_yt_dlp_download_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "C:/tools/ffmpeg.exe")

    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        return FakeYoutubeDL(opts, error=YtDlpDownloadError("HTTP Error 403"))

    downloader = AudioDownloader(ydl_factory=factory)
    with pytest.raises(DownloadError, match="HTTP Error 403"):
        downloader.download(
            DownloadRequest(url="https://www.youtube.com/watch?v=abc123", output_dir=tmp_path)
        )


def test_download_raises_cancelled_immediately_when_event_already_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "C:/tools/ffmpeg.exe")
    called = False

    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        nonlocal called
        called = True
        return FakeYoutubeDL(opts)

    cancel_event = threading.Event()
    cancel_event.set()

    downloader = AudioDownloader(ydl_factory=factory)
    with pytest.raises(DownloadCancelledError):
        downloader.download(
            DownloadRequest(url="https://www.youtube.com/watch?v=abc123", output_dir=tmp_path),
            cancel_event=cancel_event,
        )
    assert called is False


def test_download_cancels_mid_progress_and_cleans_partial_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "C:/tools/ffmpeg.exe")
    cancel_event = threading.Event()

    existing_mp3 = tmp_path / "Already Done.mp3"
    existing_mp3.write_bytes(b"mp3-ok")

    partial_base = tmp_path / "In Progress.webm"
    partial_part = Path(f"{partial_base}.part")
    partial_ytdl = Path(f"{partial_base}.ytdl")
    partial_part.write_bytes(b"partial-chunk")
    partial_ytdl.write_bytes(b"ytdl-meta")

    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        return FakeYoutubeDL(
            opts,
            progress_events=[
                {
                    "status": "downloading",
                    "filename": str(partial_base),
                    "tmpfilename": str(partial_part),
                    "downloaded_bytes": 100,
                    "total_bytes": 1000,
                    "info_dict": {"title": "In Progress"},
                },
                {
                    "status": "downloading",
                    "filename": str(partial_base),
                    "tmpfilename": str(partial_part),
                    "downloaded_bytes": 500,
                    "total_bytes": 1000,
                    "info_dict": {"title": "In Progress"},
                },
            ],
        )

    received: list[DownloadProgress] = []

    def _on_progress(event: DownloadProgress) -> None:
        received.append(event)
        cancel_event.set()

    downloader = AudioDownloader(ydl_factory=factory)
    with pytest.raises(DownloadCancelledError):
        downloader.download(
            DownloadRequest(url="https://www.youtube.com/watch?v=abc123", output_dir=tmp_path),
            on_progress=_on_progress,
            cancel_event=cancel_event,
        )

    assert len(received) == 1
    assert not partial_part.exists()
    assert not partial_ytdl.exists()
    assert existing_mp3.exists()


def test_search_returns_normalized_results_and_uses_ytsearch_expression() -> None:
    captured_opts: dict[str, Any] = {}
    captured_calls: list[tuple[str, bool]] = []

    def factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        captured_opts.update(opts)
        fake = FakeYoutubeDL(
            opts,
            info_response={
                "_type": "playlist",
                "entries": [
                    {
                        "id": "vid001",
                        "title": "Easy Lover",
                        "uploader": "Philip Bailey",
                        "duration": 287,
                        "thumbnail": "https://i.ytimg.com/vi/vid001/hqdefault.jpg",
                        "view_count": 1250000,
                    },
                    None,
                    {
                        "id": "vid002",
                        "title": "Easy Lover (Live)",
                        "channel": "Phil Collins",
                        "duration": 310,
                        "thumbnails": [
                            {"url": "https://i.ytimg.com/vi/vid002/default.jpg"},
                            {"url": "https://i.ytimg.com/vi/vid002/hqdefault.jpg"},
                        ],
                    },
                    {"title": "Sem ID nem URL"},
                ],
            },
        )
        captured_calls.clear()
        orig_extract = fake.extract_info

        def _wrapped(url: str, download: bool = True) -> dict[str, Any] | None:
            captured_calls.append((url, download))
            return orig_extract(url, download=download)

        fake.extract_info = _wrapped  # type: ignore[method-assign]
        return fake

    downloader = AudioDownloader(ydl_factory=factory)
    result = downloader.search("  Easy   Lover  ", limit=5)

    assert captured_calls == [("ytsearch5:Easy Lover", False)]
    assert captured_opts["extract_flat"] == "in_playlist"
    assert captured_opts["skip_download"] is True
    assert result.query == "Easy Lover"
    assert result.count == 2
    assert result.items[0].url == "https://www.youtube.com/watch?v=vid001"
    assert result.items[0].thumbnail_url == "https://i.ytimg.com/vi/vid001/hqdefault.jpg"
    assert result.items[0].view_count == 1250000
    assert result.items[1].uploader == "Phil Collins"
    assert result.items[1].thumbnail_url == "https://i.ytimg.com/vi/vid002/hqdefault.jpg"


def test_search_validates_inputs_and_wraps_yt_dlp_error() -> None:
    downloader = AudioDownloader()
    with pytest.raises(InvalidSearchQueryError):
        downloader.search("   ")
    with pytest.raises(InvalidSearchQueryError):
        downloader.search("Queen", limit=0)

    def failing_factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        return FakeYoutubeDL(opts, error=YtDlpDownloadError("Network timeout"))

    failing = AudioDownloader(ydl_factory=failing_factory)
    with pytest.raises(DownloadError, match="Falha ao pesquisar"):
        failing.search("Queen")
