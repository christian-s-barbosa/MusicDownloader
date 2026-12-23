"""Serviço principal de consulta e download de áudio via yt-dlp + FFmpeg."""

from __future__ import annotations

import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import DownloadError as YtDlpDownloadError

from musicdownloader.core.exceptions import (
    DownloadCancelledError,
    DownloadError,
    FfmpegNotFoundError,
)
from musicdownloader.core.models import (
    DEFAULT_SEARCH_LIMIT,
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
    is_direct_playlist_url,
    validate_audio_quality,
    validate_search_limit,
    validate_search_query,
    validate_youtube_url,
)

type YdlFactory = Callable[[dict[str, Any]], Any]


def ensure_ffmpeg_available() -> Path:
    """Garante que o executável do FFmpeg está acessível no PATH do sistema."""
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path is None:
        raise FfmpegNotFoundError(
            "FFmpeg não encontrado no PATH do sistema. "
            "Instale o FFmpeg e reinicie o terminal para converter áudios para .mp3."
        )
    return Path(ffmpeg_path)


def build_ydl_options(
    request: DownloadRequest,
    *,
    effective_playlist: bool,
    validated_quality: str,
    progress_hooks: list[Callable[[dict[str, Any]], None]] | None = None,
    postprocessor_hooks: list[Callable[[dict[str, Any]], None]] | None = None,
) -> dict[str, Any]:
    """Monta o dicionário de opções do yt-dlp para extração em MP3."""
    if effective_playlist:
        outtmpl = str(
            request.output_dir
            / "%(playlist_title|Playlist)s"
            / "%(playlist_index|0)02d - %(title)s.%(ext)s"
        )
    else:
        outtmpl = str(request.output_dir / "%(title)s.%(ext)s")

    postprocessors: list[dict[str, Any]] = [
        {
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": validated_quality,
        }
    ]
    if request.embed_metadata:
        postprocessors.append(
            {
                "key": "FFmpegMetadata",
                "add_metadata": True,
            }
        )
    if request.embed_thumbnail:
        postprocessors.extend(
            [
                {
                    "key": "FFmpegThumbnailsConvertor",
                    "format": "jpg",
                },
                {
                    "key": "EmbedThumbnail",
                    "already_have_thumbnail": False,
                },
            ]
        )

    opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "windowsfilenames": True,
        "noplaylist": not effective_playlist,
        "ignoreerrors": effective_playlist,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "writethumbnail": request.embed_thumbnail,
        "postprocessors": postprocessors,
    }
    if progress_hooks:
        opts["progress_hooks"] = progress_hooks
    if postprocessor_hooks:
        opts["postprocessor_hooks"] = postprocessor_hooks
    return opts


def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except TypeError, ValueError:
        return None


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def _extract_track_context(info_dict: dict[str, Any]) -> tuple[str, int | None, int | None]:
    title = str(info_dict.get("title") or "Áudio")
    track_index = _to_int(info_dict.get("playlist_index"))
    track_total = _to_int(info_dict.get("n_entries") or info_dict.get("playlist_count"))
    return title, track_index, track_total


def _parse_progress_event(raw: dict[str, Any]) -> DownloadProgress | None:
    status = raw.get("status")
    if status not in {"downloading", "finished"}:
        return None

    info_dict = raw.get("info_dict") or {}
    title, track_index, track_total = _extract_track_context(info_dict)

    downloaded = _to_int(raw.get("downloaded_bytes"))
    total = _to_int(raw.get("total_bytes") or raw.get("total_bytes_estimate"))

    percent: float | None = None
    if status == "finished":
        percent = 100.0
    elif downloaded is not None and total and total > 0:
        percent = min(100.0, (downloaded / total) * 100.0)

    return DownloadProgress(
        status="finished" if status == "finished" else "downloading",
        title=title,
        downloaded_bytes=downloaded,
        total_bytes=total,
        percent=percent,
        speed_bytes_per_sec=_to_float(raw.get("speed")),
        eta_seconds=_to_int(raw.get("eta")),
        track_index=track_index,
        track_total=track_total,
    )


