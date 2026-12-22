---
name: yt-dlp-ffmpeg
description: >-
  Use when implementing, debugging, or testing YouTube audio downloads, MP3
  conversion, metadata or thumbnail embedding, progress callbacks, or FFmpeg
  integration with yt-dlp in MusicDownloader.
---

# Guia de Integração `yt-dlp` + `ffmpeg`

Use este guia sempre que mexer no núcleo de download/conversão (`src/musicdownloader/core/`).

## 1. Pré-requisito: Verificar `ffmpeg` antes de baixar

Antes de invocar o `yt-dlp` para extração de áudio, verifique se o executável está acessível no `PATH`:

```python
import shutil


def ensure_ffmpeg_available() -> str:
    path = shutil.which("ffmpeg")
    if path is None:
        raise FfmpegNotFoundError(
            "FFmpeg não encontrado no PATH. Instale o FFmpeg para converter para MP3."
        )
    return path
```

Isso evita erros crípticos durante o pós-processamento do `yt-dlp`.

## 2. Configuração recomendada do `yt-dlp` para `.mp3`

Monte as opções em uma função pura (fácil de testar sem baixar nada):

```python
from pathlib import Path
from typing import Any, Callable


def build_ydl_options(
    output_dir: Path,
    audio_quality: str = "192",
    progress_hook: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "outtmpl": str(output_dir / "%(title)s.%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": audio_quality,
            },
            {
                "key": "FFmpegMetadata",
                "add_metadata": True,
            },
        ],
    }
    if progress_hook is not None:
        opts["progress_hooks"] = [progress_hook]
    return opts
```

Pontos de atenção no Windows:
- `"windowsfilenames": True` remove caracteres inválidos no Windows (`?`, `:`, `*`, `"`, `<`, `>`, `|`).
- Sempre garanta `output_dir.mkdir(parents=True, exist_ok=True)` antes do download.
- Para resolver o caminho final do `.mp3` após pós-processamento, inspecione `info["requested_downloads"][0]["filepath"]` (quando disponível) com fallback para `Path(ydl.prepare_filename(info)).with_suffix(".mp3")`.

## 3. Progresso desacoplado da interface

Nunca faça `print()` dentro do `progress_hook` no módulo `core/`. Em vez disso, traduza o dicionário bruto do `yt-dlp` para um `dataclass` de domínio (ex.: `DownloadProgress(status, downloaded_bytes, total_bytes, percent, speed)`) e repasse a um callback opcional fornecido pela CLI ou pelo futuro servidor web.

## 4. Como testar sem internet

Nos testes unitários com `pytest`:
- Use `monkeypatch.setattr(shutil, "which", ...)` para testar cenários com e sem `ffmpeg`.
- Teste `build_ydl_options()` verificando `postprocessors`, `windowsfilenames` e `outtmpl`.
- Faça mock de `yt_dlp.YoutubeDL` (como context manager `__enter__`/`__exit__`) simulando `extract_info()` e `yt_dlp.utils.DownloadError`.

## 5. Checklist de validação

1. `uv run ruff check .` sem erros.
2. `uv run pytest` com todos os testes passando offline.
3. Para validação manual com rede real (quando solicitada pelo usuário), baixe em uma pasta temporária ignorada pelo Git (ex.: `downloads/`) e verifique se o `.mp3` foi criado e tem tamanho > 0.
