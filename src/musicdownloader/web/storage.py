"""Gerenciamento seguro dos arquivos MP3 no volume compartilhado de saída."""

from __future__ import annotations

import re
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from mutagen import MutagenError
from mutagen.id3 import TALB, TIT2, TPE1
from mutagen.mp3 import MP3

from musicdownloader.core.exceptions import MusicDownloaderError
from musicdownloader.web.schemas import FileEntryResponse


class InvalidMediaPathError(MusicDownloaderError):
    """Lançada quando um caminho de arquivo solicitado é inválido ou escapa do volume."""


class MediaFileNotFoundError(MusicDownloaderError):
    """Lançada quando um arquivo MP3 solicitado não existe no volume."""


class MediaMetadataError(MusicDownloaderError):
    """Lançada quando não é possível ler ou gravar tags ID3 em um arquivo MP3."""


@dataclass(frozen=True, slots=True)
class StoredAudioFile:
    """Metadados de um arquivo MP3 presente no volume de downloads."""

    relative_path: str
    filename: str
    folder: str
    title: str
    artist: str | None
    album: str | None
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
            album=self.album,
            duration_seconds=self.duration_seconds,
            bitrate_kbps=self.bitrate_kbps,
            size_bytes=self.size_bytes,
            modified_at=self.modified_at,
        )


_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def sanitize_archive_name(raw_name: str | None, *, fallback: str = "musicdownloader") -> str:
    """Normaliza o nome sugerido para um arquivo .zip garantindo nome seguro."""
    candidate = (raw_name or "").strip()
    if candidate.lower().endswith(".zip"):
        candidate = candidate[:-4].strip()
    cleaned = _UNSAFE_FILENAME_RE.sub("_", candidate).strip(" ._")
    if not cleaned:
        cleaned = fallback
    return f"{cleaned[:100]}.zip"


