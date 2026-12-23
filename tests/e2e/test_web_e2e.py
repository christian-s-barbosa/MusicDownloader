"""Testes End-to-End (E2E) da interface web do MusicDownloader com Playwright."""

from __future__ import annotations

import threading
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import E2EAudioDownloader, LiveServerHandle

pytestmark = pytest.mark.e2e

SAMPLE_VIDEO_URL = "https://www.youtube.com/watch?v=JkRKT6T0QLg"


def test_e2e_initial_load_and_invalid_url_validation(
    start_live_server: Callable[..., LiveServerHandle],
    page: Page,
) -> None:
    server = start_live_server(ffmpeg_available=True)
    page.goto(server.base_url)

    expect(page.locator("#sseLabel")).to_have_text("SSE conectado")
    expect(page.locator("#ffmpegLabel")).to_have_text("FFmpeg pronto")
    expect(page.locator("#volumeStatsPill")).to_contain_text("0 MP3")

    # Envia URL inválida e valida alerta exibido na interface
    page.locator("#urlInput").fill("https://vimeo.com/123456")
    page.locator("#submitBtn").click()

    expect(page.locator("#formError")).to_have_class("form-error visible")
    expect(page.locator("#formErrorText")).to_contain_text("YouTube")
    expect(page.locator("#jobsCount")).to_have_text("0")


def test_e2e_inspect_download_sse_library_id3_and_audio_player(
    start_live_server: Callable[..., LiveServerHandle],
    page: Page,
) -> None:
    downloader = E2EAudioDownloader(
        track_filename="easy-lover-arquivo.mp3",
        id3_title="Easy Lover (Tag ID3)",
        id3_artist="Philip Bailey & Phil Collins",
        duration_seconds=2.0,
    )
    server = start_live_server(downloader=downloader)
    page.goto(server.base_url)
    expect(page.locator("#sseLabel")).to_have_text("SSE conectado")

    # Seleciona qualidade 320 kbps, consulta metadados e confirma download pela prévia
    page.locator('#qualityGroup button[data-q="320"]').click()
    page.locator("#urlInput").fill(SAMPLE_VIDEO_URL)
    page.locator("#inspectBtn").click()

    expect(page.locator("#previewBox")).to_have_class("preview-box visible")
    expect(page.locator("#previewTitle")).to_have_text("Easy Lover")
    expect(page.locator("#previewSub")).to_contain_text("Philip Bailey & Phil Collins")

    page.locator("#previewDownloadBtn").click()

    # Acompanha conclusão automática via SSE na fila
    job_card = page.locator("#jobsList .job-item").first
    expect(job_card.locator(".status-badge")).to_have_text("Concluído")
    expect(job_card).to_contain_text("320 kbps")

    # Verifica que a Biblioteca exibiu os metadados reais lidos das tags ID3 (mutagen)
    file_item = page.locator("#filesList .file-item").first
    expect(file_item.locator(".file-title")).to_have_text("Easy Lover (Tag ID3)")
    expect(file_item.locator(".file-sub")).to_contain_text("Philip Bailey & Phil Collins")
    expect(file_item.locator(".file-sub")).to_contain_text("00:02")
    expect(file_item.locator(".file-sub")).to_contain_text("128k")
    expect(page.locator("#volumeStatsPill")).to_contain_text("1 MP3")

    # Testa busca na biblioteca
    page.locator("#fileSearch").fill("inexistente")
    expect(page.locator("#filesList")).to_contain_text("Nenhum arquivo corresponde à busca")
    page.locator("#fileSearch").fill("Philip Bailey")
    expect(page.locator("#filesList .file-item")).to_have_count(1)

    # Abre o mini-player e verifica carregamento real dos metadados do áudio no <audio>
    file_item.locator('[data-action="play-path"]').click()
    expect(page.locator("#playerBar")).to_have_class("player-bar visible")
    expect(page.locator("#playerTitle")).to_have_text("Easy Lover (Tag ID3)")

    page.wait_for_function(
        """() => {
            const el = document.getElementById('audioElement');
            return el && el.readyState >= 1 && Number.isFinite(el.duration) && el.duration >= 1.5;
        }"""
    )
    expect(page.locator("#playerTime")).to_contain_text("/ 00:02")

    # Fecha o player
    page.locator("#playerCloseBtn").click()
    expect(page.locator("#playerBar")).not_to_have_class("player-bar visible")


