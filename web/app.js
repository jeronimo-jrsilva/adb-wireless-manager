/**
 * ADB Wireless Manager v2 — Frontend JavaScript (Vanilla ES6+)
 * Comunica-se com o backend Python em 127.0.0.1:18770 via fetch() + JSON.
 */

const state = {
  data: null,
  // Rascunho local de portas e perfis por dispositivo para não perder edições no refresh
  portDrafts: {},
  profileDrafts: {},
  qrPollTimer: null,
  autoRefreshTimer: null,
  activePairTab: "qr",
  lastQrPaired: null,
  loadSeq: 0,
  isLoading: false,
};

// ---------------------------------------------------------------------------
// Utilitários de API (fetch + JSON) e Notificações Toast
// ---------------------------------------------------------------------------

async function apiFetch(url, options = {}) {
  const opts = {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  };
  if (opts.body && typeof opts.body !== "string") {
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(url, opts);
  let json = {};
  try {
    json = await resp.json();
  } catch {
    json = { ok: false, error: `Resposta inválida do servidor (HTTP ${resp.status})` };
  }
  if (!resp.ok && json.ok !== false) {
    json.ok = false;
    json.error = json.error || `Erro HTTP ${resp.status}`;
  }
  return { status: resp.status, data: json };
}

function showToast(message, type = "info", duration = 4500) {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.25s ease";
    setTimeout(() => el.remove(), 260);
  }, duration);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

// ---------------------------------------------------------------------------
// Carregamento de Estado (GET /api/state)
// ---------------------------------------------------------------------------

async function loadState({ fast = false, quiet = false } = {}) {
  if (quiet && state.isLoading) return;
  const seq = ++state.loadSeq;
  state.isLoading = true;
  const btn = document.getElementById("btn-refresh");
  if (!quiet) {
    btn.disabled = true;
    btn.textContent = "↻ Escaneando...";
  }
  try {
    const { data } = await apiFetch(`/api/state${fast ? "?fast=1" : ""}`);
    if (seq !== state.loadSeq) return;
    state.data = data;
    renderAll();
  } catch (err) {
    if (seq !== state.loadSeq) return;
    const pill = document.getElementById("server-pill");
    pill.className = "pill badge-offline";
    pill.textContent = "Servidor offline";
    if (!quiet) showToast("Não foi possível conectar ao servidor local.", "err");
  } finally {
    if (seq === state.loadSeq) {
      state.isLoading = false;
    }
    if (!quiet) {
      btn.disabled = false;
      btn.textContent = "↻ Atualizar Radar";
    }
  }
}

// ---------------------------------------------------------------------------
// Renderização da UI
// ---------------------------------------------------------------------------

function renderAll() {
  if (!state.data) return;
  const { server, devices, discovered, sessions, logs } = state.data;

  // Pill do servidor
  const pill = document.getElementById("server-pill");
  pill.className = "pill pill-ok";
  pill.textContent = `● Online • ${server.host}:${server.port}`;

  document.getElementById("last-scan").textContent = `Último radar: ${server.timestamp}`;

  renderSessions(sessions || []);
  renderDevicesGrid("devices-grid", devices || [], true);

  const discSection = document.getElementById("discovered-section");
  if (discovered && discovered.length > 0) {
    discSection.classList.remove("hidden");
    renderDevicesGrid("discovered-grid", discovered, false);
  } else {
    discSection.classList.add("hidden");
  }

  renderLogs(logs || []);
}

function renderSessions(sessions) {
  const sec = document.getElementById("sessions-section");
  const list = document.getElementById("sessions-list");
  const count = document.getElementById("sessions-count");

  if (!sessions.length) {
    sec.classList.add("hidden");
    return;
  }

  sec.classList.remove("hidden");
  count.textContent = `${sessions.length} ativa${sessions.length > 1 ? "s" : ""}`;

  const modeLabels = {
    mirror: "📱 Espelhar",
    virtual_display: "🖥️ Display Virtual",
    camera: "🎥 Webcam/OBS",
    audio_only: "🔊 Só Áudio",
  };

  list.innerHTML = sessions
    .map(
      (s) => `
      <div class="session-item">
        <div class="session-meta">
          <span class="badge badge-mirroring">● Ativo</span>
          <strong>${escapeHtml(s.name)}</strong>
          <code>${escapeHtml(s.target)}</code>
          <span class="badge">${modeLabels[s.mode] || escapeHtml(s.mode)}</span>
          <span class="muted-meta">desde ${escapeHtml(s.started_at)} • PID ${s.pid}</span>
        </div>
        <div class="session-actions">
          <button class="btn btn-secondary btn-sm" data-stop-session="${escapeHtml(s.session_id)}">
            ⏹ Fechar Janela
          </button>
          <button class="btn btn-danger btn-sm" data-disconnect-target="${escapeHtml(s.target)}">
            ✕ Desconectar ADB
          </button>
        </div>
      </div>
    `
    )
    .join("");

  list.querySelectorAll("[data-stop-session]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch("/api/session/stop", {
        method: "POST",
        body: { session_id: btn.dataset.stopSession },
      });
      showToast("Sessão scrcpy encerrada.", "info");
      loadState({ fast: true, quiet: true });
    });
  });

  list.querySelectorAll("[data-disconnect-target]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch("/api/disconnect", {
        method: "POST",
        body: { target: btn.dataset.disconnectTarget },
      });
      showToast(`ADB desconectado de ${btn.dataset.disconnectTarget}.`, "info");
      loadState({ fast: true, quiet: true });
    });
  });
}

