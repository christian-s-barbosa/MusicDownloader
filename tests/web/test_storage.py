from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from mutagen.mp3 import MP3

from musicdownloader.web.storage import (
    InvalidMediaPathError,
    MediaFileNotFoundError,
    MediaMetadataError,
    MediaStorage,
    sanitize_archive_name,
)
from tests.mp3_factory import write_valid_mp3


def test_storage_lists_mp3_recursively_and_ignores_other_files(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    (tmp_path / "single.mp3").write_bytes(b"fake-mp3-data")
    playlist_dir = tmp_path / "Minha Playlist"
    playlist_dir.mkdir()
    (playlist_dir / "01 - Track.mp3").write_bytes(b"fake-playlist-mp3")
    (tmp_path / "notes.txt").write_text("ignorar", encoding="utf-8")

    files = storage.list_files()
    rel_paths = {item.relative_path for item in files}
    assert rel_paths == {"single.mp3", "Minha Playlist/01 - Track.mp3"}

    playlist_entry = next(f for f in files if f.folder == "Minha Playlist")
    assert playlist_entry.title == "01 - Track"
    assert playlist_entry.size_bytes == len(b"fake-playlist-mp3")


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "../fora.mp3",
        "sub/../../fora.mp3",
        "/etc/passwd.mp3",
        "arquivo.txt",
        "null\x00byte.mp3",
    ],
)
def test_storage_rejects_invalid_or_traversal_paths(tmp_path: Path, bad_path: str) -> None:
    storage = MediaStorage(tmp_path)
    with pytest.raises(InvalidMediaPathError):
        storage.resolve_safe_path(bad_path)


