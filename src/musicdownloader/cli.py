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
    SearchResult,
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


def _render_search_results(
    console: Console,
    result: SearchResult,
    *,
    show_urls: bool = False,
) -> None:
    table = Table(
        title=f'Resultados da busca: "{result.query}" ({result.count})',
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column("Título", overflow="fold")
    table.add_column("Canal", style="cyan", overflow="fold")
    table.add_column("Duração", justify="right", width=9)
    if show_urls:
        table.add_column("URL", style="dim", overflow="fold")

    for idx, item in enumerate(result.items, start=1):
        row = [
            str(idx),
            item.title,
            item.uploader or "—",
            format_duration(item.duration_seconds),
        ]
        if show_urls:
            row.append(item.url)
        table.add_row(*row)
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
        typer.Argument(
            help="URL do vídeo/playlist do YouTube ou termo de busca (com --search/-s)."
        ),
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
            help="Apenas consulta e exibe metadados (ou resultados da busca) sem baixar.",
        ),
    ] = False,
    search: Annotated[
        bool,
        typer.Option(
            "-s",
            "--search",
            help="Pesquisa vídeos no YouTube pelo texto informado em vez de receber uma URL.",
        ),
    ] = False,
    limit: Annotated[
        int,
        typer.Option(
            "-n",
            "--limit",
            help="Quantidade máxima de resultados exibidos na busca (1 a 20).",
        ),
    ] = 5,
    pick: Annotated[
        int | None,
        typer.Option(
            "--pick",
            help="Baixa diretamente o resultado de número N da busca (sem prompt interativo).",
        ),
    ] = None,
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
    """Baixa áudio do YouTube em .mp3, consulta metadados (--info) ou busca por texto (--search)."""
    console = Console()
    err_console = Console(stderr=True)
    downloader = AudioDownloader()

    if pick is not None and not search:
        err_console.print("[bold red]Erro:[/bold red] A opção --pick requer --search (-s).")
        raise typer.Exit(code=1)

    target_url = url
    effective_playlist = playlist

    try:
        if search:
            with console.status("[cyan]Buscando vídeos no YouTube...[/cyan]"):
                search_result = downloader.search(url, limit=limit)

            if search_result.count == 0:
                console.print(
                    f'[yellow]Nenhum vídeo encontrado para "{search_result.query}".[/yellow]'
                )
                if pick is not None:
                    raise typer.Exit(code=1)
                return

            _render_search_results(console, search_result, show_urls=info)
            if info:
                return

            if pick is not None:
                selected_index = pick
            else:
                selected_index = typer.prompt(
                    "Digite o número da faixa para baixar (0 para cancelar)",
                    type=int,
                    default=0,
                )
                if selected_index == 0:
                    console.print("[dim]Operação cancelada.[/dim]")
                    return

            if not (1 <= selected_index <= search_result.count):
                err_console.print(
                    f"[bold red]Erro:[/bold red] Opção inválida ({selected_index}). "
                    f"Escolha um número entre 1 e {search_result.count}."
                )
                raise typer.Exit(code=1)

            chosen = search_result.items[selected_index - 1]
            target_url = chosen.url
            effective_playlist = False
            console.print(f"[cyan]Selecionado:[/cyan] {chosen.title}")

        elif info:
            with console.status("[cyan]Consultando informações no YouTube...[/cyan]"):
                media = downloader.fetch_info(target_url, allow_playlist=effective_playlist)
            _render_media_info(console, media)
            return

        request = DownloadRequest(
            url=target_url,
            output_dir=output,
            audio_quality=quality,
            allow_playlist=effective_playlist,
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