function getEffectiveProfile(dev) {
  if (!state.profileDrafts[dev.id]) {
    state.profileDrafts[dev.id] = { ...(dev.profile || {}) };
  }
  return state.profileDrafts[dev.id];
}

function getEffectivePort(dev) {
  if (state.portDrafts[dev.id] !== undefined && state.portDrafts[dev.id] !== "") {
    return state.portDrafts[dev.id];
  }
  return dev.suggested_port ? String(dev.suggested_port) : "";
}

function formatLastActive(dev) {
  if (dev.status === "mirroring" || dev.status === "connected" || dev.status === "online") {
    return "ativo agora";
  }
  const ts = Number(dev.last_active_ts || 0);
  if (!ts) return "sem registro recente";
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (diffSec < 60) return "visto há instantes";
  if (diffSec < 3600) return `visto há ${Math.floor(diffSec / 60)} min`;
  if (diffSec < 86400) return `visto há ${Math.floor(diffSec / 3600)}h`;
  return `visto há ${Math.floor(diffSec / 86400)}d`;
}

function statusBadgeHtml(status) {
  const map = {
    mirroring: ["badge-mirroring", "🔵 Espelhando"],
    connected: ["badge-connected", "🟡 ADB Conectado"],
    online: ["badge-online", "🟢 Online (mDNS)"],
    offline: ["badge-offline", "⚪ Offline / Não detectado"],
  };
  const [cls, label] = map[status] || map.offline;
  return `<span class="badge ${cls}">${label}</span>`;
}

function renderProfileControls(dev, prof) {
  const mode = prof.mode || "mirror";
  const v4l2Available = state.data?.server?.v4l2_available;

  if (mode === "audio_only") {
    return `
      <div class="profile-options">
        <p class="audio-mode-hint">
          🔊 Envia apenas o áudio do Android para os alto-falantes/fone do PC (sem vídeo e sem controle • <code>--no-video</code>).
        </p>
      </div>
    `;
  }

  if (mode === "camera") {
    return `
      <div class="profile-options">
        <div class="compact-selects">
          <label class="mini-field">
            Câmera:
            <select data-prof-field="camera_facing">
              <option value="back" ${prof.camera_facing === "back" ? "selected" : ""}>Traseira</option>
              <option value="front" ${prof.camera_facing === "front" ? "selected" : ""}>Frontal</option>
            </select>
          </label>
          <label class="mini-field">
            Bitrate:
            <select data-prof-field="bitrate">
              ${["4M", "8M", "12M", "20M"]
                .map((b) => `<option value="${b}" ${prof.bitrate === b ? "selected" : ""}>${b}</option>`)
                .join("")}
            </select>
          </label>
          <label class="mini-field">
            FPS:
            <select data-prof-field="max_fps">
              ${[30, 60]
                .map((f) => `<option value="${f}" ${Number(prof.max_fps) === f ? "selected" : ""}>${f}</option>`)
                .join("")}
            </select>
          </label>
        </div>
        <div class="toggles-row">
          <label class="toggle-label">
            <input type="checkbox" data-prof-bool="camera_preview" ${prof.camera_preview ? "checked" : ""} />
            Mostrar preview na janela
          </label>
          <span class="field-hint">
            ${v4l2Available ? "✅ /dev/video10 pronto para OBS" : "ℹ️ /dev/video10 inativo (abrirá apenas janela de preview)"}
          </span>
        </div>
      </div>
    `;
  }

  // mirror ou virtual_display
  return `
    <div class="profile-options">
      <div class="toggles-row">
        ${
          mode === "mirror"
            ? `<label class="toggle-label">
                <input type="checkbox" data-prof-bool="turn_screen_off" ${prof.turn_screen_off ? "checked" : ""} />
                Apagar tela física
              </label>`
            : ""
        }
        <label class="toggle-label">
          <input type="checkbox" data-prof-bool="stay_awake" ${prof.stay_awake ? "checked" : ""} />
          Manter acordado
        </label>
        <label class="toggle-label">
          <input type="checkbox" data-prof-bool="uhid_keyboard" ${prof.uhid_keyboard ? "checked" : ""} />
          Teclado pt-BR (UHID)
        </label>
        <label class="toggle-label" title="Mantém o som tocando apenas no Android (--no-audio)">
          <input type="checkbox" data-prof-bool="no_audio" ${prof.no_audio ? "checked" : ""} />
          Não puxar áudio pro PC
        </label>
      </div>
      <div class="compact-selects">
        <label class="mini-field">
          Bitrate:
          <select data-prof-field="bitrate">
            ${["2M", "4M", "6M", "10M", "16M"]
              .map((b) => `<option value="${b}" ${prof.bitrate === b ? "selected" : ""}>${b}</option>`)
              .join("")}
          </select>
        </label>
        <label class="mini-field">
          FPS:
          <select data-prof-field="max_fps">
            ${[30, 60, 90]
              .map((f) => `<option value="${f}" ${Number(prof.max_fps) === f ? "selected" : ""}>${f}</option>`)
              .join("")}
          </select>
        </label>
        ${
          mode === "virtual_display"
            ? `<label class="mini-field">
                Display:
                <input type="text" data-prof-field="new_display_res" value="${escapeHtml(prof.new_display_res || "1920x1080/240")}" style="width:135px" />
              </label>`
            : `<label class="mini-field">
                Tam. máx:
                <select data-prof-field="max_size">
                  ${[
                    [0, "Nativo"],
                    [1280, "1280px"],
                    [1600, "1600px"],
                    [1920, "1920px"],
                  ]
                    .map(([v, lbl]) => `<option value="${v}" ${Number(prof.max_size || 0) === v ? "selected" : ""}>${lbl}</option>`)
                    .join("")}
                </select>
              </label>`
        }
      </div>
      <div class="profile-hint-line">
        💡 Mudanças de tela/áudio valem na próxima abertura do <code>scrcpy</code> (ao vivo: <kbd>Alt+Shift+O</kbd> religa a tela).
      </div>
    </div>
  `;
}

