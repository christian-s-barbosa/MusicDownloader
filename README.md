# MusicDownloader

Sistema em Python para baixar áudio de vídeos e playlists do YouTube em `.mp3` com metadados (título/artista) e capa (thumbnail) embutidos, usando `yt-dlp` e `ffmpeg`.

## Arquitetura

- `src/musicdownloader/core/`: núcleo de domínio independente de interface (configuração, validação, consulta de metadados, download/conversão e callbacks tipados de progresso).
- `src/musicdownloader/cli.py`: interface de linha de comando construída com `Typer` e `Rich`.
- `tests/`: testes unitários offline com `pytest`.

## Requisitos (Execução Local)

- Python `>=3.14`
- [`uv`](https://docs.astral.sh/uv/)
- `ffmpeg` disponível no `PATH`

## Uso Local (CLI)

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

## Uso com Docker

A imagem Docker já inclui **Python 3.14**, **`ffmpeg`** e **Deno** (runtime JS para o `yt-dlp`), executando com usuário não-root e montando `./downloads` do host em `/downloads`.

```powershell
# Construir a imagem
docker compose build

# Consultar metadados sem baixar
docker compose run --rm cli "https://www.youtube.com/watch?v=JkRKT6T0QLg" --info

# Baixar MP3 direto para ./downloads na sua máquina
docker compose run --rm cli "https://www.youtube.com/watch?v=JkRKT6T0QLg"

# Baixar playlist em 320 kbps
docker compose run --rm cli "https://www.youtube.com/playlist?list=..." --playlist -q 320
```

### Variáveis de ambiente

| Variável | Padrão local | Padrão Docker | Descrição |
| :--- | :--- | :--- | :--- |
| `MUSICDOWNLOADER_OUTPUT_DIR` | `downloads` | `/downloads` | Pasta padrão de saída dos arquivos `.mp3` |
| `MUSICDOWNLOADER_DEFAULT_QUALITY` | `192` | `192` | Qualidade padrão de áudio (`128`, `192`, `256`, `320`) |

## Desenvolvimento e Testes

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest
```
