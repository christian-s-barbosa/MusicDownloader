"""Ponto de entrada do servidor web local do MusicDownloader."""

from __future__ import annotations

import uvicorn

from musicdownloader.core.config import load_settings
from musicdownloader.web.app import create_app


def main() -> None:
    """Inicia o servidor web local com Uvicorn usando configurações de ambiente."""
    settings = load_settings()
    app = create_app(settings=settings)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="info",
    )


__all__ = ["create_app", "main"]
