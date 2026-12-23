"""Rota da interface web integrada do MusicDownloader."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

STATIC_DIR: Path = Path(__file__).resolve().parent.parent / "static"

router = APIRouter(include_in_schema=False)


@router.get("/")
async def index() -> FileResponse:
    """Entrega a página principal da interface web."""
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")
