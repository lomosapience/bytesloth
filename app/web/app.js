(() => {
  "use strict";

  const previewCanvas = document.getElementById("eink-preview");
  const previewCtx = previewCanvas.getContext("2d");
  if (previewCtx) previewCtx.imageSmoothingEnabled = false;
  const statusLed = document.getElementById("status-led");
  const backendPill = document.getElementById("backend-pill");
  const aiPill = document.getElementById("ai-pill");
  const cycleLabel = document.getElementById("refresh-cycle-label");
  const updatedLabel = document.getElementById("last-updated-label");
  const activeSpriteLabel = document.getElementById("active-sprite-label");
  const contextStrip = document.getElementById("context-strip");
  const pluginCountBadge = document.getElementById("plugin-count-badge");
  const proposalCountBadge = document.getElementById("proposal-count-badge");
  const modelCountBadge = document.getElementById("model-count-badge");
  const memoryCountBadge = document.getElementById("memory-count-badge");
  const activeBrainBanner = document.getElementById("active-brain-banner");
  const activeBrainText = document.getElementById("active-brain-text");
  const bannerCabinFeverTag = document.getElementById("banner-cabin-fever-tag");
  const btnGotoModels = document.getElementById("btn-goto-models");

  // Models / Brain Chain DOM
  const modelsChainList = document.getElementById("models-chain-list");
  const modelsActivePill = document.getElementById("models-active-pill");
  const llmRouterMeta = document.getElementById("llm-router-meta");
  const llmRouterPools = document.getElementById("llm-router-pools");
  const btnReloadLlmRouter = document.getElementById("btn-reload-llm-router");
  const modelProviderForm = document.getElementById("model-provider-form");
  const modelFormTitle = document.getElementById("model-form-title");
  const btnCancelEditModel = document.getElementById("btn-cancel-edit-model");
  const btnSaveModel = document.getElementById("btn-save-model");
  const mpIdInput = document.getElementById("mp-id");
  const mpNameInput = document.getElementById("mp-name");
  const mpTypeSelect = document.getElementById("mp-type");
  const mpBaseUrlInput = document.getElementById("mp-base-url");
  const mpApiKeyInput = document.getElementById("mp-api-key");
  const mpModelInput = document.getElementById("mp-model");
  const mpTimeoutInput = document.getElementById("mp-timeout");
  const btnFetchModels = document.getElementById("btn-fetch-models");
  const mpFetchedSelect = document.getElementById("mp-fetched-select");

  // Soul & Memory DOM
  const soulStatsStrip = document.getElementById("soul-stats-strip");
  const soulVoiceSummary = document.getElementById("soul-voice-summary");
  const soulTraitBars = document.getElementById("soul-trait-bars");
  const soulMemoriesList = document.getElementById("soul-memories-list");
  const soulEpisodicList = document.getElementById("soul-episodic-list");
  const offlineDeckTag = document.getElementById("offline-deck-tag");
  const addMemoryForm = document.getElementById("add-memory-form");
  const memoryCategorySelect = document.getElementById("memory-category");
  const memoryTextInput = document.getElementById("memory-text");
  const btnSimIsolation = document.getElementById("btn-sim-isolation");
  const btnSimReconnection = document.getElementById("btn-sim-reconnection");
  const btnRunReflection = document.getElementById("btn-run-reflection");

  const evolutionMetrics = document.getElementById("evolution-metrics");
  const evolutionSheetImg = document.getElementById("evolution-snapshot-sheet");
  const evolutionSheetEmpty = document.getElementById("evolution-snapshot-empty");
  const proposalsList = document.getElementById("proposals-list");
  const btnGenerateProposal = document.getElementById("btn-generate-proposal");

  const pluginSelect = document.getElementById("plugin-select");
  const emotionSelect = document.getElementById("emotion-select");
  const spriteDesc = document.getElementById("sprite-description");
  const installedPluginsList = document.getElementById("installed-plugins-list");
  const hubRegistryList = document.getElementById("hub-registry-list");
  const hubZipUpload = document.getElementById("hub-zip-upload");
  const hubZipUploadLabel = document.getElementById("hub-zip-upload-label");
  const remoteRegistryList = document.getElementById("remote-registry-list");
  const registryMetaStrip = document.getElementById("registry-meta-strip");
  const registryStatusTag = document.getElementById("registry-status-tag");
  const btnUpdateAllPlugins = document.getElementById("btn-update-all-plugins");
  const btnCheckRegistry = document.getElementById("btn-check-registry");

  // Generic Dynamic Plugin Panels DOM
  const dynamicPluginTabs = document.getElementById("dynamic-plugin-tabs");
  const dynamicPluginPanels = document.getElementById("dynamic-plugin-panels");

  const btnPreview = document.getElementById("btn-preview-sprite");
  const btnRefresh = document.getElementById("btn-refresh");
  const btnReloadHistory = document.getElementById("btn-reload-history");
  const btnReloadPlugins = document.getElementById("btn-reload-plugins");
  const spotlightCadenceSelect = document.getElementById("spotlight-cadence-select");
  const rotationSlotTag = document.getElementById("rotation-slot-tag");
  const btnToggleMotion = document.getElementById("btn-toggle-motion");
  const frameIndicator = document.getElementById("frame-indicator");
  const speedSlider = document.getElementById("anim-speed-slider");
  const speedReadout = document.getElementById("anim-speed-readout");
  const btnCadenceWeb = document.getElementById("btn-cadence-web");
  const btnCadenceEink = document.getElementById("btn-cadence-eink");

  const customForm = document.getElementById("custom-message-form");
  const customInput = document.getElementById("custom-caption");
  const btnSendMessage = document.getElementById("btn-send-message");
  const charCounter = document.getElementById("char-counter");
  const historyList = document.getElementById("history-list");
  const toastEl = document.getElementById("toast");

  let pluginsCache = [];
  let modelsCache = [];
  let lastPluginsSignature = "";
  let lastModelsSignature = "";
  let activeTabName = "screen";
  const lastDynamicViewSignatures = {};
  const panelGuideToggledByUser = {};
  let toastTimer = null;
  let motionEnabled = true;
  let motionIntervalSec = 0.5;
  let cadenceMode = "web";
  let animPollTimer = null;
  const openSettingsPlugins = new Set();
  const openGuidePlugins = new Set();
  const openResolvedProposals = new Set();
  const lastEventAiResult = {};

  let busyCount = 0;

  function showToast(message) {
    toastEl.textContent = message;
    toastEl.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("visible"), 2800);
  }

  function setBusy(isBusy) {
    busyCount = isBusy ? busyCount + 1 : Math.max(0, busyCount - 1);
    const active = busyCount > 0;
    if (statusLed) statusLed.classList.toggle("busy", active);
    document.body.classList.toggle("is-busy", active);
  }

  async function withButtonLoading(el, asyncFn, busyLabel = null) {
    if (!el) return await asyncFn();
    if (el.classList.contains("btn-loading")) return undefined;

    const labelEl = el.querySelector(".btn-label") || el;
    const origLabel = labelEl.textContent.trim();
    const fileInput = el.tagName === "LABEL" ? el.querySelector('input[type="file"]') : null;
    const isButton = el.tagName === "BUTTON";
    const wasDisabled = isButton ? el.disabled : fileInput ? fileInput.disabled : false;

    el.classList.add("btn-loading");
    el.setAttribute("aria-busy", "true");
    if (isButton) el.disabled = true;
    if (fileInput) fileInput.disabled = true;
    if (busyLabel) labelEl.textContent = busyLabel;

    try {
      return await asyncFn();
    } finally {
      if (el.isConnected) {
        el.classList.remove("btn-loading");
        el.removeAttribute("aria-busy");
        if (busyLabel && labelEl.textContent === busyLabel) {
          labelEl.textContent = origLabel;
        }
        if (isButton) el.disabled = wasDisabled;
        if (fileInput) fileInput.disabled = wasDisabled;
      }
    }
  }

  async function copyTextToClipboard(text) {
    const clean = String(text ?? "");
    if (!clean) return false;

    if (window.isSecureContext && navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(clean);
        return true;
      } catch (_) {
        // Fall through to legacy textarea copy when browser blocks Clipboard API
      }
    }

    const ta = document.createElement("textarea");
    ta.value = clean;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);

    const selection = document.getSelection();
    const prevRange = selection && selection.rangeCount > 0 ? selection.getRangeAt(0) : null;
    ta.focus();
    ta.select();
    ta.setSelectionRange(0, clean.length);

    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (_) {
      copied = false;
    } finally {
      document.body.removeChild(ta);
      if (selection && prevRange) {
        selection.removeAllRanges();
        selection.addRange(prevRange);
      }
    }
    return copied;
  }

  function flashCopiedButton(btn) {
    if (!btn) return;
    if (!btn.dataset.origLabel) {
      btn.dataset.origLabel = btn.textContent.trim();
    }
    btn.textContent = "Copied!";
    clearTimeout(btn._copyResetTimer);
    btn._copyResetTimer = setTimeout(() => {
      if (btn.isConnected && btn.dataset.origLabel) {
        btn.textContent = btn.dataset.origLabel;
      }
    }, 1500);
  }

  function isEditingInside(container) {
    if (!container) return false;
    const active = document.activeElement;
    if (
      active &&
      container.contains(active) &&
      ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName)
    ) {
      return true;
    }
    // Preserve half-filled Special Date / Calendar Event / Plugin Panel inputs even if focus briefly leaves the field
    const draftInputs = container.querySelectorAll(".de-date-input, .de-time-input, .de-desc-input, .tracker-inline-input[data-dirty='1']");
    for (const el of draftInputs) {
      if ((el.value || "").trim() !== "") return true;
    }
    return false;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderInlineMd(rawText) {
    const codeTokens = [];
    let text = escapeHtml(rawText).replace(/`([^`]+)`/g, (_m, code) => {
      const idx = codeTokens.length;
      codeTokens.push(`<code>${code}</code>`);
      return `@@CODE_${idx}@@`;
    });
    text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    text = text.replace(/(^|[^*])\*([^*]+)\*(?!\*)/g, "$1<em>$2</em>");
    text = text.replace(/@@CODE_(\d+)@@/g, (_m, i) => codeTokens[Number(i)] || "");
    return text;
  }

  function renderMarkdownSafe(md) {
    const lines = String(md ?? "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        i += 1;
        continue;
      }

      // Fenced code block
      if (trimmed.startsWith("```")) {
        const codeLines = [];
        i += 1;
        while (i < lines.length && !lines[i].trim().startsWith("```")) {
          codeLines.push(lines[i]);
          i += 1;
        }
        if (i < lines.length) i += 1; // skip closing ```
        const codeText = codeLines.join("\n").trimEnd();
        out.push(
          `<div class="md-code-wrap"><pre class="md-code"><code>${escapeHtml(codeText)}</code></pre><button type="button" class="btn btn-secondary btn-sm btn-copy-md-code">Copy</button></div>`
        );
        continue;
      }

      // Horizontal rule
      if (/^[-*_]{3,}$/.test(trimmed)) {
        out.push('<hr class="md-hr" />');
        i += 1;
        continue;
      }

      // Headings
      const hMatch = trimmed.match(/^(#{1,4})\s+(.*)$/);
      if (hMatch) {
        const level = hMatch[1].length;
        const tag = level <= 2 ? "h4" : "h5";
        out.push(`<${tag} class="md-h${level}">${renderInlineMd(hMatch[2])}</${tag}>`);
        i += 1;
        continue;
      }

      // Unordered list (supports indented sub-bullets cleanly)
      if (/^\s*[-*]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
          const isNested = /^\s{2,}[-*]\s+/.test(lines[i]);
          const content = lines[i].replace(/^\s*[-*]\s+/, "");
          items.push(
            `<li class="${isNested ? "md-li-sub" : ""}">${renderInlineMd(content)}</li>`
          );
          i += 1;
        }
        out.push(`<ul class="md-ul">${items.join("")}</ul>`);
        continue;
      }

      // Ordered list
      if (/^\s*\d+\.\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
          const content = lines[i].replace(/^\s*\d+\.\s+/, "");
          items.push(`<li>${renderInlineMd(content)}</li>`);
          i += 1;
        }
        out.push(`<ol class="md-ol">${items.join("")}</ol>`);
        continue;
      }

      // Paragraph
      const paraLines = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !lines[i].trim().startsWith("```") &&
        !/^[-*_]{3,}$/.test(lines[i].trim()) &&
        !/^#{1,4}\s+/.test(lines[i].trim()) &&
        !/^\s*[-*]\s+/.test(lines[i]) &&
        !/^\s*\d+\.\s+/.test(lines[i])
      ) {
        paraLines.push(lines[i].trim());
        i += 1;
      }
      out.push(`<p class="md-p">${renderInlineMd(paraLines.join(" "))}</p>`);
    }

    return out.join("\n");
  }

  function switchTab(tabName) {
    const prevTab = activeTabName;
    activeTabName = tabName;
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${tabName}`);
    });
    // Ensure applied/dismissed proposals start collapsed whenever the user visits Evolution
    if (tabName === "evolution" && prevTab !== "evolution") {
      openResolvedProposals.clear();
      proposalsList?.querySelectorAll("details.proposal-collapsed").forEach((det) => {
        det.open = false;
      });
    }
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  async function drawPngBlob(blob) {
    if (!previewCtx) return;
    try {
      const bmp = await createImageBitmap(blob);
      previewCtx.imageSmoothingEnabled = false;
      previewCtx.clearRect(0, 0, previewCanvas.width, previewCanvas.height);
      previewCtx.drawImage(bmp, 0, 0, previewCanvas.width, previewCanvas.height);
      bmp.close();
    } catch (_) {
      // Fallback for older browsers without createImageBitmap(Blob)
      const url = URL.createObjectURL(blob);
      const img = new Image();
      img.onload = () => {
        previewCtx.imageSmoothingEnabled = false;
        previewCtx.drawImage(img, 0, 0, previewCanvas.width, previewCanvas.height);
        URL.revokeObjectURL(url);
      };
      img.src = url;
    }
  }

  async function fetchSingleFrame() {
    try {
      const resp = await fetch(`/api/frame.png?t=${Date.now()}`, { cache: "no-store" });
      if (resp.ok) {
        await drawPngBlob(await resp.blob());
      }
    } catch (_) {}
  }

  function indexOfBytes(haystack, needle, fromIndex = 0) {
    outer: for (let i = fromIndex; i <= haystack.length - needle.length; i++) {
      for (let j = 0; j < needle.length; j++) {
        if (haystack[i + j] !== needle[j]) continue outer;
      }
      return i;
    }
    return -1;
  }

  function concatBytes(a, b) {
    const out = new Uint8Array(a.length + b.length);
    out.set(a, 0);
    out.set(b, a.length);
    return out;
  }

  async function startLiveStream() {
    // Parse multipart/x-mixed-replace PNG frames directly onto <canvas> so Safari,
    // Chrome, and Firefox all render pixel-perfect 1-bit PNGs with zero flicker.
    const pngSig = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    const pngIend = new Uint8Array([0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82]);

    while (true) {
      try {
        const resp = await fetch(`/api/screen/stream?t=${Date.now()}`, { cache: "no-store" });
        if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);
        const reader = resp.body.getReader();
        let buffer = new Uint8Array(0);

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer = concatBytes(buffer, value);

          while (true) {
            const start = indexOfBytes(buffer, pngSig, 0);
            if (start === -1) {
              if (buffer.length > 65536) buffer = new Uint8Array(0);
              break;
            }
            const end = indexOfBytes(buffer, pngIend, start + pngSig.length);
            if (end === -1) {
              if (start > 0) buffer = buffer.slice(start);
              break;
            }
            const pngBytes = buffer.slice(start, end + pngIend.length);
            buffer = buffer.slice(end + pngIend.length);
            await drawPngBlob(new Blob([pngBytes], { type: "image/png" }));
          }
        }
      } catch (_) {
        await fetchSingleFrame();
        await new Promise((r) => setTimeout(r, 1000));
      }
    }
  }

  function renderAnimationControls(anim) {
    if (!anim) return;
    motionEnabled = Boolean(anim.enabled);
    motionIntervalSec = Number(anim.interval_seconds || 0.5);
    cadenceMode = anim.cadence_mode || "web";

    btnToggleMotion.textContent = motionEnabled ? "Pause" : "Play";
    btnToggleMotion.classList.toggle("active", motionEnabled);

    const clampedSlider = Math.max(0.2, Math.min(5.0, motionIntervalSec));
    if (document.activeElement !== speedSlider) {
      speedSlider.value = String(clampedSlider);
    }
    const fps = motionIntervalSec > 0 ? (1 / motionIntervalSec).toFixed(1) : "0.0";
    speedReadout.textContent = `${motionIntervalSec.toFixed(2)}s (${fps} FPS)`;

    frameIndicator.textContent = anim.frame_label || `Frame ${(anim.frame_index ?? 0) + 1}/${anim.frame_count ?? 4}`;
    btnCadenceWeb.classList.toggle("active", cadenceMode === "web");
    btnCadenceEink.classList.toggle("active", cadenceMode === "eink");
  }

  function startFrameIndicatorPoll() {
    if (animPollTimer) clearInterval(animPollTimer);
    animPollTimer = setInterval(async () => {
      if (document.hidden || !motionEnabled) return;
      try {
        const anim = await apiJson("/api/animation");
        renderAnimationControls(anim);
      } catch (_) {}
    }, 330);
  }

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const err = await resp.json();
        detail = err.detail || detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return resp.json();
  }

  // ---- Sprite Preview Dropdowns ----

  function populatePluginDropdowns(plugins) {
    const prevPlugin = pluginSelect.value;
    const prevEmotion = emotionSelect.value;
    pluginSelect.innerHTML = "";
    plugins.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = `${p.name} (${p.id})`;
      if (p.id === prevPlugin) opt.selected = true;
      pluginSelect.appendChild(opt);
    });
    updateEmotionDropdown(prevEmotion);
  }

  function updateEmotionDropdown(preferredEmotion = null) {
    const plugin = pluginsCache.find((p) => p.id === pluginSelect.value);
    emotionSelect.innerHTML = "";
    if (!plugin) return;
    Object.keys(plugin.sprites || {}).forEach((em) => {
      const opt = document.createElement("option");
      opt.value = em;
      opt.textContent = em;
      if (preferredEmotion && em === preferredEmotion) opt.selected = true;
      emotionSelect.appendChild(opt);
    });
    updateSpriteDescription();
  }

  function updateSpriteDescription() {
    const plugin = pluginsCache.find((p) => p.id === pluginSelect.value);
    const desc = plugin?.sprites?.[emotionSelect.value] || "";
    spriteDesc.textContent = desc;
  }

  // ---- Render Live State & Dynamic Scenarios ----

  function renderState(state, { forceDomRefresh = false } = {}) {
    const display = state.display || {};
    const frame = state.frame || {};
    const ctx = state.context || {};
    const ambient = ctx.ambient_data || {};

    backendPill.textContent = `display: ${display.backend || "mock"}`;
    const activeBrain = state.active_brain || {};
    const soulData = state.soul || {};
    const soulIdentity = soulData.identity || {};

    if (activeBrain.mode === "llm") {
      aiPill.textContent = `ai: ${activeBrain.provider_name} [${activeBrain.model}]`;
    } else {
      aiPill.textContent = "ai: autonomous-soul";
    }

    if (activeBrainBanner && activeBrainText) {
      const isLlm = activeBrain.mode === "llm";
      activeBrainBanner.classList.toggle("llm", isLlm);
      activeBrainBanner.classList.toggle("fallback", !isLlm);
      activeBrainText.textContent =
        activeBrain.banner || "Fallback: On-Device Autonomous Soul";
    }

    if (bannerCabinFeverTag) {
      const cf = soulIdentity.cabin_fever ?? 0;
      const offMins = soulIdentity.offline_minutes ?? 0;
      bannerCabinFeverTag.textContent =
        offMins > 0
          ? `Cabin Fever: ${cf}/100 (${offMins}m offline)`
          : `Cabin Fever: ${cf}/100`;
      bannerCabinFeverTag.classList.toggle("status-cooldown", cf >= 75);
      bannerCabinFeverTag.classList.toggle("status-online", cf < 40);
    }

    if (state.models_chain) {
      const modelsSig = JSON.stringify(state.models_chain);
      if (forceDomRefresh || modelsSig !== lastModelsSignature) {
        lastModelsSignature = modelsSig;
        renderModelsChain(state.models_chain);
      }
    }
    if (state.soul) {
      renderSoul(state.soul);
    }

    cycleLabel.textContent = `Mode: ${display.last_refresh_mode || "none"} (${display.partial_since_full ?? 0}/${display.full_refresh_every ?? 8} partial, #${display.total_updates ?? 0})`;
    updatedLabel.textContent = `Updated: ${display.last_updated_iso ? display.last_updated_iso.replace("T", " ") : "--"}`;

    if (frame.plugin_id && frame.emotion) {
      activeSpriteLabel.textContent = `${frame.plugin_id}/${frame.emotion}${frame.is_sleep ? " [DARK]" : ""}`;
    }

    if (state.animation) {
      renderAnimationControls(state.animation);
    }

    const tempStr =
      ambient.temperature_c !== undefined && ambient.temperature_c !== null
        ? `${ambient.temperature_c}°C`
        : "--°C";
    const cityStr = ambient.city || "Stockholm";
    const condStr = ambient.weather_condition ? ` (${ambient.weather_condition})` : "";
    const simTag = ctx.simulated_scenario ? ` | SIM: ${ctx.simulated_scenario}` : "";

    const vitalsParts = [];
    if (ambient.cpu_temp_c !== undefined && ambient.cpu_temp_c !== null) {
      vitalsParts.push(`CPU ${ambient.cpu_temp_c}°C`);
    }
    if (ambient.mem_pct !== undefined && ambient.mem_pct !== null) {
      vitalsParts.push(`RAM ${ambient.mem_pct}%`);
    }
    if (ambient.cpu_pct !== undefined && ambient.cpu_pct !== null) {
      vitalsParts.push(`Load ${ambient.cpu_pct}%`);
    }
    if (ambient.disk_pct !== undefined && ambient.disk_pct !== null) {
      vitalsParts.push(`Disk ${ambient.disk_pct}%`);
    }
    if (ambient.online !== undefined) {
      vitalsParts.push(ambient.online ? "Online" : "OFFLINE");
    }
    const vitalsHtml = vitalsParts.length
      ? `<span class="${ambient.online === false ? "vitals-warn" : ""}"><strong>Vitals:</strong> ${escapeHtml(vitalsParts.join(" · "))}</span>`
      : "";

    const ageInfo = ambient.sloth_age;
    const ageHtml = ageInfo
      ? `<span><strong>Sloth Age:</strong> ${escapeHtml(ageInfo.born_today ? "Born today (Day 0)" : `${ageInfo.days_old}d old`)}</span>`
      : "";

    contextStrip.innerHTML = `
      <span><strong>Time:</strong> ${escapeHtml(ctx.local_date_str || "--")} ${escapeHtml(ctx.local_time_str || "--")}</span>
      <span><strong>Active Plugin:</strong> ${escapeHtml(frame.plugin_name || "--")}</span>
      <span><strong>Weather:</strong> ${escapeHtml(cityStr)} ${escapeHtml(tempStr)}${escapeHtml(condStr)}</span>
      ${ageHtml}
      ${vitalsHtml}
    `;

    pluginsCache = state.plugins || [];
    pluginCountBadge.textContent = String(pluginsCache.length);
    populatePluginDropdowns(pluginsCache);
    if (state.rotation) {
      const rot = state.rotation;
      const n = Number(rot.spotlight_every_n_cycles || 4);
      if (spotlightCadenceSelect && document.activeElement !== spotlightCadenceSelect) {
        const strN = String(n);
        if (!Array.from(spotlightCadenceSelect.options).some((o) => o.value === strN)) {
          const opt = document.createElement("option");
          opt.value = strN;
          opt.textContent = `Every ${n} cycles`;
          spotlightCadenceSelect.appendChild(opt);
        }
        spotlightCadenceSelect.value = strN;
      }
      if (rotationSlotTag) {
        rotationSlotTag.textContent = n <= 1 ? "Always" : `Slot ${rot.next_slot || 1}/${n}`;
      }
    }
    const pluginsSig = JSON.stringify(pluginsCache);
    const shouldRenderPlugins =
      forceDomRefresh ||
      (!isEditingInside(installedPluginsList) && pluginsSig !== lastPluginsSignature);
    if (shouldRenderPlugins) {
      lastPluginsSignature = pluginsSig;
      renderInstalledPlugins(pluginsCache);
    }
  }

  // ---- Plugin Hub Rendering ----

  function renderDateEventsWidget(pluginId, field, currentVal) {
    const isCalendar = field.type === "calendar_events";
    const events = Array.isArray(currentVal) ? currentVal : [];
    const aiRes = lastEventAiResult[`${pluginId}:${field.key}`];
    const nowIso = new Date().toISOString().slice(0, 16).replace("T", " ");

    const aiBannerHtml = aiRes
      ? `
        <div class="ai-review-banner">
          <div class="ai-review-top">
            <span class="tag tag-llm">AI Suggested Face: ${escapeHtml(aiRes.ai_suggestion?.emotion || "--")}</span>
            <span class="tag">fit: ${escapeHtml(aiRes.ai_suggestion?.fit_quality || "--")}</span>
            <span class="tag">${escapeHtml(aiRes.ai_suggestion?.model || "local")}</span>
          </div>
          <p class="ai-review-reason">${escapeHtml(aiRes.ai_suggestion?.reason || "")}</p>
          ${
            aiRes.proposal
              ? `<div class="ai-proposal-callout">
                   <span><strong>New Sprite Proposal Created:</strong> ${escapeHtml(aiRes.proposal.title)}</span>
                   <button type="button" class="btn btn-primary btn-sm btn-goto-evolution">View in Evolution Tab</button>
                 </div>`
              : ""
          }
        </div>
      `
      : "";

    const rowsHtml = events.length
      ? events
          .map((ev) => {
            const whenStr = isCalendar
              ? `${ev.date || ""} ${ev.time || ""}`.trim()
              : (ev.full_date || ev.date || "");
            const isPast = isCalendar && whenStr && whenStr < nowIso;
            return `
            <div class="date-event-item ${isPast ? "past-event" : ""}">
              <div class="date-event-meta">
                <span class="tag tag-frame">${escapeHtml(whenStr)}</span>
                <strong>${escapeHtml(ev.description)}</strong>
                <span class="tag tag-active">face: ${escapeHtml(ev.emotion || "auto")}</span>
                ${isPast ? '<span class="tag">PAST</span>' : ""}
                ${ev.proposal_id ? `<span class="tag">proposal: ${escapeHtml(ev.proposal_id)}</span>` : ""}
              </div>
              ${ev.ai_reason ? `<div class="date-event-reason">${escapeHtml(ev.ai_reason)}</div>` : ""}
              <div class="date-event-actions">
                <button type="button" class="btn btn-secondary btn-sm btn-preview-date-event"
                  data-plugin-id="${escapeHtml(pluginId)}"
                  data-emotion="${escapeHtml(ev.emotion || "")}"
                  data-desc="${escapeHtml(ev.description || "")}">Preview Face</button>
                <button type="button" class="btn btn-ghost btn-sm btn-delete-date-event"
                  data-plugin-id="${escapeHtml(pluginId)}"
                  data-setting-key="${escapeHtml(field.key)}"
                  data-event-id="${escapeHtml(ev.id)}">Remove</button>
              </div>
            </div>
          `;
          })
          .join("")
      : `<p class="muted">${
          isCalendar
            ? "No appointments scheduled yet. Add a date, time, and description below—AI picks a starter face and proposes bespoke sprites (e.g. a dog for a vet visit)."
            : "No dates added yet. Add a birthday or milestone below (recurs every year) and AI will match a face or propose a new one."
        }</p>`;

    const timeInputHtml = isCalendar
      ? `<input type="time" class="de-time-input" value="13:00" aria-label="Event time" />`
      : "";
    const placeholderText = isCalendar
      ? "Description (e.g. Vet appointment for our dog)"
      : "Description (e.g. My birthday or Mom's birthday)";

    return `
      <div class="date-events-widget full-span" data-plugin-id="${escapeHtml(pluginId)}" data-setting-key="${escapeHtml(field.key)}" data-widget-type="${escapeHtml(field.type)}">
        <div class="date-events-header">
          <label>${escapeHtml(field.label)}</label>
          <span class="setting-help">${escapeHtml(field.description)}</span>
        </div>
        <div class="date-event-add-row ${isCalendar ? "has-time" : ""}">
          <input type="date" class="de-date-input" aria-label="Event date" />
          ${timeInputHtml}
          <input type="text" class="de-desc-input" maxlength="200" placeholder="${escapeHtml(placeholderText)}" />
          <button type="button" class="btn btn-primary btn-sm btn-add-date-event"
            data-plugin-id="${escapeHtml(pluginId)}"
            data-setting-key="${escapeHtml(field.key)}">Add &amp; Ask AI</button>
        </div>
        <div class="de-inline-msg" aria-live="polite"></div>
        ${aiBannerHtml}
        <div class="date-event-list">${rowsHtml}</div>
      </div>
    `;
  }

  function renderSettingInput(pluginId, field, currentVal) {
    if (field.type === "date_events" || field.type === "calendar_events") {
      return renderDateEventsWidget(pluginId, field, currentVal);
    }
    const inputId = `setting-${pluginId}-${field.key}`;
    if (field.type === "boolean") {
      const checked = currentVal ? "checked" : "";
      return `
        <div class="form-row">
          <label class="checkbox-row" for="${escapeHtml(inputId)}">
            <input type="checkbox" id="${escapeHtml(inputId)}" data-key="${escapeHtml(field.key)}" data-type="boolean" ${checked} />
            <span>${escapeHtml(field.label)}</span>
          </label>
          <span class="setting-help">${escapeHtml(field.description)}</span>
        </div>
      `;
    }
    if (field.type === "list") {
      const textVal = Array.isArray(currentVal) ? currentVal.join("\n") : String(currentVal ?? "");
      return `
        <div class="form-row">
          <label for="${escapeHtml(inputId)}">${escapeHtml(field.label)}</label>
          <textarea id="${escapeHtml(inputId)}" data-key="${escapeHtml(field.key)}" data-type="list">${escapeHtml(textVal)}</textarea>
          <span class="setting-help">${escapeHtml(field.description)}</span>
        </div>
      `;
    }
    const inputType = field.type === "number" ? "number" : "text";
    const stepAttr = field.type === "number" ? 'step="any"' : "";
    return `
      <div class="form-row">
        <label for="${escapeHtml(inputId)}">${escapeHtml(field.label)}</label>
        <input type="${inputType}" ${stepAttr} id="${escapeHtml(inputId)}" data-key="${escapeHtml(field.key)}" data-type="${escapeHtml(field.type)}" value="${escapeHtml(currentVal ?? "")}" />
        <span class="setting-help">${escapeHtml(field.description)}</span>
      </div>
    `;
  }

  function renderInstalledPlugins(plugins) {
    if (!plugins.length) {
      installedPluginsList.innerHTML = '<p class="muted">No plugins installed in ./plugins/.</p>';
      return;
    }

    installedPluginsList.innerHTML = plugins
      .map((p) => {
        const cardClasses = [
          "plugin-card",
          p.is_active ? "active-plugin" : "",
          !p.enabled ? "disabled-plugin" : "",
        ]
          .filter(Boolean)
          .join(" ");

        const activeTag = p.is_active ? '<span class="tag tag-active">ACTIVE</span>' : "";
        const errTag = p.last_error
          ? `<span class="tag" title="${escapeHtml(p.last_error)}">ERROR</span>`
          : "";
        const spriteCount = Object.keys(p.sprites || {}).length;

        const settingsSchema = p.settings_schema || [];
        const hasDateEvents = settingsSchema.some(
          (f) => f.type === "date_events" || f.type === "calendar_events"
        );
        const isOpen = openSettingsPlugins.has(p.id) || hasDateEvents;
        const settingsHtml = settingsSchema.length
          ? `
            <details class="plugin-settings-box" data-plugin-id="${escapeHtml(p.id)}" ${isOpen ? "open" : ""}>
              <summary>Configure Plugin (${settingsSchema.length})</summary>
              <form class="plugin-settings-form" data-plugin-id="${escapeHtml(p.id)}">
                <div class="settings-grid">
                  ${settingsSchema
                    .map((f) => renderSettingInput(p.id, f, p.settings?.[f.key] ?? f.default))
                    .join("")}
                </div>
                <button type="submit" class="btn btn-primary btn-sm">Save Settings</button>
              </form>
            </details>
          `
          : "";

        const guideHtml = p.setup_guide
          ? `
            <details class="plugin-settings-box plugin-guide-box" data-plugin-id="${escapeHtml(p.id)}" ${openGuidePlugins.has(p.id) ? "open" : ""}>
              <summary>Quick Setup Guide</summary>
              <div class="plugin-guide-md">${renderMarkdownSafe(p.setup_guide)}</div>
            </details>
          `
          : "";

        const openPanelBtn = p.ui_panel
          ? `<button type="button" class="btn btn-primary btn-sm btn-open-plugin-panel" data-plugin-id="${escapeHtml(p.id)}">Open ${escapeHtml(p.ui_panel.tab_label || p.name)} &rarr;</button>`
          : "";

        return `
          <article class="${cardClasses}">
            <div class="plugin-card-top">
              <div>
                <div class="plugin-title-row">
                  <h3>${escapeHtml(p.name)}</h3>
                  <span class="tag">v${escapeHtml(p.version)}</span>
                  <span class="tag">priority: ${escapeHtml(p.priority)}</span>
                  <span class="tag">${spriteCount} sprites</span>
                  ${activeTag}
                  ${errTag}
                </div>
                <p class="plugin-desc">${escapeHtml(p.description)}</p>
              </div>
              <div class="plugin-actions">
                ${openPanelBtn}
                <label class="toggle-label">
                  <input type="checkbox" class="plugin-enable-toggle" data-plugin-id="${escapeHtml(p.id)}" ${p.enabled ? "checked" : ""} />
                  <span>${p.enabled ? "Enabled" : "Disabled"}</span>
                </label>
                <button class="btn btn-secondary btn-sm btn-test-plugin" data-plugin-id="${escapeHtml(p.id)}">Test Now</button>
              </div>
            </div>
            ${guideHtml}
            ${settingsHtml}
          </article>
        `;
      })
      .join("");

    // Bind toggles
    installedPluginsList.querySelectorAll(".plugin-enable-toggle").forEach((chk) => {
      chk.addEventListener("change", () => {
        const pid = chk.dataset.pluginId;
        const enabled = chk.checked;
        runAction(
          () =>
            apiJson(`/api/plugins/${encodeURIComponent(pid)}`, {
              method: "PATCH",
              body: JSON.stringify({ enabled }),
            }),
          `${pid} ${enabled ? "enabled" : "disabled"}`
        );
      });
    });

    // Bind Test Now buttons
    installedPluginsList.querySelectorAll(".btn-test-plugin").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.pluginId;
        runAction(
          async () => {
            await apiJson(`/api/plugins/${encodeURIComponent(pid)}/test`, { method: "POST" });
            switchTab("screen");
          },
          `Testing plugin: ${pid}`,
          { button: btn, busyLabel: "Testing..." }
        );
      });
    });

    // Track details open/close state across re-renders
    installedPluginsList.querySelectorAll(".plugin-settings-box:not(.plugin-guide-box)").forEach((det) => {
      det.addEventListener("toggle", () => {
        const pid = det.dataset.pluginId;
        if (!pid) return;
        if (det.open) openSettingsPlugins.add(pid);
        else openSettingsPlugins.delete(pid);
      });
    });

    installedPluginsList.querySelectorAll(".plugin-guide-box").forEach((det) => {
      det.addEventListener("toggle", () => {
        const pid = det.dataset.pluginId;
        if (!pid) return;
        if (det.open) openGuidePlugins.add(pid);
        else openGuidePlugins.delete(pid);
      });
    });

    installedPluginsList.querySelectorAll(".btn-open-plugin-panel").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.pluginId;
        if (pid) switchTab(`plugin-${pid}`);
      });
    });

    bindCopyCodeButtons(installedPluginsList);

    // Pressing Enter inside Special Date / Calendar inputs submits "Add & Ask AI" instead of outer form
    installedPluginsList
      .querySelectorAll(".de-date-input, .de-time-input, .de-desc-input")
      .forEach((inp) => {
        inp.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            const widget = inp.closest(".date-events-widget");
            widget?.querySelector(".btn-add-date-event")?.click();
          }
        });
      });

    async function submitDateEventWidget(widget) {
      if (!widget) return false;
      const dateInput = widget.querySelector(".de-date-input");
      const timeInput = widget.querySelector(".de-time-input");
      const descInput = widget.querySelector(".de-desc-input");
      const msgEl = widget.querySelector(".de-inline-msg");
      const addBtn = widget.querySelector(".btn-add-date-event");

      const dateVal = dateInput?.value?.trim() || "";
      const timeVal = timeInput ? timeInput.value.trim() : null;
      const descVal = descInput?.value?.trim() || "";
      const pid = widget.dataset.pluginId;
      const settingKey = widget.dataset.settingKey || "events";
      const isCalendar = widget.dataset.widgetType === "calendar_events";

      if (!dateVal) {
        if (msgEl) {
          msgEl.className = "de-inline-msg error";
          msgEl.textContent = "Please select a full date (year, month, and day) first.";
        }
        dateInput?.focus();
        showToast("Please pick a full date first.");
        return false;
      }
      if (isCalendar && !timeVal) {
        if (msgEl) {
          msgEl.className = "de-inline-msg error";
          msgEl.textContent = "Please choose an appointment time (HH:MM).";
        }
        timeInput?.focus();
        showToast("Please choose an appointment time.");
        return false;
      }
      if (!descVal) {
        if (msgEl) {
          msgEl.className = "de-inline-msg error";
          msgEl.textContent = "Please enter a short description for this event.";
        }
        descInput?.focus();
        showToast("Please enter an event description.");
        return false;
      }

      if (msgEl) {
        msgEl.className = "de-inline-msg";
        msgEl.textContent = "Asking AI to match a sprite and check for new face proposals...";
      }
      if (addBtn) {
        addBtn.disabled = true;
        addBtn.classList.add("btn-loading");
        addBtn.textContent = "Adding...";
      }
      openSettingsPlugins.add(pid);
      try {
        const bodyObj = { setting_key: settingKey, date: dateVal, description: descVal };
        if (timeVal) bodyObj.time = timeVal;
        const res = await apiJson(`/api/plugins/${encodeURIComponent(pid)}/events`, {
          method: "POST",
          body: JSON.stringify(bodyObj),
        });
        lastEventAiResult[`${pid}:${settingKey}`] = res;
        return true;
      } catch (err) {
        if (msgEl) {
          msgEl.className = "de-inline-msg error";
          msgEl.textContent = `Could not add event: ${err.message}`;
        }
        throw err;
      } finally {
        if (addBtn) {
          addBtn.classList.remove("btn-loading");
          addBtn.disabled = false;
          addBtn.textContent = "Add & Ask AI";
        }
      }
    }

    // Bind Date Events Add + Ask AI buttons
    installedPluginsList.querySelectorAll(".btn-add-date-event").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const widget = btn.closest(".date-events-widget");
        setBusy(true);
        try {
          const ok = await submitDateEventWidget(widget);
          if (ok) {
            await syncAll({ forceDomRefresh: true });
            showToast("Added event & consulted AI!");
          }
        } catch (err) {
          showToast(`Error: ${err.message}`);
        } finally {
          setBusy(false);
        }
      });
    });

    // Bind Date Event Delete buttons
    installedPluginsList.querySelectorAll(".btn-delete-date-event").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.pluginId;
        const settingKey = btn.dataset.settingKey || "events";
        const eventId = btn.dataset.eventId;
        openSettingsPlugins.add(pid);
        runAction(
          () =>
            apiJson(
              `/api/plugins/${encodeURIComponent(pid)}/events/${encodeURIComponent(eventId)}?setting_key=${encodeURIComponent(settingKey)}`,
              { method: "DELETE" }
            ),
          "Removed date event",
          { button: btn, busyLabel: "..." }
        );
      });
    });

    // Bind Date Event Preview Face buttons
    installedPluginsList.querySelectorAll(".btn-preview-date-event").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.pluginId;
        const emotion = btn.dataset.emotion;
        const desc = btn.dataset.desc;
        runAction(
          async () => {
            await apiJson("/api/preview", {
              method: "POST",
              body: JSON.stringify({ plugin_id: pid, emotion }),
            });
            switchTab("screen");
          },
          `Previewed ${emotion} for "${desc}"`,
          { button: btn, busyLabel: "Previewing..." }
        );
      });
    });

    // Bind Jump to Evolution tab buttons inside AI review callout
    installedPluginsList.querySelectorAll(".btn-goto-evolution").forEach((btn) => {
      btn.addEventListener("click", () => switchTab("evolution"));
    });

    // Bind inline settings forms
    installedPluginsList.querySelectorAll(".plugin-settings-form").forEach((form) => {
        form.addEventListener("submit", async (e) => {
          e.preventDefault();
          const pid = form.dataset.pluginId;
          const payload = {};
          form.querySelectorAll("[data-key]").forEach((el) => {
            const key = el.dataset.key;
            const type = el.dataset.type;
            if (type === "date_events" || type === "calendar_events") {
              return;
            } else if (type === "boolean") {
              payload[key] = el.checked;
            } else if (type === "number") {
              payload[key] = el.value === "" ? 0 : Number(el.value);
            } else if (type === "list") {
              payload[key] = el.value
                .split(/\r?\n/)
                .map((s) => s.trim())
                .filter(Boolean);
            } else {
              payload[key] = el.value;
            }
          });
          const pendingWidgets = Array.from(form.querySelectorAll(".date-events-widget")).filter(
            (w) => {
              const d = w.querySelector(".de-date-input")?.value?.trim() || "";
              const desc = w.querySelector(".de-desc-input")?.value?.trim() || "";
              return Boolean(d || desc);
            }
          );
          const saveBtn = form.querySelector('button[type="submit"]');
          await withButtonLoading(
            saveBtn,
            async () => {
              setBusy(true);
              try {
                for (const w of pendingWidgets) {
                  const ok = await submitDateEventWidget(w);
                  if (!ok) return;
                }
                if (Object.keys(payload).length > 0) {
                  await apiJson(`/api/plugins/${encodeURIComponent(pid)}`, {
                    method: "PATCH",
                    body: JSON.stringify({ settings: payload }),
                  });
                }
                await syncAll({ forceDomRefresh: true });
                showToast(
                  pendingWidgets.length ? `Saved event & settings for ${pid}!` : `Saved settings for ${pid}`
                );
              } catch (err) {
                showToast(`Error: ${err.message}`);
              } finally {
                setBusy(false);
              }
            },
            "Saving..."
          );
        });
    });
  }

  function renderRemoteRegistry(reg) {
    if (!reg || !remoteRegistryList) return;
    const sources = reg.sources || [];
    const primaryUrl = sources[0]?.url || "Not configured";
    const plugins = reg.plugins || [];
    const updatesCount = reg.updates_available ?? 0;
    const compatibleUpdatesCount = plugins.filter(
      (p) => p.update_available && p.compatible && !p.local_override
    ).length;

    if (btnUpdateAllPlugins) {
      if (compatibleUpdatesCount > 0) {
        btnUpdateAllPlugins.style.display = "";
        btnUpdateAllPlugins.dataset.count = String(compatibleUpdatesCount);
        if (!btnUpdateAllPlugins.classList.contains("btn-loading")) {
          btnUpdateAllPlugins.textContent = `Update All (${compatibleUpdatesCount})`;
        }
      } else {
        btnUpdateAllPlugins.style.display = "none";
        btnUpdateAllPlugins.dataset.count = "0";
      }
    }

    if (registryStatusTag) {
      if (reg.last_error) {
        registryStatusTag.textContent = "Fetch Error";
        registryStatusTag.className = "tag status-cooldown";
      } else if (!reg.last_checked_at) {
        registryStatusTag.textContent = "Ready to Check";
        registryStatusTag.className = "tag";
      } else if (updatesCount > 0) {
        registryStatusTag.textContent = `${updatesCount} Update(s) Available`;
        registryStatusTag.className = "tag tag-frame";
      } else {
        registryStatusTag.textContent = `${plugins.length} Plugin(s) Synced`;
        registryStatusTag.className = "tag status-online";
      }
    }

    if (registryMetaStrip) {
      const checkedStr = reg.last_checked_at
        ? reg.last_checked_at.replace("T", " ")
        : "Not checked yet";
      const errHtml = reg.last_error
        ? `<span class="vitals-warn"><strong>Error:</strong> ${escapeHtml(reg.last_error)}</span>`
        : "";
      registryMetaStrip.innerHTML = `
        <span><strong>Source:</strong> <code>${escapeHtml(primaryUrl)}</code></span>
        <span><strong>Last Checked:</strong> ${escapeHtml(checkedStr)}</span>
        <span><strong>Auth:</strong> ${reg.token_configured ? "GitHub Token Set" : "Public Raw"}</span>
        ${errHtml}
      `;
    }

    if (!plugins.length) {
      remoteRegistryList.innerHTML = reg.last_checked_at
        ? '<p class="muted">No plugins returned from the configured registry URL.</p>'
        : '<p class="muted">Click &ldquo;Check for Updates&rdquo; to fetch live plugins from GitHub.</p>';
      return;
    }

    remoteRegistryList.innerHTML = plugins
      .map((p) => {
        const previewHtml = p.preview_sprite_url
          ? `<img class="registry-preview-img" src="${escapeHtml(p.preview_sprite_url)}" alt="${escapeHtml(p.name)} sprite" loading="lazy" />`
          : "";
        let statusTag = '<span class="tag">AVAILABLE</span>';
        let btnLabel = `Install v${p.version}`;
        let btnClass = "btn-primary";
        let btnDisabled = !p.compatible;
        let btnTitle = "";
        if (p.local_override) {
          statusTag = `<span class="tag status-online">LOCAL EVOLVED (v${escapeHtml(p.installed_version)})</span>`;
          btnLabel = `Protected (./data/local_plugins/)`;
          btnClass = "btn-secondary";
          btnDisabled = true;
          btnTitle = "Protected local evolution in ./data/local_plugins/ — never overwritten by remote updates.";
        } else if (p.update_available) {
          statusTag = `<span class="tag tag-frame">UPDATE: v${escapeHtml(p.installed_version)} &rarr; v${escapeHtml(p.version)}</span>`;
          btnLabel = `Update to v${p.version}`;
          btnClass = "btn-primary";
        } else if (p.installed) {
          statusTag = `<span class="tag tag-active">INSTALLED (v${escapeHtml(p.installed_version)})</span>`;
          btnLabel = `Reinstall v${p.version}`;
          btnClass = "btn-secondary";
        }

        return `
          <article class="hub-card">
            <div class="registry-card-head">
              ${previewHtml}
              <div>
                <div class="plugin-title-row">
                  <h3>${escapeHtml(p.name)}</h3>
                  <span class="tag">v${escapeHtml(p.version)}</span>
                  <span class="tag">priority: ${escapeHtml(p.priority)}</span>
                  ${statusTag}
                </div>
                <p class="plugin-desc">${escapeHtml(p.description)}</p>
                ${p.changelog ? `<p class="registry-changelog"><strong>Changelog:</strong> ${escapeHtml(p.changelog)}</p>` : ""}
              </div>
            </div>
            <div class="btn-row">
              <button class="btn ${btnClass} btn-sm btn-install-remote" data-plugin-id="${escapeHtml(p.id)}" title="${escapeHtml(btnTitle)}" ${btnDisabled ? "disabled" : ""}>
                ${escapeHtml(p.compatible ? btnLabel : `Requires Core >= ${p.min_core_version}`)}
              </button>
            </div>
          </article>
        `;
      })
      .join("");

    remoteRegistryList.querySelectorAll(".btn-install-remote").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.pluginId;
        const origLabel = btn.textContent.trim();
        const busyLabel = origLabel.toLowerCase().startsWith("update")
          ? "Updating..."
          : origLabel.toLowerCase().startsWith("reinstall")
            ? "Reinstalling..."
            : "Installing...";
        runAction(
          () => apiJson(`/api/registry/install/${encodeURIComponent(pid)}`, { method: "POST" }),
          `Installed ${pid} from GitHub Registry & hot-reloaded!`,
          { button: btn, busyLabel }
        );
      });
    });
  }

  function renderHubCatalog(packages) {
    if (!packages.length) {
      hubRegistryList.innerHTML = '<p class="muted">No .zip packages found in ./hub_registry/.</p>';
      return;
    }

    hubRegistryList.innerHTML = packages
      .map(
        (pkg) => `
        <article class="hub-card">
          <div>
            <div class="plugin-title-row">
              <h3>${escapeHtml(pkg.name)}</h3>
              <span class="tag">v${escapeHtml(pkg.version)}</span>
              <span class="tag">priority: ${escapeHtml(pkg.priority)}</span>
            </div>
            <p class="plugin-desc">${escapeHtml(pkg.description)}</p>
          </div>
          <div class="btn-row">
            <button class="btn ${pkg.installed ? "btn-secondary" : "btn-primary"} btn-sm btn-install-hub" data-plugin-id="${escapeHtml(pkg.id)}">
              ${pkg.installed ? "Reinstall from Hub" : "Install & Hot-Reload"}
            </button>
          </div>
        </article>
      `
      )
      .join("");

    hubRegistryList.querySelectorAll(".btn-install-hub").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.pluginId;
        runAction(
          () => apiJson(`/api/hub/install/${encodeURIComponent(pid)}`, { method: "POST" }),
          `Installed & hot-reloaded ${pid}!`,
          { button: btn, busyLabel: "Installing..." }
        );
      });
    });
  }

  // ---- v2.0 Models / Brain Chain Manager ----

  function formatProviderStatusBadge(p) {
    if (!p.enabled || p.status === "disabled") {
      return '<span class="tag status-disabled">Disabled</span>';
    }
    if (p.status === "online") {
      const lat = p.last_latency_ms != null ? ` (${p.last_latency_ms} ms)` : "";
      return `<span class="tag status-online">Online${lat}</span>`;
    }
    if (p.status === "cooldown" || p.status === "offline") {
      const rem = p.cooldown_remaining_sec > 0 ? ` (${p.cooldown_remaining_sec}s)` : "";
      return `<span class="tag status-cooldown">Cooldown / Offline${rem}</span>`;
    }
    return '<span class="tag">Idle</span>';
  }

  function resetModelForm() {
    mpIdInput.value = "";
    mpNameInput.value = "";
    mpTypeSelect.value = "openai_compat";
    mpBaseUrlInput.value = "";
    mpApiKeyInput.value = "";
    mpModelInput.value = "";
    mpTimeoutInput.value = "10";
    mpFetchedSelect.style.display = "none";
    mpFetchedSelect.innerHTML = "";
    modelFormTitle.textContent = "Add New Model Provider";
    btnSaveModel.textContent = "Add Provider to Chain";
    btnCancelEditModel.style.display = "none";
  }

  function startEditModel(providerId) {
    const p = modelsCache.find((item) => item.id === providerId);
    if (!p) return;
    mpIdInput.value = p.id;
    mpNameInput.value = p.name || "";
    mpTypeSelect.value = p.provider_type || "openai_compat";
    mpBaseUrlInput.value = p.base_url || "";
    mpApiKeyInput.value = "";
    mpApiKeyInput.placeholder = p.has_api_key
      ? `Stored key (${p.api_key_masked}) — leave blank to keep`
      : "Optional for local Ollama";
    mpModelInput.value = p.model || "";
    mpTimeoutInput.value = String(p.timeout_sec ?? 10);
    mpFetchedSelect.style.display = "none";
    modelFormTitle.textContent = `Edit Provider: ${p.name}`;
    btnSaveModel.textContent = "Save Provider Changes";
    btnCancelEditModel.style.display = "inline-flex";
    modelProviderForm.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function renderPoolRouter(poolRouter) {
    if (!llmRouterPools) return;
    if (!poolRouter || !poolRouter.pools) {
      if (llmRouterMeta) {
        llmRouterMeta.textContent = "Config-driven LLM Pool Router is disabled or no config file was found.";
      }
      llmRouterPools.innerHTML =
        '<p class="muted">Mount or edit <code>./config/llm_router.yaml</code> (or <code>./data/config/llm_router.yaml</code>) to enable pool routing.</p>';
      return;
    }

    const sched = poolRouter.scheduler || {};
    const reset = poolRouter.reset_policy || {};
    const effMin = poolRouter.effective_pulse_interval_minutes ?? sched.pulse_interval_minutes ?? 5;
    if (llmRouterMeta) {
      llmRouterMeta.innerHTML = `
        <span><strong>Config:</strong> <code>${escapeHtml(poolRouter.config_path || "config/llm_router.yaml")}</code></span>
        <span><strong>Pulse Cadence:</strong> ${escapeHtml(effMin)}m ${sched.adaptive_cadence ? "(adaptive)" : "(fixed)"}</span>
        <span><strong>Reflection Target:</strong> ~${escapeHtml(sched.reflection_target_minutes ?? 90)}m</span>
        <span><strong>Evolution Window:</strong> ${escapeHtml(sched.evolution_window || "00:05")} ${escapeHtml(sched.timezone || "")} (every ${escapeHtml(sched.evolution_interval_hours ?? 24)}h)</span>
        <span><strong>Quota Reset:</strong> ${escapeHtml(reset.reset_time || "00:00")} ${escapeHtml(reset.timezone || "")} (+${escapeHtml(reset.buffer_minutes ?? 1)}m)</span>
      `;
    }

    const modelsMap = poolRouter.models || {};
    const pools = Object.entries(poolRouter.pools);
    if (!pools.length) {
      llmRouterPools.innerHTML = '<p class="muted">No pools configured in llm_router.yaml.</p>';
      return;
    }

    llmRouterPools.innerHTML = pools
      .map(([name, pool]) => {
        const budget = pool.budget || {};
        const fallbackBadge = pool.fallback_pool
          ? `<span class="tag">&rarr; ${escapeHtml(pool.fallback_pool)}</span>`
          : '<span class="tag">terminal pool</span>';
        const chips = (pool.models || [])
          .map((mid) => {
            const m = modelsMap[mid] || {};
            const st = m.credentials_ready === false ? "no-key" : m.status || "ready";
            const statusCls =
              st === "ready"
                ? "status-online"
                : st === "cooldown"
                  ? "status-cooldown"
                  : st === "exhausted" || st === "no-key"
                    ? "status-disabled"
                    : "";
            const lim = m.limits || {};
            const tpmTag = lim.tpm && lim.tpm <= 32000 ? ` &middot; ${Math.round(lim.tpm / 1000)}K TPM` : "";
            const rpdStr =
              m.remaining_rpd != null && lim.rpd != null
                ? `${m.remaining_rpd}/${lim.rpd} RPD`
                : "";
            const note =
              st === "no-key"
                ? "no key"
                : st === "cooldown" && m.cooldown_remaining_sec > 0
                  ? `${m.cooldown_remaining_sec}s cd`
                  : st;
            return `<span class="tag ${statusCls}" title="${escapeHtml(m.provider || "")} (${escapeHtml(m.model_name || mid)})">${escapeHtml(mid)} &middot; ${escapeHtml(rpdStr)}${tpmTag} [${escapeHtml(note)}]</span>`;
          })
          .join("");

        return `
          <article class="plugin-card">
            <div class="plugin-card-top">
              <div>
                <div class="plugin-title-row">
                  <h3><code>${escapeHtml(name)}</code></h3>
                  <span class="tag tag-active">${escapeHtml(pool.ready_models ?? 0)}/${escapeHtml(pool.total_models ?? 0)} ready</span>
                  ${fallbackBadge}
                  <span class="tag">${escapeHtml(budget.memory_limit ?? 10)} mem &middot; ${escapeHtml(budget.max_output_tokens ?? 320)} tok &middot; ${escapeHtml(budget.shared_sprite_limit ?? 24)} sprites</span>
                </div>
                ${pool.description ? `<p class="plugin-desc">${escapeHtml(pool.description)}</p>` : ""}
                <div class="router-model-chips">${chips}</div>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  function renderModelsChain(chain) {
    if (!chain || !modelsChainList) return;
    renderPoolRouter(chain.pool_router);
    const providers = chain.providers || [];
    modelsCache = providers;
    if (modelCountBadge) modelCountBadge.textContent = String(providers.length);
    if (modelsActivePill) {
      modelsActivePill.textContent = chain.active_brain?.banner || "Fallback: On-Device Autonomous Soul";
    }

    if (!providers.length) {
      modelsChainList.innerHTML =
        '<p class="muted">No local/custom priority overrides configured. ByteSloth is routing through the LLM Pools above (and falls back to the On-Device Autonomous Soul Engine). Add local Ollama or custom servers below.</p>';
      return;
    }

    modelsChainList.innerHTML = providers
      .map((p, idx) => {
        const cardClasses = [
          "plugin-card",
          p.is_active ? "active-plugin" : "",
          !p.enabled ? "disabled-plugin" : "",
        ]
          .filter(Boolean)
          .join(" ");
        const typeLabel = p.provider_type === "gemini_native" ? "Gemini Native" : "OpenAI-Compat";
        const activeTag = p.is_active ? '<span class="tag tag-active">ACTIVE BRAIN</span>' : "";
        const keyInfo = p.has_api_key ? `Key: ${escapeHtml(p.api_key_masked)}` : "No API Key";
        const errLine = p.last_error
          ? `<div class="date-event-reason vitals-warn">Last error: ${escapeHtml(p.last_error)}</div>`
          : "";

        return `
          <article class="${cardClasses}">
            <div class="plugin-card-top">
              <div>
                <div class="plugin-title-row">
                  <span class="prio-badge">#${escapeHtml(p.priority)}</span>
                  <h3>${escapeHtml(p.name)}</h3>
                  <span class="tag">${escapeHtml(typeLabel)}</span>
                  <span class="tag tag-frame">${escapeHtml(p.model)}</span>
                  ${formatProviderStatusBadge(p)}
                  ${activeTag}
                </div>
                <p class="plugin-desc">
                  <code>${escapeHtml(p.base_url || "native-sdk")}</code>
                  &middot; Timeout: ${escapeHtml(p.timeout_sec)}s
                  &middot; ${keyInfo}
                </p>
                ${errLine}
              </div>
              <div class="plugin-actions">
                <button type="button" class="btn btn-secondary btn-icon btn-move-model"
                  data-id="${escapeHtml(p.id)}" data-dir="up" ${idx === 0 ? "disabled" : ""}
                  title="Move Up (Higher Priority)">&#9650;</button>
                <button type="button" class="btn btn-secondary btn-icon btn-move-model"
                  data-id="${escapeHtml(p.id)}" data-dir="down" ${idx === providers.length - 1 ? "disabled" : ""}
                  title="Move Down (Lower Priority)">&#9660;</button>
                <label class="toggle-label">
                  <input type="checkbox" class="model-enable-toggle" data-id="${escapeHtml(p.id)}" ${p.enabled ? "checked" : ""} />
                  <span>${p.enabled ? "Enabled" : "Disabled"}</span>
                </label>
                <button type="button" class="btn btn-secondary btn-sm btn-ping-model" data-id="${escapeHtml(p.id)}">Ping / Test</button>
                <button type="button" class="btn btn-secondary btn-sm btn-edit-model" data-id="${escapeHtml(p.id)}">Edit</button>
                <button type="button" class="btn btn-danger btn-sm btn-delete-model" data-id="${escapeHtml(p.id)}">Delete</button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    modelsChainList.querySelectorAll(".btn-move-model").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        const direction = btn.dataset.dir;
        runAction(
          () =>
            apiJson(`/api/models/${encodeURIComponent(id)}/move`, {
              method: "POST",
              body: JSON.stringify({ direction }),
            }),
          `Moved provider ${direction}`,
          { button: btn }
        );
      });
    });

    modelsChainList.querySelectorAll(".model-enable-toggle").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = chk.dataset.id;
        const enabled = chk.checked;
        runAction(
          () =>
            apiJson(`/api/models/${encodeURIComponent(id)}`, {
              method: "PATCH",
              body: JSON.stringify({ enabled }),
            }),
          `Provider ${enabled ? "enabled" : "disabled"}`
        );
      });
    });

    modelsChainList.querySelectorAll(".btn-ping-model").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        withButtonLoading(
          btn,
          async () => {
            setBusy(true);
            try {
              const res = await apiJson(`/api/models/${encodeURIComponent(id)}/ping`, {
                method: "POST",
              });
              if (res.chain) renderModelsChain(res.chain);
              if (res.ok) {
                showToast(`Ping OK: ${res.latency_ms} ms`);
              } else {
                showToast(`Ping failed (${res.latency_ms} ms): ${res.error || "Unreachable"}`);
              }
            } catch (err) {
              showToast(`Ping error: ${err.message}`);
            } finally {
              setBusy(false);
            }
          },
          "Pinging..."
        );
      });
    });

    modelsChainList.querySelectorAll(".btn-edit-model").forEach((btn) => {
      btn.addEventListener("click", () => startEditModel(btn.dataset.id));
    });

    modelsChainList.querySelectorAll(".btn-delete-model").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        runAction(
          () => apiJson(`/api/models/${encodeURIComponent(id)}`, { method: "DELETE" }),
          "Removed model provider",
          { button: btn, busyLabel: "Removing..." }
        );
      });
    });
  }

  // ---- v2.0 Soul & Memory Inspector ----

  function renderSoul(soul) {
    if (!soul || !soulTraitBars) return;
    const id = soul.identity || {};
    const memories = soul.memories || [];
    const episodic = soul.recent_episodic || [];
    const deck = soul.offline_deck || {};

    if (memoryCountBadge) memoryCountBadge.textContent = String(memories.length);

    if (soulStatsStrip) {
      soulStatsStrip.innerHTML = `
        <span><strong>Days Alive:</strong> ${escapeHtml(id.days_alive ?? 0)} (born ${escapeHtml(id.birth_date || "--")})</span>
        <span><strong>Total Thoughts:</strong> ${escapeHtml(id.total_thoughts ?? 0)}</span>
        <span><strong>Offline Streak:</strong> ${escapeHtml(id.offline_minutes ?? 0)} min</span>
        <span><strong>Reflection Cycle:</strong> ${escapeHtml(id.llm_cycles_since_reflection ?? 0)} / ${escapeHtml(soul.reflection_interval ?? 6)}</span>
        <span><strong>Last Brain:</strong> ${escapeHtml(id.last_provider_name ? `${id.last_provider_name} [${id.last_model}]` : "On-Device Autonomous Soul")}</span>
      `;
    }

    if (soulVoiceSummary) {
      soulVoiceSummary.textContent = id.personality_summary || "";
    }

    const schema = Array.isArray(soul.stat_schema) && soul.stat_schema.length
      ? soul.stat_schema
      : [
          { key: "restfulness", label: "Restfulness", kind: "vital", value: id.restfulness ?? 78, last_delta: 0, builtin: true },
          { key: "morale", label: "Mood / Morale", kind: "vital", value: id.morale ?? 76, last_delta: 0, builtin: true },
          { key: "fitness", label: "Physical Shape", kind: "vital", value: id.fitness ?? 60, last_delta: 0, builtin: true },
          { key: "focus", label: "Focus", kind: "vital", value: id.focus ?? 68, last_delta: 0, builtin: true },
          { key: "social", label: "Social Bond", kind: "vital", value: id.social ?? 65, last_delta: 0, builtin: true },
          { key: "satiety", label: "Satiety / Fika", kind: "vital", value: id.satiety ?? 72, last_delta: 0, builtin: true },
          { key: "stress", label: "Stress Load", kind: "pressure", value: id.stress ?? 18, last_delta: 0, builtin: true },
          { key: "caffeine_need", label: "Caffeine Need", kind: "pressure", value: id.caffeine_need ?? 58, last_delta: 0, builtin: true },
          { key: "cabin_fever", label: "Cabin Fever", kind: "pressure", value: id.cabin_fever ?? 0, last_delta: 0, builtin: true },
          { key: "sarcasm", label: "Sarcasm", kind: "trait", value: id.sarcasm ?? 65, last_delta: 0, builtin: true },
          { key: "curiosity", label: "Curiosity", kind: "trait", value: id.curiosity ?? 72, last_delta: 0, builtin: true },
          { key: "discipline", label: "Discipline", kind: "trait", value: id.discipline ?? 55, last_delta: 0, builtin: true },
          { key: "coziness", label: "Coziness", kind: "trait", value: id.coziness ?? 70, last_delta: 0, builtin: true },
        ];

    const fillClassFor = (s) => {
      const v = Number(s.value ?? 0);
      if (s.key === "cabin_fever") return v >= 75 ? "cabin-deep" : v >= 40 ? "cabin-mild" : "cabin-ok";
      if (s.key === "caffeine_need") return "caffeine";
      if (s.kind === "pressure") return v >= 70 ? "cabin-deep" : v >= 40 ? "cabin-mild" : "cabin-ok";
      if (s.kind === "trait") return s.key === "curiosity" ? "curiosity" : s.builtin ? "" : "custom";
      if (v <= 25) return "cabin-deep";
      if (v <= 45) return "cabin-mild";
      return "morale";
    };

    const renderStatCard = (s) => {
      const val = Math.max(0, Math.min(100, Number(s.value ?? 0)));
      const d = Number(s.last_delta ?? 0);
      let deltaHtml = "";
      if (d !== 0) {
        const isGood = s.kind === "pressure" ? d < 0 : d > 0;
        const sign = d > 0 ? `+${d}` : String(d);
        deltaHtml = `<span class="stat-delta-pill ${isGood ? "pos" : "neg"}">${escapeHtml(sign)}</span>`;
      }
      const label =
        s.key === "cabin_fever"
          ? `${s.label} (${soul.cabin_fever_stage || "none"})`
          : s.label;
      return `
        <div class="trait-card" title="${escapeHtml(s.description || "")}">
          <div class="trait-header">
            <strong>${escapeHtml(label)}</strong>
            <span class="trait-value">${deltaHtml}${escapeHtml(val)} / 100</span>
          </div>
          <div class="trait-track">
            <div class="trait-fill ${fillClassFor(s)}" style="width: ${val}%"></div>
          </div>
        </div>
      `;
    };

    const liveVitals = schema.filter((s) => s.builtin !== false && (s.kind === "vital" || s.kind === "pressure"));
    const dnaTraits = schema.filter((s) => s.builtin !== false && s.kind === "trait");
    const customStats = schema.filter((s) => s.builtin === false);
    const lastSrc = id.last_stat_source ? ` · last action: ${escapeHtml(id.last_stat_source)}` : "";

    const groups = [
      `<div class="soul-stat-group"><div class="soul-stat-group-title">Live Vitals &amp; Pressure Gauges<span class="muted">${lastSrc}</span></div><div class="trait-bars-grid">${liveVitals.map(renderStatCard).join("")}</div></div>`,
      `<div class="soul-stat-group"><div class="soul-stat-group-title">Personality DNA <span class="muted">(slow-evolving traits)</span></div><div class="trait-bars-grid">${dnaTraits.map(renderStatCard).join("")}</div></div>`,
    ];
    if (customStats.length) {
      groups.push(
        `<div class="soul-stat-group"><div class="soul-stat-group-title">Evolved Custom Parameters <span class="muted">(AI Evolution)</span></div><div class="trait-bars-grid">${customStats.map(renderStatCard).join("")}</div></div>`
      );
    }
    soulTraitBars.className = "soul-stat-groups";
    soulTraitBars.innerHTML = groups.join("");

    if (soulMemoriesList) {
      if (!memories.length) {
        soulMemoriesList.innerHTML =
          '<p class="muted">No core memories distilled yet. Add a custom memory above or wait for the 6-cycle autonomous reflection loop.</p>';
      } else {
        soulMemoriesList.innerHTML = memories
          .map(
            (m) => `
            <article class="memory-card">
              <div>
                <div class="plugin-title-row">
                  <span class="tag tag-frame">${escapeHtml(m.category)}</span>
                  <span class="tag">${escapeHtml(m.source)}</span>
                  ${m.provider_imprint ? `<span class="tag tag-llm">${escapeHtml(m.provider_imprint)}</span>` : ""}
                  <span class="history-time">${escapeHtml((m.created_at || "").replace("T", " "))}</span>
                </div>
                <p class="memory-text">${escapeHtml(m.text)}</p>
              </div>
              <button type="button" class="btn btn-ghost btn-sm btn-delete-memory" data-id="${escapeHtml(m.id)}">Remove</button>
            </article>
          `
          )
          .join("");

        soulMemoriesList.querySelectorAll(".btn-delete-memory").forEach((btn) => {
          btn.addEventListener("click", () => {
            const memId = btn.dataset.id;
            runAction(
              () => apiJson(`/api/soul/memories/${encodeURIComponent(memId)}`, { method: "DELETE" }),
              "Removed core memory",
              { button: btn, busyLabel: "Removing..." }
            );
          });
        });
      }
    }

    if (offlineDeckTag) {
      offlineDeckTag.textContent = `Offline Deck: ${deck.total_captions ?? 0} captions (${deck.generated_by || "builtin-seed"})`;
    }

    if (soulEpisodicList) {
      if (!episodic.length) {
        soulEpisodicList.innerHTML = '<p class="muted">No episodic thoughts logged yet.</p>';
      } else {
        soulEpisodicList.innerHTML = episodic
          .map((e) => {
            const brainTag = e.used_llm
              ? `<span class="tag tag-llm">${escapeHtml(e.provider_name)} [${escapeHtml(e.model)}]</span>`
              : `<span class="tag">${escapeHtml(e.provider_name || e.model || "autonomous-soul")}</span>`;
            const noteHtml = e.memory_note
              ? `<div class="history-reason"><strong>Memory Note:</strong> ${escapeHtml(e.memory_note)}</div>`
              : "";
            const deltaEntries = Object.entries(e.stat_deltas || {}).filter(([, v]) => Number(v) !== 0);
            const deltasHtml = deltaEntries.length
              ? `<div class="history-reason"><strong>Stat Impact:</strong> ${deltaEntries
                  .map(([k, v]) => `${escapeHtml(k)} ${Number(v) > 0 ? `+${v}` : v}`)
                  .join(" · ")}</div>`
              : "";
            return `
              <article class="history-item">
                <div class="history-top">
                  <div class="history-tags">
                    <span class="tag">${escapeHtml(e.trigger)}</span>
                    <span class="tag">${escapeHtml(e.plugin_id)}/${escapeHtml(e.emotion)}</span>
                    ${brainTag}
                    ${e.cabin_fever > 0 ? `<span class="tag status-cooldown">CF ${escapeHtml(e.cabin_fever)}</span>` : ""}
                  </div>
                  <span class="history-time">${escapeHtml((e.timestamp || "").replace("T", " "))}</span>
                </div>
                <div class="history-caption">&ldquo;${escapeHtml(e.caption)}&rdquo;</div>
                ${noteHtml}
                ${deltasHtml}
              </article>
            `;
          })
          .join("");
      }
    }
  }

  // ---- History ----

  function renderHistory(items) {
    if (!items || items.length === 0) {
      historyList.innerHTML = '<p class="muted">No behavior changes logged yet.</p>';
      return;
    }
    historyList.innerHTML = items
      .map((item) => {
        const llmLabel = item.provider_name
          ? `${item.provider_name} [${item.model}]`
          : item.model;
        const llmTag = item.used_llm
          ? `<span class="tag tag-llm">AI: ${escapeHtml(llmLabel)}</span>`
          : `<span class="tag">${escapeHtml(item.provider_name || item.model || "autonomous-soul")}</span>`;
        const sleepTag = item.is_sleep ? '<span class="tag tag-sleep">SLEEP</span>' : "";
        const fromState = item.transition?.from;
        const transitionText = fromState
          ? `${fromState.plugin_id}/${fromState.emotion} → ${item.plugin_id}/${item.emotion}`
          : `init → ${item.plugin_id}/${item.emotion}`;
        const reasonHtml = item.reason
          ? `<div class="history-reason"><strong>Reason:</strong> ${escapeHtml(item.reason)}</div>`
          : "";
        const noteHtml = item.memory_note
          ? `<div class="history-reason"><strong>Memory Note:</strong> ${escapeHtml(item.memory_note)}</div>`
          : "";
        return `
          <article class="history-item">
            <div class="history-top">
              <div class="history-tags">
                <span class="tag">${escapeHtml(item.trigger || item.source)}</span>
                <span class="tag">${escapeHtml(transitionText)}</span>
                ${llmTag}
                ${sleepTag}
              </div>
              <span class="history-time">${escapeHtml((item.timestamp || item.created_at).replace("T", " "))}</span>
            </div>
            <div class="history-caption">&ldquo;${escapeHtml(item.caption)}&rdquo;</div>
            ${reasonHtml}
            ${noteHtml}
            <details class="history-details">
              <summary>AI JSONL Record &amp; Context Snapshot</summary>
              <pre>${escapeHtml(JSON.stringify({ trigger: item.trigger, transition: item.transition, reason: item.reason, context_snapshot: item.context_snapshot }, null, 2))}</pre>
            </details>
          </article>
        `;
      })
      .join("");
  }

  function renderEvolution(evo) {
    if (!evo) return;
    const m = evo.today_metrics || {};
    const proposals = evo.proposals || [];
    const pendingCount = proposals.filter((p) => p.status === "pending").length;
    proposalCountBadge.textContent = String(pendingCount);

    const topPlugins = Object.entries(m.top_plugins || {})
      .map(([k, v]) => `${k}(${v})`)
      .join(", ") || "None yet";
    const topTrans = (m.top_transitions || [])[0];
    const topTransStr = topTrans
      ? `${topTrans.from} -> ${topTrans.to} (${topTrans.count}x)`
      : "Gathering...";

    evolutionMetrics.innerHTML = `
      <span><strong>Schedule:</strong> Daily at ${String(evo.scheduled_hour ?? 23).padStart(2, "0")}:00</span>
      <span><strong>Transitions:</strong> ${escapeHtml(m.total_transitions ?? 0)}</span>
      <span><strong>Boredom:</strong> ${escapeHtml(m.boredom_score ?? 0)}/100</span>
      <span><strong>Max Streak:</strong> ${escapeHtml(m.longest_same_emotion_streak ?? 0)}x</span>
      <span><strong>Memories Fed:</strong> ${escapeHtml(evo.memories_fed ?? 0)}</span>
      <span><strong>Snapshots:</strong> ${escapeHtml(evo.snapshots_today ?? 0)} / ${escapeHtml(evo.max_snapshots_per_day ?? 4)}</span>
      <span><strong>Top Loop:</strong> ${escapeHtml(topTransStr)}</span>
      <span><strong>Top Plugins:</strong> ${escapeHtml(topPlugins)}</span>
    `;

    if ((evo.snapshots_today ?? 0) > 0) {
      evolutionSheetImg.src = `/api/evolution/snapshot-sheet.png?t=${Date.now()}`;
      evolutionSheetImg.style.display = "block";
      evolutionSheetEmpty.style.display = "none";
    } else {
      evolutionSheetImg.style.display = "none";
      evolutionSheetEmpty.style.display = "block";
    }

    if (!proposals.length) {
      proposalsList.innerHTML =
        '<p class="muted">No proposals generated yet. Click "Generate Proposal Now" to review today\'s logs &amp; snapshots.</p>';
      return;
    }

    // Show pending proposals first (expanded), then applied/dismissed proposals collapsed by default
    const sortedProposals = [...proposals].sort((a, b) => {
      const aPending = a.status === "pending" ? 0 : 1;
      const bPending = b.status === "pending" ? 0 : 1;
      return aPending - bPending;
    });

    proposalsList.innerHTML = sortedProposals
      .map((p) => {
        const obsHtml = (p.observations || [])
          .map((o) => `<li>${escapeHtml(o)}</li>`)
          .join("");
        const isResolved = p.status === "applied" || p.status === "dismissed";
        const statusTag =
          p.status === "applied"
            ? '<span class="tag tag-active">APPLIED</span>'
            : p.status === "dismissed"
            ? '<span class="tag">DISMISSED</span>'
            : '<span class="tag tag-frame">PENDING</span>';
        const scopeTag =
          p.target_scope === "local"
            ? '<span class="tag tag-warn">LOCAL</span>'
            : '<span class="tag">REGISTRY</span>';
        const inspiredList = p.inspired_by || [];
        const inspiredHtml = inspiredList.length
          ? `<div class="proposal-inspired"><span class="muted">Inspired by:</span> ${inspiredList
              .map((s) => `<span class="tag">${escapeHtml(s)}</span>`)
              .join("")}</div>`
          : "";

        const actionsHtml = `
          <div class="plugin-actions">
            <button class="btn btn-primary btn-sm btn-copy-prompt" data-id="${escapeHtml(p.id)}">Copy Prompt</button>
            ${
              p.status !== "applied"
                ? `<button class="btn btn-secondary btn-sm btn-mark-prop" data-id="${escapeHtml(p.id)}" data-status="applied">Mark Applied</button>`
                : ""
            }
            ${
              p.status !== "dismissed"
                ? `<button class="btn btn-ghost btn-sm btn-mark-prop" data-id="${escapeHtml(p.id)}" data-status="dismissed">Dismiss</button>`
                : ""
            }
          </div>
        `;

        if (isResolved) {
          const isOpen = openResolvedProposals.has(p.id);
          return `
            <article class="plugin-card proposal-resolved">
              <details class="proposal-collapsed" data-proposal-id="${escapeHtml(p.id)}" ${isOpen ? "open" : ""}>
                <summary class="proposal-summary-row">
                  <div class="plugin-title-row">
                    <h3>${escapeHtml(p.title)}</h3>
                    <span class="tag">${escapeHtml(p.category)}</span>
                    ${scopeTag}
                    ${statusTag}
                    <span class="tag">${escapeHtml(p.date_key || "")}</span>
                  </div>
                </summary>
                <div class="proposal-collapsed-body">
                  <div class="plugin-card-top">
                    <p class="plugin-desc">${escapeHtml(p.expected_impact)}</p>
                    ${actionsHtml}
                  </div>
                  ${inspiredHtml}
                  <ul class="proposal-obs">${obsHtml}</ul>
                  <pre class="proposal-prompt" id="prompt-${escapeHtml(p.id)}">${escapeHtml(p.agy_prompt)}</pre>
                  <span class="setting-help">Saved prompt file: ${escapeHtml(p.prompt_file || "")}</span>
                </div>
              </details>
            </article>
          `;
        }

        return `
          <article class="plugin-card">
            <div class="plugin-card-top">
              <div>
                <div class="plugin-title-row">
                  <h3>${escapeHtml(p.title)}</h3>
                  <span class="tag">${escapeHtml(p.category)}</span>
                  ${scopeTag}
                  ${statusTag}
                  <span class="tag">${escapeHtml(p.model || "local")}</span>
                </div>
                <p class="plugin-desc">${escapeHtml(p.expected_impact)}</p>
              </div>
              ${actionsHtml}
            </div>
            ${inspiredHtml}
            <ul class="proposal-obs">${obsHtml}</ul>
            <pre class="proposal-prompt" id="prompt-${escapeHtml(p.id)}">${escapeHtml(p.agy_prompt)}</pre>
            <span class="setting-help">Saved prompt file: ${escapeHtml(p.prompt_file || "")}</span>
          </article>
        `;
      })
      .join("");

    proposalsList.querySelectorAll("details.proposal-collapsed").forEach((det) => {
      det.addEventListener("toggle", () => {
        const pid = det.dataset.proposalId;
        if (!pid) return;
        if (det.open) openResolvedProposals.add(pid);
        else openResolvedProposals.delete(pid);
      });
    });

    proposalsList.querySelectorAll(".btn-copy-prompt").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pre = document.getElementById(`prompt-${btn.dataset.id}`);
        if (!pre) return;
        const ok = await copyTextToClipboard(pre.textContent || "");
        if (ok) {
          flashCopiedButton(btn);
          showToast("Copied AI prompt to clipboard!");
        } else {
          showToast("Could not copy automatically - select & copy below");
        }
      });
    });

    proposalsList.querySelectorAll(".btn-mark-prop").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        const status = btn.dataset.status;
        runAction(
          () =>
            apiJson(`/api/evolution/proposals/${encodeURIComponent(id)}`, {
              method: "PATCH",
              body: JSON.stringify({ status }),
            }),
          `Proposal marked ${status}`,
          { button: btn, busyLabel: "Updating..." }
        );
      });
    });
  }

  // ---- Generic Declarative Plugin Panel Renderer (`ui_panel`) ----

  function bindCopyCodeButtons(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll(".btn-copy-md-code").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const codeEl = btn.closest(".md-code-wrap")?.querySelector("code");
        if (!codeEl) return;
        const ok = await copyTextToClipboard((codeEl.textContent || "").trim());
        if (ok) {
          flashCopiedButton(btn);
          showToast("Copied command to clipboard!");
        } else {
          showToast("Could not copy automatically - select & copy the code block");
        }
      });
    });
  }

  function toneTagClass(tone) {
    if (tone === "ok") return "tag tag-active";
    if (tone === "warn") return "tag tag-warn";
    return "tag";
  }

  function btnStyleClass(style) {
    if (style === "primary") return "btn btn-primary btn-sm";
    if (style === "secondary") return "btn btn-secondary btn-sm";
    return "btn btn-ghost btn-sm";
  }

  function renderTrackerCardItem(item) {
    const cls = [
      "tracker-item",
      item.highlight === "warn" ? "is-warn" : "",
      item.highlight === "muted" || item.online === false ? "is-offline" : "",
    ]
      .filter(Boolean)
      .join(" ");

    const tagsHtml = (item.tags || [])
      .map((t) => `<span class="${toneTagClass(t.tone)}">${escapeHtml(t.text)}</span>`)
      .join("");

    const dotHtml =
      item.online !== undefined && item.online !== null
        ? `<span class="tracker-dot ${item.online ? "online" : ""}"></span>`
        : "";

    let actionsHtml = "";
    if (item.input || (item.actions && item.actions.length)) {
      const inpHtml = item.input
        ? `<input
            type="text"
            class="tracker-inline-input"
            data-key="${escapeHtml(item.input.key || "value")}"
            maxlength="${escapeHtml(item.input.max_length || 60)}"
            value="${escapeHtml(item.input.value || "")}"
            placeholder="${escapeHtml(item.input.placeholder || "")}"
          />`
        : "";
      const btnsHtml = (item.actions || [])
        .map(
          (act) => `
            <button
              type="button"
              class="${btnStyleClass(act.style)} btn-plugin-action"
              data-action="${escapeHtml(act.name)}"
              data-include-input="${act.include_input ? "1" : ""}"
              data-payload="${escapeHtml(JSON.stringify(act.payload || {}))}"
              data-prompt="${escapeHtml(act.prompt ? JSON.stringify(act.prompt) : "")}"
            >${escapeHtml(act.label)}</button>
          `
        )
        .join("");
      actionsHtml = `<div class="tracker-action-row">${inpHtml}${btnsHtml}</div>`;
    }

    let subItemsHtml = "";
    if (item.sub_items && item.sub_items.length) {
      subItemsHtml = `
        <div class="tracker-sub-items">
          ${item.sub_items
            .map((sub) => {
              const subDot =
                sub.online !== undefined && sub.online !== null
                  ? `<span class="tracker-dot ${sub.online ? "online" : ""}"></span>`
                  : "";
              const subBtns = (sub.actions || [])
                .map(
                  (act) => `
                    <button
                      type="button"
                      class="${btnStyleClass(act.style)} btn-plugin-action"
                      data-action="${escapeHtml(act.name)}"
                      data-payload="${escapeHtml(JSON.stringify(act.payload || {}))}"
                      data-prompt="${escapeHtml(act.prompt ? JSON.stringify(act.prompt) : "")}"
                    >${escapeHtml(act.label)}</button>
                  `
                )
                .join("");
              return `
                <div class="tracker-sub-row">
                  <div>
                    ${subDot}
                    <strong>${escapeHtml(sub.title)}</strong>
                    ${sub.meta ? `<span class="tracker-item-meta">${escapeHtml(sub.meta)}</span>` : ""}
                  </div>
                  <div class="btn-row">${subBtns}</div>
                </div>
              `;
            })
            .join("")}
        </div>
      `;
    }

    return `
      <article class="${cls}">
        <div class="tracker-item-head">
          <div class="tracker-item-title">
            ${dotHtml}
            <strong>${escapeHtml(item.title)}</strong>
            ${tagsHtml}
          </div>
          ${item.time_label ? `<span class="history-time">${escapeHtml(item.time_label)}</span>` : ""}
        </div>
        ${item.meta ? `<div class="tracker-item-meta">${escapeHtml(item.meta)}</div>` : ""}
        ${actionsHtml}
        ${subItemsHtml}
      </article>
    `;
  }

  function renderCustomPluginPage(pluginId, data) {
    const panelEl = document.getElementById(`tab-plugin-${pluginId}`);
    if (!panelEl || !data) return;
    const spec = data.ui_panel || {};
    const version = String(data.version || "1");
    const rawEntry = String(spec.entry || "ui/index.html").replace(/^\/+/, "");
    const entryRel = rawEntry.startsWith("ui/") ? rawEntry.slice(3) : rawEntry;
    const targetSrc = `/api/plugins/${encodeURIComponent(pluginId)}/ui/${entryRel}?v=${encodeURIComponent(version)}`;

    let iframe = panelEl.querySelector("iframe.plugin-custom-iframe");
    if (iframe && iframe.dataset.version === version && iframe.dataset.entry === entryRel) {
      try {
        iframe.contentWindow?.postMessage({ type: "bytesloth:view", data }, "*");
      } catch (_) {
        // Ignore cross-origin frame startup race
      }
      return;
    }

    const defaultHeight = Math.max(260, Math.min(3000, Number(spec.height || 720)));
    panelEl.innerHTML = "";
    iframe = document.createElement("iframe");
    iframe.className = "plugin-custom-iframe";
    iframe.dataset.pluginId = pluginId;
    iframe.dataset.version = version;
    iframe.dataset.entry = entryRel;
    iframe.setAttribute("sandbox", "allow-scripts allow-forms");
    iframe.setAttribute("title", `${spec.tab_label || data.name || pluginId} Panel`);
    iframe.style.height = `${defaultHeight}px`;
    iframe.src = targetSrc;
    iframe.addEventListener("load", () => {
      try {
        iframe.contentWindow?.postMessage({ type: "bytesloth:view", data }, "*");
      } catch (_) {}
    });
    panelEl.appendChild(iframe);
  }

  // Scoped postMessage bridge: each sandboxed custom_page iframe can ONLY access its own plugin API
  window.addEventListener("message", async (event) => {
    const msg = event.data;
    if (!msg || typeof msg !== "object" || typeof msg.type !== "string" || !msg.type.startsWith("bytesloth:")) {
      return;
    }
    const iframes = dynamicPluginPanels
      ? Array.from(dynamicPluginPanels.querySelectorAll("iframe.plugin-custom-iframe"))
      : [];
    const iframe = iframes.find((el) => el.contentWindow === event.source);
    if (!iframe) return;

    const pluginId = iframe.dataset.pluginId;
    if (!pluginId) return;

    const reply = (payload) => {
      try {
        event.source?.postMessage(payload, "*");
      } catch (_) {}
    };

    if (msg.type === "bytesloth:resize") {
      const h = Number(msg.height);
      if (Number.isFinite(h)) {
        const clamped = Math.max(260, Math.min(3000, Math.ceil(h)));
        iframe.style.height = `${clamped}px`;
      }
      return;
    }

    if (msg.type === "bytesloth:toast") {
      if (msg.message) showToast(String(msg.message).slice(0, 120));
      return;
    }

    if (msg.type === "bytesloth:getView") {
      try {
        const data = await apiJson(`/api/plugins/${encodeURIComponent(pluginId)}/view`);
        const badgeEl = document.getElementById(`tab-badge-plugin-${pluginId}`);
        if (badgeEl && data.view && data.view.badge !== undefined && data.view.badge !== null) {
          badgeEl.textContent = String(data.view.badge);
        }
        reply({ type: "bytesloth:response", reqId: msg.reqId, ok: true, data });
      } catch (err) {
        reply({ type: "bytesloth:response", reqId: msg.reqId, ok: false, error: err.message });
      }
      return;
    }

    if (msg.type === "bytesloth:action") {
      const actionName = String(msg.action || "").trim();
      if (!actionName) {
        reply({ type: "bytesloth:response", reqId: msg.reqId, ok: false, error: "Missing action name" });
        return;
      }
      try {
        const res = await apiJson(
          `/api/plugins/${encodeURIComponent(pluginId)}/action/${encodeURIComponent(actionName)}`,
          {
            method: "POST",
            body: JSON.stringify({ payload: msg.payload || {} }),
          }
        );
        const badgeEl = document.getElementById(`tab-badge-plugin-${pluginId}`);
        if (badgeEl && res.view && res.view.badge !== undefined && res.view.badge !== null) {
          badgeEl.textContent = String(res.view.badge);
        }
        if (res.message) showToast(res.message);
        reply({ type: "bytesloth:response", reqId: msg.reqId, ok: true, data: res });
      } catch (err) {
        showToast(`Error: ${err.message}`);
        reply({ type: "bytesloth:response", reqId: msg.reqId, ok: false, error: err.message });
      }
    }
  });

  function renderDynamicPluginPanel(pluginId, data, { forceDomRefresh = false } = {}) {
    const panelEl = document.getElementById(`tab-plugin-${pluginId}`);
    const badgeEl = document.getElementById(`tab-badge-plugin-${pluginId}`);
    if (!panelEl || !data) return;

    const spec = data.ui_panel || {};
    const view = data.view || {};
    if (badgeEl && view.badge !== undefined && view.badge !== null) {
      badgeEl.textContent = String(view.badge);
    }

    if (spec.type === "custom_page") {
      renderCustomPluginPage(pluginId, data);
      return;
    }

    const sig = JSON.stringify({
      enabled: data.enabled,
      setup_guide: data.setup_guide,
      view,
    });
    if (!forceDomRefresh && (sig === lastDynamicViewSignatures[pluginId] || isEditingInside(panelEl))) {
      return;
    }
    lastDynamicViewSignatures[pluginId] = sig;

    const metaHtml = (view.meta || [])
      .map((m) => {
        const valHtml = m.code ? `<code>${escapeHtml(m.value)}</code>` : escapeHtml(m.value);
        return `<span><strong>${escapeHtml(m.label)}:</strong> ${valHtml}</span>`;
      })
      .join("");

    const bannerHtml = view.banner
      ? `
        <div class="tracker-banner ${view.banner.tone === "warn" ? "warn" : ""}">
          <span><strong>${escapeHtml(view.banner.text)}</strong></span>
          ${
            view.banner.action
              ? `<button type="button" class="btn btn-ghost btn-sm btn-plugin-action"
                  data-action="${escapeHtml(view.banner.action.name)}"
                  data-payload="${escapeHtml(JSON.stringify(view.banner.action.payload || {}))}"
                >${escapeHtml(view.banner.action.label)}</button>`
              : ""
          }
        </div>
      `
      : "";

    const guideOpen = panelGuideToggledByUser[pluginId] !== undefined
      ? panelGuideToggledByUser[pluginId]
      : Boolean(view.show_setup_guide);
    const guideHtml = data.setup_guide
      ? `
        <details class="plugin-settings-box dynamic-panel-guide" data-plugin-id="${escapeHtml(pluginId)}" ${guideOpen ? "open" : ""}>
          <summary>Quick Setup Guide</summary>
          <div class="plugin-guide-md">${renderMarkdownSafe(data.setup_guide)}</div>
        </details>
      `
      : "";

    const leftItems = view.left_items || [];
    const rightItems = view.right_items || [];

    panelEl.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div>
            <h2>${escapeHtml(spec.tab_label || data.name)} ${spec.subtitle ? `<span class="muted">(${escapeHtml(spec.subtitle)})</span>` : ""}</h2>
          </div>
          <div class="btn-row">
            <span class="${toneTagClass(view.status_tone)}">${escapeHtml(view.status_text || (data.enabled ? "Active" : "Disabled"))}</span>
            <button type="button" class="btn btn-secondary btn-sm btn-refresh-plugin-panel">Refresh</button>
          </div>
        </div>
        ${metaHtml ? `<div class="context-strip">${metaHtml}</div>` : ""}
        ${bannerHtml}
        ${guideHtml}
      </div>

      <div class="tracker-split-grid">
        <div class="card">
          <div class="card-header">
            <h2>${escapeHtml(spec.left_title || "Discovered")}</h2>
            ${view.left_count ? `<span class="tag">${escapeHtml(view.left_count)}</span>` : ""}
          </div>
          ${spec.left_description ? `<p class="plugin-desc">${escapeHtml(spec.left_description)}</p>` : ""}
          <div class="tracker-list">
            ${
              leftItems.length
                ? leftItems.map(renderTrackerCardItem).join("")
                : `<p class="muted">${escapeHtml(view.left_empty || "No items discovered yet.")}</p>`
            }
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <h2>${escapeHtml(spec.right_title || "Tracked")}</h2>
            ${view.right_count ? `<span class="tag tag-active">${escapeHtml(view.right_count)}</span>` : ""}
          </div>
          ${spec.right_description ? `<p class="plugin-desc">${escapeHtml(spec.right_description)}</p>` : ""}
          <div class="tracker-list">
            ${
              rightItems.length
                ? rightItems.map(renderTrackerCardItem).join("")
                : `<p class="muted">${escapeHtml(view.right_empty || "No tracked items yet.")}</p>`
            }
          </div>
        </div>
      </div>
    `;

    bindCopyCodeButtons(panelEl);

    panelEl.querySelector(".dynamic-panel-guide summary")?.addEventListener("click", () => {
      const det = panelEl.querySelector(".dynamic-panel-guide");
      if (det) panelGuideToggledByUser[pluginId] = !det.open;
    });

    panelEl.querySelector(".btn-refresh-plugin-panel")?.addEventListener("click", (e) => {
      const btn = e.currentTarget;
      runAction(
        async () => {
          const fresh = await apiJson(`/api/plugins/${encodeURIComponent(pluginId)}/view`);
          renderDynamicPluginPanel(pluginId, fresh, { forceDomRefresh: true });
        },
        `${spec.tab_label || data.name} refreshed`,
        { button: btn, busyLabel: "Refreshing..." }
      );
    });

    panelEl.querySelectorAll(".tracker-inline-input").forEach((inp) => {
      inp.addEventListener("input", () => {
        inp.dataset.dirty = "1";
      });
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          inp.closest(".tracker-action-row")?.querySelector(".btn-plugin-action")?.click();
        }
      });
    });

    panelEl.querySelectorAll(".btn-plugin-action").forEach((btn) => {
      btn.addEventListener("click", () => {
        const actionName = btn.dataset.action;
        if (!actionName) return;
        let payload = {};
        try {
          payload = JSON.parse(btn.dataset.payload || "{}");
        } catch (_) {
          payload = {};
        }

        if (btn.dataset.includeInput === "1") {
          const inp = btn.closest(".tracker-action-row")?.querySelector(".tracker-inline-input");
          const val = (inp?.value || "").trim();
          if (!val) {
            showToast(inp?.placeholder || "Please enter a value first.");
            inp?.focus();
            return;
          }
          payload[inp.dataset.key || "value"] = val;
          inp.dataset.dirty = "";
        }

        if (btn.dataset.prompt) {
          try {
            const pSpec = JSON.parse(btn.dataset.prompt);
            const entered = window.prompt(pSpec.message || "Enter value:", pSpec.default || "");
            if (!entered || !entered.trim()) return;
            payload[pSpec.key || "value"] = entered.trim();
          } catch (_) {
            return;
          }
        }

        runAction(
          async () => {
            const res = await apiJson(
              `/api/plugins/${encodeURIComponent(pluginId)}/action/${encodeURIComponent(actionName)}`,
              {
                method: "POST",
                body: JSON.stringify({ payload }),
              }
            );
            renderDynamicPluginPanel(pluginId, res, { forceDomRefresh: true });
            if (res.message) showToast(res.message);
          },
          null,
          { button: btn, busyLabel: "Working..." }
        );
      });
    });
  }

  async function syncDynamicPluginPanels(plugins, { forceDomRefresh = false } = {}) {
    if (!dynamicPluginTabs || !dynamicPluginPanels) return;
    const panelPlugins = (plugins || []).filter((p) => p.ui_panel);
    const activeIds = new Set(panelPlugins.map((p) => p.id));

    // Remove tabs/panels for plugins that were uninstalled or no longer declare ui_panel
    dynamicPluginTabs.querySelectorAll(".tab-btn").forEach((btn) => {
      const pid = btn.dataset.pluginId;
      if (pid && !activeIds.has(pid)) {
        btn.remove();
        document.getElementById(`tab-plugin-${pid}`)?.remove();
        delete lastDynamicViewSignatures[pid];
        if (activeTabName === `plugin-${pid}`) switchTab("screen");
      }
    });

    // Ensure a tab button and section container exist for each ui_panel plugin
    panelPlugins.forEach((p) => {
      const tabKey = `plugin-${p.id}`;
      let btn = dynamicPluginTabs.querySelector(`.tab-btn[data-plugin-id="${p.id}"]`);
      if (!btn) {
        btn = document.createElement("button");
        btn.className = "tab-btn";
        btn.dataset.tab = tabKey;
        btn.dataset.pluginId = p.id;
        btn.setAttribute("role", "tab");
        btn.setAttribute("aria-selected", activeTabName === tabKey ? "true" : "false");
        btn.innerHTML = `${escapeHtml(p.ui_panel.tab_label || p.name)} <span class="tab-count" id="tab-badge-plugin-${escapeHtml(p.id)}">0</span>`;
        btn.addEventListener("click", () => switchTab(tabKey));
        dynamicPluginTabs.appendChild(btn);
      }
      btn.classList.toggle("active", activeTabName === tabKey);

      let sec = document.getElementById(`tab-${tabKey}`);
      if (!sec) {
        sec = document.createElement("section");
        sec.id = `tab-${tabKey}`;
        sec.className = "tab-panel";
        dynamicPluginPanels.appendChild(sec);
      }
      sec.classList.toggle("active", activeTabName === tabKey);
    });

    if (!panelPlugins.length) return;
    const views = await Promise.all(
      panelPlugins.map((p) =>
        apiJson(`/api/plugins/${encodeURIComponent(p.id)}/view`).catch(() => null)
      )
    );
    panelPlugins.forEach((p, idx) => {
      if (views[idx]) {
        renderDynamicPluginPanel(p.id, views[idx], { forceDomRefresh });
      }
    });
  }

  async function syncAll({ forceDomRefresh = false } = {}) {
    try {
      const [state, hist, hub, evo, reg] = await Promise.all([
        apiJson("/api/state"),
        apiJson("/api/history?limit=20"),
        apiJson("/api/hub"),
        apiJson("/api/evolution"),
        apiJson("/api/registry"),
      ]);
      renderState(state, { forceDomRefresh });
      renderHistory(hist.items || []);
      renderHubCatalog(hub.packages || []);
      renderEvolution(evo);
      renderRemoteRegistry(reg);
      await syncDynamicPluginPanels(state.plugins || [], { forceDomRefresh });
    } catch (err) {
      showToast(`Sync failed: ${err.message}`);
    }
  }

  async function runAction(actionFn, successMsg, options = {}) {
    const { button = null, busyLabel = null } = options;
    return await withButtonLoading(
      button,
      async () => {
        setBusy(true);
        try {
          await actionFn();
          await syncAll({ forceDomRefresh: true });
          if (successMsg) showToast(successMsg);
        } catch (err) {
          showToast(`Error: ${err.message}`);
        } finally {
          setBusy(false);
        }
      },
      busyLabel
    );
  }

  // Event listeners
  pluginSelect.addEventListener("change", () => updateEmotionDropdown());
  emotionSelect.addEventListener("change", () => updateSpriteDescription());

  btnPreview.addEventListener("click", () => {
    const plugin_id = pluginSelect.value;
    const emotion = emotionSelect.value;
    runAction(
      () =>
        apiJson("/api/preview", {
          method: "POST",
          body: JSON.stringify({ plugin_id, emotion }),
        }),
      `Previewed ${plugin_id}/${emotion}`,
      { button: btnPreview, busyLabel: "Previewing..." }
    );
  });

  btnRefresh.addEventListener("click", () => {
    runAction(
      () => apiJson("/api/refresh", { method: "POST" }),
      "Screen refreshed with live plugin context!",
      { button: btnRefresh, busyLabel: "Refreshing..." }
    );
  });

  btnReloadHistory.addEventListener("click", () => {
    withButtonLoading(
      btnReloadHistory,
      async () => {
        setBusy(true);
        try {
          await syncAll();
          showToast("History reloaded");
        } finally {
          setBusy(false);
        }
      },
      "Reloading..."
    );
  });

  btnReloadPlugins.addEventListener("click", () => {
    runAction(
      () => apiJson("/api/plugins/reload", { method: "POST" }),
      "Hot-reloaded all plugins!",
      { button: btnReloadPlugins, busyLabel: "Reloading..." }
    );
  });

  if (spotlightCadenceSelect) {
    spotlightCadenceSelect.addEventListener("change", () => {
      const val = Math.max(1, Number(spotlightCadenceSelect.value || 4));
      runAction(
        () =>
          apiJson("/api/rotation", {
            method: "POST",
            body: JSON.stringify({ spotlight_every_n_cycles: val }),
          }),
        val === 1
          ? "Spotlight rotation disabled (top priority always wins)"
          : `Spotlight cadence set to every ${val} cycles!`,
        { button: rotationSlotTag }
      );
    });
  }

  if (btnCheckRegistry) {
    btnCheckRegistry.addEventListener("click", () => {
      withButtonLoading(
        btnCheckRegistry,
        async () => {
          setBusy(true);
          try {
            const reg = await apiJson("/api/registry/check", { method: "POST" });
            renderRemoteRegistry(reg);
            if (reg.last_error) {
              showToast(`Registry check error: ${reg.last_error}`);
            } else {
              showToast(
                `Fetched ${reg.plugins?.length ?? 0} plugin(s) from GitHub (${reg.updates_available ?? 0} update(s))`
              );
            }
          } catch (err) {
            showToast(`Registry check failed: ${err.message}`);
          } finally {
            setBusy(false);
          }
        },
        "Checking..."
      );
    });

    if (btnUpdateAllPlugins) {
      btnUpdateAllPlugins.addEventListener("click", () => {
        const count = Number(btnUpdateAllPlugins.dataset.count || 0);
        withButtonLoading(
          btnUpdateAllPlugins,
          async () => {
            setBusy(true);
            try {
              const res = await apiJson("/api/registry/update-all", { method: "POST" });
              await syncAll({ forceDomRefresh: true });
              if (res.registry) renderRemoteRegistry(res.registry);
              const okN = res.updated_count ?? 0;
              const failN = res.failed_count ?? 0;
              if (okN === 0 && failN === 0) {
                showToast("All installed plugins are already up to date.");
              } else if (failN > 0) {
                const failIds = (res.failed || []).map((f) => f.id).join(", ");
                showToast(`Updated ${okN} plugin(s); ${failN} failed (${failIds}).`);
              } else {
                showToast(`Updated all ${okN} plugin(s) & hot-reloaded!`);
              }
            } catch (err) {
              showToast(`Update all failed: ${err.message}`);
            } finally {
              setBusy(false);
            }
          },
          count > 0 ? `Updating (${count})...` : "Updating..."
        );
      });
    }
  }

  btnGenerateProposal.addEventListener("click", () => {
    runAction(
      () => apiJson("/api/evolution/propose", { method: "POST" }),
      "Generated new daily evolution proposal!",
      { button: btnGenerateProposal, busyLabel: "Generating..." }
    );
  });

  btnToggleMotion.addEventListener("click", () => {
    const targetState = !motionEnabled;
    runAction(
      () =>
        apiJson("/api/animation", {
          method: "POST",
          body: JSON.stringify({ enabled: targetState }),
        }),
      targetState ? "Animation playing" : "Animation paused",
      { button: btnToggleMotion, busyLabel: "Updating..." }
    );
  });

  speedSlider.addEventListener("input", () => {
    const val = Number(speedSlider.value);
    const fps = (1 / val).toFixed(2);
    speedReadout.textContent = `${val.toFixed(2)}s (${fps} FPS)`;
  });

  speedSlider.addEventListener("change", () => {
    const val = Number(speedSlider.value);
    runAction(
      () =>
        apiJson("/api/animation", {
          method: "POST",
          body: JSON.stringify({ enabled: true, interval_seconds: val }),
        }),
      `Animation interval set to ${val.toFixed(2)}s`
    );
  });

  [btnCadenceWeb, btnCadenceEink].forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.cadence;
      runAction(
        () =>
          apiJson("/api/animation", {
            method: "POST",
            body: JSON.stringify({ enabled: true, cadence_mode: mode }),
          }),
        mode === "web"
          ? "Switched to Smooth Web preview (0.33s / 3.0 FPS)"
          : "Switched to Hardware E-Ink cadence (3.5s / 0.3 FPS)",
        { button: btn, busyLabel: "Applying..." }
      );
    });
  });

  customInput.addEventListener("input", () => {
    charCounter.textContent = `${customInput.value.length} / 70`;
  });

  customForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const caption = customInput.value.trim();
    if (!caption) return;
    runAction(
      () =>
        apiJson("/api/say", {
          method: "POST",
          body: JSON.stringify({ caption }),
        }),
      "Custom caption sent to screen!",
      { button: btnSendMessage, busyLabel: "Sending..." }
    );
  });

  hubZipUpload.addEventListener("change", () => {
    const file = hubZipUpload.files?.[0];
    if (!file) return;
    withButtonLoading(
      hubZipUploadLabel,
      async () => {
        setBusy(true);
        try {
          const formData = new FormData();
          formData.append("file", file);
          const resp = await fetch("/api/hub/upload", { method: "POST", body: formData });
          if (!resp.ok) {
            const err = await resp.json().catch(() => ({}));
            throw new Error(err.detail || `HTTP ${resp.status}`);
          }
          const data = await resp.json();
          await syncAll({ forceDomRefresh: true });
          if (data.kind === "vital_mappings") {
            showToast(
              `Uploaded vital mappings (${(data.plugins || []).length} plugin(s), ${(data.registered_stats || []).length} stat(s))`
            );
          } else if (data.plugin?.source === "local_evolved") {
            showToast(`Uploaded local evolution plugin: ${data.installed}`);
          } else {
            showToast(`Uploaded & installed plugin: ${data.installed}`);
          }
        } catch (err) {
          showToast(`Upload failed: ${err.message}`);
        } finally {
          hubZipUpload.value = "";
          setBusy(false);
        }
      },
      "Uploading..."
    );
  });

  // ---- v2.0 Model Priority Chain & Soul Event Listeners ----

  if (btnGotoModels) {
    btnGotoModels.addEventListener("click", () => switchTab("models"));
  }

  if (mpTypeSelect) {
    mpTypeSelect.addEventListener("change", () => {
      if (mpTypeSelect.value === "gemini_native") {
        if (!mpBaseUrlInput.value.trim()) {
          mpBaseUrlInput.value = "https://generativelanguage.googleapis.com/v1beta/openai";
        }
        mpModelInput.placeholder = "e.g. gemini-2.5-flash-lite";
      } else {
        mpBaseUrlInput.placeholder = "http://host.docker.internal:11434/v1";
        mpModelInput.placeholder = "e.g. qwen2.5:7b or llama3.2:3b";
      }
    });
  }

  if (btnCancelEditModel) {
    btnCancelEditModel.addEventListener("click", () => resetModelForm());
  }

  if (btnFetchModels) {
    btnFetchModels.addEventListener("click", () => {
      const provider_type = mpTypeSelect.value;
      const base_url = mpBaseUrlInput.value.trim();
      const api_key = mpApiKeyInput.value.trim();
      const provider_id = mpIdInput.value.trim() || null;

      withButtonLoading(
        btnFetchModels,
        async () => {
          setBusy(true);
          try {
            const res = await apiJson("/api/models/fetch", {
              method: "POST",
              body: JSON.stringify({ provider_type, base_url, api_key, provider_id }),
            });
            const models = res.models || [];
            if (!models.length) {
              showToast("Endpoint responded but returned 0 models.");
              return;
            }
            mpFetchedSelect.innerHTML = models
              .map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`)
              .join("");
            mpFetchedSelect.style.display = "block";
            if (!mpModelInput.value.trim()) {
              mpModelInput.value = models[0];
            } else if (models.includes(mpModelInput.value.trim())) {
              mpFetchedSelect.value = mpModelInput.value.trim();
            }
            showToast(`Fetched ${models.length} model(s) from server!`);
          } catch (err) {
            showToast(`Fetch failed: ${err.message}`);
          } finally {
            setBusy(false);
          }
        },
        "Fetching..."
      );
    });
  }

  if (btnReloadLlmRouter) {
    btnReloadLlmRouter.addEventListener("click", () => {
      runAction(
        async () => {
          await apiJson("/api/llm-router/reload", { method: "POST" });
        },
        "Reloaded llm_router.yaml pools & budgets!",
        { button: btnReloadLlmRouter, busyLabel: "Reloading..." }
      );
    });
  }

  if (mpFetchedSelect) {
    mpFetchedSelect.addEventListener("change", () => {
      if (mpFetchedSelect.value) {
        mpModelInput.value = mpFetchedSelect.value;
      }
    });
  }

  if (modelProviderForm) {
    modelProviderForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const saveBtn = modelProviderForm.querySelector('button[type="submit"]');
      const editId = mpIdInput.value.trim();
      const payload = {
        name: mpNameInput.value.trim(),
        provider_type: mpTypeSelect.value,
        base_url: mpBaseUrlInput.value.trim(),
        model: mpModelInput.value.trim(),
        timeout_sec: Number(mpTimeoutInput.value || 10),
      };
      const rawKey = mpApiKeyInput.value.trim();
      if (rawKey || !editId) {
        payload.api_key = rawKey;
      }

      if (editId) {
        runAction(
          async () => {
            await apiJson(`/api/models/${encodeURIComponent(editId)}`, {
              method: "PATCH",
              body: JSON.stringify(payload),
            });
            resetModelForm();
          },
          `Updated model provider: ${payload.name}`,
          { button: saveBtn, busyLabel: "Saving..." }
        );
      } else {
        runAction(
          async () => {
            await apiJson("/api/models", {
              method: "POST",
              body: JSON.stringify(payload),
            });
            resetModelForm();
          },
          `Added ${payload.name} to priority chain!`,
          { button: saveBtn, busyLabel: "Saving..." }
        );
      }
    });
  }

  if (addMemoryForm) {
    addMemoryForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const addBtn = addMemoryForm.querySelector('button[type="submit"]');
      const text = memoryTextInput.value.trim();
      const category = memoryCategorySelect.value;
      if (!text) return;
      runAction(
        async () => {
          await apiJson("/api/soul/memories", {
            method: "POST",
            body: JSON.stringify({ text, category }),
          });
          memoryTextInput.value = "";
        },
        "Added core memory to ByteSloth's soul!",
        { button: addBtn, busyLabel: "Adding..." }
      );
    });
  }

  if (btnSimIsolation) {
    btnSimIsolation.addEventListener("click", () => {
      runAction(
        async () => {
          const res = await apiJson("/api/soul/simulate-isolation", {
            method: "POST",
            body: JSON.stringify({}),
          });
          const cf = res.soul?.identity?.cabin_fever ?? 0;
          showToast(`Isolation simulated! Cabin Fever: ${cf}/100`);
        },
        null,
        { button: btnSimIsolation, busyLabel: "Simulating..." }
      );
    });
  }

  if (btnSimReconnection) {
    btnSimReconnection.addEventListener("click", () => {
      runAction(
        async () => {
          const res = await apiJson("/api/soul/simulate-reconnection", {
            method: "POST",
            body: JSON.stringify({}),
          });
          switchTab("screen");
          showToast(`Reconnected after ${res.isolation_minutes}m isolation! Cabin fever reset to 0.`);
        },
        null,
        { button: btnSimReconnection, busyLabel: "Reconnecting..." }
      );
    });
  }

  if (btnRunReflection) {
    btnRunReflection.addEventListener("click", () => {
      runAction(
        async () => {
          const res = await apiJson("/api/soul/reflect", { method: "POST" });
          if (res.reflected) {
            showToast(`Reflected via ${res.provider}: +${(res.added_memories || []).length} memory`);
          } else {
            showToast(res.reason || "Reflection skipped");
          }
        },
        null,
        { button: btnRunReflection, busyLabel: "Reflecting..." }
      );
    });
  }

  // Boot
  (async () => {
    await Promise.all([syncAll({ forceDomRefresh: true }), fetchSingleFrame()]);
    startLiveStream();
    startFrameIndicatorPoll();
    setInterval(() => syncAll({ forceDomRefresh: false }), 15000);
  })();
})();