function renderDevicesGrid(containerId, devices, isSavedList) {
  const grid = document.getElementById(containerId);
  if (!devices.length) {
    grid.innerHTML = `<div class="empty-state">Nenhum dispositivo cadastrado. Clique em <strong>+ Novo Dispositivo</strong> ou <strong>📷 Parear Dispositivo</strong>.</div>`;
    return;
  }

  const savedOffline = (state.data?.devices || []).filter((d) => d.status === "offline");

  grid.innerHTML = devices
    .map((dev) => {
      const prof = getEffectiveProfile(dev);
      const portVal = getEffectivePort(dev);
      const iconEmoji = dev.icon === "tablet" ? "📟" : "📱";
      const cardClass =
        dev.status === "mirroring" ? "is-mirroring" : dev.status === "online" ? "is-online" : "";

      const portChips = (dev.detected_ports || [])
        .map((p) => `<button type="button" class="chip" data-pick-port="${p}">${p}</button>`)
        .join("");

      let dhcpBlock = "";
      if (!isSavedList) {
        if (dev.matched_saved_id) {
          dhcpBlock = `
            <div class="dhcp-merge-row">
              <span class="field-hint">💡 Mesmo modelo de <strong>${escapeHtml(dev.matched_saved_name)}</strong> (IP mudou no DHCP?)</span>
              <button type="button" class="btn btn-secondary btn-xs" data-dhcp-update="${escapeHtml(dev.matched_saved_id)}">
                🔄 Atualizar IP de ${escapeHtml(dev.matched_saved_name)}
              </button>
            </div>
          `;
        } else if (savedOffline.length > 0) {
          dhcpBlock = `
            <div class="dhcp-merge-row">
              <span class="field-hint">🔄 IP mudou no DHCP?</span>
              <select class="dhcp-select" data-dhcp-select>
                ${savedOffline.map((s) => `<option value="${escapeHtml(s.id)}">${escapeHtml(s.name)} (${escapeHtml(s.ip)})</option>`).join("")}
              </select>
              <button type="button" class="btn btn-secondary btn-xs" data-dhcp-apply>
                Atualizar IP
              </button>
            </div>
          `;
        }
      }

      return `
      <article class="device-card ${cardClass}" data-device-id="${escapeHtml(dev.id)}">
        <div class="device-top">
          <div class="device-title-wrap">
            <div class="device-icon">${iconEmoji}</div>
            <div>
              <h3 class="device-name">${escapeHtml(dev.name)}</h3>
              <p class="device-ip-line">${escapeHtml(dev.ip)}${dev.adb_model ? ` • ${escapeHtml(dev.adb_model)}` : ""} • <span class="last-seen-tag">${escapeHtml(formatLastActive(dev))}</span></p>
            </div>
          </div>
          ${statusBadgeHtml(dev.status)}
        </div>

        ${dhcpBlock}

        <div class="port-row">
          <label for="port-${escapeHtml(dev.id)}">Porta:</label>
          <input
            id="port-${escapeHtml(dev.id)}"
            class="port-input"
            type="text"
            inputmode="numeric"
            placeholder="Auto / Manual"
            value="${escapeHtml(portVal)}"
            data-port-input="${escapeHtml(dev.id)}"
          />
          <div class="port-chips">${portChips || '<span class="field-hint">sem porta mDNS</span>'}</div>
          <button type="button" class="btn btn-ghost btn-xs" data-nmap-ip="${escapeHtml(dev.ip)}" title="Escanear portas via Nmap (fallback)">
            🔎 Nmap
          </button>
        </div>

        <div class="quick-actions-row">
          <span class="quick-label">Ações ADB:</span>
          <button type="button" class="btn btn-ghost btn-xs" data-adb-action="screenshot" title="Capturar tela do Android direto para ~/Imagens/Posts/ + clipboard">
            📸 Print
          </button>
          <button type="button" class="btn btn-ghost btn-xs" data-adb-action="wakeup" title="Acordar tela física do dispositivo">
            ☀️ Acordar
          </button>
          <button type="button" class="btn btn-ghost btn-xs" data-adb-action="media_scan" title="Forçar rescan do MediaStore (interno + cartão SD) para Galeria e Namida">
            🔄 Mídia
          </button>
          <button type="button" class="btn btn-ghost btn-xs" data-install-apk-btn title="Instalar arquivo .apk do PC via ADB Wi-Fi">
            📦 APK
          </button>
          <input type="file" accept=".apk" class="hidden" data-apk-file-input />
        </div>

        <div class="mode-selector">
          ${[
            ["mirror", "📱 Espelhar"],
            ["virtual_display", "🖥️ Virtual"],
            ["camera", "🎥 Câmera"],
            ["audio_only", "🔊 Áudio"],
          ]
            .map(
              ([m, lbl]) => `
              <button type="button" class="mode-btn ${(prof.mode || "mirror") === m ? "active" : ""}" data-set-mode="${m}">
                ${lbl}
              </button>
            `
            )
            .join("")}
        </div>

        ${renderProfileControls(dev, prof)}

        <div class="card-actions">
          <div class="card-actions-left">
            <button type="button" class="btn btn-primary" data-connect-btn>
              ${dev.status === "mirroring" ? "🔄 Reconectar (aplicar)" : "▶ Conectar &amp; Abrir"}
            </button>
            <button type="button" class="btn btn-secondary btn-sm" data-pair-device>
              🔗 Parear
            </button>
          </div>
          <div class="card-actions-right">
            ${
              isSavedList
                ? `<button type="button" class="btn btn-ghost btn-sm" data-edit-device>✎ Editar</button>
                   <button type="button" class="btn btn-ghost btn-sm" data-delete-device title="Remover dispositivo">🗑️</button>`
                : `<button type="button" class="btn btn-secondary btn-sm" data-save-discovered>+ Salvar na lista</button>`
            }
          </div>
        </div>
      </article>
    `;
    })
    .join("");

  // Bind de eventos por card
  devices.forEach((dev) => {
    const card = grid.querySelector(`[data-device-id="${CSS.escape(dev.id)}"]`);
    if (!card) return;
    const prof = getEffectiveProfile(dev);

    // Input de porta
    const portInput = card.querySelector("[data-port-input]");
    portInput?.addEventListener("input", (e) => {
      state.portDrafts[dev.id] = e.target.value.replace(/\D+/g, "");
      e.target.value = state.portDrafts[dev.id];
    });

    // Chips de porta detectada
    card.querySelectorAll("[data-pick-port]").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.portDrafts[dev.id] = chip.dataset.pickPort;
        if (portInput) portInput.value = chip.dataset.pickPort;
      });
    });

    // Scan Nmap fallback
    card.querySelector("[data-nmap-ip]")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "⏳ Scan...";
      const { data } = await apiFetch("/api/scan", {
        method: "POST",
        body: { ip: dev.ip, use_nmap: true },
      });
      btn.disabled = false;
      btn.textContent = "🔎 Nmap";
      if (data.nmap_ports && data.nmap_ports.length > 0) {
        state.portDrafts[dev.id] = String(data.nmap_ports[0]);
        showToast(`Nmap encontrou porta(s) em ${dev.name}: ${data.nmap_ports.join(", ")}`, "ok");
        if (portInput) portInput.value = String(data.nmap_ports[0]);
      } else {
        showToast(`Nenhuma porta aberta encontrada em ${dev.ip}. Confira se Depuração por Wi-Fi está ligada.`, "warn");
      }
      loadState({ fast: true, quiet: true });
    });

    // Helper para auto-salvar perfil do dispositivo salvo
    async function autoSaveProfile() {
      if (!dev.saved) return;
      try {
        await apiFetch("/api/devices", {
          method: "POST",
          body: {
            id: dev.id,
            name: dev.name,
            ip: dev.ip,
            icon: dev.icon || "phone",
            notes: dev.notes || "",
            profile: prof,
          },
        });
      } catch {
        // Silencioso; será salvo no próximo conectar
      }
    }

    // Botões de modo scrcpy
    card.querySelectorAll("[data-set-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        prof.mode = btn.dataset.setMode;
        autoSaveProfile();
        renderAll();
      });
    });

    // Checkboxes e selects do perfil
    card.querySelectorAll("[data-prof-bool]").forEach((chk) => {
      chk.addEventListener("change", () => {
        prof[chk.dataset.profBool] = chk.checked;
        autoSaveProfile();
      });
    });

    card.querySelectorAll("[data-prof-field]").forEach((el) => {
      el.addEventListener("change", () => {
        const key = el.dataset.profField;
        const val = el.value;
        prof[key] = key === "max_fps" || key === "max_size" ? Number(val) : val;
        autoSaveProfile();
      });
    });

    // Botão Conectar & Abrir (ou Reconectar aplicando novas opções se já estiver espelhando)
    card.querySelector("[data-connect-btn]")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const chosenPort = (portInput?.value || "").trim();
      const isReconnecting = dev.status === "mirroring" && (dev.sessions || []).length > 0;
      btn.disabled = true;
      btn.textContent = isReconnecting ? "🔄 Reiniciando..." : "⏳ Conectando...";

      if (isReconnecting) {
        for (const sess of dev.sessions) {
          await apiFetch("/api/session/stop", {
            method: "POST",
            body: { session_id: sess.session_id },
          });
        }
        await new Promise((r) => setTimeout(r, 350));
      }

      const { data } = await apiFetch("/api/connect", {
        method: "POST",
        body: {
          device_id: dev.saved ? dev.id : "",
          name: dev.name,
          ip: dev.ip,
          port: chosenPort,
          profile: prof,
        },
      });

      btn.disabled = false;
      btn.textContent = dev.status === "mirroring" ? "🔄 Reconectar (aplicar)" : "▶ Conectar & Abrir";

      if (data.ok) {
        showToast(
          isReconnecting ? `${dev.name} reconectado com as novas opções!` : `${dev.name} aberto com sucesso!`,
          "ok"
        );
        if (data.warning) showToast(data.warning, "warn", 6000);
        loadState({ fast: true, quiet: true });
      } else {
        showToast(data.error || "Falha ao conectar.", "err", 6500);
        if (data.needs_pairing) {
          document.getElementById("console-details").open = true;
        }
        loadState({ fast: true, quiet: true });
      }
    });

    // Ações rápidas ADB (Print, Acordar, Rescan MediaStore)
    card.querySelectorAll("[data-adb-action]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const action = btn.dataset.adbAction;
        const prevText = btn.textContent;
        const chosenPort = (portInput?.value || "").trim();
        btn.disabled = true;
        btn.textContent = "⏳...";
        const { data } = await apiFetch("/api/device/action", {
          method: "POST",
          body: { name: dev.name, ip: dev.ip, port: chosenPort, action },
        });
        btn.disabled = false;
        btn.textContent = prevText;
        if (data.ok) {
          showToast(data.message || "Ação concluída!", "ok", 5000);
          loadState({ fast: true, quiet: true });
        } else {
          showToast(data.error || "Falha na ação ADB.", "err", 6000);
        }
      });
    });

    // Instalar APK via Wi-Fi
    const apkBtn = card.querySelector("[data-install-apk-btn]");
    const apkInput = card.querySelector("[data-apk-file-input]");
    apkBtn?.addEventListener("click", () => apkInput?.click());
    apkInput?.addEventListener("change", async () => {
      const file = apkInput.files?.[0];
      apkInput.value = "";
      if (!file) return;
      const chosenPort = (portInput?.value || "").trim();
      const prevText = apkBtn.textContent;
      apkBtn.disabled = true;
      apkBtn.textContent = "⏳ Instalando...";
      showToast(`Enviando ${file.name} para ${dev.name}...`, "info", 4000);
      try {
        const qs = new URLSearchParams({
          ip: dev.ip,
          port: chosenPort,
          name: dev.name,
          filename: file.name,
        });
        const resp = await fetch(`/api/device/install-apk?${qs.toString()}`, {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream" },
          body: file,
        });
        const data = await resp.json();
        if (resp.ok && data.ok) {
          showToast(data.message || `${file.name} instalado!`, "ok", 6000);
        } else {
          showToast(data.error || "Falha ao instalar APK.", "err", 7000);
        }
      } catch (err) {
        showToast(`Erro no upload do APK: ${err.message}`, "err", 6000);
      } finally {
        apkBtn.disabled = false;
        apkBtn.textContent = prevText;
        loadState({ fast: true, quiet: true });
      }
    });

    // Anti-DHCP: atualizar IP de um dispositivo salvo
    async function applyDhcpUpdate(targetSavedId, triggerBtn) {
      if (!targetSavedId) return;
      triggerBtn.disabled = true;
      const { data } = await apiFetch("/api/devices/update-ip", {
        method: "POST",
        body: { device_id: targetSavedId, new_ip: dev.ip },
      });
      triggerBtn.disabled = false;
      if (data.ok) {
        showToast(data.message || "IP atualizado!", "ok", 5000);
        loadState({ fast: true, quiet: true });
      } else {
        showToast(data.error || "Falha ao atualizar IP.", "err", 5500);
      }
    }
    card.querySelector("[data-dhcp-update]")?.addEventListener("click", (e) => {
      applyDhcpUpdate(e.currentTarget.dataset.dhcpUpdate, e.currentTarget);
    });
    card.querySelector("[data-dhcp-apply]")?.addEventListener("click", (e) => {
      const sel = card.querySelector("[data-dhcp-select]");
      if (sel?.value) applyDhcpUpdate(sel.value, e.currentTarget);
    });

    // Botão Parear pré-preenchido
    card.querySelector("[data-pair-device]")?.addEventListener("click", () => {
      openPairModal({ name: dev.name, ip: dev.ip, tab: "qr" });
    });

    // Editar dispositivo salvo
    card.querySelector("[data-edit-device]")?.addEventListener("click", () => {
      openDeviceModal(dev);
    });

    // Remover dispositivo salvo
    card.querySelector("[data-delete-device]")?.addEventListener("click", async () => {
      if (!confirm(`Remover "${dev.name}" (${dev.ip}) da sua lista?`)) return;
      const { data } = await apiFetch(`/api/devices/${encodeURIComponent(dev.id)}`, {
        method: "DELETE",
      });
      if (data.ok) {
        showToast(`${dev.name} removido.`, "info");
        loadState({ fast: true, quiet: true });
      }
    });

    // Salvar dispositivo descoberto via mDNS
    card.querySelector("[data-save-discovered]")?.addEventListener("click", () => {
      openDeviceModal({ id: "", name: dev.name, ip: dev.ip, icon: "phone", notes: "" });
    });
  });
}

