from __future__ import annotations

import hashlib
import json
import urllib.error
from urllib.parse import parse_qs, urlparse

from musicdownloader.web.navidrome import NavidromeClient


def test_navidrome_client_noop_when_not_configured() -> None:
    client = NavidromeClient()
    assert client.is_configured is False

    result = client.trigger_scan()
    assert result.configured is False
    assert result.triggered is False
    client.trigger_scan_async()


def test_navidrome_client_builds_valid_subsonic_md5_token_url() -> None:
    client = NavidromeClient(
        base_url="http://navidrome:4533/",
        username="chris",
        password="my-password",
    )
    assert client.is_configured is True

    url = client.build_scan_url(full_scan=True, salt="abcdef12")
    parsed = urlparse(url)
    params = parse_qs(parsed.query)

    expected_token = hashlib.md5(b"my-passwordabcdef12").hexdigest()
    assert parsed.scheme == "http"
    assert parsed.netloc == "navidrome:4533"
    assert parsed.path == "/rest/startScan"
    assert params["u"] == ["chris"]
    assert params["s"] == ["abcdef12"]
    assert params["t"] == [expected_token]
    assert params["f"] == ["json"]
    assert params["fullScan"] == ["true"]


def test_navidrome_client_trigger_scan_parses_ok_and_handles_errors_safely() -> None:
    requested: list[str] = []

    def ok_fetcher(url: str, timeout: float) -> bytes:
        requested.append(url)
        return json.dumps(
            {
                "subsonic-response": {
                    "status": "ok",
                    "scanStatus": {"scanning": True, "count": 42},
                }
            }
        ).encode("utf-8")

    ok_client = NavidromeClient(
        base_url="http://navidrome:4533",
        username="chris",
        password="secret",
        http_fetcher=ok_fetcher,
    )
    ok = ok_client.trigger_scan()
    assert ok.configured is True
    assert ok.triggered is True
    assert ok.scanning is True
    assert ok.count == 42
    assert len(requested) == 1

    def auth_error_fetcher(url: str, timeout: float) -> bytes:
        return json.dumps(
            {
                "subsonic-response": {
                    "status": "failed",
                    "error": {"code": 40, "message": "Wrong username or password"},
                }
            }
        ).encode("utf-8")

    auth_err_client = NavidromeClient(
        base_url="http://navidrome:4533",
        username="chris",
        password="wrong",
        http_fetcher=auth_error_fetcher,
    )
    auth_err = auth_err_client.trigger_scan()
    assert auth_err.configured is True
    assert auth_err.triggered is False
    assert "Wrong username or password" in auth_err.detail

    def network_error_fetcher(url: str, timeout: float) -> bytes:
        raise urllib.error.URLError("Connection refused")

    net_err_client = NavidromeClient(
        base_url="http://navidrome:4533",
        username="chris",
        password="secret",
        http_fetcher=network_error_fetcher,
    )
    net_err = net_err_client.trigger_scan()
    assert net_err.configured is True
    assert net_err.triggered is False
    assert "Connection refused" in net_err.detail