def test_storage_raises_not_found_for_missing_mp3(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    with pytest.raises(MediaFileNotFoundError):
        storage.resolve_safe_path("inexistente.mp3")


def test_storage_delete_removes_file_and_empty_playlist_folder(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    playlist_dir = tmp_path / "Album Teste"
    playlist_dir.mkdir()
    track = playlist_dir / "01 - Song.mp3"
    track.write_bytes(b"mp3")

    deleted = storage.delete_file("Album Teste/01 - Song.mp3")
    assert deleted == "Album Teste/01 - Song.mp3"
    assert not track.exists()
    assert not playlist_dir.exists()
    assert tmp_path.exists()


def test_storage_reads_real_id3_tags_duration_and_bitrate(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    mp3_path = write_valid_mp3(
        tmp_path / "arquivo-generico.mp3",
        duration_seconds=3.0,
        title="Canção Real com Acentos",
        artist="Banda Teste ID3",
    )

    files = storage.list_files()
    assert len(files) == 1
    entry = files[0]

    assert entry.filename == mp3_path.name
    assert entry.title == "Canção Real com Acentos"
    assert entry.artist == "Banda Teste ID3"
    assert entry.duration_seconds == 3
    assert entry.bitrate_kbps == 128
    assert entry.size_bytes == mp3_path.stat().st_size


def test_storage_reads_audio_info_with_filename_fallback_when_id3_absent_or_blank(
    tmp_path: Path,
) -> None:
    storage = MediaStorage(tmp_path)
    write_valid_mp3(
        tmp_path / "Sem Tags.mp3",
        duration_seconds=2.0,
    )
    write_valid_mp3(
        tmp_path / "Tags Em Branco.mp3",
        duration_seconds=1.0,
        title="   ",
        artist="   ",
    )

    files_by_name = {item.filename: item for item in storage.list_files()}

    no_tags = files_by_name["Sem Tags.mp3"]
    assert no_tags.title == "Sem Tags"
    assert no_tags.artist is None
    assert no_tags.duration_seconds == 2
    assert no_tags.bitrate_kbps == 128

    blank_tags = files_by_name["Tags Em Branco.mp3"]
    assert blank_tags.title == "Tags Em Branco"
    assert blank_tags.artist is None
    assert blank_tags.duration_seconds == 1
    assert blank_tags.bitrate_kbps == 128


def test_storage_falls_back_safely_on_corrupted_mp3(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    corrupted = tmp_path / "Corrompido.mp3"
    corrupted.write_bytes(b"not-a-valid-mp3-stream")

    files = storage.list_files()
    assert len(files) == 1
    entry = files[0]
    assert entry.title == "Corrompido"
    assert entry.artist is None
    assert entry.duration_seconds is None
    assert entry.bitrate_kbps is None


def test_storage_creates_zip_archive_for_folder_and_selected_paths(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    write_valid_mp3(tmp_path / "Solo.mp3", duration_seconds=1.0, title="Solo")
    write_valid_mp3(tmp_path / "Rock Mix" / "01 - A.mp3", duration_seconds=1.0, title="A")
    write_valid_mp3(tmp_path / "Rock Mix" / "02 - B.mp3", duration_seconds=1.0, title="B")

    # 1. Pasta específica (playlist)
    folder_name, folder_entries = storage.resolve_folder_files("Rock Mix")
    assert folder_name == "Rock Mix.zip"
    zip_path = storage.create_zip_archive(folder_entries)
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            assert sorted(zf.namelist()) == ["01 - A.mp3", "02 - B.mp3"]
            assert all(info.compress_type == zipfile.ZIP_STORED for info in zf.infolist())
    finally:
        zip_path.unlink(missing_ok=True)

    # 2. Seleção explícita deduplicada
    sel_name, sel_entries = storage.resolve_many_paths(
        ["Solo.mp3", "Rock Mix/01 - A.mp3", "Solo.mp3"],
        archive_name="Minha:Seleção/Especial?",
    )
    assert sel_name == "Minha_Seleção_Especial.zip"
    zip_sel = storage.create_zip_archive(sel_entries)
    try:
        with zipfile.ZipFile(zip_sel, "r") as zf:
            assert sorted(zf.namelist()) == ["Rock Mix/01 - A.mp3", "Solo.mp3"]
    finally:
        zip_sel.unlink(missing_ok=True)


def test_storage_zip_rejects_traversal_and_missing_folders(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    assert sanitize_archive_name("   ") == "musicdownloader.zip"

    with pytest.raises(MediaFileNotFoundError):
        storage.resolve_folder_files(None)

    tmp_path.mkdir(exist_ok=True)
    with pytest.raises(InvalidMediaPathError):
        storage.resolve_folder_files("../fora")

    with pytest.raises(MediaFileNotFoundError):
        storage.resolve_folder_files("inexistente")


def test_storage_updates_id3_metadata_and_preserves_embedded_cover(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    cover_data = b"\xff\xd8\xff\xe0FAKE-JPEG-COVER"
    mp3_path = write_valid_mp3(
        tmp_path / "suja.mp3",
        duration_seconds=2.0,
        title="Banda - Musica (Official Video 4K)",
        artist="Canal Upload",
        cover_bytes=cover_data,
    )

    updated = storage.update_metadata(
        "suja.mp3",
        title="Música Limpa",
        artist="Artista Oficial",
        album="Álbum Clássico",
    )
    assert updated.title == "Música Limpa"
    assert updated.artist == "Artista Oficial"
    assert updated.album == "Álbum Clássico"
    assert updated.duration_seconds == 2

    # Confirma persistência real no arquivo MP3 e preservação da capa (APIC)
    reloaded = MP3(mp3_path)
    assert reloaded.tags is not None
    assert str(reloaded.tags["TIT2"]) == "Música Limpa"
    assert str(reloaded.tags["TPE1"]) == "Artista Oficial"
    assert str(reloaded.tags["TALB"]) == "Álbum Clássico"
    apic_frames = reloaded.tags.getall("APIC")
    assert len(apic_frames) == 1
    assert apic_frames[0].data == cover_data

    # Limpar artista/álbum remove os frames sem quebrar o título
    cleared = storage.update_metadata("suja.mp3", title="Só Título", artist="  ", album=None)
    assert cleared.title == "Só Título"
    assert cleared.artist is None
    assert cleared.album is None


def test_storage_update_metadata_adds_tags_to_untagged_and_rejects_corrupted(
    tmp_path: Path,
) -> None:
    storage = MediaStorage(tmp_path)
    write_valid_mp3(tmp_path / "sem-tags.mp3", duration_seconds=1.0)

    updated = storage.update_metadata(
        "sem-tags.mp3",
        title="Novo Título",
        artist="Novo Artista",
        album="Novo Álbum",
    )
    assert updated.title == "Novo Título"
    assert updated.artist == "Novo Artista"
    assert updated.album == "Novo Álbum"

    with pytest.raises(MediaMetadataError):
        storage.update_metadata("sem-tags.mp3", title="   ")

    (tmp_path / "quebrado.mp3").write_bytes(b"not-valid-mp3")
    with pytest.raises(MediaMetadataError):
        storage.update_metadata("quebrado.mp3", title="Teste")
