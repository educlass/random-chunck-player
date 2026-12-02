(() => {
  "use strict";

  const slotEls = Array.from(document.querySelectorAll(".video-slot"));
  const playerContainer = document.getElementById("playerContainer");
  const stageOverlay = document.getElementById("stageOverlay");
  const overlayTitle = document.getElementById("overlayTitle");
  const overlaySubtitle = document.getElementById("overlaySubtitle");
  const btnOverlayAction = document.getElementById("btnOverlayAction");

  const btnLiveBadge = document.getElementById("btnLiveBadge");
  const hudChunkBadge = document.getElementById("hudChunkBadge");
  const hudFilename = document.getElementById("hudFilename");
  const rotateLabel = document.getElementById("rotateLabel");
  const chunkProgressTrack = document.getElementById("chunkProgressTrack");
  const chunkProgressFill = document.getElementById("chunkProgressFill");
  const chunkProgressThumb = document.getElementById("chunkProgressThumb");
  const seekTooltip = document.getElementById("seekTooltip");
  const chunkTimeLabel = document.getElementById("chunkTimeLabel");
  const videoTimeLabel = document.getElementById("videoTimeLabel");

  const btnPlayPause = document.getElementById("btnPlayPause");
  const btnPrevChunk = document.getElementById("btnPrevChunk");
  const btnNextChunk = document.getElementById("btnNextChunk");
  const btnBack10 = document.getElementById("btnBack10");
  const btnFwd10 = document.getElementById("btnFwd10");
  const btnMute = document.getElementById("btnMute");
  const volumeSlider = document.getElementById("volumeSlider");
  const speedSelect = document.getElementById("speedSelect");
  const btnFullscreen = document.getElementById("btnFullscreen");
  const btnRotate = document.getElementById("btnRotate");
  const btnToggleSidebar = document.getElementById("btnToggleSidebar");
  const sidebar = document.getElementById("sidebar");

  const btnAddFiles = document.getElementById("btnAddFiles");
  const btnAddFolder = document.getElementById("btnAddFolder");
  const btnServerBrowser = document.getElementById("btnServerBrowser");
  const btnAddNetwork = document.getElementById("btnAddNetwork");
  const btnClearAll = document.getElementById("btnClearAll");
  const chkRecursive = document.getElementById("chkRecursive");

  const inputMinutes = document.getElementById("inputMinutes");
  const inputSeconds = document.getElementById("inputSeconds");
  const btnGenerateQueue = document.getElementById("btnGenerateQueue");
  const btnStartLive = document.getElementById("btnStartLive");
  const btnReshuffleRemaining = document.getElementById("btnReshuffleRemaining");
  const btnResetQueue = document.getElementById("btnResetQueue");

  const fsModal = document.getElementById("fsModal");
  const btnFsClose = document.getElementById("btnFsClose");
  const btnFsUp = document.getElementById("btnFsUp");
  const fsCurrentPath = document.getElementById("fsCurrentPath");
  const fsList = document.getElementById("fsList");
  const btnFsAddFolder = document.getElementById("btnFsAddFolder");
  const btnFsAddSelected = document.getElementById("btnFsAddSelected");
  const fsSelectedCount = document.getElementById("fsSelectedCount");

  const globalChunksLabel = document.getElementById("globalChunksLabel");
  const globalRemainingLabel = document.getElementById("globalRemainingLabel");
  const globalBarFill = document.getElementById("globalBarFill");
  const videoCountBadge = document.getElementById("videoCountBadge");
  const playlistList = document.getElementById("playlistList");
  const videosList = document.getElementById("videosList");

  const slots = slotEls.map((el) => ({
    el,
    chunkIndex: -1,
    chunkId: null,
    videoId: null,
    ready: false,
    token: 0,
  }));

  let activeSlotIdx = 0;
  let appState = null;
  let videoMap = new Map();
  let loadToken = 0;
  let transitioning = false;
  let manualRotation = 0;
  let hudTimer = null;
  let isSeeking = false;
  let rafId = null;

  let masterVolume = 1.0;
  let masterMuted = false;
  let wakeLock = null;
  let fsDirPath = null;
  let fsParentPath = null;
  const fsSelectedFiles = new Set();

  async function requestWakeLock() {
    if ("wakeLock" in navigator && !wakeLock) {
      try {
        wakeLock = await navigator.wakeLock.request("screen");
        wakeLock.addEventListener("release", () => {
          wakeLock = null;
        });
      } catch (_) {}
    }
  }

  function releaseWakeLock() {
    if (wakeLock) {
      wakeLock.release().catch(() => {});
      wakeLock = null;
    }
  }

  const savedVol = localStorage.getItem("rcp_volume");
  if (savedVol !== null) {
    masterVolume = Math.min(1, Math.max(0, parseFloat(savedVol)));
    volumeSlider.value = String(masterVolume);
  }
  if (localStorage.getItem("rcp_muted") === "true") {
    masterMuted = true;
  }

  function activeVideo() {
    return slots[activeSlotIdx].el;
  }

  function formatTime(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    const mm = String(m).padStart(2, "0");
    const ss = String(r).padStart(2, "0");
    return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    return res.json();
  }

  function getVideoMap() {
    return videoMap;
  }

  function getCurrentChunk() {
    if (!appState || !appState.queue) return null;
    const { chunks, current_index } = appState.queue;
    if (!chunks || current_index < 0 || current_index >= chunks.length) return null;
    return chunks[current_index];
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabName);
    });
    document.getElementById("tabPlaylist").classList.toggle("active", tabName === "playlist");
    document.getElementById("tabVideos").classList.toggle("active", tabName === "videos");
  }

  function waitForEvent(el, eventName, timeoutMs = 4000) {
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        el.removeEventListener(eventName, finish);
        el.removeEventListener("error", finish);
        resolve();
      };
      const timer = setTimeout(finish, timeoutMs);
      el.addEventListener(eventName, finish);
      el.addEventListener("error", finish);
    });
  }

  function applyRotation(nativeRot = 0) {
    const total = ((nativeRot || 0) + manualRotation) % 360;
    rotateLabel.textContent = `${total}°`;
    const el = activeVideo();
    if (total === 90 || total === 270) {
      const rect = playerContainer.getBoundingClientRect();
      const scale = rect.height > 0 && rect.width > 0 ? Math.min(rect.width / rect.height, rect.height / rect.width) : 0.75;
      el.style.transform = `rotate(${total}deg) scale(${scale.toFixed(3)})`;
    } else {
      el.style.transform = total === 0 ? "" : `rotate(${total}deg)`;
    }
  }

  function showOverlay(title, subtitle, actionLabel = null, onAction = null) {
    overlayTitle.textContent = title;
    overlaySubtitle.textContent = subtitle;
    if (actionLabel && onAction) {
      btnOverlayAction.textContent = actionLabel;
      btnOverlayAction.classList.remove("hidden");
      btnOverlayAction.onclick = onAction;
      stageOverlay.classList.add("interactive");
    } else {
      btnOverlayAction.classList.add("hidden");
      btnOverlayAction.onclick = null;
      stageOverlay.classList.remove("interactive");
    }
    stageOverlay.classList.remove("hidden");
  }

  function hideOverlay() {
    stageOverlay.classList.add("hidden");
    stageOverlay.classList.remove("interactive");
    btnOverlayAction.classList.add("hidden");
  }

  function resetHudTimer() {
    playerContainer.classList.remove("hud-hidden");
    clearTimeout(hudTimer);
    if (!activeVideo().paused) {
      hudTimer = setTimeout(() => {
        playerContainer.classList.add("hud-hidden");
      }, 2500);
    }
  }

  function updateVolumeIcon() {
    btnMute.textContent = masterMuted || masterVolume === 0 ? "🔇" : "🔊";
  }

  function applyAudioSettingsToActive() {
    slots.forEach((s, idx) => {
      if (idx === activeSlotIdx) {
        s.el.volume = masterVolume;
        s.el.muted = masterMuted;
        s.el.playbackRate = parseFloat(speedSelect.value);
      } else {
        s.el.muted = true;
        if (!s.el.paused) s.el.pause();
      }
    });
  }

  function clearSlot(slot) {
    slot.token++;
    slot.chunkIndex = -1;
    slot.chunkId = null;
    slot.videoId = null;
    slot.ready = false;
    slot.el.pause();
    slot.el.removeAttribute("src");
    slot.el.load();
  }

  function clearDeck() {
    stopRafMonitor();
    slots.forEach(clearSlot);
  }

  async function prepareSlot(slot, chunkIdx, startOverrideSeconds = null) {
    const chunks = appState && appState.queue ? appState.queue.chunks : [];
    if (chunkIdx < 0 || chunkIdx >= chunks.length) return;
    const chunk = chunks[chunkIdx];
    const token = ++slot.token;

    slot.chunkIndex = chunkIdx;
    slot.chunkId = chunk.id;
    slot.ready = false;
    slot.el.muted = true;

    if (slot.videoId !== chunk.video_id || slot.el.readyState < 1) {
      slot.videoId = chunk.video_id;
      slot.el.src = `/api/stream/${chunk.video_id}`;
      await waitForEvent(slot.el, "loadedmetadata", 15000);
      if (token !== slot.token) return;
    }

    const targetStart = startOverrideSeconds !== null ? startOverrideSeconds : chunk.start_seconds;
    if (Math.abs(slot.el.currentTime - targetStart) > 0.05) {
      slot.el.currentTime = targetStart;
      await waitForEvent(slot.el, "seeked", 4000);
      if (token !== slot.token) return;
    }

    if (slot.el.readyState < 3) {
      await waitForEvent(slot.el, "canplay", 4000);
      if (token !== slot.token) return;
    }

    slot.ready = true;
  }

  function fillPreloadDeck() {
    if (!appState || !appState.queue || !appState.queue.chunks.length) return;
    const { chunks, current_index } = appState.queue;
    const desired = [];
    for (const offset of [1, 2]) {
      const idx = current_index + offset;
      if (idx < chunks.length) desired.push({ idx, chunk: chunks[idx] });
    }

    const standbySlots = slots.filter((_, idx) => idx !== activeSlotIdx);
    const keptSlotIndices = new Set();
    const missing = [];

    for (const target of desired) {
      const match = standbySlots.find(
        (s) => s.chunkIndex === target.idx && s.chunkId === target.chunk.id
      );
      if (match) {
        keptSlotIndices.add(match);
      } else {
        missing.push(target);
      }
    }

    const freeSlots = standbySlots.filter((s) => !keptSlotIndices.has(s));
    missing.forEach((target, i) => {
      const slot = freeSlots[i];
      if (slot) {
        prepareSlot(slot, target.idx);
      }
    });

    for (const offset of [1, 2, 3]) {
      const idx = current_index + offset;
      if (idx < chunks.length) {
        fetch(`/api/prewarm/${chunks[idx].video_id}`, { method: "POST" }).catch(() => {});
      }
    }
  }

  function updateProgressUI(el, chunk) {
    const elapsed = Math.max(0, el.currentTime - chunk.start_seconds);
    const total = Math.max(0.001, chunk.duration);
    const pct = Math.min(100, (elapsed / total) * 100);

    if (!isSeeking) {
      chunkProgressFill.style.width = `${pct}%`;
      chunkProgressThumb.style.left = `${pct}%`;
    }

    chunkTimeLabel.textContent = `${formatTime(elapsed)} / ${formatTime(total)}`;
    const vid = videoMap.get(chunk.video_id);
    videoTimeLabel.textContent = `Vídeo: ${formatTime(el.currentTime)} / ${formatTime(vid ? vid.duration : 0)}`;
  }

  function startRafMonitor() {
    stopRafMonitor();
    const tick = () => {
      const chunk = getCurrentChunk();
      const el = activeVideo();
      if (!chunk || el.paused) {
        rafId = null;
        return;
      }
      updateProgressUI(el, chunk);
      if (!transitioning && el.currentTime >= chunk.end_seconds - 0.04) {
        advanceChunk();
        return;
      }
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
  }

  function stopRafMonitor() {
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
  }

  function renderUI() {
    if (!appState) return;
    const { videos, queue, config } = appState;
    videoMap = new Map();
    for (const v of videos || []) videoMap.set(v.id, v);
    const chunk = getCurrentChunk();

    if (document.activeElement !== inputMinutes && document.activeElement !== inputSeconds) {
      const totalSec = Math.round((config.chunk_minutes || 5) * 60);
      inputMinutes.value = String(Math.floor(totalSec / 60));
      inputSeconds.value = String(totalSec % 60);
    }

    globalChunksLabel.textContent = `Blocos: ${queue.completed_chunks} / ${queue.total_chunks}`;
    globalRemainingLabel.textContent = `Restante: ${formatTime(queue.remaining_duration)}`;
    const pct = queue.total_duration > 0 ? (queue.completed_duration / queue.total_duration) * 100 : 0;
    globalBarFill.style.width = `${Math.min(100, pct).toFixed(1)}%`;

    videoCountBadge.textContent = String(videos.length);
    const isLive = Boolean(appState.live && appState.live.active);
    btnLiveBadge.classList.toggle("hidden", !isLive);
    btnStartLive.textContent = isLive ? "■ Parar Canal 24/7" : "● Canal 24/7 (Loop)";

    if (chunk) {
      const vid = videoMap.get(chunk.video_id);
      hudChunkBadge.textContent = `Bloco ${queue.current_index + 1} / ${queue.total_chunks}`;
      hudFilename.textContent = vid ? vid.filename : chunk.video_id;
      applyRotation(vid ? vid.display_rotation : 0);
    } else {
      hudChunkBadge.textContent = "Bloco 0 / 0";
      hudFilename.textContent = videos.length > 0 ? `${videos.length} vídeo(s) carregado(s)` : "Nenhum vídeo carregado";
    }

    playlistList.innerHTML = "";
    queue.chunks.forEach((c, idx) => {
      const vid = videoMap.get(c.video_id);
      const el = document.createElement("div");
      el.className = "chunk-item" + (idx === queue.current_index ? " active" : "") + (c.completed ? " completed" : "");
      el.innerHTML = `
        <div class="chunk-item-top">
          <span class="item-title">#${idx + 1} • ${vid ? vid.filename : c.video_id}</span>
          <span>${c.completed ? "✓" : ""}</span>
        </div>
        <div class="item-meta">
          <span>${formatTime(c.start_seconds)} – ${formatTime(c.end_seconds)}</span>
          <span>${formatTime(c.duration)}</span>
        </div>
      `;
      el.addEventListener("click", () => jumpToChunk(idx));
      playlistList.appendChild(el);
    });

    const activeEl = playlistList.querySelector(".chunk-item.active");
    if (activeEl) {
      activeEl.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }

    videosList.innerHTML = "";
    videos.forEach((v) => {
      const el = document.createElement("div");
      el.className = "video-item";
      const modeLabel = v.playback_mode === "direct" ? "Direto" : v.playback_mode === "remux" ? "Remux" : "Proxy";
      el.innerHTML = `
        <div class="video-item-top">
          <span class="item-title" title="${v.path}">${v.filename}</span>
          <button class="remove-btn" title="Remover vídeo">✕</button>
        </div>
        <div class="item-meta">
          <span>${v.completed_chunks}/${v.total_chunks} blocos • ${formatTime(v.watched_duration)} / ${formatTime(v.duration)}</span>
          <span class="mode-badge">${modeLabel}</span>
        </div>
      `;
      el.querySelector(".remove-btn").addEventListener("click", async (e) => {
        e.stopPropagation();
        appState = await api(`/api/videos/${v.id}`, { method: "DELETE" });
        slots.forEach((s) => {
          if (s.videoId === v.id) clearSlot(s);
        });
        renderUI();
        await activateChunk(appState.queue.current_index, false);
      });
      videosList.appendChild(el);
    });
  }

  async function activateChunk(index, autoplay = true, startOverrideSeconds = null) {
    const token = ++loadToken;
    const chunks = appState && appState.queue ? appState.queue.chunks : [];
    if (!chunks.length || index < 0 || index >= chunks.length) {
      clearDeck();
      if (appState && appState.queue.total_chunks > 0 && appState.queue.completed_chunks >= appState.queue.total_chunks) {
        showOverlay("Concluído!", "Todos os blocos de todos os vídeos foram reproduzidos.");
      } else if (appState && appState.videos && appState.videos.length > 0) {
        showOverlay(
          `${appState.videos.length} vídeo(s) carregado(s)`,
          "Defina o tamanho do bloco e clique em Gerar / Embaralhar ou Canal 24/7 para iniciar."
        );
      } else {
        showOverlay("Random Chunk Player", "Adicione vídeos ou uma pasta no painel lateral para começar.");
      }
      return;
    }

    const chunk = chunks[index];
    transitioning = false;

    const matchedIdx = slots.findIndex(
      (s) => s.chunkIndex === index && s.chunkId === chunk.id
    );

    if (matchedIdx !== -1 && slots[matchedIdx].ready && startOverrideSeconds === null) {
      if (matchedIdx !== activeSlotIdx) {
        slots[activeSlotIdx].el.pause();
        slots[activeSlotIdx].el.classList.remove("active");
        slots[matchedIdx].el.classList.add("active");
        activeSlotIdx = matchedIdx;
      }
      const vid = videoMap.get(chunk.video_id);
      applyRotation(vid ? vid.display_rotation : 0);
      applyAudioSettingsToActive();
      hideOverlay();
      if (autoplay) {
        try {
          await activeVideo().play();
        } catch (_) {
          if (appState.live && appState.live.active) {
            showOverlay("Canal 24/7 Ao Vivo", "Toque no botão abaixo para entrar na transmissão.", "▶ Entrar Ao Vivo", () => syncToLive(true, true));
          }
        }
      }
      fillPreloadDeck();
      return;
    }

    const targetIdx = matchedIdx !== -1 ? matchedIdx : activeSlotIdx;
    const vid = videoMap.get(chunk.video_id);
    if (vid && vid.playback_mode !== "direct") {
      showOverlay("Preparando vídeo...", `Convertendo ${vid.filename} (${vid.playback_mode})`);
    } else {
      hideOverlay();
    }

    slots[activeSlotIdx].el.pause();
    await prepareSlot(slots[targetIdx], index, startOverrideSeconds);
    if (token !== loadToken) return;

    if (targetIdx !== activeSlotIdx) {
      slots[activeSlotIdx].el.classList.remove("active");
      slots[targetIdx].el.classList.add("active");
      activeSlotIdx = targetIdx;
    }

    applyRotation(vid ? vid.display_rotation : 0);
    applyAudioSettingsToActive();
    hideOverlay();
    if (autoplay) {
      try {
        await activeVideo().play();
      } catch (_) {
        if (appState.live && appState.live.active) {
          showOverlay("Canal 24/7 Ao Vivo", "Toque no botão abaixo para entrar na transmissão.", "▶ Entrar Ao Vivo", () => syncToLive(true));
        }
      }
    }
    fillPreloadDeck();
  }

  function unlockDeckMedia() {
    const activeEl = activeVideo();
    if (activeEl && activeEl.paused && activeEl.readyState >= 1) {
      activeEl.play().catch(() => {});
    }
    slots.forEach((s, idx) => {
      if (idx !== activeSlotIdx && s.el.paused && s.el.readyState >= 1) {
        s.el.muted = true;
        s.el.play().then(() => s.el.pause()).catch(() => {});
      }
    });
  }

  async function syncToLive(autoplay = true, fromUserGesture = false) {
    if (fromUserGesture) {
      unlockDeckMedia();
    }
    const res = await api("/api/live?include_state=1");
    appState = res.state;
    renderUI();
    if (res.live && res.live.active) {
      const activeSlot = slots[activeSlotIdx];
      if (
        activeSlot.chunkIndex === res.live.chunk_index &&
        activeSlot.chunkId === res.live.chunk_id &&
        activeSlot.ready
      ) {
        const drift = Math.abs(activeVideo().currentTime - res.live.video_position);
        if (drift >= 2.5) {
          activeVideo().currentTime = res.live.video_position;
        }
        applyAudioSettingsToActive();
        hideOverlay();
        if (autoplay && activeVideo().paused) {
          try {
            await activeVideo().play();
          } catch (_) {
            showOverlay("Canal 24/7 Ao Vivo", "Toque no botão abaixo para entrar na transmissão.", "▶ Entrar Ao Vivo", () => syncToLive(true, true));
          }
        }
        fillPreloadDeck();
        return;
      }
      await activateChunk(res.live.chunk_index, autoplay, res.live.video_position);
    }
  }

  async function jumpToChunk(index) {
    appState = await api("/api/queue/select", {
      method: "POST",
      body: JSON.stringify({ index }),
    });
    renderUI();
    await activateChunk(index, true);
  }

  async function advanceChunk() {
    if (transitioning || !appState) return;
    transitioning = true;
    const idx = appState.queue.current_index;
    const hasNext = idx + 1 < appState.queue.chunks.length;

    appState.queue.chunks[idx].completed = true;
    appState.queue.completed_chunks = appState.queue.chunks.filter((c) => c.completed).length;
    if (hasNext) {
      appState.queue.current_index = idx + 1;
    }

    renderUI();
    if (hasNext) {
      await activateChunk(idx + 1, true);
    } else if (appState.live && appState.live.active) {
      await syncToLive(true);
      return;
    } else {
      activeVideo().pause();
      stopRafMonitor();
      showOverlay("Concluído!", "100% do tempo de todos os vídeos foi reproduzido.");
    }

    api("/api/queue/complete", {
      method: "POST",
      body: JSON.stringify({ index: idx, advance: true }),
    }).catch(() => {});
  }

  // Bind events to all 3 video slots
  slotEls.forEach((el) => {
    el.addEventListener("timeupdate", () => {
      if (el !== activeVideo()) return;
      const chunk = getCurrentChunk();
      if (!chunk) return;
      updateProgressUI(el, chunk);
      if (!transitioning && el.currentTime >= chunk.end_seconds - 0.04) {
        advanceChunk();
      }
    });

    el.addEventListener("ended", () => {
      if (el !== activeVideo()) return;
      if (!transitioning) advanceChunk();
    });

    el.addEventListener("play", () => {
      if (el !== activeVideo()) return;
      btnPlayPause.textContent = "⏸";
      resetHudTimer();
      startRafMonitor();
      requestWakeLock();
    });

    el.addEventListener("pause", () => {
      if (el !== activeVideo()) return;
      btnPlayPause.textContent = "▶";
      clearTimeout(hudTimer);
      stopRafMonitor();
      releaseWakeLock();
      playerContainer.classList.remove("hud-hidden");
    });

    el.addEventListener("click", () => {
      if (el === activeVideo()) togglePlay();
    });

    el.addEventListener("dblclick", () => {
      if (el === activeVideo()) toggleFullscreen();
    });
  });

  function seekFromEvent(e) {
    const chunk = getCurrentChunk();
    if (!chunk) return;
    const rect = chunkProgressTrack.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    const target = chunk.start_seconds + ratio * chunk.duration;
    activeVideo().currentTime = Math.min(chunk.end_seconds - 0.05, Math.max(chunk.start_seconds, target));
  }

  chunkProgressTrack.addEventListener("mousedown", (e) => {
    isSeeking = true;
    seekFromEvent(e);
  });
  window.addEventListener("mousemove", (e) => {
    if (isSeeking) seekFromEvent(e);
  });
  window.addEventListener("mouseup", () => {
    isSeeking = false;
  });
  chunkProgressTrack.addEventListener("mousemove", (e) => {
    const chunk = getCurrentChunk();
    if (!chunk) return;
    const rect = chunkProgressTrack.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    seekTooltip.textContent = formatTime(ratio * chunk.duration);
    seekTooltip.style.left = `${ratio * 100}%`;
    seekTooltip.classList.remove("hidden");
  });
  chunkProgressTrack.addEventListener("mouseleave", () => {
    seekTooltip.classList.add("hidden");
  });

  function togglePlay() {
    const el = activeVideo();
    if (el.paused) el.play().catch(() => {});
    else el.pause();
  }

  btnPlayPause.addEventListener("click", togglePlay);

  btnBack10.addEventListener("click", () => {
    const chunk = getCurrentChunk();
    if (!chunk) return;
    const el = activeVideo();
    el.currentTime = Math.max(chunk.start_seconds, el.currentTime - 10);
  });

  btnFwd10.addEventListener("click", () => {
    const chunk = getCurrentChunk();
    if (!chunk) return;
    const el = activeVideo();
    el.currentTime = Math.min(chunk.end_seconds - 0.1, el.currentTime + 10);
  });

  btnPrevChunk.addEventListener("click", () => {
    if (appState && appState.queue.current_index > 0) {
      jumpToChunk(appState.queue.current_index - 1);
    }
  });

  btnNextChunk.addEventListener("click", () => {
    if (appState && appState.queue.current_index + 1 < appState.queue.chunks.length) {
      jumpToChunk(appState.queue.current_index + 1);
    }
  });

  btnMute.addEventListener("click", () => {
    masterMuted = !masterMuted;
    localStorage.setItem("rcp_muted", String(masterMuted));
    applyAudioSettingsToActive();
    updateVolumeIcon();
  });

  volumeSlider.addEventListener("input", () => {
    masterVolume = parseFloat(volumeSlider.value);
    masterMuted = masterVolume === 0;
    localStorage.setItem("rcp_volume", String(masterVolume));
    localStorage.setItem("rcp_muted", String(masterMuted));
    applyAudioSettingsToActive();
    updateVolumeIcon();
  });

  speedSelect.addEventListener("change", () => {
    applyAudioSettingsToActive();
  });

  async function toggleFullscreen() {
    const nativeFsEl = document.fullscreenElement || document.webkitFullscreenElement;
    const isPseudo = playerContainer.classList.contains("pseudo-fullscreen");

    if (nativeFsEl || isPseudo) {
      if (nativeFsEl) {
        if (document.exitFullscreen) {
          await document.exitFullscreen().catch(() => {});
        } else if (document.webkitExitFullscreen) {
          document.webkitExitFullscreen();
        }
      }
      playerContainer.classList.remove("pseudo-fullscreen");
      if (screen.orientation && screen.orientation.unlock) {
        try { screen.orientation.unlock(); } catch (_) {}
      }
      return;
    }

    const reqFs = playerContainer.requestFullscreen || playerContainer.webkitRequestFullscreen;
    if (reqFs) {
      try {
        await reqFs.call(playerContainer);
        if (screen.orientation && screen.orientation.lock) {
          screen.orientation.lock("landscape").catch(() => {});
        }
        return;
      } catch (_) {}
    }

    const docEl = document.documentElement;
    const docReqFs = docEl.requestFullscreen || docEl.webkitRequestFullscreen;
    if (docReqFs) {
      try {
        await docReqFs.call(docEl);
        playerContainer.classList.add("pseudo-fullscreen");
        sidebar.classList.add("collapsed");
        return;
      } catch (_) {}
    }

    playerContainer.classList.add("pseudo-fullscreen");
    sidebar.classList.add("collapsed");
  }
  btnFullscreen.addEventListener("click", toggleFullscreen);

  btnRotate.addEventListener("click", () => {
    manualRotation = (manualRotation + 90) % 360;
    const chunk = getCurrentChunk();
    const vid = chunk ? videoMap.get(chunk.video_id) : null;
    applyRotation(vid ? vid.display_rotation : 0);
  });

  btnToggleSidebar.addEventListener("click", () => {
    sidebar.classList.toggle("collapsed");
  });

  playerContainer.addEventListener("mousemove", resetHudTimer);
  playerContainer.addEventListener("touchstart", resetHudTimer, { passive: true });

  function handleVideosAdded(res) {
    if (!res || !res.state) return;
    appState = res.state;
    renderUI();
    if (res.errors && res.errors.length > 0) {
      console.error("Video probe errors:", res.errors);
      showOverlay(
        "Erro ao carregar vídeo(s)",
        res.errors[0].error || "Falha ao inspecionar arquivo com ffprobe."
      );
      return;
    }
    if (res.added === 0 && appState.videos.length === 0) {
      showOverlay(
        "Nenhum vídeo encontrado",
        "Verifique se a pasta contém arquivos de vídeo suportados e se 'Incluir subpastas' está marcado."
      );
      return;
    }
    if (appState.queue.total_chunks === 0 && appState.videos.length > 0) {
      switchTab("videos");
      showOverlay(
        `${appState.videos.length} vídeo(s) carregado(s)`,
        "Defina o tamanho do bloco e clique em Gerar / Embaralhar ou Canal 24/7 para iniciar."
      );
    }
  }

  function hasLocalDisplay() {
    return Boolean(appState && appState.server && appState.server.has_display);
  }

  async function openFsModal(path = null) {
    fsSelectedFiles.clear();
    fsSelectedCount.textContent = "0";
    fsModal.classList.remove("hidden");
    await loadFsDir(path);
  }

  async function loadFsDir(path = null) {
    const q = path ? `?path=${encodeURIComponent(path)}` : "";
    const data = await api(`/api/fs/list${q}`);
    fsDirPath = data.path;
    fsParentPath = data.parent;
    fsCurrentPath.textContent = data.path;
    btnFsUp.disabled = !data.parent;
    fsList.innerHTML = "";

    data.dirs.forEach((d) => {
      const el = document.createElement("div");
      el.className = "fs-entry";
      el.textContent = `📁 ${d.name}`;
      el.addEventListener("click", () => loadFsDir(d.path));
      fsList.appendChild(el);
    });

    data.files.forEach((f) => {
      const el = document.createElement("div");
      el.className = "fs-entry";
      el.textContent = `🎬 ${f.name}`;
      el.addEventListener("click", () => {
        if (fsSelectedFiles.has(f.path)) {
          fsSelectedFiles.delete(f.path);
          el.classList.remove("selected");
        } else {
          fsSelectedFiles.add(f.path);
          el.classList.add("selected");
        }
        fsSelectedCount.textContent = String(fsSelectedFiles.size);
      });
      fsList.appendChild(el);
    });
  }

  btnFsClose.addEventListener("click", () => fsModal.classList.add("hidden"));
  btnFsUp.addEventListener("click", () => {
    if (fsParentPath) loadFsDir(fsParentPath);
  });
  btnFsAddFolder.addEventListener("click", async () => {
    if (!fsDirPath) return;
    fsModal.classList.add("hidden");
    try {
      handleVideosAdded(
        await api("/api/videos/add", {
          method: "POST",
          body: JSON.stringify({ paths: [fsDirPath], recursive: chkRecursive.checked }),
        })
      );
    } catch (err) {
      showOverlay("Erro ao adicionar pasta", err.message);
    }
  });
  btnFsAddSelected.addEventListener("click", async () => {
    if (!fsSelectedFiles.size) return;
    fsModal.classList.add("hidden");
    try {
      handleVideosAdded(
        await api("/api/videos/add", {
          method: "POST",
          body: JSON.stringify({ paths: Array.from(fsSelectedFiles), recursive: false }),
        })
      );
    } catch (err) {
      showOverlay("Erro ao adicionar vídeos", err.message);
    }
  });

  btnServerBrowser.addEventListener("click", () => openFsModal());

  btnAddFiles.addEventListener("click", async () => {
    if (!hasLocalDisplay()) {
      openFsModal();
      return;
    }
    handleVideosAdded(await api("/api/dialogs/files", { method: "POST" }));
  });

  btnAddFolder.addEventListener("click", async () => {
    if (!hasLocalDisplay()) {
      openFsModal();
      return;
    }
    handleVideosAdded(
      await api("/api/dialogs/folder", {
        method: "POST",
        body: JSON.stringify({ recursive: chkRecursive.checked }),
      })
    );
  });

  btnAddNetwork.addEventListener("click", async () => {
    if (!hasLocalDisplay()) {
      openFsModal();
      return;
    }
    handleVideosAdded(
      await api("/api/dialogs/network", {
        method: "POST",
        body: JSON.stringify({ recursive: chkRecursive.checked }),
      })
    );
  });

  btnClearAll.addEventListener("click", async () => {
    appState = await api("/api/videos/clear", { method: "POST" });
    clearDeck();
    renderUI();
    await activateChunk(-1, false);
  });

  function getConfiguredMinutes() {
    const mins = parseFloat(inputMinutes.value) || 0;
    const secs = parseFloat(inputSeconds.value) || 0;
    return Math.max(0.05, mins + secs / 60);
  }

  btnGenerateQueue.addEventListener("click", async () => {
    try {
      appState = await api("/api/queue/generate", {
        method: "POST",
        body: JSON.stringify({ chunk_minutes: getConfiguredMinutes() }),
      });
      clearDeck();
      switchTab("playlist");
      renderUI();
      await activateChunk(0, true);
    } catch (err) {
      showOverlay("Erro ao gerar fila", err.message);
    }
  });

  btnStartLive.addEventListener("click", async () => {
    try {
      if (appState && appState.live && appState.live.active) {
        appState = await api("/api/live/stop", { method: "POST" });
        renderUI();
        return;
      }
      unlockDeckMedia();
      const res = await api("/api/live/start", {
        method: "POST",
        body: JSON.stringify({ chunk_minutes: getConfiguredMinutes(), loop_forever: true }),
      });
      appState = res.state;
      clearDeck();
      switchTab("playlist");
      renderUI();
      if (res.live && res.live.active) {
        await activateChunk(res.live.chunk_index, true, res.live.video_position);
      }
    } catch (err) {
      showOverlay("Erro ao iniciar Canal 24/7", err.message);
    }
  });

  btnLiveBadge.addEventListener("click", () => syncToLive(true, true));

  document.querySelectorAll(".pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      const m = parseFloat(pill.dataset.min);
      const totalSec = Math.round(m * 60);
      inputMinutes.value = String(Math.floor(totalSec / 60));
      inputSeconds.value = String(totalSec % 60);
    });
  });

  btnReshuffleRemaining.addEventListener("click", async () => {
    appState = await api("/api/queue/reshuffle-remaining", {
      method: "POST",
      body: JSON.stringify({}),
    });
    renderUI();
    fillPreloadDeck();
  });

  btnResetQueue.addEventListener("click", async () => {
    appState = await api("/api/queue/reset", {
      method: "POST",
      body: JSON.stringify({}),
    });
    clearDeck();
    switchTab("playlist");
    renderUI();
    await activateChunk(0, true);
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  window.addEventListener("keydown", (e) => {
    const tag = document.activeElement ? document.activeElement.tagName : "";
    if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;

    switch (e.code) {
      case "Space":
        e.preventDefault();
        togglePlay();
        break;
      case "ArrowLeft":
        e.preventDefault();
        btnBack10.click();
        break;
      case "ArrowRight":
        e.preventDefault();
        btnFwd10.click();
        break;
      case "ArrowUp":
        e.preventDefault();
        masterVolume = Math.min(1, masterVolume + 0.05);
        volumeSlider.value = String(masterVolume);
        applyAudioSettingsToActive();
        updateVolumeIcon();
        break;
      case "ArrowDown":
        e.preventDefault();
        masterVolume = Math.max(0, masterVolume - 0.05);
        volumeSlider.value = String(masterVolume);
        applyAudioSettingsToActive();
        updateVolumeIcon();
        break;
      case "KeyM":
        btnMute.click();
        break;
      case "KeyF":
        toggleFullscreen();
        break;
      case "KeyN":
        btnNextChunk.click();
        break;
      case "KeyP":
        btnPrevChunk.click();
        break;
      case "KeyB":
        btnToggleSidebar.click();
        break;
    }
  });

  (async () => {
    updateVolumeIcon();
    appState = await api("/api/state");
    renderUI();
    if (appState.live && appState.live.active) {
      await syncToLive(true);
    } else {
      await activateChunk(appState.queue.current_index, false);
    }
  })();
})();
