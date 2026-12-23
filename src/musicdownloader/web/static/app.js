(() => {
  "use strict";

  const ACTIVE_STATUSES = new Set(["queued", "downloading", "postprocessing"]);
  const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled"]);
  const STATUS_RANK = {
    queued: 0,
    downloading: 1,
    postprocessing: 2,
    completed: 3,
    failed: 3,
    cancelled: 3,
  };

  const state = {
    jobs: [],
    files: [],
    outputDir: "downloads",
    totalSizeBytes: 0,
    selectedQuality: "192",
    currentFilter: "all",
    previewUrl: null,
    previewTitle: null,
    currentFile: null,
    pendingDeletePath: null,
    pendingEditPath: null,
    eventSource: null,
    hasConnectedOnce: false,
    batchMode: false,
  };

  // Referências DOM
  const singleUrlRow = document.getElementById("singleUrlRow");
  const urlInput = document.getElementById("urlInput");
  const clearInputBtn = document.getElementById("clearInputBtn");
  const inspectBtn = document.getElementById("inspectBtn");
  const submitBtn = document.getElementById("submitBtn");
  const downloadForm = document.getElementById("downloadForm");
  const batchToggleBtn = document.getElementById("batchToggleBtn");
  const batchPanel = document.getElementById("batchPanel");
  const batchInput = document.getElementById("batchInput");
  const batchCount = document.getElementById("batchCount");
  const clearBatchBtn = document.getElementById("clearBatchBtn");
  const batchSubmitBtn = document.getElementById("batchSubmitBtn");
  const exportZipBtn = document.getElementById("exportZipBtn");
  const playlistToggle = document.getElementById("playlistToggle");
  const thumbToggle = document.getElementById("thumbToggle");
  const metaToggle = document.getElementById("metaToggle");
  const formError = document.getElementById("formError");
  const formErrorText = document.getElementById("formErrorText");
  const previewBox = document.getElementById("previewBox");
  const previewArt = document.getElementById("previewArt");
  const previewTitle = document.getElementById("previewTitle");
  const previewSub = document.getElementById("previewSub");
  const previewTracks = document.getElementById("previewTracks");
  const searchResultsBox = document.getElementById("searchResultsBox");
  const searchResultsTitle = document.getElementById("searchResultsTitle");
  const searchResultsList = document.getElementById("searchResultsList");
  const jobsList = document.getElementById("jobsList");
  const filesList = document.getElementById("filesList");
  const fileSearch = document.getElementById("fileSearch");
  const jobsCount = document.getElementById("jobsCount");
  const filesCount = document.getElementById("filesCount");
  const volumeStatsPill = document.getElementById("volumeStatsPill");
  const destinationHint = document.getElementById("destinationHint");
  const sseDot = document.getElementById("sseDot");
  const sseLabel = document.getElementById("sseLabel");
  const ffmpegDot = document.getElementById("ffmpegDot");
  const ffmpegLabel = document.getElementById("ffmpegLabel");

  // Player DOM
  const audioEl = document.getElementById("audioElement");
  const playerBar = document.getElementById("playerBar");
  const playerTitle = document.getElementById("playerTitle");
  const playerArtist = document.getElementById("playerArtist");
  const playerToggleBtn = document.getElementById("playerToggleBtn");
  const playerSeek = document.getElementById("playerSeek");
  const playerTime = document.getElementById("playerTime");
  const playerDownloadLink = document.getElementById("playerDownloadLink");

  // Modal DOM
  const deleteModal = document.getElementById("deleteModal");
  const deleteModalPath = document.getElementById("deleteModalPath");
  const confirmDeleteBtn = document.getElementById("confirmDeleteBtn");
  const metadataModal = document.getElementById("metadataModal");
  const metadataModalPath = document.getElementById("metadataModalPath");
  const metadataForm = document.getElementById("metadataForm");
  const metaTitleInput = document.getElementById("metaTitleInput");
  const metaArtistInput = document.getElementById("metaArtistInput");
  const metaAlbumInput = document.getElementById("metaAlbumInput");
  const metadataModalError = document.getElementById("metadataModalError");
  const saveMetadataBtn = document.getElementById("saveMetadataBtn");

  // Utilitários
  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function encodeRelativePath(relativePath) {
    return relativePath
      .split("/")
      .map((segment) => encodeURIComponent(segment))
      .join("/");
  }

  function formatDuration(seconds) {
    if (seconds == null || Number.isNaN(seconds) || seconds < 0) return "—";
    const total = Math.floor(seconds);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    if (hours > 0) {
      return `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
    }
    return `${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }

  function formatBytes(bytes) {
    if (bytes == null || bytes < 0) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    const units = ["KB", "MB", "GB"];
    let value = bytes / 1024;
    let unitIndex = 0;
    while (value >= 1024 && unitIndex < units.length - 1) {
      value /= 1024;
      unitIndex += 1;
    }
    return `${value.toFixed(1).replace(".", ",")} ${units[unitIndex]}`;
  }

  function formatSpeed(bytesPerSec) {
    if (!bytesPerSec || bytesPerSec <= 0) return null;
    return `${formatBytes(bytesPerSec)}/s`;
  }

  function formatViewCount(views) {
    if (views == null || Number.isNaN(views) || views < 0) return null;
    if (views >= 1_000_000) {
      return `${(views / 1_000_000).toFixed(1).replace(".", ",")} mi visualizações`;
    }
    if (views >= 1_000) {
      return `${(views / 1_000).toFixed(1).replace(".", ",")} mil visualizações`;
    }
    return `${views} visualizações`;
  }

  function isUrlLike(value) {
    const trimmed = String(value || "").trim().toLowerCase();
    return /^(https?|ftp):\/\//.test(trimmed) || trimmed.startsWith("www.");
  }

  function updateInputMode() {
    const raw = urlInput.value.trim();
    const isSearchMode = Boolean(raw) && !isUrlLike(raw);
    inspectBtn.hidden = isSearchMode;
    if (!submitBtn.disabled) {
      submitBtn.textContent = isSearchMode ? "Buscar no YouTube" : "Baixar MP3";
    }
  }

  function parseBatchLines(text) {
    return String(text || "")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line && !line.startsWith("#"));
  }

  function updateBatchCount() {
    const lines = parseBatchLines(batchInput.value);
    batchCount.textContent = `${lines.length} URL(s)`;
  }

  function setBatchMode(enabled) {
    state.batchMode = Boolean(enabled);
    singleUrlRow.hidden = state.batchMode;
    batchPanel.hidden = !state.batchMode;
    batchToggleBtn.textContent = state.batchMode ? "Modo único" : "Lote (várias URLs)";
    clearFormError();
    if (state.batchMode) {
      previewBox.classList.remove("visible");
      searchResultsBox.classList.remove("visible");
      updateBatchCount();
      batchInput.focus();
    } else {
      updateInputMode();
      urlInput.focus();
    }
  }

  function parseContentDispositionFilename(disposition, fallbackName) {
    const utf8Match = disposition.match(/filename\*=utf-8''([^;]+)/i);
    if (utf8Match && utf8Match[1]) {
      try {
        return decodeURIComponent(utf8Match[1].trim());
      } catch {
        // segue para fallback simples
      }
    }
    const plainMatch = disposition.match(/filename="?([^";]+)"?/i);
    return plainMatch && plainMatch[1] ? plainMatch[1].trim() : fallbackName;
  }

  async function downloadZipFromEndpoint(endpoint, fetchOptions = {}, fallbackName = "musicdownloader.zip") {
    const response = await fetch(endpoint, fetchOptions);
    if (!response.ok) {
      let detail = `Erro HTTP ${response.status} ao gerar arquivo .zip.`;
      try {
        const data = await response.json();
        if (data && typeof data.detail === "string") detail = data.detail;
      } catch {
        // mantém mensagem padrão
      }
      throw new Error(detail);
    }

    const disposition = response.headers.get("Content-Disposition") || "";
    const filename = parseContentDispositionFilename(disposition, fallbackName);

    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }

  function formatRelativeTime(isoString) {
    if (!isoString) return "";
    const parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) return "";
    const diffSec = Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
    if (diffSec < 30) return "agora";
    if (diffSec < 3600) return `há ${Math.floor(diffSec / 60)} min`;
    if (diffSec < 86400) return `há ${Math.floor(diffSec / 3600)} h`;
    return parsed.toLocaleDateString("pt-BR");
  }

  function showToast(message, type = "ok") {
    const container = document.getElementById("toastContainer");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    window.setTimeout(() => el.remove(), 3800);
  }

  function showFormError(message) {
    urlInput.classList.add("invalid");
    formErrorText.textContent = message;
    formError.classList.add("visible");
  }

  function clearFormError() {
    urlInput.classList.remove("invalid");
    formError.classList.remove("visible");
  }

  function setSelectedQuality(quality) {
    state.selectedQuality = quality;
    document.querySelectorAll("#qualityGroup button").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.q === quality);
    });
  }

  async function apiRequest(url, options = {}) {
    const response = await fetch(url, {
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });

    if (response.status === 204) {
      return null;
    }

    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }

    if (!response.ok) {
      const detail =
        (data && typeof data.detail === "string" && data.detail) ||
        `Erro HTTP ${response.status} ao comunicar com o servidor.`;
      throw new Error(detail);
    }
    return data;
  }

  // Renderização: Jobs
  function upsertJob(job) {
    const idx = state.jobs.findIndex((item) => item.id === job.id);
    if (idx >= 0) {
      const existing = state.jobs[idx];
      // Evita que respostas HTTP atrasadas (ex.: POST /api/downloads ou /cancel)
      // sobrescrevam estados mais recentes já recebidos via SSE.
      if (TERMINAL_STATUSES.has(existing.status) && !TERMINAL_STATUSES.has(job.status)) {
        return;
      }
      const existingRank = STATUS_RANK[existing.status] ?? 0;
      const incomingRank = STATUS_RANK[job.status] ?? 0;
      if (incomingRank < existingRank) {
        return;
      }
      if (
        existing.stage === "Cancelando..." &&
        !TERMINAL_STATUSES.has(job.status) &&
        job.stage !== "Cancelando..."
      ) {
        job = { ...job, stage: "Cancelando..." };
      }
      state.jobs[idx] = job;
    } else {
      state.jobs.unshift(job);
    }
    renderJobs();
  }

  function renderJobs() {
    const activeCount = state.jobs.filter((job) => ACTIVE_STATUSES.has(job.status)).length;
    jobsCount.textContent = activeCount
      ? `${state.jobs.length} • ${activeCount} ativo(s)`
      : String(state.jobs.length);
    document.getElementById("tabJobsBtn").textContent = `Fila & Histórico (${state.jobs.length})`;

    const filtered = state.jobs.filter((job) => {
      if (state.currentFilter === "active") return ACTIVE_STATUSES.has(job.status);
      if (state.currentFilter === "completed") return job.status === "completed";
      if (state.currentFilter === "failed") {
        return job.status === "failed" || job.status === "cancelled";
      }
      return true;
    });

    if (!filtered.length) {
      jobsList.innerHTML = `
        <div class="empty-state">
          <strong>Nenhum download neste filtro</strong>
          Cole uma URL do YouTube acima para iniciar uma conversão em MP3.
        </div>`;
      return;
    }

    jobsList.innerHTML = filtered
      .map((job) => {
        const isActive = ACTIVE_STATUSES.has(job.status);
        const badgeText =
          {
            queued: "Na fila",
            downloading: "Baixando",
            postprocessing: "Processando",
            completed: "Concluído",
            failed: "Falhou",
            cancelled: "Cancelado",
          }[job.status] || job.status;

        const pct = Math.max(0, Math.min(100, Math.round(job.percent || 0)));
        const speedText = formatSpeed(job.speed_bytes_per_sec);
        const etaText = job.eta_seconds != null ? formatDuration(job.eta_seconds) : null;
        const statsParts = [`${pct}%`];
        if (speedText) statsParts.push(speedText);
        if (etaText && etaText !== "—") statsParts.push(`ETA ${etaText}`);

        const progressHtml = isActive
          ? `
          <div class="progress-wrap">
            <div class="progress-track">
              <div class="progress-fill ${job.status === "postprocessing" ? "post" : ""}" style="width:${pct}%"></div>
            </div>
            <div class="progress-stats">
              <span>${escapeHtml(job.stage || "Processando...")}</span>
              <span class="mono">${escapeHtml(statsParts.join(" • "))}</span>
            </div>
          </div>`
          : "";

        const errorHtml = job.error_message
          ? `<div class="job-error-box">${escapeHtml(job.error_message)}</div>`
          : "";

        const partialHtml =
          job.failures && job.failures.length
            ? `
          <details class="partial-warn">
            <summary>${job.tracks.length} faixa(s) salva(s) • ${job.failures.length} falha(s)</summary>
            <ul>
              ${job.failures
                .map(
                  (f) =>
                    `<li><strong>${escapeHtml(f.title)}:</strong> ${escapeHtml(f.reason)}</li>`,
                )
                .join("")}
            </ul>
          </details>`
            : "";

        const firstTrack = job.tracks && job.tracks.length ? job.tracks[0] : null;
        const pathLabel = firstTrack
          ? job.tracks.length > 1
            ? `${job.tracks.length} arquivos salvos em ${state.outputDir}`
            : `${state.outputDir}/${firstTrack.relative_path}`
          : job.url;

        return `
          <article class="job-item ${isActive ? "active" : ""} ${job.status === "failed" ? "failed" : ""}">
            <div class="job-head">
              <div class="job-head-info">
                <div class="job-title">${escapeHtml(job.title)}</div>
                <div class="job-meta">
                  <span class="mini-tag mono">${escapeHtml(job.audio_quality)} kbps</span>
                  ${job.allow_playlist ? `<span class="mini-tag">Playlist</span>` : ""}
                  ${job.embed_thumbnail ? `<span class="mini-tag">Capa</span>` : ""}
                  ${job.embed_metadata ? `<span class="mini-tag">ID3</span>` : ""}
                  <span>• ${escapeHtml(formatRelativeTime(job.created_at))}</span>
                </div>
              </div>
              <span class="status-badge status-${escapeHtml(job.status)}">${escapeHtml(badgeText)}</span>
            </div>

            ${progressHtml}
            ${errorHtml}
            ${partialHtml}

            <div class="job-footer">
              <span class="path-hint" title="${escapeHtml(pathLabel)}">${escapeHtml(pathLabel)}</span>
              <div class="job-actions">
                ${
                  isActive
                    ? `<button type="button" class="btn btn-cancel btn-sm" data-action="cancel-job" data-job-id="${escapeHtml(job.id)}" ${job.stage === "Cancelando..." ? "disabled" : ""}>${job.stage === "Cancelando..." ? "Cancelando..." : "✕ Cancelar"}</button>`
                    : ""
                }
                ${
                  job.status === "completed" && firstTrack
                    ? `<button type="button" class="btn btn-secondary btn-sm" data-action="play-path" data-path="${escapeHtml(firstTrack.relative_path)}">▶ Ouvir</button>`
                    : ""
                }
                ${
                  job.status === "completed" && job.tracks && job.tracks.length > 1
                    ? `<button type="button" class="btn btn-secondary btn-sm" data-action="export-job-zip" data-job-id="${escapeHtml(job.id)}">⬇ .zip</button>`
                    : ""
                }
                ${
                  job.status === "failed" || job.status === "cancelled"
                    ? `<button type="button" class="btn btn-primary btn-sm" data-action="retry-job" data-job-id="${escapeHtml(job.id)}">↻ Tentar novamente</button>`
                    : ""
                }
                ${
                  !isActive
                    ? `<button type="button" class="icon-btn danger" title="Remover do histórico" data-action="delete-job" data-job-id="${escapeHtml(job.id)}">✕</button>`
                    : ""
                }
              </div>
            </div>
          </article>`;
      })
      .join("");
  }

  // Renderização: Biblioteca (/downloads)
  function renderFiles() {
    const query = fileSearch.value.trim().toLowerCase();
    const filtered = state.files.filter((file) => {
      if (!query) return true;
      return (
        file.title.toLowerCase().includes(query) ||
        (file.artist || "").toLowerCase().includes(query) ||
        (file.album || "").toLowerCase().includes(query) ||
        file.folder.toLowerCase().includes(query) ||
        file.filename.toLowerCase().includes(query)
      );
    });

    filesCount.textContent = String(state.files.length);
    document.getElementById("tabFilesBtn").textContent = `Biblioteca (${state.files.length})`;
    volumeStatsPill.textContent = `${state.outputDir} • ${state.files.length} MP3 • ${formatBytes(state.totalSizeBytes)}`;
    exportZipBtn.disabled = filtered.length === 0;
    exportZipBtn.title = query
      ? `Exportar ${filtered.length} MP3(s) filtrado(s) em .zip`
      : "Exportar toda a biblioteca em .zip";

    if (!filtered.length) {
      filesList.innerHTML = `
        <div class="empty-state">
          <strong>${state.files.length ? "Nenhum arquivo corresponde à busca" : "Volume de downloads vazio"}</strong>
          ${
            state.files.length
              ? "Tente outro termo de pesquisa."
              : "Os arquivos MP3 baixados aparecerão aqui e ficarão disponíveis no volume compartilhado."
          }
        </div>`;
      return;
    }

    filesList.innerHTML = filtered
      .map((file) => {
        const isCurrent =
          state.currentFile && state.currentFile.relative_path === file.relative_path;
        const isPlaying = isCurrent && !audioEl.paused;
        const downloadHref = `/api/files/${encodeRelativePath(file.relative_path)}?download=1`;
        const techMeta = [
          formatDuration(file.duration_seconds),
          file.bitrate_kbps ? `${file.bitrate_kbps}k` : null,
          formatBytes(file.size_bytes),
        ]
          .filter(Boolean)
          .join(" • ");

        return `
          <div class="file-item ${isCurrent ? "playing" : ""}">
            <button
              type="button"
              class="icon-btn play ${isPlaying ? "active" : ""}"
              data-action="play-path"
              data-path="${escapeHtml(file.relative_path)}"
              title="${isPlaying ? "Pausar" : "Ouvir"}"
            >${isPlaying ? "⏸" : "▶"}</button>
            <div class="file-info">
              <div class="file-title" title="${escapeHtml(file.title)}">${escapeHtml(file.title)}</div>
              <div class="file-sub">
                <span>${escapeHtml(file.artist || "Artista desconhecido")}</span>
                ${file.album ? `<span class="album-tag">💿 ${escapeHtml(file.album)}</span>` : ""}
                ${file.folder ? `<span class="folder-tag">📁 ${escapeHtml(file.folder)}</span>` : ""}
                <span class="mono">${escapeHtml(techMeta)}</span>
              </div>
            </div>
            <div class="file-actions">
              <button
                type="button"
                class="icon-btn"
                data-action="edit-file-metadata"
                data-path="${escapeHtml(file.relative_path)}"
                title="Editar tags ID3"
              >✎</button>
              <a class="icon-btn" href="${downloadHref}" download title="Baixar MP3">⬇</a>
              <button
                type="button"
                class="icon-btn danger"
                data-action="ask-delete-file"
                data-path="${escapeHtml(file.relative_path)}"
                title="Excluir do volume"
              >🗑</button>
            </div>
          </div>`;
      })
      .join("");
  }

  // Player de Áudio real (<audio>)
  function playByRelativePath(relativePath) {
    const file = state.files.find((item) => item.relative_path === relativePath) || {
      relative_path: relativePath,
      title: relativePath.split("/").pop().replace(/\.mp3$/i, ""),
      artist: null,
    };

    if (state.currentFile && state.currentFile.relative_path === file.relative_path) {
      if (audioEl.paused) {
        audioEl.play().catch(() => showToast("Não foi possível reproduzir o áudio.", "danger"));
      } else {
        audioEl.pause();
      }
      return;
    }

    state.currentFile = file;
    const streamUrl = `/api/files/${encodeRelativePath(file.relative_path)}`;
    audioEl.src = streamUrl;
    audioEl.load();

    playerBar.classList.add("visible");
    playerTitle.textContent = file.title;
    playerArtist.textContent = `${file.artist || "MP3"} • ${file.relative_path}`;
    playerDownloadLink.href = `${streamUrl}?download=1`;
    playerSeek.value = 0;
    playerTime.textContent = "00:00 / 00:00";

    audioEl.play().catch(() => showToast("Não foi possível iniciar a reprodução.", "danger"));
    renderFiles();
  }

  audioEl.addEventListener("play", () => {
    playerToggleBtn.textContent = "⏸";
    renderFiles();
  });

  audioEl.addEventListener("pause", () => {
    playerToggleBtn.textContent = "▶";
    renderFiles();
  });

  audioEl.addEventListener("loadedmetadata", () => {
    if (Number.isFinite(audioEl.duration)) {
      playerSeek.max = audioEl.duration;
      playerTime.textContent = `${formatDuration(audioEl.currentTime)} / ${formatDuration(audioEl.duration)}`;
    }
  });

  audioEl.addEventListener("timeupdate", () => {
    if (Number.isFinite(audioEl.duration) && audioEl.duration > 0) {
      playerSeek.max = audioEl.duration;
      playerSeek.value = audioEl.currentTime;
      playerTime.textContent = `${formatDuration(audioEl.currentTime)} / ${formatDuration(audioEl.duration)}`;
    }
  });

  audioEl.addEventListener("ended", () => {
    playerToggleBtn.textContent = "▶";
    renderFiles();
  });

  playerToggleBtn.addEventListener("click", () => {
    if (!state.currentFile) return;
    if (audioEl.paused) {
      audioEl.play().catch(() => {});
    } else {
      audioEl.pause();
    }
  });

  playerSeek.addEventListener("input", () => {
    if (Number.isFinite(audioEl.duration)) {
      audioEl.currentTime = Number(playerSeek.value);
    }
  });

  document.getElementById("playerCloseBtn").addEventListener("click", () => {
    audioEl.pause();
    audioEl.removeAttribute("src");
    audioEl.load();
    state.currentFile = null;
    playerBar.classList.remove("visible");
    renderFiles();
  });

  // Consultas à API
  async function loadHealth() {
    try {
      const data = await apiRequest("/api/health");
      state.outputDir = data.output_dir;
      destinationHint.textContent = `Destino: ${data.output_dir}`;
      setSelectedQuality(data.default_quality || "192");

      if (data.ffmpeg_available) {
        ffmpegDot.className = "dot";
        ffmpegLabel.textContent = "FFmpeg pronto";
      } else {
        ffmpegDot.className = "dot error";
        ffmpegLabel.textContent = "FFmpeg ausente";
      }
    } catch {
      ffmpegDot.className = "dot error";
      ffmpegLabel.textContent = "Servidor offline";
    }
  }

  async function loadJobs() {
    try {
      const data = await apiRequest("/api/downloads");
      state.jobs = data.jobs || [];
      renderJobs();
    } catch (err) {
      showToast(err.message, "danger");
    }
  }

  async function loadFiles() {
    try {
      const data = await apiRequest("/api/files");
      state.outputDir = data.output_dir;
      state.totalSizeBytes = data.total_size_bytes || 0;
      state.files = data.files || [];
      renderFiles();
    } catch (err) {
      showToast(err.message, "danger");
    }
  }

  // SSE em tempo real
  function connectSse() {
    if (state.eventSource) {
      state.eventSource.close();
    }

    const es = new EventSource("/api/events");
    state.eventSource = es;

    es.addEventListener("connected", () => {
      sseDot.className = "dot";
      sseLabel.textContent = "SSE conectado";
      if (state.hasConnectedOnce) {
        loadJobs();
        loadFiles();
      }
      state.hasConnectedOnce = true;
    });

    es.onopen = () => {
      sseDot.className = "dot";
      sseLabel.textContent = "SSE conectado";
    };

    es.onerror = () => {
      sseDot.className = "dot warn";
      sseLabel.textContent = "Reconectando SSE...";
    };

    es.addEventListener("job_created", (event) => {
      upsertJob(JSON.parse(event.data));
    });

    es.addEventListener("job_progress", (event) => {
      upsertJob(JSON.parse(event.data));
    });

    es.addEventListener("job_completed", (event) => {
      const job = JSON.parse(event.data);
      upsertJob(job);
      loadFiles();
      showToast(`Download concluído: ${job.title}`);
    });

    es.addEventListener("job_failed", (event) => {
      const job = JSON.parse(event.data);
      upsertJob(job);
      showToast(`Falha no download: ${job.title}`, "danger");
    });

    es.addEventListener("job_cancelled", (event) => {
      const job = JSON.parse(event.data);
      upsertJob(job);
      showToast(`Download cancelado: ${job.title}`, "warn");
    });

    es.addEventListener("job_deleted", (event) => {
      const payload = JSON.parse(event.data);
      state.jobs = state.jobs.filter((item) => item.id !== payload.id);
      renderJobs();
    });

    es.addEventListener("jobs_cleared", () => {
      state.jobs = state.jobs.filter((item) => ACTIVE_STATUSES.has(item.status));
      renderJobs();
    });

    es.addEventListener("files_changed", () => {
      loadFiles();
    });
  }

  // Formulário: Buscar, Consultar e Baixar
  async function handleSearch() {
    const rawQuery = urlInput.value.trim();
    if (!rawQuery) {
      showFormError("Informe uma URL ou um termo para buscar no YouTube.");
      return;
    }

    clearFormError();
    previewBox.classList.remove("visible");
    submitBtn.disabled = true;
    submitBtn.textContent = "Buscando...";

    try {
      const data = await apiRequest(`/api/search?q=${encodeURIComponent(rawQuery)}&limit=8`);
      searchResultsTitle.textContent = `Resultados para "${data.query}" (${data.count})`;
      searchResultsBox.classList.add("visible");

      if (!data.items || !data.items.length) {
        searchResultsList.innerHTML = `
          <div class="empty-state">
            <strong>Nenhum vídeo encontrado</strong>
            Tente outro termo de pesquisa ou cole a URL direta do YouTube.
          </div>`;
        return;
      }

      searchResultsList.innerHTML = data.items
        .map((item) => {
          const thumbHtml = item.thumbnail_url
            ? `<img class="search-thumb-img" src="${escapeHtml(item.thumbnail_url)}" alt="" loading="lazy" onerror="this.style.display='none';this.nextElementSibling.style.display='grid';" /><span class="search-thumb-fallback" style="display:none" aria-hidden="true">🎵</span>`
            : `<span class="search-thumb-fallback" aria-hidden="true">🎵</span>`;

          const viewsText = formatViewCount(item.view_count);
          const metaParts = [
            item.uploader || "Canal desconhecido",
            formatDuration(item.duration_seconds),
            viewsText,
          ].filter(Boolean);

          return `
            <div class="search-result-item">
              <div class="search-thumb">${thumbHtml}</div>
              <div class="search-item-info">
                <div class="search-item-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
                <div class="search-item-meta">${escapeHtml(metaParts.join(" • "))}</div>
              </div>
              <div class="search-item-actions">
                <a class="icon-btn" href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer" title="Abrir no YouTube">↗</a>
                <button
                  type="button"
                  class="btn btn-primary btn-sm"
                  data-action="download-search-item"
                  data-url="${escapeHtml(item.url)}"
                  data-title="${escapeHtml(item.title)}"
                >⬇ Baixar MP3</button>
              </div>
            </div>`;
        })
        .join("");
    } catch (err) {
      searchResultsBox.classList.remove("visible");
      showFormError(err.message);
    } finally {
      submitBtn.disabled = false;
      updateInputMode();
    }
  }

  async function handleInspect() {
    const rawUrl = urlInput.value.trim();
    if (!rawUrl) {
      showFormError("Informe uma URL do YouTube para consultar.");
      return;
    }
    if (!isUrlLike(rawUrl)) {
      await handleSearch();
      return;
    }

    clearFormError();
    searchResultsBox.classList.remove("visible");
    inspectBtn.disabled = true;
    inspectBtn.textContent = "Consultando...";

    try {
      const media = await apiRequest("/api/info", {
        method: "POST",
        body: JSON.stringify({
          url: rawUrl,
          allow_playlist: playlistToggle.checked,
        }),
      });

      state.previewUrl = rawUrl;
      state.previewTitle = media.title;
      previewBox.classList.add("visible");

      if (media.is_playlist) {
        previewArt.textContent = "📀";
        previewTitle.textContent = `${media.title} (Playlist)`;
        previewSub.innerHTML = [
          `<span>Canal: ${escapeHtml(media.uploader || "Desconhecido")}</span>`,
          `<span>• ${media.track_count} faixa(s)</span>`,
          `<span>• Duração total: ${escapeHtml(formatDuration(media.duration_seconds))}</span>`,
        ].join("");
        previewTracks.innerHTML = media.tracks
          .map(
            (track, index) => `
            <div class="preview-track-row">
              <span class="mono" style="color:var(--text-dim)">${String(index + 1).padStart(2, "0")}</span>
              <span>${escapeHtml(track.title)}</span>
              <span class="mono" style="color:var(--text-muted)">${escapeHtml(formatDuration(track.duration_seconds))}</span>
            </div>`,
          )
          .join("");
      } else {
        previewArt.textContent = "🎵";
        previewTitle.textContent = media.title;
        previewSub.innerHTML = [
          `<span>Canal: ${escapeHtml(media.uploader || "Desconhecido")}</span>`,
          `<span>• Duração: ${escapeHtml(formatDuration(media.duration_seconds))}</span>`,
          `<span>• Saída: MP3 ${escapeHtml(state.selectedQuality)} kbps</span>`,
        ].join("");
        previewTracks.innerHTML = "";
      }
    } catch (err) {
      previewBox.classList.remove("visible");
      showFormError(err.message);
    } finally {
      inspectBtn.disabled = false;
      inspectBtn.textContent = "Consultar";
    }
  }

  async function handleSubmitDownload() {
    const rawUrl = urlInput.value.trim();
    if (!rawUrl) {
      showFormError("Informe uma URL do YouTube para baixar.");
      return;
    }

    clearFormError();
    submitBtn.disabled = true;
    submitBtn.textContent = "Enfileirando...";

    try {
      const titleHint =
        previewBox.classList.contains("visible") && state.previewUrl === rawUrl
          ? state.previewTitle
          : null;

      const job = await apiRequest("/api/downloads", {
        method: "POST",
        body: JSON.stringify({
          url: rawUrl,
          audio_quality: state.selectedQuality,
          allow_playlist: playlistToggle.checked,
          embed_thumbnail: thumbToggle.checked,
          embed_metadata: metaToggle.checked,
          title_hint: titleHint,
        }),
      });

      upsertJob(job);
      previewBox.classList.remove("visible");
      searchResultsBox.classList.remove("visible");
      urlInput.value = "";
      clearInputBtn.classList.remove("visible");
      showToast("Download adicionado à fila");
    } catch (err) {
      showFormError(err.message);
    } finally {
      submitBtn.disabled = false;
      updateInputMode();
    }
  }

  async function handleSubmitBatch() {
    const urls = parseBatchLines(batchInput.value);
    if (!urls.length) {
      showFormError("Cole ao menos uma URL do YouTube no campo de lote.");
      return;
    }

    clearFormError();
    batchSubmitBtn.disabled = true;
    batchSubmitBtn.textContent = "Enfileirando...";

    try {
      const result = await apiRequest("/api/downloads/batch", {
        method: "POST",
        body: JSON.stringify({
          urls,
          audio_quality: state.selectedQuality,
          allow_playlist: playlistToggle.checked,
          embed_thumbnail: thumbToggle.checked,
          embed_metadata: metaToggle.checked,
        }),
      });

      (result.jobs || []).forEach((job) => upsertJob(job));

      if (result.rejected_count > 0) {
        batchInput.value = result.rejected.map((item) => item.url).join("\n");
        updateBatchCount();
        showFormError(
          `${result.created_count} download(s) enfileirado(s), mas ${result.rejected_count} URL(s) foram rejeitadas e mantidas abaixo para correção.`,
        );
        showToast(`${result.created_count} item(ns) adicionado(s) à fila`, "warn");
      } else {
        batchInput.value = "";
        updateBatchCount();
        showToast(`${result.created_count} download(s) adicionado(s) à fila`);
      }
    } catch (err) {
      showFormError(err.message);
    } finally {
      batchSubmitBtn.disabled = false;
      batchSubmitBtn.textContent = "Baixar lote";
    }
  }

  // Event Listeners
  urlInput.addEventListener("input", () => {
    clearInputBtn.classList.toggle("visible", Boolean(urlInput.value));
    clearFormError();
    updateInputMode();
  });

  urlInput.addEventListener("paste", (event) => {
    const pasted = event.clipboardData ? event.clipboardData.getData("text") : "";
    if (pasted && /\r?\n/.test(pasted.trim())) {
      event.preventDefault();
      batchInput.value = pasted.trim();
      urlInput.value = "";
      clearInputBtn.classList.remove("visible");
      setBatchMode(true);
    }
  });

  batchToggleBtn.addEventListener("click", () => {
    setBatchMode(!state.batchMode);
  });

  batchInput.addEventListener("input", () => {
    clearFormError();
    updateBatchCount();
  });

  clearBatchBtn.addEventListener("click", () => {
    batchInput.value = "";
    clearFormError();
    updateBatchCount();
    batchInput.focus();
  });

  batchSubmitBtn.addEventListener("click", handleSubmitBatch);

  clearInputBtn.addEventListener("click", () => {
    urlInput.value = "";
    clearInputBtn.classList.remove("visible");
    clearFormError();
    previewBox.classList.remove("visible");
    searchResultsBox.classList.remove("visible");
    updateInputMode();
    urlInput.focus();
  });

  document.getElementById("closeErrorBtn").addEventListener("click", clearFormError);
  document.getElementById("closePreviewBtn").addEventListener("click", () => {
    previewBox.classList.remove("visible");
  });
  document.getElementById("closeSearchBtn").addEventListener("click", () => {
    searchResultsBox.classList.remove("visible");
  });

  searchResultsList.addEventListener("click", async (event) => {
    const target = event.target.closest('[data-action="download-search-item"]');
    if (!target) return;

    const itemUrl = target.dataset.url;
    const itemTitle = target.dataset.title || null;
    target.disabled = true;
    target.textContent = "Enfileirando...";

    try {
      const job = await apiRequest("/api/downloads", {
        method: "POST",
        body: JSON.stringify({
          url: itemUrl,
          audio_quality: state.selectedQuality,
          allow_playlist: false,
          embed_thumbnail: thumbToggle.checked,
          embed_metadata: metaToggle.checked,
          title_hint: itemTitle,
        }),
      });
      upsertJob(job);
      target.textContent = "✓ Na fila";
      showToast("Download adicionado à fila");
    } catch (err) {
      target.disabled = false;
      target.textContent = "⬇ Baixar MP3";
      showToast(err.message, "danger");
    }
  });

  document.querySelectorAll("#qualityGroup button").forEach((btn) => {
    btn.addEventListener("click", () => setSelectedQuality(btn.dataset.q));
  });

  inspectBtn.addEventListener("click", handleInspect);
  document.getElementById("previewDownloadBtn").addEventListener("click", handleSubmitDownload);
  downloadForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const raw = urlInput.value.trim();
    if (!raw) {
      showFormError("Informe uma URL ou um termo para buscar no YouTube.");
      return;
    }
    if (isUrlLike(raw)) {
      handleSubmitDownload();
    } else {
      handleSearch();
    }
  });

  document.querySelectorAll("#jobFilters .filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      document
        .querySelectorAll("#jobFilters .filter-pill")
        .forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.currentFilter = btn.dataset.filter;
      renderJobs();
    });
  });

  fileSearch.addEventListener("input", renderFiles);

  document.getElementById("clearDoneBtn").addEventListener("click", async () => {
    try {
      const res = await apiRequest("/api/downloads", { method: "DELETE" });
      state.jobs = state.jobs.filter((job) => ACTIVE_STATUSES.has(job.status));
      renderJobs();
      showToast(
        res.deleted_count
          ? `${res.deleted_count} registro(s) removido(s) do histórico`
          : "Nenhum registro finalizado para limpar",
      );
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("refreshFilesBtn").addEventListener("click", async () => {
    await loadFiles();
    showToast("Lista de arquivos atualizada");
  });

  exportZipBtn.addEventListener("click", async () => {
    const query = fileSearch.value.trim().toLowerCase();
    const filtered = state.files.filter((file) => {
      if (!query) return true;
      return (
        file.title.toLowerCase().includes(query) ||
        (file.artist || "").toLowerCase().includes(query) ||
        (file.album || "").toLowerCase().includes(query) ||
        file.folder.toLowerCase().includes(query) ||
        file.filename.toLowerCase().includes(query)
      );
    });
    if (!filtered.length) return;

    exportZipBtn.disabled = true;
    exportZipBtn.textContent = "Gerando .zip...";
    try {
      if (query) {
        await downloadZipFromEndpoint(
          "/api/export/zip",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              relative_paths: filtered.map((f) => f.relative_path),
              archive_name: `busca-${query}`,
            }),
          },
          "musicdownloader-selecao.zip",
        );
      } else {
        await downloadZipFromEndpoint("/api/export/zip", {}, "musicdownloader-biblioteca.zip");
      }
      showToast("Arquivo .zip gerado com sucesso");
    } catch (err) {
      showToast(err.message, "danger");
    } finally {
      exportZipBtn.textContent = "⬇ Baixar .zip";
      renderFiles();
    }
  });

  // Event delegation para lista de jobs
  jobsList.addEventListener("click", async (event) => {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;

    if (action === "play-path") {
      playByRelativePath(target.dataset.path);
    } else if (action === "export-job-zip") {
      const job = state.jobs.find((item) => item.id === target.dataset.jobId);
      if (!job || !job.tracks || !job.tracks.length) return;
      target.disabled = true;
      target.textContent = "Gerando...";
      try {
        await downloadZipFromEndpoint(
          "/api/export/zip",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              relative_paths: job.tracks.map((t) => t.relative_path),
              archive_name: job.title,
            }),
          },
          "playlist.zip",
        );
        showToast(`Playlist exportada em .zip: ${job.title}`);
      } catch (err) {
        showToast(err.message, "danger");
      } finally {
        target.disabled = false;
        target.textContent = "⬇ .zip";
      }
    } else if (action === "cancel-job") {
      const jobId = target.dataset.jobId;
      target.disabled = true;
      target.textContent = "Cancelando...";
      try {
        const updated = await apiRequest(`/api/downloads/${encodeURIComponent(jobId)}/cancel`, {
          method: "POST",
        });
        upsertJob(updated);
      } catch (err) {
        target.disabled = false;
        target.textContent = "✕ Cancelar";
        showToast(err.message, "danger");
      }
    } else if (action === "retry-job") {
      const jobId = target.dataset.jobId;
      try {
        const retried = await apiRequest(`/api/downloads/${encodeURIComponent(jobId)}/retry`, {
          method: "POST",
        });
        upsertJob(retried);
        showToast("Download reenfileirado");
      } catch (err) {
        showToast(err.message, "danger");
      }
    } else if (action === "delete-job") {
      const jobId = target.dataset.jobId;
      try {
        await apiRequest(`/api/downloads/${encodeURIComponent(jobId)}`, { method: "DELETE" });
        state.jobs = state.jobs.filter((item) => item.id !== jobId);
        renderJobs();
      } catch (err) {
        showToast(err.message, "danger");
      }
    }
  });

  // Event delegation para biblioteca de arquivos
  filesList.addEventListener("click", (event) => {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;

    if (action === "play-path") {
      playByRelativePath(target.dataset.path);
    } else if (action === "edit-file-metadata") {
      const file = state.files.find((item) => item.relative_path === target.dataset.path);
      if (!file) return;
      state.pendingEditPath = file.relative_path;
      metadataModalPath.textContent = `${state.outputDir}/${file.relative_path}`;
      metaTitleInput.value = file.title || "";
      metaArtistInput.value = file.artist || "";
      metaAlbumInput.value = file.album || "";
      metadataModalError.textContent = "";
      metadataModalError.classList.remove("visible");
      metadataModal.classList.add("visible");
      metaTitleInput.focus();
    } else if (action === "ask-delete-file") {
      state.pendingDeletePath = target.dataset.path;
      deleteModalPath.textContent = `${state.outputDir}/${state.pendingDeletePath}`;
      deleteModal.classList.add("visible");
    }
  });

  // Modal de edição de tags ID3
  document.getElementById("cancelMetadataBtn").addEventListener("click", () => {
    state.pendingEditPath = null;
    metadataModal.classList.remove("visible");
  });

  metadataForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.pendingEditPath) return;

    const title = metaTitleInput.value.trim();
    if (!title) {
      metadataModalError.textContent = "Informe o título da faixa.";
      metadataModalError.classList.add("visible");
      metaTitleInput.focus();
      return;
    }

    metadataModalError.classList.remove("visible");
    saveMetadataBtn.disabled = true;
    saveMetadataBtn.textContent = "Salvando...";

    try {
      const updated = await apiRequest(
        `/api/files/${encodeRelativePath(state.pendingEditPath)}/metadata`,
        {
          method: "PATCH",
          body: JSON.stringify({
            title,
            artist: metaArtistInput.value.trim() || null,
            album: metaAlbumInput.value.trim() || null,
          }),
        },
      );

      if (state.currentFile && state.currentFile.relative_path === updated.relative_path) {
        state.currentFile = updated;
        playerTitle.textContent = updated.title;
        playerArtist.textContent = `${updated.artist || "MP3"} • ${updated.relative_path}`;
      }

      state.pendingEditPath = null;
      metadataModal.classList.remove("visible");
      await loadFiles();
      showToast("Tags ID3 atualizadas com sucesso");
    } catch (err) {
      metadataModalError.textContent = err.message;
      metadataModalError.classList.add("visible");
    } finally {
      saveMetadataBtn.disabled = false;
      saveMetadataBtn.textContent = "Salvar tags";
    }
  });

  // Modal de exclusão
  document.getElementById("cancelDeleteBtn").addEventListener("click", () => {
    state.pendingDeletePath = null;
    deleteModal.classList.remove("visible");
  });

  confirmDeleteBtn.addEventListener("click", async () => {
    if (!state.pendingDeletePath) return;
    const pathToDelete = state.pendingDeletePath;
    confirmDeleteBtn.disabled = true;

    try {
      await apiRequest(`/api/files/${encodeRelativePath(pathToDelete)}`, { method: "DELETE" });
      if (state.currentFile && state.currentFile.relative_path === pathToDelete) {
        audioEl.pause();
        audioEl.removeAttribute("src");
        audioEl.load();
        state.currentFile = null;
        playerBar.classList.remove("visible");
      }
      state.pendingDeletePath = null;
      deleteModal.classList.remove("visible");
      await loadFiles();
      showToast("Arquivo excluído do volume", "warn");
    } catch (err) {
      showToast(err.message, "danger");
    } finally {
      confirmDeleteBtn.disabled = false;
    }
  });

  // Abas Mobile
  document.querySelectorAll(".mobile-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".mobile-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      const isJobs = tab.dataset.tab === "jobs";
      document.getElementById("jobsPanel").classList.toggle("mobile-hidden", !isJobs);
      document.getElementById("filesPanel").classList.toggle("mobile-hidden", isJobs);
    });
  });

  // Inicialização
  async function init() {
    await Promise.all([loadHealth(), loadJobs(), loadFiles()]);
    connectSse();
  }

  init();
})();