function renderLogs(logs) {
  document.getElementById("log-count").textContent = `${logs.length} evento${logs.length === 1 ? "" : "s"}`;
  const container = document.getElementById("logs-list");
  if (!logs.length) {
    container.innerHTML = `<div class="muted-meta">Sem eventos registrados.</div>`;
    return;
  }
  container.innerHTML = logs
    .map(
      (l) => `
      <div class="log-entry">
        <div class="log-head">
          <span class="log-time">[${escapeHtml(l.time)}]</span>
          <span class="log-${escapeHtml(l.level)}">${escapeHtml(l.message)}</span>
        </div>
        ${l.detail ? `<div class="log-detail">${escapeHtml(l.detail)}</div>` : ""}
      </div>
    `
    )
    .join("");
}

// ---------------------------------------------------------------------------
// Modal de Pareamento (QR Code + Código de 6 Dígitos)
// ---------------------------------------------------------------------------

function openPairModal({ name = "", ip = "", tab = "qr" } = {}) {
  document.getElementById("pair-name").value = name;
  document.getElementById("pair-ip").value = ip;
  document.getElementById("pair-port").value = "";
  document.getElementById("pair-code-input").value = "";
  document.getElementById("qr-save-name").value = name;
  document.getElementById("pair-code-result").classList.add("hidden");
  document.getElementById("detected-pair-list").classList.add("hidden");
  document.getElementById("qr-success-box").classList.add("hidden");
  state.lastQrPaired = null;

  document.getElementById("pair-modal").classList.remove("hidden");
  switchPairTab(tab);
}

