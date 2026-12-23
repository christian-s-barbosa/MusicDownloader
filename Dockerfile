# syntax=docker/dockerfile:1

FROM python:3.14-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev --no-editable


FROM python:3.14-slim AS runtime

ARG PUID=1000
ARG PGID=1000

LABEL org.opencontainers.image.title="MusicDownloader" \
      org.opencontainers.image.description="Sistema em Python para baixar áudio do YouTube em MP3 com metadados ID3 e capa (CLI + Servidor Web)." \
      org.opencontainers.image.source="https://github.com/christian-s-barbosa/MusicDownloader" \
      org.opencontainers.image.licenses="MIT"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

RUN groupadd --gid "${PGID}" app \
    && useradd --uid "${PUID}" --gid "${PGID}" --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /downloads /data /tmp/.cache \
    && chown app:app /downloads /data /tmp/.cache \
    && chmod 775 /downloads /data

WORKDIR /app

COPY --from=builder --chown=app:app /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    HOME="/tmp" \
    XDG_CACHE_HOME="/tmp/.cache" \
    PYTHONUNBUFFERED=1 \
    MUSICDOWNLOADER_OUTPUT_DIR="/downloads" \
    MUSICDOWNLOADER_DB_PATH="/data/musicdownloader.db" \
    MUSICDOWNLOADER_DEFAULT_QUALITY="192" \
    MUSICDOWNLOADER_HOST="0.0.0.0" \
    MUSICDOWNLOADER_PORT="8000" \
    MUSICDOWNLOADER_MAX_CONCURRENT_DOWNLOADS="2"

USER app

EXPOSE 8000

VOLUME ["/downloads", "/data"]

ENTRYPOINT ["musicdownloader"]
CMD ["--help"]
