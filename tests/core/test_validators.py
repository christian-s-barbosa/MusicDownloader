from __future__ import annotations

import pytest

from musicdownloader.core.exceptions import (
    InvalidQualityError,
    InvalidSearchQueryError,
    InvalidUrlError,
)
from musicdownloader.core.validators import (
    is_direct_playlist_url,
    validate_audio_quality,
    validate_search_limit,
    validate_search_query,
    validate_youtube_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com/watch?v=dQw4w9WgXcQ&list=PL123",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/abc123XYZ",
        "https://www.youtube.com/live/abc123XYZ",
        "https://www.youtube.com/embed/abc123XYZ",
        "https://www.youtube.com/playlist?list=PL1234567890",
    ],
)
def test_validate_youtube_url_accepts_supported_urls(url: str) -> None:
    assert validate_youtube_url(f"  {url}  ") == url


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        "not-a-url",
        "ftp://www.youtube.com/watch?v=abc",
        "https://vimeo.com/123456",
        "https://www.youtube.com/",
        "https://www.youtube.com/watch",
        "https://www.youtube.com/playlist",
        "https://youtu.be/",
        "https://youtu.be/a/b",
        "https://www.youtube.com/shorts/",
    ],
)
def test_validate_youtube_url_rejects_invalid_urls(url: str) -> None:
    with pytest.raises(InvalidUrlError):
        validate_youtube_url(url)


def test_is_direct_playlist_url_distinguishes_playlist_from_watch_with_list() -> None:
    assert is_direct_playlist_url("https://www.youtube.com/playlist?list=PL123") is True
    assert is_direct_playlist_url("https://music.youtube.com/playlist?list=PL123") is True
    assert is_direct_playlist_url("https://www.youtube.com/watch?v=abc&list=PL123") is False
    assert is_direct_playlist_url("https://youtu.be/abc123") is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("128", "128"),
        ("192", "192"),
        ("256", "256"),
        ("320", "320"),
        ("320k", "320"),
        (" 192KBPS ", "192"),
    ],
)
def test_validate_audio_quality_normalizes_valid_values(raw: str, expected: str) -> None:
    assert validate_audio_quality(raw) == expected


@pytest.mark.parametrize("raw", ["", "64", "512", "high", "abc"])
def test_validate_audio_quality_rejects_unsupported_values(raw: str) -> None:
    with pytest.raises(InvalidQualityError):
        validate_audio_quality(raw)


def test_validate_search_query_normalizes_whitespace() -> None:
    assert validate_search_query("   Queen   Bohemian\tRhapsody  ") == "Queen Bohemian Rhapsody"


@pytest.mark.parametrize("raw", ["", "   ", "\n\t", "a" * 201])
def test_validate_search_query_rejects_empty_or_too_long(raw: str) -> None:
    with pytest.raises(InvalidSearchQueryError):
        validate_search_query(raw)


@pytest.mark.parametrize("limit", [1, 5, 8, 20])
def test_validate_search_limit_accepts_range(limit: int) -> None:
    assert validate_search_limit(limit) == limit


@pytest.mark.parametrize("limit", [0, -1, 21, 100])
def test_validate_search_limit_rejects_out_of_range(limit: int) -> None:
    with pytest.raises(InvalidSearchQueryError):
        validate_search_limit(limit)
