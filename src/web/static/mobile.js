(() => {
  "use strict";

  const stage = document.getElementById("stage");
  const slotEls = Array.from(document.querySelectorAll(".video-slot"));
  const mobileOverlay = document.getElementById("mobileOverlay");
  const overlayTitle = document.getElementById("overlayTitle");
  const overlaySubtitle = document.getElementById("overlaySubtitle");
  const btnWatchLive = document.getElementById("btnWatchLive");

  const btnResync = document.getElementById("btnResync");
  const hudTitle = document.getElementById("hudTitle");
  const hudChunk = document.getElementById("hudChunk");
  const progressFill = document.getElementById("progressFill");
  const timeLabel = document.getElementById("timeLabel");

  const btnPlay = document.getElementById("btnPlay");
  const btnMute = document.getElementById("btnMute");
  const btnRotate = document.getElementById("btnRotate");
  const btnFs = document.getElementById("btnFs");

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
  let muted = false;
  let hudTimer = null;
  let rafId = null;
  let pollTimer = null;
  let wakeLock = null;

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

  async function api(path) {
    const res = await fetch(path);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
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

  async function requestWakeLock() {
    if ("wakeLock" in navigator && !wakeLock) {
      try {
        wakeLock = await navigator.wakeLock.request("screen");
        wakeLock.addEventListener("release", () => { wakeLock = null; });
      } catch (_) {}
    }
  }

  function releaseWakeLock() {
    if (wakeLock) {
      wakeLock.release().catch(() => {});
      wakeLock = null;
    }
  }

  function resetHudTimer() {
    stage.classList.remove("hud-hidden");
    clearTimeout(hudTimer);
    if (!activeVideo().paused) {
      hudTimer = setTimeout(() => stage.classList.add("hud-hidden"), 2500);
    }
  }

  function applyRotation(nativeRot = 0) {
    const total = ((nativeRot || 0) + manualRotation) % 360;
    const el = activeVideo();
    if (total === 90 || total === 270) {
      const rect = stage.getBoundingClientRect();
      const scale = rect.height > 0 && rect.width > 0 ? Math.min(rect.width / rect.height, rect.height / rect.width) : 0.75;
      el.style.transform = `rotate(${total}deg) scale(${scale.toFixed(3)})`;
    } else {
      el.style.transform = total === 0 ? "" : `rotate(${total}deg)`;
    }
  }

  function applyAudioSettings() {
    slots.forEach((s, idx) => {
      if (idx === activeSlotIdx) {
        s.el.muted = muted;
      } else {
        s.el.muted = true;
        if (!s.el.paused) s.el.pause();
      }
    });
    btnMute.textContent = muted ? "🔇" : "🔊";
  }

  function showStandby(title, subtitle, showWatchBtn = false) {
    overlayTitle.textContent = title;
    overlaySubtitle.textContent = subtitle;
    btnWatchLive.classList.toggle("hidden", !showWatchBtn);
    mobileOverlay.classList.remove("hidden");
  }

  function hideOverlay() {
    mobileOverlay.classList.add("hidden");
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

  async function enterFullscreen() {
    const docEl = document.documentElement;
    const reqFs = docEl.requestFullscreen || docEl.webkitRequestFullscreen;
    if (reqFs) {
      try {
        await reqFs.call(docEl);
        if (screen.orientation && screen.orientation.lock) {
          screen.orientation.lock("landscape").catch(() => {});
        }
      } catch (_) {}
    }
  }

  async function toggleFullscreen() {
    const fsEl = document.fullscreenElement || document.webkitFullscreenElement;
    if (fsEl) {
      if (document.exitFullscreen) await document.exitFullscreen().catch(() => {});
      else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
      if (screen.orientation && screen.orientation.unlock) {
        try { screen.orientation.unlock(); } catch (_) {}
      }
    } else {
      await enterFullscreen();
    }
  }

  async function prepareSlot(slot, chunkIdx, startOverride = null) {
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

    const targetStart = startOverride !== null ? startOverride : chunk.start_seconds;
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
    const kept = new Set();
    const missing = [];

    for (const target of desired) {
      const match = standbySlots.find((s) => s.chunkIndex === target.idx && s.chunkId === target.chunk.id);
      if (match) kept.add(match);
      else missing.push(target);
    }

    const free = standbySlots.filter((s) => !kept.has(s));
    missing.forEach((target, i) => {
      if (free[i]) prepareSlot(free[i], target.idx);
    });
  }

  function getCurrentChunk() {
    if (!appState || !appState.queue) return null;
    const { chunks, current_index } = appState.queue;
    if (!chunks || current_index < 0 || current_index >= chunks.length) return null;
    return chunks[current_index];
  }

  function updateHudInfo() {
    const chunk = getCurrentChunk();
    if (!chunk || !appState) return;
    const vid = videoMap.get(chunk.video_id);
    hudTitle.textContent = vid ? vid.filename : chunk.video_id;
    hudChunk.textContent = `${appState.queue.current_index + 1} / ${appState.queue.total_chunks}`;
    applyRotation(vid ? vid.display_rotation : 0);
  }

  function updateProgress(el, chunk) {
    const elapsed = Math.max(0, el.currentTime - chunk.start_seconds);
    const total = Math.max(0.001, chunk.duration);
    progressFill.style.width = `${Math.min(100, (elapsed / total) * 100)}%`;
    timeLabel.textContent = `${formatTime(elapsed)} / ${formatTime(total)}`;
  }

  function startRaf() {
    stopRaf();
    const tick = () => {
      const chunk = getCurrentChunk();
      const el = activeVideo();
      if (!chunk || el.paused) {
        rafId = null;
        return;
      }
      updateProgress(el, chunk);
      if (!transitioning && el.currentTime >= chunk.end_seconds - 0.04) {
        advanceChunk();
        return;
      }
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
  }

  function stopRaf() {
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
  }

  async function activateChunk(index, startOverride = null) {
    const token = ++loadToken;
    const chunks = appState && appState.queue ? appState.queue.chunks : [];
    if (!chunks.length || index < 0 || index >= chunks.length) return;

    const chunk = chunks[index];
    transitioning = false;
    updateHudInfo();

    const matchedIdx = slots.findIndex((s) => s.chunkIndex === index && s.chunkId === chunk.id);
    if (matchedIdx !== -1 && slots[matchedIdx].ready && startOverride === null) {
      if (matchedIdx !== activeSlotIdx) {
        slots[activeSlotIdx].el.pause();
        slots[activeSlotIdx].el.classList.remove("active");
        slots[matchedIdx].el.classList.add("active");
        activeSlotIdx = matchedIdx;
      }
      applyAudioSettings();
      updateHudInfo();
      hideOverlay();
      try {
        await activeVideo().play();
      } catch (_) {
        showStandby("Canal 24/7 Ao Vivo", "Toque no botão abaixo para assistir em tela cheia.", true);
      }
      fillPreloadDeck();
      return;
    }

    const targetIdx = matchedIdx !== -1 ? matchedIdx : activeSlotIdx;
    slots[activeSlotIdx].el.pause();
    await prepareSlot(slots[targetIdx], index, startOverride);
    if (token !== loadToken) return;

    if (targetIdx !== activeSlotIdx) {
      slots[activeSlotIdx].el.classList.remove("active");
      slots[targetIdx].el.classList.add("active");
      activeSlotIdx = targetIdx;
    }

    applyAudioSettings();
    updateHudInfo();
    hideOverlay();
    try {
      await activeVideo().play();
    } catch (_) {
      showStandby("Canal 24/7 Ao Vivo", "Toque no botão abaixo para assistir em tela cheia.", true);
    }
    fillPreloadDeck();
  }

  async function advanceChunk() {
    if (transitioning || !appState) return;
    transitioning = true;
    const idx = appState.queue.current_index;
    const hasNext = idx + 1 < appState.queue.chunks.length;
    if (hasNext) {
      appState.queue.current_index = idx + 1;
      await activateChunk(idx + 1);
    } else {
      await syncToLive(false);
    }
  }

  async function syncToLive(fromUserGesture = false) {
    if (fromUserGesture) {
      unlockDeckMedia();
    }
    try {
      const res = await api("/api/live?include_state=1");
      appState = res.state;
      videoMap = new Map();
      for (const v of (appState.videos || [])) videoMap.set(v.id, v);

      if (!res.live || !res.live.active) {
        stopRaf();
        activeVideo().pause();
        showStandby(
          "Nenhuma transmissão ao vivo",
          "Inicie o Canal 24/7 no painel principal. Verificando automaticamente...",
          false
        );
        schedulePoll();
        return;
      }

      clearTimeout(pollTimer);
      const activeSlot = slots[activeSlotIdx];
      if (
        activeSlot.chunkIndex === res.live.chunk_index &&
        activeSlot.chunkId === res.live.chunk_id &&
        activeSlot.ready
      ) {
        if (Math.abs(activeVideo().currentTime - res.live.video_position) >= 2.5) {
          activeVideo().currentTime = res.live.video_position;
        }
        applyAudioSettings();
        updateHudInfo();
        hideOverlay();
        if (activeVideo().paused) {
          try {
            await activeVideo().play();
          } catch (_) {
            showStandby("Canal 24/7 Ao Vivo", "Toque no botão abaixo para assistir em tela cheia.", true);
          }
        }
        fillPreloadDeck();
        return;
      }

      await activateChunk(res.live.chunk_index, res.live.video_position);
    } catch (_) {
      showStandby("Sem conexão com o servidor", "Tentando reconectar...", false);
      schedulePoll();
    }
  }

  function schedulePoll() {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(() => syncToLive(false), 5000);
  }

  slotEls.forEach((el) => {
    el.addEventListener("timeupdate", () => {
      if (el !== activeVideo()) return;
      const chunk = getCurrentChunk();
      if (!chunk) return;
      updateProgress(el, chunk);
      if (!transitioning && el.currentTime >= chunk.end_seconds - 0.04) {
        advanceChunk();
      }
    });
    el.addEventListener("ended", () => {
      if (el === activeVideo() && !transitioning) advanceChunk();
    });
    el.addEventListener("play", () => {
      if (el !== activeVideo()) return;
      btnPlay.textContent = "⏸";
      resetHudTimer();
      startRaf();
      requestWakeLock();
    });
    el.addEventListener("pause", () => {
      if (el !== activeVideo()) return;
      btnPlay.textContent = "▶";
      clearTimeout(hudTimer);
      stopRaf();
      releaseWakeLock();
      stage.classList.remove("hud-hidden");
    });
  });

  btnWatchLive.addEventListener("click", async () => {
    unlockDeckMedia();
    await enterFullscreen();
    await syncToLive(true);
  });

  btnResync.addEventListener("click", () => syncToLive(true));
  btnPlay.addEventListener("click", () => {
    const el = activeVideo();
    if (el.paused) el.play().catch(() => {});
    else el.pause();
  });
  btnMute.addEventListener("click", () => {
    muted = !muted;
    applyAudioSettings();
  });
  btnRotate.addEventListener("click", () => {
    manualRotation = (manualRotation + 90) % 360;
    const chunk = getCurrentChunk();
    const vid = chunk ? videoMap.get(chunk.video_id) : null;
    applyRotation(vid ? vid.display_rotation : 0);
  });
  btnFs.addEventListener("click", toggleFullscreen);

  stage.addEventListener("touchstart", resetHudTimer, { passive: true });
  stage.addEventListener("mousemove", resetHudTimer);

  syncToLive(false);
})();