function closePairModal() {
  stopQrPolling();
  apiFetch("/api/pair/qr/cancel", { method: "POST" }).catch(() => {});
  document.getElementById("pair-modal").classList.add("hidden");
}

function switchPairTab(tab) {
  state.activePairTab = tab;
  const isQr = tab === "qr";
  document.getElementById("tab-qr").classList.toggle("active", isQr);
  document.getElementById("tab-code").classList.toggle("active", !isQr);
  document.getElementById("pane-qr").classList.toggle("hidden", !isQr);
  document.getElementById("pane-code").classList.toggle("hidden", isQr);

  if (isQr) {
    startQrFlow();
  } else {
    stopQrPolling();
    apiFetch("/api/pair/qr/cancel", { method: "POST" }).catch(() => {});
  }
}

function stopQrPolling() {
  if (state.qrPollTimer) {
    clearInterval(state.qrPollTimer);
    state.qrPollTimer = null;
  }
}

async function startQrFlow() {
  stopQrPolling();
  const qrBox = document.getElementById("qr-box");
  const statusBox = document.getElementById("qr-status-box");
  const statusText = document.getElementById("qr-status-text");
  const timerEl = document.getElementById("qr-timer");
  const successBox = document.getElementById("qr-success-box");

  successBox.classList.add("hidden");
  qrBox.innerHTML = `<div class="qr-placeholder">Gerando QR Code...</div>`;
  statusBox.className = "status-banner status-info";
  statusText.textContent = "Iniciando escuta mDNS...";
  timerEl.textContent = "120s";

  const { data } = await apiFetch("/api/pair/qr/start", { method: "POST" });
  if (!data.ok) {
    qrBox.innerHTML = `<div class="qr-placeholder">Erro ao gerar QR</div>`;
    statusBox.className = "status-banner status-err";
    statusText.textContent = data.error || "Erro ao gerar QR Code.";
    return;
  }

  renderQrStatus(data);
  state.qrPollTimer = setInterval(async () => {
    const res = await apiFetch("/api/pair/qr/status");
    renderQrStatus(res.data);
  }, 1000);
}

