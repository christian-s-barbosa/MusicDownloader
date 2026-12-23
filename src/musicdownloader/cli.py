"""Camada de interface de linha de comando (Typer + Rich) do MusicDownloader."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TaskProgressColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.table import Table

from musicdownloader.core import (
    DEFAULT_AUDIO_QUALITY,
    DEFAULT_OUTPUT_DIR,
    ENV_DEFAULT_QUALITY,
    ENV_OUTPUT_DIR,
    AudioDownloader,
    DownloadProgress,
    DownloadRequest,
    DownloadResult,
    MediaInfo,
    MusicDownloaderError,
)

app = typer.Typer(
    name="musicdownloader",
    help="Baixe áudio de vídeos e playlists do YouTube em MP3 com metadados e capa.",
    add_completion=False,
    no_args_is_help=True,
)

_POSTPROCESSOR_LABELS: dict[str, str] = {
    "FFmpegExtractAudio": "Convertendo para MP3",
    "FFmpegMetadata": "Gravando metadados",
    "FFmpegThumbnailsConvertor": "Preparando capa",
    "EmbedThumbnail": "Embutindo capa no MP3",
}


def format_duration(seconds: int | None) -> str:
    """Formata segundos como MM:SS ou HH:MM:SS."""
    if seconds is None or seconds < 0:
        return "—"
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _format_progress_label(event: DownloadProgress) -> str:
    prefix = ""
    if event.track_index is not None and event.track_total:
        prefix = f"[{event.track_index}/{event.track_total}] "

    title = event.title
    if len(title) > 42:
        title = title[:39] + "..."

    if event.status == "postprocessing":
        step = _POSTPROCESSOR_LABELS.get(event.postprocessor or "", "Processando áudio")
        return f"[yellow]{prefix}{step}:[/yellow] {title}"
    if event.status == "finished":
        return f"[green]{prefix}Download concluído:[/green] {title}"
    return f"[cyan]{prefix}Baixando:[/cyan] {title}"


def _render_media_info(console: Console, media: MediaInfo) -> None:
    if not media.is_playlist:
        track = media.tracks[0] if media.tracks else None
        lines = [
            f"[bold]Título:[/bold] {media.title}",
            f"[bold]Canal:[/bold] {media.uploader or 'Desconhecido'}",
            f"[bold]Duração:[/bold] {format_duration(media.duration_seconds)}",
            f"[bold]URL:[/bold] {track.url if track else media.url}",
        ]
        console.print(Panel("\n".join(lines), title="Informações do Vídeo", border_style="cyan"))
        return

    header = (
        f"[bold]Playlist:[/bold] {media.title}\n"
        f"[bold]Canal:[/bold] {media.uploader or 'Desconhecido'}\n"
        f"[bold]Faixas disponíveis:[/bold] {media.track_count}\n"
        f"[bold]Duração total:[/bold] {format_duration(media.duration_seconds)}"
    )
    console.print(Panel(header, title="Informações da Playlist", border_style="cyan"))

    table = Table(show_header=True, header_style="bold magenta")
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column("Título", overflow="fold")
    table.add_column("Canal", style="cyan", overflow="fold")
    table.add_column("Duração", justify="right", width=9)

    for idx, track in enumerate(media.tracks, start=1):
        table.add_row(
            str(idx),
            track.title,
            track.uploader or "—",
            format_duration(track.duration_seconds),
        )
    console.print(table)


def _render_download_result(console: Console, result: DownloadResult) -> None:
    if result.tracks:
        title = (
            f"Download concluído ({result.succeeded_count} faixa(s))"
            if result.is_playlist
            else "Download concluído"
        )
        lines = [
            f"[green]✓[/green] {track.title}\n  [dim]{track.filepath}[/dim]"
            for track in result.tracks
        ]
        console.print(Panel("\n".join(lines), title=title, border_style="green"))

    if result.has_failures:
        fail_lines = [
            f"[red]✗[/red] {failure.title}: {failure.reason}" for failure in result.failures
        ]
        console.print(
            Panel(
                "\n".join(fail_lines),
                title=f"Faixas não baixadas ({result.failed_count})",
                border_style="yellow",
            )
        )


@app.command()
def run(
    url: Annotated[
        str,
        typer.Argument(help="URL do vídeo ou playlist do YouTube."),
    ],
    output: Annotated[
        Path,
        typer.Option(
            "-o",
            "--output",
            envvar=ENV_OUTPUT_DIR,
            help="Pasta de destino onde os arquivos .mp3 serão salvos.",
        ),
    ] = DEFAULT_OUTPUT_DIR,
    quality: Annotated[
        str,
        typer.Option(
            "-q",
            "--quality",
            envvar=ENV_DEFAULT_QUALITY,
            help="Qualidade de áudio do MP3 em kbps (128, 192, 256 ou 320).",
        ),
    ] = DEFAULT_AUDIO_QUALITY,
    playlist: Annotated[
        bool,
        typer.Option(
            "--playlist",
            help="Baixa todas as faixas quando a URL pertence a uma playlist.",
        ),
    ] = False,
    info: Annotated[
        bool,
        typer.Option(
            "--info",
            help="Apenas consulta e exibe metadados sem baixar o áudio.",
        ),
    ] = False,
    embed_thumbnail: Annotated[
        bool,
        typer.Option(
            "--thumbnail/--no-thumbnail",
            help="Embutir a capa (thumbnail) no arquivo .mp3.",
        ),
    ] = True,
    embed_metadata: Annotated[
        bool,
        typer.Option(
            "--metadata/--no-metadata",
            help="Gravar metadados (título/artista) no arquivo .mp3.",
        ),
    ] = True,
) -> None:
    """Baixa áudio do YouTube em .mp3 ou consulta metadados com --info."""
    console = Console()
    err_console = Console(stderr=True)
    downloader = AudioDownloader()

    try:
        if info:
            with console.status("[cyan]Consultando informações no YouTube...[/cyan]"):
                media = downloader.fetch_info(url, allow_playlist=playlist)
            _render_media_info(console, media)
            return

        request = DownloadRequest(
            url=url,
            output_dir=output,
            audio_quality=quality,
            allow_playlist=playlist,
            embed_thumbnail=embed_thumbnail,
            embed_metadata=embed_metadata,
        )

        with Progress(
            SpinnerColumn(),
            TextColumn("{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeRemainingColumn(),
            console=console,
            transient=True,
        ) as progress:
            task_id: TaskID = progress.add_task("[cyan]Preparando download...[/cyan]", total=None)

            def _on_progress(event: DownloadProgress) -> None:
                description = _format_progress_label(event)
                if event.status == "downloading":
                    if event.total_bytes and event.total_bytes > 0:
                        progress.update(
                            task_id,
                            description=description,
                            total=event.total_bytes,
                            completed=event.downloaded_bytes or 0,
                        )
                    else:
                        progress.update(task_id, description=description, total=None)
                elif event.status in {"finished", "postprocessing"}:
                    total = event.total_bytes or progress.tasks[0].total or 100
                    progress.update(
                        task_id,
                        description=description,
                        total=total,
                        completed=total,
                    )

            result = downloader.download(request, on_progress=_on_progress)

    except MusicDownloaderError as exc:
        err_console.print(f"[bold red]Erro:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    _render_download_result(console, result)
    if result.succeeded_count == 0 and result.has_failures:
        raise typer.Exit(code=1)


def main() -> None:
    """Ponto de entrada do script de console `musicdownloader`."""
    app()