def test_e2e_cancel_running_download_filter_and_retry_via_ui(
    start_live_server: Callable[..., LiveServerHandle],
    page: Page,
) -> None:
    gate = threading.Event()
    started = threading.Event()
    downloader = E2EAudioDownloader(gate=gate, started_event=started)
    server = start_live_server(downloader=downloader)

    page.goto(server.base_url)
    expect(page.locator("#sseLabel")).to_have_text("SSE conectado")

    page.locator("#urlInput").fill(SAMPLE_VIDEO_URL)
    page.locator("#submitBtn").click()

    assert started.wait(timeout=5.0), "Worker de download não iniciou a tempo."

    job_card = page.locator("#jobsList .job-item").first
    expect(job_card.locator(".status-badge")).to_have_text("Baixando")
    cancel_btn = job_card.locator('[data-action="cancel-job"]')
    expect(cancel_btn).to_be_visible()

    # Cancela enquanto o download está em andamento e aguarda o servidor registrar o pedido
    with page.expect_response(lambda resp: resp.url.endswith("/cancel") and resp.status == 200):
        cancel_btn.click()
    gate.set()

    expect(job_card.locator(".status-badge")).to_have_text("Cancelado")

    # Filtra por Falhas / Cancelados e aciona "Tentar novamente"
    page.locator('#jobFilters button[data-filter="failed"]').click()
    expect(page.locator("#jobsList .job-item")).to_have_count(1)

    retry_btn = job_card.locator('[data-action="retry-job"]')
    expect(retry_btn).to_be_visible()
    retry_btn.click()

    # Volta para "Todos" e verifica que o novo job foi concluído e gerou o MP3
    page.locator('#jobFilters button[data-filter="all"]').click()
    expect(page.locator("#jobsList .job-item .status-badge", has_text="Concluído")).to_have_count(1)
    expect(page.locator("#filesList .file-item")).to_have_count(1)


def test_e2e_delete_file_with_modal_and_clear_finished_history(
    start_live_server: Callable[..., LiveServerHandle],
    page: Page,
) -> None:
    server = start_live_server()
    page.goto(server.base_url)
    expect(page.locator("#sseLabel")).to_have_text("SSE conectado")

    # Faz um download completo
    page.locator("#urlInput").fill(SAMPLE_VIDEO_URL)
    page.locator("#submitBtn").click()

    expect(page.locator("#jobsList .job-item .status-badge")).to_have_text("Concluído")
    expect(page.locator("#filesList .file-item")).to_have_count(1)

    # Abre modal de exclusão, cancela uma vez e depois confirma
    page.locator('#filesList [data-action="ask-delete-file"]').click()
    expect(page.locator("#deleteModal")).to_have_class("modal-backdrop visible")
    expect(page.locator("#deleteModalPath")).to_contain_text("Easy Lover.mp3")

    page.locator("#cancelDeleteBtn").click()
    expect(page.locator("#deleteModal")).not_to_have_class("modal-backdrop visible")
    expect(page.locator("#filesList .file-item")).to_have_count(1)

    page.locator('#filesList [data-action="ask-delete-file"]').click()
    page.locator("#confirmDeleteBtn").click()

    expect(page.locator("#deleteModal")).not_to_have_class("modal-backdrop visible")
    expect(page.locator("#filesList .file-item")).to_have_count(0)
    expect(page.locator("#volumeStatsPill")).to_contain_text("0 MP3")

    # Limpa o histórico de jobs finalizados
    page.locator("#clearDoneBtn").click()
    expect(page.locator("#jobsCount")).to_have_text("0")
    expect(page.locator("#jobsList")).to_contain_text("Nenhum download neste filtro")


def test_e2e_search_by_text_and_download_from_results(
    start_live_server: Callable[..., LiveServerHandle],
    page: Page,
) -> None:
    downloader = E2EAudioDownloader(
        track_filename="Easy Lover.mp3",
        id3_title="Easy Lover (Busca ID3)",
        id3_artist="Philip Bailey & Phil Collins",
        duration_seconds=2.0,
    )
    server = start_live_server(downloader=downloader)
    page.goto(server.base_url)
    expect(page.locator("#sseLabel")).to_have_text("SSE conectado")

    # Ao digitar texto comum (não-URL), o formulário alterna para o modo de busca
    page.locator("#urlInput").fill("Philip Bailey Easy Lover")
    expect(page.locator("#submitBtn")).to_have_text("Buscar no YouTube")
    expect(page.locator("#inspectBtn")).to_be_hidden()

    page.locator("#submitBtn").click()

    expect(page.locator("#searchResultsBox")).to_have_class("search-box visible")
    expect(page.locator("#searchResultsTitle")).to_contain_text(
        'Resultados para "Philip Bailey Easy Lover" (2)'
    )

    results = page.locator("#searchResultsList .search-result-item")
    expect(results).to_have_count(2)
    expect(results.first).to_contain_text("Easy Lover (Official)")
    expect(results.first).to_contain_text("1,2 mi visualizações")

    # Clica em "Baixar MP3" no primeiro resultado e acompanha conclusão + Biblioteca
    first_dl_btn = results.first.locator('[data-action="download-search-item"]')
    first_dl_btn.click()
    expect(first_dl_btn).to_have_text("✓ Na fila")
    expect(first_dl_btn).to_be_disabled()

    expect(page.locator("#jobsList .job-item .status-badge")).to_have_text("Concluído")
    file_item = page.locator("#filesList .file-item").first
    expect(file_item.locator(".file-title")).to_have_text("Easy Lover (Busca ID3)")
    expect(file_item.locator(".file-sub")).to_contain_text("Philip Bailey & Phil Collins")


