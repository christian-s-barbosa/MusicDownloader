# MusicDownloader

Sistema em Python para baixar áudio de vídeos e playlists do YouTube em `.mp3` com metadados (título/artista) e capa (thumbnail) embutidos, usando `yt-dlp` e `ffmpeg`.

Disponível como **CLI** (Fase 1) e **Servidor Web Local com interface integrada, SSE e histórico SQLite** (Fase 2), compartilhando o mesmo núcleo de domínio.

## Arquitetura

- `src/musicdownloader/core/`: núcleo de domínio independente de interface (configuração, validação, consulta de metadados, download/conversão e callbacks tipados de progresso).
- `src/musicdownloader/cli.py`: interface de linha de comando construída com `Typer` e `Rich`.
- `src/musicdownloader/web/`: servidor web local com `FastAPI`, fila assíncrona (`ThreadPoolExecutor`), progresso em tempo real via SSE (`/api/events`), histórico persistido em SQLite e interface web integrada.
- `tests/`: testes unitários e de API 100% offline com `pytest`.

## Requisitos (Execução Local)

- Python `>=3.14`
- [`uv`](https://docs.astral.sh/uv/)
- `ffmpeg` disponível no `PATH`

## Uso Local

### Servidor Web + Interface (Fase 2)

```powershell
# Iniciar o servidor em http://127.0.0.1:8000
uv run musicdownloader-web
```

Acesse `http://127.0.0.1:8000` no navegador (ou `http://127.0.0.1:8000/docs` para a documentação interativa da API).

### Linha de Comando — CLI (Fase 1)

```powershell
# Consultar metadados sem baixar
uv run musicdownloader "https://www.youtube.com/watch?v=JkRKT6T0QLg" --info

# Baixar áudio em MP3 (padrão: ./downloads, 192 kbps, com capa e metadados)
uv run musicdownloader "https://www.youtube.com/watch?v=JkRKT6T0QLg"

# Escolher pasta de saída e qualidade (128, 192, 256 ou 320 kbps)
uv run musicdownloader "https://www.youtube.com/watch?v=JkRKT6T0QLg" -o "downloads\musicas" -q 320

# Baixar uma playlist inteira
uv run musicdownloader "https://www.youtube.com/playlist?list=..." --playlist

# Buscar por música/artista direto no YouTube (escolhe interativamente qual baixar)
uv run musicdownloader "Philip Bailey Easy Lover" --search

# Apenas listar resultados da busca com URLs (sem baixar) ou baixar o 1º resultado direto
uv run musicdownloader "Philip Bailey Easy Lover" -s --info
uv run musicdownloader "Philip Bailey Easy Lover" -s --pick 1

# Baixar múltiplas URLs em lote (por argumentos ou arquivo .txt com uma URL por linha)
uv run musicdownloader "https://youtu.be/id1" "https://youtu.be/id2"
uv run musicdownloader --batch-file urls.txt -q 320
```

## Uso com Docker

A imagem Docker inclui **Python 3.14**, **`ffmpeg`**, **Deno** e **`yt-dlp[default]`** (com `yt-dlp-ejs`), executando com usuário não-root (`app`) e separando o volume de mídia (`/downloads`) do banco SQLite (`/data`).

```powershell
# Construir a imagem e subir o servidor web em background (http://localhost:8000)
docker compose up -d --build

# Ver logs do servidor web
docker compose logs -f web

# Usar a CLI pontualmente no mesmo container/volume
docker compose run --rm cli "https://www.youtube.com/watch?v=JkRKT6T0QLg" --info
docker compose run --rm cli "https://www.youtube.com/watch?v=JkRKT6T0QLg"
```

### Compartilhando o volume de MP3 com outros apps

Por padrão, o serviço monta `./downloads` em `/downloads`, mantendo o diretório limpo **somente com arquivos `.mp3`** (o banco SQLite fica isolado no volume `musicdownloader_data` em `/data`). Você também pode apontar `MUSICDOWNLOADER_DOWNLOADS_VOLUME` para outra pasta do host ou para um volume Docker compartilhado.

### Stack completa para Homelab (MusicDownloader + Navidrome + CasaOS + Tailscale)

Quer transformar o projeto no seu servidor pessoal de streaming (com download offline e sem anúncios no celular via **Tempus**)? Use a imagem publicada no GHCR (`ghcr.io/christian-s-barbosa/musicdownloader:latest`, multi-arch `amd64` + `arm64`) junto com o [docker-compose.homelab.yml](docker-compose.homelab.yml) seguindo o passo a passo em **[docs/homelab.md](docs/homelab.md)** (incluindo importação pronta para **CasaOS**).

### Variáveis de ambiente

| Variável | Padrão local | Padrão Docker | Descrição |
| :--- | :--- | :--- | :--- |
| `MUSICDOWNLOADER_OUTPUT_DIR` | `downloads` | `/downloads` | Pasta de saída dos arquivos `.mp3` |
| `MUSICDOWNLOADER_DB_PATH` | `data/musicdownloader.db` | `/data/musicdownloader.db` | Caminho do banco SQLite de histórico da fila |
| `MUSICDOWNLOADER_DEFAULT_QUALITY` | `192` | `192` | Qualidade padrão (`128`, `192`, `256`, `320`) |
| `MUSICDOWNLOADER_HOST` | `127.0.0.1` | `0.0.0.0` | Endereço de bind do servidor web |
| `MUSICDOWNLOADER_PORT` | `8000` | `8000` | Porta HTTP do servidor web |
| `MUSICDOWNLOADER_MAX_CONCURRENT_DOWNLOADS` | `2` | `2` | Limite de downloads simultâneos (`1` a `8`) |

## Desenvolvimento e Testes

```powershell
uv run ruff check .
uv run ruff format --check .

# Testes unitários e de API (rápidos, 100% offline)
uv run pytest

# Testes End-to-End no navegador (Playwright — requer Chromium instalado uma vez)
uv run playwright install chromium
uv run pytest -m e2e
```

## Aviso Legal e Uso Pessoal

Este projeto foi desenvolvido exclusivamente para fins **educacionais e de uso pessoal**. Utilize-o apenas com conteúdos de domínio público, sob licenças livres ou para os quais você possua autorização expressa, respeitando os direitos autorais e os Termos de Serviço das plataformas de origem.

## Licença

Distribuído sob a [Licença MIT](LICENSE).

