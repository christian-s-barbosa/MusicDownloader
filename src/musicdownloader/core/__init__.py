"""API pública do núcleo independente de interface do MusicDownloader."""

from musicdownloader.core.config import (
    ENV_DEFAULT_QUALITY,
    ENV_OUTPUT_DIR,
    AppSettings,
    load_settings,
)
from musicdownloader.core.downloader import (
    AudioDownloader,
    build_ydl_options,
    ensure_ffmpeg_available,
)
from musicdownloader.core.exceptions import (
    DownloadError,
    FfmpegNotFoundError,
    InvalidQualityError,
    InvalidUrlError,
    MusicDownloaderError,
)
from musicdownloader.core.models import (
    DEFAULT_AUDIO_QUALITY,
    DEFAULT_OUTPUT_DIR,
    VALID_AUDIO_QUALITIES,
    DownloadedTrack,
    DownloadProgress,
    DownloadRequest,
    DownloadResult,
    FailedTrack,
    MediaInfo,
    ProgressCallback,
    ProgressStatus,
    TrackInfo,
)
from musicdownloader.core.validators import (
    is_direct_playlist_url,
    validate_audio_quality,
    validate_youtube_url,
)

__all__ = [
    "AppSettings",
    "AudioDownloader",
    "DEFAULT_AUDIO_QUALITY",
    "DEFAULT_OUTPUT_DIR",
    "ENV_DEFAULT_QUALITY",
    "ENV_OUTPUT_DIR",
    "DownloadError",
    "DownloadProgress",
    "DownloadRequest",
    "DownloadResult",
    "DownloadedTrack",
    "FailedTrack",
    "FfmpegNotFoundError",
    "InvalidQualityError",
    "InvalidUrlError",
    "MediaInfo",
    "MusicDownloaderError",
    "ProgressCallback",
    "ProgressStatus",
    "TrackInfo",
    "VALID_AUDIO_QUALITIES",
    "build_ydl_options",
    "ensure_ffmpeg_available",
    "is_direct_playlist_url",
    "load_settings",
    "validate_audio_quality",
    "validate_youtube_url",
]
