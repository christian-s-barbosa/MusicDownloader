import yt_dlp

import musicdownloader


def test_package_imports() -> None:
    assert callable(musicdownloader.main)
    assert hasattr(yt_dlp, "YoutubeDL")
