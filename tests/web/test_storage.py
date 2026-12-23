from __future__ import annotations

from pathlib import Path

import pytest

from musicdownloader.web.storage import (
    InvalidMediaPathError,
    MediaFileNotFoundError,
    MediaStorage,
)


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