def test_e2e_batch_download_and_export_library_zip(
    start_live_server: Callable[..., LiveServerHandle],
    page: Page,
    tmp_path: Path,
) -> None:
    server = start_live_server()
    page.goto(server.base_url)
    expect(page.locator("#sseLabel")).to_have_text("SSE conectado")
    expect(page.locator("#exportZipBtn")).to_be_disabled()

    # Alterna para o modo lote, informa 2 URLs válidas + 1 inválida + comentário
    page.locator("#batchToggleBtn").click()
    expect(page.locator("#batchPanel")).to_be_visible()

    page.locator("#batchInput").fill(
        "# lista de teste\n"
        "https://www.youtube.com/watch?v=batchOne001\n"
        "https://vimeo.com/invalida999\n"
        "https://youtu.be/batchTwo002\n"
    )
    expect(page.locator("#batchCount")).to_have_text("3 URL(s)")

    page.locator("#batchSubmitBtn").click()

    # A URL inválida permanece no campo com aviso, enquanto as 2 válidas concluem via SSE
    expect(page.locator("#formError")).to_have_class("form-error visible")
    expect(page.locator("#batchInput")).to_have_value("https://vimeo.com/invalida999")
    expect(page.locator("#jobsList .job-item .status-badge", has_text="Concluído")).to_have_count(2)
    expect(page.locator("#filesList .file-item")).to_have_count(2)
    expect(page.locator("#exportZipBtn")).to_be_enabled()

    # Clica em "Baixar .zip" e valida o arquivo .zip real baixado pelo navegador
    with page.expect_download() as download_info:
        page.locator("#exportZipBtn").click()
    download = download_info.value
    assert download.suggested_filename.endswith(".zip")

    saved_zip = tmp_path / download.suggested_filename
    download.save_as(saved_zip)

    with zipfile.ZipFile(saved_zip, "r") as zf:
        names = sorted(zf.namelist())
        assert len(names) == 2
        assert all(name.endswith(".mp3") for name in names)


def test_e2e_edit_mp3_id3_metadata_via_modal(
    start_live_server: Callable[..., LiveServerHandle],
    page: Page,
) -> None:
    server = start_live_server()
    page.goto(server.base_url)
    expect(page.locator("#sseLabel")).to_have_text("SSE conectado")

    # Baixa uma música primeiro
    page.locator("#urlInput").fill(SAMPLE_VIDEO_URL)
    page.locator("#submitBtn").click()
    expect(page.locator("#filesList .file-item")).to_have_count(1)

    # Abre modal de edição de tags ID3
    page.locator('#filesList [data-action="edit-file-metadata"]').click()
    expect(page.locator("#metadataModal")).to_have_class("modal-backdrop visible")
    expect(page.locator("#metaTitleInput")).to_have_value("Easy Lover (ID3 Real)")

    page.locator("#metaTitleInput").fill("Easy Lover")
    page.locator("#metaArtistInput").fill("Philip Bailey")
    page.locator("#metaAlbumInput").fill("Chinese Wall")
    page.locator("#saveMetadataBtn").click()

    expect(page.locator("#metadataModal")).not_to_have_class("modal-backdrop visible")

    file_item = page.locator("#filesList .file-item").first
    expect(file_item.locator(".file-title")).to_have_text("Easy Lover")
    expect(file_item.locator(".file-sub")).to_contain_text("Philip Bailey")
    expect(file_item.locator(".file-sub")).to_contain_text("Chinese Wall")

    # Recarrega a página e busca pelo álbum para provar persistência real no MP3
    page.reload()
    expect(page.locator("#sseLabel")).to_have_text("SSE conectado")
    page.locator("#fileSearch").fill("Chinese Wall")
    expect(page.locator("#filesList .file-item")).to_have_count(1)
    expect(page.locator("#filesList .file-item .file-title").first).to_have_text("Easy Lover")