def _read_mp3_metadata(
    filepath: Path,
) -> tuple[str, str | None, str | None, int | None, int | None]:
    """Lê título, artista, álbum, duração e bitrate de um MP3 com fallback seguro."""
    fallback_title = filepath.stem
    try:
        audio = MP3(filepath)
    except MutagenError, OSError, ValueError:
        return fallback_title, None, None, None, None

    tags = audio.tags
    title = fallback_title
    artist: str | None = None
    album: str | None = None
    if tags is not None:
        raw_title = tags.get("TIT2")
        if raw_title and str(raw_title).strip():
            title = str(raw_title).strip()
        raw_artist = tags.get("TPE1")
        if raw_artist and str(raw_artist).strip():
            artist = str(raw_artist).strip()
        raw_album = tags.get("TALB")
        if raw_album and str(raw_album).strip():
            album = str(raw_album).strip()

    duration_seconds: int | None = None
    bitrate_kbps: int | None = None
    if audio.info is not None:
        if getattr(audio.info, "length", None):
            duration_seconds = int(round(audio.info.length))
        if getattr(audio.info, "bitrate", None):
            bitrate_kbps = int(round(audio.info.bitrate / 1000))

    return title, artist, album, duration_seconds, bitrate_kbps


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
            title, artist, album, duration_seconds, bitrate_kbps = _read_mp3_metadata(path)
            modified_at = datetime.fromtimestamp(mtime, tz=UTC).isoformat()

            entries.append(
                StoredAudioFile(
                    relative_path=rel.as_posix(),
                    filename=path.name,
                    folder=folder,
                    title=title,
                    artist=artist,
                    album=album,
                    duration_seconds=duration_seconds,
                    bitrate_kbps=bitrate_kbps,
                    size_bytes=size_bytes,
                    modified_at=modified_at,
                )
            )
        return entries

    def update_metadata(
        self,
        relative_path: str,
        *,
        title: str,
        artist: str | None = None,
        album: str | None = None,
    ) -> StoredAudioFile:
        """Atualiza tags ID3 (TIT2, TPE1, TALB) de um MP3 preservando capa e demais frames."""
        clean_title = title.strip()
        if not clean_title:
            raise MediaMetadataError("O título da faixa não pode ficar vazio.")
        clean_artist = artist.strip() if artist is not None else ""
        clean_album = album.strip() if album is not None else ""

        target = self.resolve_safe_path(relative_path)
        try:
            audio = MP3(target)
        except (MutagenError, OSError, ValueError) as exc:
            raise MediaMetadataError(
                f"Arquivo MP3 inválido ou corrompido para edição de tags: '{relative_path}'."
            ) from exc

        if audio.tags is None:
            audio.add_tags()
        assert audio.tags is not None

        audio.tags.delall("TIT2")
        audio.tags.add(TIT2(encoding=3, text=clean_title))

        audio.tags.delall("TPE1")
        if clean_artist:
            audio.tags.add(TPE1(encoding=3, text=clean_artist))

        audio.tags.delall("TALB")
        if clean_album:
            audio.tags.add(TALB(encoding=3, text=clean_album))

        try:
            audio.save()
        except (MutagenError, OSError) as exc:
            raise MediaMetadataError(f"Não foi possível salvar as tags ID3: {exc}") from exc

        base = self._output_dir.resolve()
        rel = target.relative_to(base)
        folder = rel.parent.as_posix() if rel.parent != Path(".") else ""
        stat = target.stat()
        read_title, read_artist, read_album, duration_seconds, bitrate_kbps = _read_mp3_metadata(
            target
        )
        return StoredAudioFile(
            relative_path=rel.as_posix(),
            filename=target.name,
            folder=folder,
            title=read_title,
            artist=read_artist,
            album=read_album,
            duration_seconds=duration_seconds,
            bitrate_kbps=bitrate_kbps,
            size_bytes=stat.st_size,
            modified_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
        )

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

    def resolve_folder_files(self, folder: str | None = None) -> tuple[str, list[tuple[Path, str]]]:
        """Resolve os arquivos MP3 da biblioteca inteira ou de uma subpasta segura.

        Retorna (nome_arquivo_zip, lista de (caminho_absoluto, caminho_dentro_do_zip)).
        """
        if not self._output_dir.exists():
            raise MediaFileNotFoundError("Nenhum arquivo MP3 disponível para exportação.")

        base = self._output_dir.resolve()
        cleaned_folder = (folder or "").strip().replace("\\", "/").strip("/")

        if not cleaned_folder:
            target_root = base
            archive_name = sanitize_archive_name("musicdownloader-biblioteca")
        else:
            if "\x00" in cleaned_folder:
                raise InvalidMediaPathError("Nome de pasta inválido.")
            rel_folder = Path(cleaned_folder)
            if rel_folder.is_absolute() or ".." in rel_folder.parts:
                raise InvalidMediaPathError("Caminho de pasta não permitido.")
            target_root = (base / rel_folder).resolve()
            if not target_root.is_relative_to(base):
                raise InvalidMediaPathError(
                    "Acesso fora do diretório de downloads não é permitido."
                )
            if not target_root.exists() or not target_root.is_dir():
                raise MediaFileNotFoundError(f"Pasta não encontrada: '{cleaned_folder}'.")
            archive_name = sanitize_archive_name(target_root.name)

        pairs: list[tuple[Path, str]] = []
        for path in sorted(target_root.rglob("*")):
            if path.is_file() and path.suffix.lower() == ".mp3":
                arcname = path.relative_to(target_root).as_posix()
                pairs.append((path, arcname))

        if not pairs:
            raise MediaFileNotFoundError("Nenhum arquivo MP3 encontrado para exportar em .zip.")

        return archive_name, pairs

    def resolve_many_paths(
        self,
        relative_paths: list[str],
        *,
        archive_name: str | None = None,
    ) -> tuple[str, list[tuple[Path, str]]]:
        """Valida uma lista de caminhos relativos de MP3 e prepara pares para empacotamento .zip."""
        if not relative_paths:
            raise InvalidMediaPathError("Informe ao menos um arquivo MP3 para exportar.")

        base = self._output_dir.resolve()
        seen: set[Path] = set()
        pairs: list[tuple[Path, str]] = []
        for raw in relative_paths:
            resolved = self.resolve_safe_path(raw)
            if resolved in seen:
                continue
            seen.add(resolved)
            pairs.append((resolved, resolved.relative_to(base).as_posix()))

        resolved_name = sanitize_archive_name(
            archive_name,
            fallback="musicdownloader-selecao",
        )
        return resolved_name, pairs

    def create_zip_archive(self, entries: list[tuple[Path, str]]) -> Path:
        """Gera um arquivo .zip temporário (ZIP_STORED, sem recompressão) com os MP3s informados."""
        if not entries:
            raise MediaFileNotFoundError("Nenhum arquivo MP3 encontrado para exportar em .zip.")

        tmp = tempfile.NamedTemporaryFile(
            prefix="musicdownloader-",
            suffix=".zip",
            delete=False,
        )
        tmp_path = Path(tmp.name)
        tmp.close()

        try:
            with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_STORED) as zf:
                for filepath, arcname in entries:
                    zf.write(filepath, arcname=arcname)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

        return tmp_path
