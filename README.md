# MusicDownloader

Sistema em Python para baixar áudio de vídeos e playlists do YouTube em `.mp3` com metadados (título/artista) e capa (thumbnail) embutidos, usando `yt-dlp` e `ffmpeg`.

## Arquitetura

- `src/musicdownloader/core/`: núcleo de domínio independente de interface (validação, consulta de metadados, download/conversão e callbacks tipados de progresso).
- `src/musicdownloader/cli.py`: interface de linha de comando construída com `Typer` e `Rich`.
- `tests/`: testes unitários offline com `pytest`.

## Requisitos

- Python `>=3.14`
- [`uv`](https://docs.astral.sh/uv/)
- `ffmpeg` disponível no `PATH`

## Uso (CLI)

```powershell
# Consultar metadados sem baixar
uv run musicdownloader "https://www.youtube.com/watch?v=JkRKT6T0QLg" --info

# Baixar áudio em MP3 (padrão: ./downloads, 192 kbps, com capa e metadados)
uv run musicdownloader "https://www.youtube.com/watch?v=JkRKT6T0QLg"

# Escolher pasta de saída e qualidade (128, 192, 256 ou 320 kbps)
uv run musicdownloader "https://www.youtube.com/watch?v=JkRKT6T0QLg" -o "downloads\musicas" -q 320

# Baixar uma playlist inteira
uv run musicdownloader "https://www.youtube.com/playlist?list=..." --playlist
```

## Desenvolvimento e Testes

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest
```
