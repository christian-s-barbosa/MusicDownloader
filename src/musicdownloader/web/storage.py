"""Gerenciamento seguro dos arquivos MP3 no volume compartilhado de saída."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from mutagen import MutagenError
from mutagen.mp3 import MP3

from musicdownloader.core.exceptions import MusicDownloaderError
from musicdownloader.web.schemas import FileEntryResponse


class InvalidMediaPathError(MusicDownloaderError):
    """Lançada quando um caminho de arquivo solicitado é inválido ou escapa do volume."""


class MediaFileNotFoundError(MusicDownloaderError):
    """Lançada quando um arquivo MP3 solicitado não existe no volume."""


@dataclass(frozen=True, slots=True)
class StoredAudioFile:
    """Metadados de um arquivo MP3 presente no volume de downloads."""

    relative_path: str
    filename: str
    folder: str
    title: str
    artist: str | None
    duration_seconds: int | None
    bitrate_kbps: int | None
    size_bytes: int
    modified_at: str

    def to_response(self) -> FileEntryResponse:
        return FileEntryResponse(
            relative_path=self.relative_path,
            filename=self.filename,
            folder=self.folder,
            title=self.title,
            artist=self.artist,
            duration_seconds=self.duration_seconds,
            bitrate_kbps=self.bitrate_kbps,
            size_bytes=self.size_bytes,
            modified_at=self.modified_at,
        )


def _read_mp3_metadata(filepath: Path) -> tuple[str, str | None, int | None, int | None]:
    """Lê título, artista, duração e bitrate de um MP3 com fallback seguro."""
    fallback_title = filepath.stem
    try:
        audio = MP3(filepath)
    except MutagenError, OSError, ValueError:
        return fallback_title, None, None, None

    tags = audio.tags
    title = fallback_title
    artist: str | None = None
    if tags is not None:
        raw_title = tags.get("TIT2")
        if raw_title and str(raw_title).strip():
            title = str(raw_title).strip()
        raw_artist = tags.get("TPE1")
        if raw_artist and str(raw_artist).strip():
            artist = str(raw_artist).strip()

    duration_seconds: int | None = None
    bitrate_kbps: int | None = None
    if audio.info is not None:
        if getattr(audio.info, "length", None):
            duration_seconds = int(round(audio.info.length))
        if getattr(audio.info, "bitrate", None):
            bitrate_kbps = int(round(audio.info.bitrate / 1000))

    return title, artist, duration_seconds, bitrate_kbps


class MediaStorage:
    """Abstração segura sobre o diretório/volume de arquivos MP3."""

    def __init__(self, output_dir: Path) -> None:
        self._output_dir = output_dir

    @property
    def output_dir(self) -> Path:
        return self._output_dir

    def to_relative_posix(self, filepath: Path) -> str:
        """Converte um caminho salvo dentro de output_dir em caminho relativo POSIX."""
        base = self._output_dir.resolve()
        resolved = filepath.resolve()
        try:
            return resolved.relative_to(base).as_posix()
        except ValueError:
            return filepath.name

    def resolve_safe_path(self, relative_path: str) -> Path:
        """Valida e resolve um caminho relativo estritamente dentro de output_dir."""
        cleaned = relative_path.strip().replace("\\", "/")
        if not cleaned or "\x00" in cleaned or cleaned.startswith("/"):
            raise InvalidMediaPathError("Caminho de arquivo inválido.")

        candidate_rel = Path(cleaned)
        if candidate_rel.is_absolute() or ".." in candidate_rel.parts:
            raise InvalidMediaPathError("Caminho de arquivo não permitido.")

        if candidate_rel.suffix.lower() != ".mp3":
            raise InvalidMediaPathError("Apenas arquivos .mp3 podem ser acessados.")

        base = self._output_dir.resolve()
        resolved = (base / candidate_rel).resolve()

        if not resolved.is_relative_to(base):
            raise InvalidMediaPathError("Acesso fora do diretório de downloads não é permitido.")

        if not resolved.exists() or not resolved.is_file():
            raise MediaFileNotFoundError(f"Arquivo não encontrado: '{cleaned}'.")

        return resolved

    def list_files(self) -> list[StoredAudioFile]:
        """Lista todos os arquivos .mp3 dentro do volume, do mais recente para o mais antigo."""
        if not self._output_dir.exists():
            return []

        base = self._output_dir.resolve()
        candidates: list[tuple[float, Path]] = []
        for path in base.rglob("*"):
            if path.is_file() and path.suffix.lower() == ".mp3":
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                candidates.append((mtime, path))

        candidates.sort(key=lambda item: item[0], reverse=True)

        entries: list[StoredAudioFile] = []
        for mtime, path in candidates:
            try:
                size_bytes = path.stat().st_size
            except OSError:
                continue

            rel = path.relative_to(base)
            folder = rel.parent.as_posix() if rel.parent != Path(".") else ""
            title, artist, duration_seconds, bitrate_kbps = _read_mp3_metadata(path)
            modified_at = datetime.fromtimestamp(mtime, tz=UTC).isoformat()

            entries.append(
                StoredAudioFile(
                    relative_path=rel.as_posix(),
                    filename=path.name,
                    folder=folder,
                    title=title,
                    artist=artist,
                    duration_seconds=duration_seconds,
                    bitrate_kbps=bitrate_kbps,
                    size_bytes=size_bytes,
                    modified_at=modified_at,
                )
            )
        return entries

    def delete_file(self, relative_path: str) -> str:
        """Exclui um arquivo .mp3 do volume e remove subpastas vazias criadas por playlists."""
        target = self.resolve_safe_path(relative_path)
        base = self._output_dir.resolve()
        rel_posix = target.relative_to(base).as_posix()
        parent = target.parent

        target.unlink()

        # Limpa subpastas vazias dentro do volume sem nunca tocar na raiz output_dir
        while parent != base and parent.is_relative_to(base):
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

        return rel_posix