def _parse_postprocessor_event(raw: dict[str, Any]) -> DownloadProgress | None:
    if raw.get("status") != "started":
        return None

    info_dict = raw.get("info_dict") or {}
    title, track_index, track_total = _extract_track_context(info_dict)
    postprocessor = str(raw.get("postprocessor") or "") or None

    return DownloadProgress(
        status="postprocessing",
        title=title,
        percent=100.0,
        track_index=track_index,
        track_total=track_total,
        postprocessor=postprocessor,
    )


_PARTIAL_SUFFIXES: tuple[str, ...] = (".part", ".ytdl")


def _cleanup_partial_files(tracked_paths: set[Path], output_dir: Path) -> None:
    """Remove arquivos parciais (.part/.ytdl/temporários) gerados por um download cancelado."""
    try:
        base = output_dir.resolve()
    except OSError:
        return

    candidates: set[Path] = set()
    for raw_path in tracked_paths:
        candidates.add(raw_path)
        for suffix in _PARTIAL_SUFFIXES:
            candidates.add(Path(f"{raw_path}{suffix}"))

    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if not resolved.is_relative_to(base) or not resolved.is_file():
            continue
        # Nunca remove arquivos .mp3 já finalizados
        if resolved.suffix.lower() == ".mp3":
            continue
        if resolved.suffix.lower() in _PARTIAL_SUFFIXES or candidate in tracked_paths:
            try:
                resolved.unlink()
            except OSError:
                pass


def _resolve_output_filepath(entry: dict[str, Any], ydl: Any) -> Path:
    requested = entry.get("requested_downloads")
    if isinstance(requested, list) and requested:
        first = requested[0]
        if isinstance(first, dict) and first.get("filepath"):
            return Path(str(first["filepath"]))

    for key in ("filepath", "_filename"):
        if entry.get(key):
            return Path(str(entry[key])).with_suffix(".mp3")

    prepared = ydl.prepare_filename(entry)
    return Path(str(prepared)).with_suffix(".mp3")


def _entry_to_track_info(entry: dict[str, Any], fallback_url: str) -> TrackInfo:
    video_id = str(entry.get("id") or "")
    entry_url = entry.get("webpage_url") or entry.get("url")
    if entry_url and str(entry_url).startswith(("http://", "https://")):
        resolved_url = str(entry_url)
    elif video_id:
        resolved_url = f"https://www.youtube.com/watch?v={video_id}"
    else:
        resolved_url = fallback_url

    uploader = entry.get("uploader") or entry.get("channel")
    return TrackInfo(
        video_id=video_id,
        title=str(entry.get("title") or "Sem título"),
        url=resolved_url,
        uploader=str(uploader) if uploader else None,
        duration_seconds=_to_int(entry.get("duration")),
    )


def _extract_thumbnail_url(entry: dict[str, Any]) -> str | None:
    direct = entry.get("thumbnail")
    if isinstance(direct, str) and direct.startswith(("http://", "https://")):
        return direct

    thumbnails = entry.get("thumbnails")
    if isinstance(thumbnails, list):
        for thumb in reversed(thumbnails):
            if isinstance(thumb, dict):
                candidate = thumb.get("url")
                if isinstance(candidate, str) and candidate.startswith(("http://", "https://")):
                    return candidate
    return None


def _entry_to_search_item(entry: dict[str, Any]) -> SearchResultItem | None:
    video_id = str(entry.get("id") or "").strip()
    raw_url = entry.get("webpage_url") or entry.get("url")
    if isinstance(raw_url, str) and raw_url.startswith(("http://", "https://")):
        resolved_url = raw_url
    elif video_id:
        resolved_url = f"https://www.youtube.com/watch?v={video_id}"
    else:
        return None

    uploader = entry.get("uploader") or entry.get("channel")
    return SearchResultItem(
        video_id=video_id,
        title=str(entry.get("title") or "Sem título"),
        url=resolved_url,
        uploader=str(uploader) if uploader else None,
        duration_seconds=_to_int(entry.get("duration")),
        thumbnail_url=_extract_thumbnail_url(entry),
        view_count=_to_int(entry.get("view_count")),
    )


