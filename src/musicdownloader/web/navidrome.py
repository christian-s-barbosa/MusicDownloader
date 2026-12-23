"""Cliente leve (stdlib) para disparo automático de scan no Navidrome via API Subsonic."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from musicdownloader.core.config import AppSettings

logger = logging.getLogger(__name__)

_SUBSONIC_API_VERSION: str = "1.16.1"
_SUBSONIC_CLIENT_NAME: str = "musicdownloader"
_DEFAULT_TIMEOUT_SECONDS: float = 5.0

type HttpFetcher = Callable[[str, float], bytes]


def _default_http_fetcher(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "MusicDownloader/0.2"},
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return bytes(response.read())


@dataclass(frozen=True, slots=True)
class NavidromeScanResult:
    """Resultado de uma tentativa de disparo de scan no Navidrome."""

    configured: bool
    triggered: bool
    scanning: bool | None = None
    count: int | None = None
    detail: str = ""


class NavidromeClient:
    """Dispara `startScan` na API OpenSubsonic do Navidrome de forma resiliente (best-effort)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        username: str | None = None,
        password: str | None = None,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
        http_fetcher: HttpFetcher | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/") if base_url else None
        self._username = username or None
        self._password = password or None
        self._timeout_seconds = timeout_seconds
        self._http_fetcher = http_fetcher or _default_http_fetcher

    @classmethod
    def from_settings(
        cls,
        settings: AppSettings,
        *,
        http_fetcher: HttpFetcher | None = None,
    ) -> NavidromeClient:
        return cls(
            base_url=settings.navidrome_url,
            username=settings.navidrome_user,
            password=settings.navidrome_password,
            http_fetcher=http_fetcher,
        )

    @property
    def is_configured(self) -> bool:
        return bool(self._base_url and self._username and self._password)

    def build_scan_url(
        self,
        *,
        full_scan: bool = False,
        salt: str | None = None,
    ) -> str:
        """Monta a URL autenticada (Subsonic token MD5 + salt) para `/rest/startScan`."""
        if not self.is_configured:
            raise ValueError("NavidromeClient não está configurado.")
        assert self._base_url is not None
        assert self._username is not None
        assert self._password is not None

        resolved_salt = salt or secrets.token_hex(8)
        token = hashlib.md5(
            f"{self._password}{resolved_salt}".encode(),
            usedforsecurity=False,
        ).hexdigest()

        params: dict[str, str] = {
            "u": self._username,
            "t": token,
            "s": resolved_salt,
            "v": _SUBSONIC_API_VERSION,
            "c": _SUBSONIC_CLIENT_NAME,
            "f": "json",
        }
        if full_scan:
            params["fullScan"] = "true"

        query = urllib.parse.urlencode(params)
        return f"{self._base_url}/rest/startScan?{query}"

    def trigger_scan(self, *, full_scan: bool = False) -> NavidromeScanResult:
        """Solicita scan imediato no Navidrome sem propagar falhas de rede."""
        if not self.is_configured:
            return NavidromeScanResult(
                configured=False,
                triggered=False,
                detail="Integração com Navidrome não configurada.",
            )

        url = self.build_scan_url(full_scan=full_scan)
        try:
            raw_body = self._http_fetcher(url, self._timeout_seconds)
            payload: Any = json.loads(raw_body.decode("utf-8"))
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            UnicodeDecodeError,
            ValueError,
        ) as exc:
            logger.warning("Falha ao notificar scan do Navidrome: %s", exc)
            return NavidromeScanResult(
                configured=True,
                triggered=False,
                detail=f"Não foi possível contatar o Navidrome: {exc}",
            )

        subsonic = payload.get("subsonic-response") if isinstance(payload, dict) else None
        if not isinstance(subsonic, dict):
            return NavidromeScanResult(
                configured=True,
                triggered=False,
                detail="Resposta inesperada da API Subsonic do Navidrome.",
            )

        if subsonic.get("status") != "ok":
            err = subsonic.get("error")
            message = (
                str(err.get("message"))
                if isinstance(err, dict) and err.get("message")
                else "Erro retornado pelo Navidrome."
            )
            logger.warning("Navidrome recusou startScan: %s", message)
            return NavidromeScanResult(
                configured=True,
                triggered=False,
                detail=message,
            )

        scan_status = subsonic.get("scanStatus")
        scanning = (
            bool(scan_status.get("scanning"))
            if isinstance(scan_status, dict) and "scanning" in scan_status
            else None
        )
        raw_count = scan_status.get("count") if isinstance(scan_status, dict) else None
        count = int(raw_count) if isinstance(raw_count, int) else None

        return NavidromeScanResult(
            configured=True,
            triggered=True,
            scanning=scanning,
            count=count,
            detail="Scan do Navidrome iniciado com sucesso.",
        )

    def trigger_scan_async(self, *, full_scan: bool = False) -> None:
        """Dispara o scan em thread daemon (não-bloqueante e silencioso quando desativado)."""
        if not self.is_configured:
            return
        thread = threading.Thread(
            target=self.trigger_scan,
            kwargs={"full_scan": full_scan},
            name="navidrome-scan",
            daemon=True,
        )
        thread.start()