function renderQrStatus(qr) {
  const qrBox = document.getElementById("qr-box");
  const statusBox = document.getElementById("qr-status-box");
  const statusText = document.getElementById("qr-status-text");
  const timerEl = document.getElementById("qr-timer");
  const successBox = document.getElementById("qr-success-box");

  if (qr.qr_svg && !qrBox.querySelector("svg")) {
    qrBox.innerHTML = qr.qr_svg;
  }

  statusText.textContent = qr.message || qr.status;
  timerEl.textContent = qr.active ? `${qr.remaining_seconds}s` : "";

  if (qr.status === "waiting" || qr.status === "pairing") {
    statusBox.className = "status-banner status-info";
  } else if (qr.status === "paired") {
    statusBox.className = "status-banner status-ok";
    stopQrPolling();
    state.lastQrPaired = qr;

    // Tenta preencher nome automaticamente se o IP já existe nos salvos
    const existing = (state.data?.devices || []).find((d) => d.ip === qr.paired_ip);
    const nameInput = document.getElementById("qr-save-name");
    if (existing && !nameInput.value) {
      nameInput.value = existing.name;
    }

    document.getElementById("qr-success-info").textContent = qr.connect_port
      ? `IP detectado: ${qr.paired_ip} • Porta de conexão: ${qr.connect_port}`
      : `IP detectado: ${qr.paired_ip}. Clique abaixo para salvar e conectar.`;
    successBox.classList.remove("hidden");
    showToast(`Dispositivo pareado via QR (${qr.paired_ip})!`, "ok");
    loadState({ quiet: true });
  } else if (qr.status === "error") {
    statusBox.className = "status-banner status-err";
    stopQrPolling();
  } else if (qr.status === "expired" || qr.status === "cancelled") {
    statusBox.className = "status-banner status-warn";
    stopQrPolling();
  }
}

