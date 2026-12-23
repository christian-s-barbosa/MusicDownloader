"""Exceções de domínio do núcleo MusicDownloader."""

from __future__ import annotations


class MusicDownloaderError(Exception):
    """Exceção base para todos os erros de domínio do MusicDownloader."""


class InvalidUrlError(MusicDownloaderError):
    """Lançada quando a URL informada não é uma URL válida do YouTube."""


class InvalidSearchQueryError(MusicDownloaderError):
    """Lançada quando o termo ou limite de busca no YouTube é inválido."""


class InvalidQualityError(MusicDownloaderError):
    """Lançada quando a qualidade de áudio solicitada não é suportada."""


class InvalidConfigError(MusicDownloaderError):
    """Lançada quando uma variável de configuração possui valor inválido."""


class FfmpegNotFoundError(MusicDownloaderError):
    """Lançada quando o executável do FFmpeg não está disponível no PATH."""


class DownloadError(MusicDownloaderError):
    """Lançada quando ocorre falha ao consultar ou baixar o áudio."""


class DownloadCancelledError(MusicDownloaderError):
    """Lançada quando um download em andamento é cancelado pelo usuário."""
