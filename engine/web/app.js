(function () {
  "use strict";

  const INPUT_WIRE_MAGIC = 1230262349;
  const INPUT_FLAG_FOCUS_LOST = 1;

  const dom = {
    canvas: document.getElementById("viewport"),
    pinOverlay: document.getElementById("pin-overlay"),
    sceneName: document.getElementById("scene-name"),
    connPill: document.getElementById("conn-pill"),
    connLabel: document.getElementById("conn-label"),
    tickVal: document.getElementById("tick-val"),
    digestVal: document.getElementById("digest-val"),
    modeVal: document.getElementById("mode-val"),
    btnPinMode: document.getElementById("btn-pin-mode"),
    btnDrawer: document.getElementById("btn-drawer"),
    pinCountBadge: document.getElementById("pin-count-badge"),
    pinBanner: document.getElementById("pin-mode-banner"),
    btnCancelPinMode: document.getElementById("btn-cancel-pin-mode"),
    gameHudPill: document.getElementById("game-hud-pill"),
    btnPlayPause: document.getElementById("btn-play-pause"),
    btnStep: document.getElementById("btn-step"),
    btnReset: document.getElementById("btn-reset"),
    scrubber: document.getElementById("timeline-scrubber"),
    scrubberCur: document.getElementById("scrubber-cur"),
    scrubberMax: document.getElementById("scrubber-max"),
    pinDrawer: document.getElementById("pin-drawer"),
    btnCloseDrawer: document.getElementById("btn-close-drawer"),
    manifestMeta: document.getElementById("manifest-meta"),
    pinComposer: document.getElementById("pin-composer"),
    pickModeTag: document.getElementById("pick-mode-tag"),
    pickTickLabel: document.getElementById("pick-tick-label"),
    pickEntity: document.getElementById("pick-entity"),
    pickPart: document.getElementById("pick-part"),
    pickSeamRow: document.getElementById("pick-seam-row"),
    pickSeam: document.getElementById("pick-seam"),
    pickWorld: document.getElementById("pick-world"),
    pinNoteInput: document.getElementById("pin-note-input"),
    composerError: document.getElementById("composer-error"),
    btnCancelCompose: document.getElementById("btn-cancel-compose"),
    btnSubmitPin: document.getElementById("btn-submit-pin"),
    pinList: document.getElementById("pin-list"),
    authModal: document.getElementById("auth-error-modal"),
    authText: document.getElementById("auth-error-text"),
  };

  const state = {
    renderer: null,
    ws: null,
    connected: false,
    paused: false,
    readOnly: false,
    pinMode: false,
    drawerOpen: false,
    filter: "all",
    tick: 0,
    seq: 0,
    maxRecordedTick: 0,
    digest: "00000000",
    hud: "",
    lastHudFetchMs: 0,
    manifestRev: 0,
    pins: [],
    lastPacket: null,
    pendingPick: null,
    meshShas: new Map(),
    inputSeq: 0,
    keys: { left: false, right: false, up: false, down: false, jump: false },
    reconnectTimer: null,
  };

  window.__MIST_DEBUG__ = {
    connected: false,
    webglOk: false,
    tick: 0,
    seq: 0,
    framesRendered: 0,
    meshesLoaded: 0,
    instancesDrawn: 0,
    pinCount: 0,
    hud: "",
    lastError: "",
  };

  function syncDebug() {
    window.__MIST_DEBUG__.connected = state.connected;
    window.__MIST_DEBUG__.tick = state.tick;
    window.__MIST_DEBUG__.seq = state.seq;
    window.__MIST_DEBUG__.hud = state.hud;
    window.__MIST_DEBUG__.meshesLoaded = state.renderer ? state.renderer.meshes.size : 0;
    window.__MIST_DEBUG__.framesRendered = state.renderer ? state.renderer.framesRendered : 0;
    window.__MIST_DEBUG__.instancesDrawn = state.renderer ? state.renderer.lastInstancesDrawn : 0;
    window.__MIST_DEBUG__.pinCount = state.pins.length;
  }

  function setConnStatus(cls, text) {
    dom.connPill.className = "status-pill " + cls;
    dom.connLabel.textContent = text;
  }

  function updatePlaybackUi() {
    dom.tickVal.textContent = String(state.tick);
    dom.digestVal.textContent = state.digest.slice(0, 8) || "00000000";
    dom.btnPlayPause.textContent = state.paused ? "Resume" : "Pause";
    dom.modeVal.textContent = state.readOnly ? "Read-Only" : (state.paused ? "Paused" : "Live");
    if (state.connected) {
      setConnStatus(state.paused ? "status-paused" : "status-live", state.paused ? "Paused" : "Live 60 Hz");
    }
    const maxT = Math.max(state.maxRecordedTick, state.tick);
    dom.scrubber.max = String(maxT);
    dom.scrubber.value = String(state.tick);
    dom.scrubberCur.textContent = String(state.tick);
    dom.scrubberMax.textContent = String(maxT);
  }

  function extractHashToken() {
    const hash = window.location.hash || "";
    const prefix = "#token=";
    if (!hash.startsWith(prefix)) {
      return "";
    }
    const raw = hash.slice(prefix.length);
    const amp = raw.indexOf("&");
    const tok = amp >= 0 ? raw.slice(0, amp) : raw;
    try {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    } catch (_err) {
    }
    return tok;
  }

  async function apiFetch(path, opts) {
    const res = await fetch(path, Object.assign({ credentials: "same-origin" }, opts || {}));
    return res;
  }

  async function bootstrapSession() {
    const token = extractHashToken();
    if (token) {
      const res = await apiFetch("/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: token }),
      });
      if (!res.ok) {
        dom.authModal.classList.remove("hidden");
        dom.authText.textContent = "Launch token was rejected (" + res.status + "). Re-open the current mist play URL.";
        window.__MIST_DEBUG__.lastError = "session_rejected_" + res.status;
        return false;
      }
      const data = await res.json();
      state.readOnly = Boolean(data.read_only);
    }
    const stRes = await apiFetch("/api/state");
    if (stRes.status === 401 || stRes.status === 403) {
      dom.authModal.classList.remove("hidden");
      window.__MIST_DEBUG__.lastError = "state_auth_" + stRes.status;
      return false;
    }
    if (!stRes.ok) {
      throw new Error("Failed to load /api/state: " + stRes.status);
    }
    const st = await stRes.json();
    dom.authModal.classList.add("hidden");
    state.tick = st.tick || 0;
    state.seq = st.seq || 0;
    state.paused = Boolean(st.paused);
    state.readOnly = Boolean(st.read_only);
    state.maxRecordedTick = st.max_recorded_tick || 0;
    state.digest = st.tick_digest_64 || "";
    applyHudText(st.hud || "");
    dom.sceneName.textContent = st.scene_name || "Mist Scene";
    updatePlaybackUi();
    await loadMeshes(st.meshes || []);
    await refreshPins();
    return true;
  }

  function applyHudText(txt) {
    state.hud = txt || "";
    if (!dom.gameHudPill) {
      return;
    }
    if (!state.hud) {
      dom.gameHudPill.classList.add("hidden");
      dom.gameHudPill.textContent = "";
      dom.gameHudPill.classList.remove("hud-win", "hud-fail");
      return;
    }
    dom.gameHudPill.textContent = state.hud;
    dom.gameHudPill.classList.remove("hidden");
    dom.gameHudPill.classList.toggle("hud-win", state.hud.indexOf("Victory") === 0);
    dom.gameHudPill.classList.toggle("hud-fail", state.hud.indexOf("Fell") === 0);
  }

  async function pollHudState() {
    try {
      const stRes = await apiFetch("/api/state");
      if (!stRes.ok) {
        return;
      }
      const st = await stRes.json();
      if (st && typeof st.hud === "string") {
        applyHudText(st.hud);
      }
      if (st && typeof st.tick_digest_64 === "string" && st.tick_digest_64) {
        state.digest = st.tick_digest_64;
      }
      syncDebug();
    } catch (_err) {
    }
  }

  async function loadMeshes(meshList) {
    for (let i = 0; i < meshList.length; i++) {
      const item = meshList[i];
      if (!item || !item.mesh_sha256) {
        continue;
      }
      if (state.meshShas.get(item.model_id) === item.mesh_sha256) {
        continue;
      }
      const res = await apiFetch("/api/meshes/" + encodeURIComponent(item.mesh_sha256));
      if (!res.ok) {
        throw new Error("Failed to fetch mesh " + item.model_id + ": " + res.status);
      }
      const buf = await res.arrayBuffer();
      if (state.renderer) {
        state.renderer.uploadMeshBlob(item.model_id, buf);
      }
      state.meshShas.set(item.model_id, item.mesh_sha256);
    }
    syncDebug();
  }

  async function refreshPins() {
    const res = await apiFetch("/api/pins");
    if (!res.ok) {
      return;
    }
    const data = await res.json();
    state.manifestRev = data.manifest_rev || 0;
    state.pins = Array.isArray(data.pins) ? data.pins : [];
    dom.pinCountBadge.textContent = String(state.pins.length);
    dom.manifestMeta.textContent = "Revision " + state.manifestRev + " · " + state.pins.length + " pin" + (state.pins.length === 1 ? "" : "s");
    renderPinList();
    syncDebug();
  }

  function artifactBasename(p) {
    if (!p) {
      return "";
    }
    const idx = p.lastIndexOf("/");
    return idx >= 0 ? p.slice(idx + 1) : p;
  }

  function renderPinList() {
    dom.pinList.textContent = "";
    const filtered = state.pins.filter(function (pin) {
      if (state.filter === "all") {
        return true;
      }
      return pin.status === state.filter;
    });
    if (filtered.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = state.pins.length === 0
        ? "No Review Pins yet. Click Drop Pin and select any surface in the 3D scene."
        : "No pins match this filter.";
      dom.pinList.appendChild(empty);
      return;
    }
    for (let i = filtered.length - 1; i >= 0; i--) {
      const pin = filtered[i];
      const card = document.createElement("article");
      card.className = "pin-card";

      const head = document.createElement("div");
      head.className = "pin-card-head";
      const idEl = document.createElement("span");
      idEl.className = "pin-card-id";
      const tk = pin.playback ? (" · tick " + pin.playback.tick) : "";
      idEl.textContent = pin.id + tk;
      const badge = document.createElement("span");
      badge.className = "pin-badge " + (pin.status === "resolved" ? "pin-badge-resolved" : "pin-badge-open");
      badge.textContent = pin.status;
      head.appendChild(idEl);
      head.appendChild(badge);
      card.appendChild(head);

      const tgt = document.createElement("div");
      tgt.className = "pin-card-target";
      const ent = pin.target && pin.target.entity ? pin.target.entity : "(view)";
      const prt = pin.target && pin.target.part ? (" · " + pin.target.part) : "";
      tgt.textContent = ent + prt;
      card.appendChild(tgt);

      const note = document.createElement("p");
      note.className = "pin-card-note";
      note.textContent = pin.note || "(no note)";
      card.appendChild(note);

      if (pin.resolution && pin.resolution.reply) {
        const rep = document.createElement("div");
        rep.className = "pin-card-reply";
        const rstat = pin.resolution.replay_status ? ("[" + pin.resolution.replay_status + "] ") : "";
        rep.textContent = rstat + pin.resolution.reply;
        card.appendChild(rep);
      }

      const beforeName = artifactBasename(pin.before_screenshot);
      const afterName = pin.resolution ? artifactBasename(pin.resolution.after_screenshot) : "";
      if (beforeName || afterName) {
        const thumbs = document.createElement("div");
        thumbs.className = "pin-thumbs";
        if (beforeName) {
          const bBox = document.createElement("div");
          bBox.className = "pin-thumb-box";
          const bLab = document.createElement("span");
          bLab.className = "pin-thumb-label";
          bLab.textContent = "Before";
          const bImg = document.createElement("img");
          bImg.className = "pin-thumb-img";
          bImg.alt = pin.id + " before";
          bImg.src = "/api/pins/artifacts/" + encodeURIComponent(beforeName);
          bBox.appendChild(bLab);
          bBox.appendChild(bImg);
          thumbs.appendChild(bBox);
        }
        if (afterName) {
          const aBox = document.createElement("div");
          aBox.className = "pin-thumb-box";
          const aLab = document.createElement("span");
          aLab.className = "pin-thumb-label";
          aLab.textContent = "After";
          const aImg = document.createElement("img");
          aImg.className = "pin-thumb-img";
          aImg.alt = pin.id + " after";
          aImg.src = "/api/pins/artifacts/" + encodeURIComponent(afterName);
          aBox.appendChild(aLab);
          aBox.appendChild(aImg);
          thumbs.appendChild(aBox);
        }
        card.appendChild(thumbs);
      }
      dom.pinList.appendChild(card);
    }
  }

  function renderPinOverlayMarkers() {
    dom.pinOverlay.textContent = "";
    if (!state.renderer || !state.lastPacket || !state.lastPacket.pins.length) {
      return;
    }
    const anchors = state.lastPacket.pins;
    for (let i = 0; i < anchors.length; i++) {
      const a = anchors[i];
      const pt = state.renderer.projectWorldPoint(a.pos);
      if (!pt) {
        continue;
      }
      const btn = document.createElement("button");
      const isResolved = a.mode >= 10;
      btn.type = "button";
      btn.className = "pin-marker" + (isResolved ? " resolved" : "");
      btn.style.left = pt.x.toFixed(1) + "px";
      btn.style.top = pt.y.toFixed(1) + "px";
      const dot = document.createElement("span");
      dot.className = "pin-marker-dot";
      const txt = document.createElement("span");
      txt.textContent = "#" + a.pinIndex;
      btn.appendChild(dot);
      btn.appendChild(txt);
      btn.addEventListener("click", function () {
        setDrawerOpen(true);
      });
      dom.pinOverlay.appendChild(btn);
    }
  }

  function sendInputWire(flags) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) {
      return;
    }
    const buf = new ArrayBuffer(16);
    const dv = new DataView(buf);
    state.inputSeq = (state.inputSeq + 1) >>> 0;
    let mx = 0;
    let mz = 0;
    let btns = 0;
    if ((flags & INPUT_FLAG_FOCUS_LOST) === 0) {
      if (state.keys.right) {
        mx += 1000;
      }
      if (state.keys.left) {
        mx -= 1000;
      }
      if (state.keys.down) {
        mz += 1000;
      }
      if (state.keys.up) {
        mz -= 1000;
      }
      if (state.keys.jump) {
        btns |= 1;
      }
    }
    dv.setUint32(0, INPUT_WIRE_MAGIC, true);
    dv.setUint32(4, state.inputSeq, true);
    dv.setInt16(8, mx, true);
    dv.setInt16(10, mz, true);
    dv.setUint16(12, btns, true);
    dv.setUint16(14, flags & 65535, true);
    state.ws.send(buf);
  }

  function connectWs() {
    if (state.reconnectTimer) {
      clearTimeout(state.reconnectTimer);
      state.reconnectTimer = null;
    }
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = proto + "//" + window.location.host + "/ws";
    const ws = new WebSocket(wsUrl);
    ws.binaryType = "arraybuffer";
    state.ws = ws;

    ws.addEventListener("open", function () {
      state.connected = true;
      updatePlaybackUi();
      syncDebug();
    });

    ws.addEventListener("message", function (ev) {
      if (!(ev.data instanceof ArrayBuffer)) {
        return;
      }
      const pkt = window.MistRender.parseRenderPacket(ev.data);
      if (!pkt) {
        return;
      }
      state.lastPacket = pkt;
      state.tick = pkt.tick;
      state.seq = pkt.seq;
      if (pkt.tick > state.maxRecordedTick) {
        state.maxRecordedTick = pkt.tick;
      }
      if (state.renderer) {
        state.renderer.renderPacket(pkt);
      }
      renderPinOverlayMarkers();
      updatePlaybackUi();
      const nowMs = Date.now();
      if (nowMs - state.lastHudFetchMs >= 300) {
        state.lastHudFetchMs = nowMs;
        pollHudState();
      }
      syncDebug();
    });

    ws.addEventListener("close", function () {
      state.connected = false;
      setConnStatus("status-error", "Reconnecting");
      syncDebug();
      state.reconnectTimer = setTimeout(connectWs, 800);
    });
  }

  async function sendPlayControl(body) {
    const res = await apiFetch("/api/play/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      return;
    }
    const data = await res.json();
    state.tick = data.tick || 0;
    state.paused = Boolean(data.paused);
    state.maxRecordedTick = data.max_recorded_tick || state.maxRecordedTick;
    state.digest = data.tick_digest_64 || state.digest;
    updatePlaybackUi();
    pollHudState();
  }

  function setPinMode(on) {
    state.pinMode = Boolean(on);
    dom.btnPinMode.classList.toggle("active", state.pinMode);
    dom.btnPinMode.setAttribute("aria-pressed", state.pinMode ? "true" : "false");
    dom.canvas.classList.toggle("pin-cursor", state.pinMode);
    dom.pinBanner.classList.toggle("hidden", !state.pinMode);
    if (state.pinMode && !state.paused) {
      sendPlayControl({ action: "pause" });
    }
  }

  function setDrawerOpen(open) {
    state.drawerOpen = Boolean(open);
    dom.pinDrawer.classList.toggle("hidden", !state.drawerOpen);
    dom.btnDrawer.setAttribute("aria-expanded", state.drawerOpen ? "true" : "false");
    if (state.drawerOpen) {
      refreshPins();
    }
  }

  async function handleViewportClick(ev) {
    if (!state.pinMode) {
      return;
    }
    const rect = dom.canvas.getBoundingClientRect();
    const uvX = Math.min(1, Math.max(0, (ev.clientX - rect.left) / Math.max(1, rect.width)));
    const uvY = Math.min(1, Math.max(0, (ev.clientY - rect.top) / Math.max(1, rect.height)));
    const vw = Math.max(16, Math.round(rect.width));
    const vh = Math.max(16, Math.round(rect.height));

    const res = await apiFetch("/api/pick", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uv_x: uvX, uv_y: uvY, viewport_w: vw, viewport_h: vh }),
    });
    if (!res.ok) {
      return;
    }
    const pick = await res.json();
    state.pendingPick = { uvX: uvX, uvY: uvY, vw: vw, vh: vh, pick: pick };
    dom.pickModeTag.textContent = pick.mode || "scene";
    dom.pickTickLabel.textContent = "tick " + (pick.tick || state.tick);
    dom.pickEntity.textContent = pick.hit ? (pick.entity || "—") : "(empty sky)";
    dom.pickPart.textContent = pick.hit ? (pick.part || "—") : "view pin";
    if (pick.seam_runner_up) {
      dom.pickSeamRow.classList.remove("hidden");
      dom.pickSeam.textContent = pick.seam_runner_up;
    } else {
      dom.pickSeamRow.classList.add("hidden");
    }
    const wp = pick.world_pos || [0, 0, 0];
    dom.pickWorld.textContent = wp[0].toFixed(2) + ", " + wp[1].toFixed(2) + ", " + wp[2].toFixed(2);
    dom.composerError.classList.add("hidden");
    dom.pinComposer.classList.remove("hidden");
    setDrawerOpen(true);
    dom.pinNoteInput.focus();
  }

  async function submitPendingPin() {
    if (!state.pendingPick) {
      return;
    }
    if (state.readOnly) {
      dom.composerError.textContent = "Read-only mode: launch via bin/mist play to write pins.";
      dom.composerError.classList.remove("hidden");
      return;
    }
    const note = dom.pinNoteInput.value.trim();
    const key = "ui_" + Date.now() + "_" + Math.floor(Math.random() * 100000);
    dom.btnSubmitPin.disabled = true;
    try {
      const res = await apiFetch("/api/pins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          uv_x: state.pendingPick.uvX,
          uv_y: state.pendingPick.uvY,
          viewport_w: state.pendingPick.vw,
          viewport_h: state.pendingPick.vh,
          note: note,
          expected_rev: state.manifestRev,
          idempotency_key: key,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        dom.composerError.textContent = "Pin write failed: " + (data.error || res.status);
        dom.composerError.classList.remove("hidden");
        return;
      }
      dom.pinNoteInput.value = "";
      dom.pinComposer.classList.add("hidden");
      state.pendingPick = null;
      setPinMode(false);
      await refreshPins();
    } finally {
      dom.btnSubmitPin.disabled = false;
    }
  }

  function bindInputs() {
    function mapCode(code) {
      if (code === "KeyA" || code === "ArrowLeft") return "left";
      if (code === "KeyD" || code === "ArrowRight") return "right";
      if (code === "KeyW" || code === "ArrowUp") return "up";
      if (code === "KeyS" || code === "ArrowDown") return "down";
      if (code === "Space") return "jump";
      return "";
    }

    window.addEventListener("keydown", function (ev) {
      if (document.activeElement && (document.activeElement.tagName === "TEXTAREA" || document.activeElement.tagName === "INPUT")) {
        return;
      }
      if (ev.code === "KeyP") {
        sendPlayControl({ action: state.paused ? "resume" : "pause" });
        return;
      }
      const k = mapCode(ev.code);
      if (k) {
        ev.preventDefault();
        if (!state.keys[k]) {
          state.keys[k] = true;
          sendInputWire(0);
        }
      }
    });

    window.addEventListener("keyup", function (ev) {
      const k = mapCode(ev.code);
      if (k && state.keys[k]) {
        state.keys[k] = false;
        sendInputWire(0);
      }
    });

    function clearInputsOnBlur() {
      state.keys.left = false;
      state.keys.right = false;
      state.keys.up = false;
      state.keys.down = false;
      state.keys.jump = false;
      sendInputWire(INPUT_FLAG_FOCUS_LOST);
    }

    window.addEventListener("blur", clearInputsOnBlur);
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) {
        clearInputsOnBlur();
      }
    });

    const touchBtns = document.querySelectorAll(".touch-btn");
    touchBtns.forEach(function (btn) {
      const k = btn.getAttribute("data-key");
      if (!k) return;
      function down(ev) {
        ev.preventDefault();
        btn.classList.add("pressed");
        state.keys[k] = true;
        sendInputWire(0);
      }
      function up(ev) {
        ev.preventDefault();
        btn.classList.remove("pressed");
        state.keys[k] = false;
        sendInputWire(0);
      }
      btn.addEventListener("pointerdown", down);
      btn.addEventListener("pointerup", up);
      btn.addEventListener("pointercancel", up);
      btn.addEventListener("pointerleave", up);
    });
  }

  function bindUiEvents() {
    dom.canvas.addEventListener("click", handleViewportClick);
    dom.btnPinMode.addEventListener("click", function () {
      setPinMode(!state.pinMode);
    });
    dom.btnCancelPinMode.addEventListener("click", function () {
      setPinMode(false);
    });
    dom.btnDrawer.addEventListener("click", function () {
      setDrawerOpen(!state.drawerOpen);
    });
    dom.btnCloseDrawer.addEventListener("click", function () {
      setDrawerOpen(false);
    });
    dom.btnCancelCompose.addEventListener("click", function () {
      dom.pinComposer.classList.add("hidden");
      state.pendingPick = null;
    });
    dom.btnSubmitPin.addEventListener("click", submitPendingPin);
    dom.btnPlayPause.addEventListener("click", function () {
      sendPlayControl({ action: state.paused ? "resume" : "pause" });
    });
    dom.btnStep.addEventListener("click", function () {
      sendPlayControl({ action: "step", steps: 1 });
    });
    dom.btnReset.addEventListener("click", function () {
      sendPlayControl({ action: "reset" });
    });
    dom.scrubber.addEventListener("change", function () {
      const tgt = parseInt(dom.scrubber.value, 10) || 0;
      sendPlayControl({ action: "seek", tick: tgt });
    });
    document.querySelectorAll(".tab-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        document.querySelectorAll(".tab-btn").forEach(function (b) {
          b.classList.remove("active");
        });
        btn.classList.add("active");
        state.filter = btn.getAttribute("data-filter") || "all";
        renderPinList();
      });
    });
    window.addEventListener("resize", function () {
      if (state.renderer && state.lastPacket) {
        state.renderer.renderPacket(state.lastPacket);
        renderPinOverlayMarkers();
      }
    });
  }

  async function init() {
    try {
      state.renderer = new window.MistRender.MistRenderer(dom.canvas);
      window.__MIST_DEBUG__.webglOk = true;
    } catch (err) {
      window.__MIST_DEBUG__.lastError = String(err);
      setConnStatus("status-error", "WebGL2 unavailable");
    }
    bindInputs();
    bindUiEvents();
    try {
      const ok = await bootstrapSession();
      if (ok) {
        connectWs();
      }
    } catch (err) {
      window.__MIST_DEBUG__.lastError = String(err);
      setConnStatus("status-error", "Connection error");
    }
  }

  init();
})();