class AudioDownloader:
    """Serviço desacoplado para consultar metadados e baixar áudio do YouTube em MP3."""

    def __init__(self, ydl_factory: YdlFactory | None = None) -> None:
        self._ydl_factory = ydl_factory

    def _create_ydl(self, opts: dict[str, Any]) -> Any:
        factory = self._ydl_factory or yt_dlp.YoutubeDL
        return factory(opts)

    def search(self, query: str, *, limit: int = DEFAULT_SEARCH_LIMIT) -> SearchResult:
        """Pesquisa vídeos no YouTube por texto/artista usando ytsearch sem baixar mídia."""
        clean_query = validate_search_query(query)
        validated_limit = validate_search_limit(limit)

        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": "in_playlist",
            "ignoreerrors": True,
            "noplaylist": True,
        }
        search_expr = f"ytsearch{validated_limit}:{clean_query}"

        try:
            with self._create_ydl(opts) as ydl:
                info = ydl.extract_info(search_expr, download=False)
        except YtDlpDownloadError as exc:
            raise DownloadError(f"Falha ao pesquisar vídeos no YouTube: {exc}") from exc

        if not isinstance(info, dict):
            return SearchResult(query=clean_query, items=())

        raw_entries = list(info.get("entries") or [])
        items: list[SearchResultItem] = []
        for entry in raw_entries:
            if not isinstance(entry, dict):
                continue
            item = _entry_to_search_item(entry)
            if item is not None:
                items.append(item)

        return SearchResult(query=clean_query, items=tuple(items))

    def fetch_info(self, url: str, *, allow_playlist: bool = False) -> MediaInfo:
        """Consulta metadados de um vídeo ou playlist sem realizar download."""
        clean_url = validate_youtube_url(url)
        effective_playlist = allow_playlist or is_direct_playlist_url(clean_url)

        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": not effective_playlist,
            "extract_flat": "in_playlist" if effective_playlist else False,
            "ignoreerrors": effective_playlist,
        }

        try:
            with self._create_ydl(opts) as ydl:
                info = ydl.extract_info(clean_url, download=False)
        except YtDlpDownloadError as exc:
            raise DownloadError(f"Falha ao consultar informações do YouTube: {exc}") from exc

        if not isinstance(info, dict):
            raise DownloadError("Não foi possível obter metadados para a URL informada.")

        is_playlist = info.get("_type") == "playlist" or "entries" in info
        if is_playlist:
            raw_entries = list(info.get("entries") or [])
            tracks = tuple(
                _entry_to_track_info(entry, clean_url)
                for entry in raw_entries
                if isinstance(entry, dict)
            )
            total_duration = (
                sum(t.duration_seconds for t in tracks if t.duration_seconds is not None)
                if any(t.duration_seconds is not None for t in tracks)
                else None
            )
            uploader = info.get("uploader") or info.get("channel")
            return MediaInfo(
                title=str(info.get("title") or "Playlist sem título"),
                url=str(info.get("webpage_url") or clean_url),
                is_playlist=True,
                tracks=tracks,
                uploader=str(uploader) if uploader else None,
                duration_seconds=total_duration,
            )

        track = _entry_to_track_info(info, clean_url)
        return MediaInfo(
            title=track.title,
            url=track.url,
            is_playlist=False,
            tracks=(track,),
            uploader=track.uploader,
            duration_seconds=track.duration_seconds,
        )

    def download(
        self,
        request: DownloadRequest,
        on_progress: ProgressCallback | None = None,
        *,
        cancel_event: threading.Event | None = None,
    ) -> DownloadResult:
        """Baixa e converte um vídeo ou playlist do YouTube para MP3."""
        clean_url = validate_youtube_url(request.url)
        validated_quality = validate_audio_quality(request.audio_quality)
        ensure_ffmpeg_available()

        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError("Download cancelado pelo usuário.")

        effective_playlist = request.allow_playlist or is_direct_playlist_url(clean_url)
        request.output_dir.mkdir(parents=True, exist_ok=True)

        progress_hooks: list[Callable[[dict[str, Any]], None]] = []
        postprocessor_hooks: list[Callable[[dict[str, Any]], None]] = []
        tracked_temp_paths: set[Path] = set()

        def _check_cancelled() -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise DownloadCancelledError("Download cancelado pelo usuário.")

        def _track_temp_paths(raw: dict[str, Any]) -> None:
            for key in ("tmpfilename", "filename"):
                value = raw.get(key)
                if isinstance(value, str) and value:
                    tracked_temp_paths.add(Path(value))

        if on_progress is not None or cancel_event is not None:

            def _handle_progress(raw: dict[str, Any]) -> None:
                _track_temp_paths(raw)
                _check_cancelled()
                if on_progress is not None:
                    event = _parse_progress_event(raw)
                    if event is not None:
                        on_progress(event)

            def _handle_postprocessor(raw: dict[str, Any]) -> None:
                _check_cancelled()
                if on_progress is not None:
                    event = _parse_postprocessor_event(raw)
                    if event is not None:
                        on_progress(event)

            progress_hooks.append(_handle_progress)
            postprocessor_hooks.append(_handle_postprocessor)

        opts = build_ydl_options(
            request,
            effective_playlist=effective_playlist,
            validated_quality=validated_quality,
            progress_hooks=progress_hooks,
            postprocessor_hooks=postprocessor_hooks,
        )

        try:
            with self._create_ydl(opts) as ydl:
                _check_cancelled()
                info = ydl.extract_info(clean_url, download=True)
                _check_cancelled()
                if not isinstance(info, dict):
                    raise DownloadError("O yt-dlp não retornou dados do download.")
                return self._build_download_result(
                    info=info,
                    ydl=ydl,
                    output_dir=request.output_dir,
                    fallback_url=clean_url,
                )
        except DownloadCancelledError:
            _cleanup_partial_files(tracked_temp_paths, request.output_dir)
            raise
        except YtDlpDownloadError as exc:
            if cancel_event is not None and cancel_event.is_set():
                _cleanup_partial_files(tracked_temp_paths, request.output_dir)
                raise DownloadCancelledError("Download cancelado pelo usuário.") from exc
            raise DownloadError(f"Falha ao baixar áudio do YouTube: {exc}") from exc

    def _build_download_result(
        self,
        *,
        info: dict[str, Any],
        ydl: Any,
        output_dir: Path,
        fallback_url: str,
    ) -> DownloadResult:
        is_playlist = info.get("_type") == "playlist" or "entries" in info
        if not is_playlist:
            track = self._entry_to_downloaded_track(info, ydl, fallback_url)
            return DownloadResult(
                tracks=(track,),
                failures=(),
                output_dir=output_dir,
                is_playlist=False,
            )

        tracks: list[DownloadedTrack] = []
        failures: list[FailedTrack] = []
        raw_entries = list(info.get("entries") or [])

        for index, entry in enumerate(raw_entries, start=1):
            if not isinstance(entry, dict):
                failures.append(
                    FailedTrack(
                        title=f"Faixa #{index}",
                        reason="Vídeo indisponível, privado ou removido.",
                    )
                )
                continue
            tracks.append(self._entry_to_downloaded_track(entry, ydl, fallback_url))

        return DownloadResult(
            tracks=tuple(tracks),
            failures=tuple(failures),
            output_dir=output_dir,
            is_playlist=True,
        )

    @staticmethod
    def _entry_to_downloaded_track(
        entry: dict[str, Any],
        ydl: Any,
        fallback_url: str,
    ) -> DownloadedTrack:
        uploader = entry.get("uploader") or entry.get("channel")
        source_url = entry.get("webpage_url") or fallback_url
        return DownloadedTrack(
            title=str(entry.get("title") or "Sem título"),
            filepath=_resolve_output_filepath(entry, ydl),
            uploader=str(uploader) if uploader else None,
            duration_seconds=_to_int(entry.get("duration")),
            source_url=str(source_url) if source_url else None,
        )