// ---------------------------------------------------------------------------
// Modal de Dispositivo (Adicionar / Editar)
// ---------------------------------------------------------------------------

function openDeviceModal(dev = null) {
  document.getElementById("device-modal-title").textContent = dev && dev.id ? "Editar Dispositivo" : "Novo Dispositivo";
  document.getElementById("dev-id").value = dev?.id || "";
  document.getElementById("dev-name").value = dev?.name || "";
  document.getElementById("dev-ip").value = dev?.ip || "";
  document.getElementById("dev-icon").value = dev?.icon || "phone";
  document.getElementById("dev-notes").value = dev?.notes || "";
  document.getElementById("device-modal").classList.remove("hidden");
  document.getElementById("dev-name").focus();
}

function closeDeviceModal() {
  document.getElementById("device-modal").classList.add("hidden");
}

// ---------------------------------------------------------------------------
// Inicialização e Listeners Globais
// ---------------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", () => {
  // Botões da Topbar
  document.getElementById("btn-refresh").addEventListener("click", () => loadState());
  document.getElementById("btn-open-pair").addEventListener("click", () => openPairModal({ tab: "qr" }));
  document.getElementById("btn-add-device").addEventListener("click", () => openDeviceModal());

  // Limpar logs
  document.getElementById("btn-clear-logs").addEventListener("click", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    await apiFetch("/api/logs/clear", { method: "POST" });
    loadState({ fast: true, quiet: true });
  });

  // Modal de pareamento
  document.getElementById("btn-close-pair").addEventListener("click", closePairModal);
  document.getElementById("tab-qr").addEventListener("click", () => switchPairTab("qr"));
  document.getElementById("tab-code").addEventListener("click", () => switchPairTab("code"));
  document.getElementById("btn-qr-regen").addEventListener("click", () => {
    document.getElementById("qr-box").innerHTML = "";
    startQrFlow();
  });
  document.getElementById("btn-qr-cancel").addEventListener("click", async () => {
    stopQrPolling();
    const { data } = await apiFetch("/api/pair/qr/cancel", { method: "POST" });
    renderQrStatus(data);
  });

  // Salvar e conectar pós-QR
  document.getElementById("btn-qr-save-connect").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const qr = state.lastQrPaired;
    if (!qr || !qr.paired_ip) {
      showToast("Nenhum pareamento QR recente ativo. Use o card do dispositivo ou gere um novo QR.", "warn", 5000);
      return;
    }
    btn.disabled = true;
    const origText = btn.textContent;
    btn.textContent = "⏳ Conectando...";
    try {
      const name = document.getElementById("qr-save-name").value.trim() || `Android (${qr.paired_ip.split(".").pop()})`;
      const saved = await apiFetch("/api/devices", {
        method: "POST",
        body: { name, ip: qr.paired_ip },
      });
      const devId = saved.data?.id || "";
      const conn = await apiFetch("/api/connect", {
        method: "POST",
        body: { device_id: devId, name, ip: qr.paired_ip, port: qr.connect_port || "" },
      });
      if (conn.data.ok) {
        showToast(`${name} salvo e aberto!`, "ok");
        closePairModal();
        loadState({ quiet: true });
      } else {
        showToast(conn.data.error || "Salvo, mas informe a porta no card principal para abrir o scrcpy.", "warn", 6500);
        closePairModal();
        loadState({ quiet: true });
      }
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  });

  // Auto-detectar porta de pareamento na aba Código
  document.getElementById("btn-detect-pair-port").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const ipHint = document.getElementById("pair-ip").value.trim();
    btn.disabled = true;
    btn.textContent = "⏳ Buscando...";

    const { data } = await apiFetch(`/api/pair/detect-port?ip=${encodeURIComponent(ipHint)}`);
    btn.disabled = false;
    btn.textContent = "🔍 Auto-detectar";

    const listEl = document.getElementById("detected-pair-list");
    const services = data.services || [];
    if (!services.length) {
      listEl.classList.add("hidden");
      showToast("Nenhuma tela de pareamento detectada na rede. Abra 'Parear dispositivo com código' no Android primeiro.", "warn", 6000);
      return;
    }

    // Se encontrou só 1, já preenche direto!
    if (services.length === 1) {
      document.getElementById("pair-ip").value = services[0].ip;
      document.getElementById("pair-port").value = String(services[0].port);
      document.getElementById("pair-code-input").focus();
      showToast(`Detectado: ${services[0].ip}:${services[0].port}. Agora digite só o código de 6 dígitos!`, "ok");
      listEl.classList.add("hidden");
      return;
    }

    listEl.classList.remove("hidden");
    listEl.innerHTML = services
      .map(
        (s) => `
        <button type="button" class="chip" data-fill-ip="${escapeHtml(s.ip)}" data-fill-port="${s.port}">
          ${escapeHtml(s.ip)}:${s.port}
        </button>
      `
      )
      .join("");
    listEl.querySelectorAll("[data-fill-ip]").forEach((c) => {
      c.addEventListener("click", () => {
        document.getElementById("pair-ip").value = c.dataset.fillIp;
        document.getElementById("pair-port").value = c.dataset.fillPort;
        document.getElementById("pair-code-input").focus();
      });
    });
  });

  // Submit formulário de pareamento manual por código
  document.getElementById("pair-code-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("btn-submit-pair-code");
    const resBox = document.getElementById("pair-code-result");

    const name = document.getElementById("pair-name").value.trim() || "Android";
    const ip = document.getElementById("pair-ip").value.trim();
    const port = document.getElementById("pair-port").value.trim();
    const code = document.getElementById("pair-code-input").value.trim();

    btn.disabled = true;
    btn.textContent = "⏳ Pareando...";
    resBox.classList.add("hidden");

    const { data } = await apiFetch("/api/pair/code", {
      method: "POST",
      body: { name, ip, port, code },
    });

    btn.disabled = false;
    btn.textContent = "🔗 Parear Agora";
    resBox.classList.remove("hidden");

    if (data.ok) {
      resBox.className = "status-banner status-ok";
      resBox.textContent = data.connect_port
        ? `✅ ${data.message} Porta de conexão detectada: ${data.connect_port}.`
        : `✅ ${data.message} Atualize o radar para conectar.`;
      // Garante que está salvo na lista
      await apiFetch("/api/devices", { method: "POST", body: { name, ip } });
      showToast(`${name} pareado e salvo!`, "ok");
      loadState({ quiet: true });
    } else {
      resBox.className = "status-banner status-err";
      resBox.textContent = `❌ ${data.error || "Falha no pareamento."}`;
    }
  });

  // Modal de dispositivo (CRUD)
  document.getElementById("btn-close-device").addEventListener("click", closeDeviceModal);
  document.getElementById("btn-cancel-device").addEventListener("click", closeDeviceModal);
  document.getElementById("device-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("dev-id").value.trim();
    const name = document.getElementById("dev-name").value.trim();
    const ip = document.getElementById("dev-ip").value.trim();
    const icon = document.getElementById("dev-icon").value;
    const notes = document.getElementById("dev-notes").value.trim();

    const existing = (state.data?.devices || []).find((d) => d.id === id);
    const { data } = await apiFetch("/api/devices", {
      method: "POST",
      body: { id, name, ip, icon, notes, profile: existing?.profile },
    });
    if (data.ok) {
      showToast(`Dispositivo "${name}" salvo!`, "ok");
      closeDeviceModal();
      loadState({ quiet: true });
    } else {
      showToast(data.error || "Erro ao salvar dispositivo.", "err");
    }
  });

  // Fechar modais com ESC
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!document.getElementById("pair-modal").classList.contains("hidden")) closePairModal();
      if (!document.getElementById("device-modal").classList.contains("hidden")) closeDeviceModal();
    }
  });

  // Alternância de tema Obsidian (@jero.labs) ↔ Editorial Creme (SIRA v2)
  const themeBtn = document.getElementById("btn-toggle-theme");
  function syncThemeButton() {
    if (!themeBtn) return;
    const cur = document.documentElement.getAttribute("data-theme") || "obsidian";
    themeBtn.textContent = cur === "creme" ? "🌙 Obsidian" : "☀️ Creme";
  }
  syncThemeButton();
  themeBtn?.addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "obsidian";
    const next = cur === "creme" ? "obsidian" : "creme";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("adb_manager_theme_v1", next);
    syncThemeButton();
  });

  // Carga inicial + auto-refresh suave de sessões/radar a cada 8s (sem atrapalhar digitação)
  loadState();
  state.autoRefreshTimer = setInterval(() => {
    const pairOpen = !document.getElementById("pair-modal").classList.contains("hidden");
    const devOpen = !document.getElementById("device-modal").classList.contains("hidden");
    const activeTag = document.activeElement?.tagName;
    if (!pairOpen && !devOpen && activeTag !== "INPUT" && activeTag !== "SELECT") {
      loadState({ fast: true, quiet: true });
    }
  }, 8000);
});
