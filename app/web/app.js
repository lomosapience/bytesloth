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

  // Models / Generic LLM Router DOM
  const modelsActivePill = document.getElementById("models-active-pill");
  const legacyChainNotice = document.getElementById("legacy-chain-notice");
  const llmRouterMeta = document.getElementById("llm-router-meta");
  const llmRouterPools = document.getElementById("llm-router-pools");
  const btnReloadLlmRouter = document.getElementById("btn-reload-llm-router");
  const btnToggleYamlEditor = document.getElementById("btn-toggle-yaml-editor");
  const btnResetLlmRouter = document.getElementById("btn-reset-llm-router");
  const llmRouterYamlBox = document.getElementById("llm-router-yaml-box");
  const llmRouterYamlPath = document.getElementById("llm-router-yaml-path");
  const llmRouterYamlText = document.getElementById("llm-router-yaml-text");
  const btnSaveLlmYaml = document.getElementById("btn-save-llm-yaml");
  const btnCancelLlmYaml = document.getElementById("btn-cancel-llm-yaml");

  // Pool editor DOM
  const routerPoolForm = document.getElementById("router-pool-form");
  const routerPoolFormTitle = document.getElementById("router-pool-form-title");
  const btnNewRouterPool = document.getElementById("btn-new-router-pool");
  const btnCancelRouterPool = document.getElementById("btn-cancel-router-pool");
  const rpOrigNameInput = document.getElementById("rp-orig-name");
  const rpNameInput = document.getElementById("rp-name");
  const rpFallbackSelect = document.getElementById("rp-fallback");
  const rpStrategySelect = document.getElementById("rp-strategy");
  const btnResetLlmStats = document.getElementById("btn-reset-llm-stats");
  const rpDescriptionInput = document.getElementById("rp-description");
  const rpModelsSelector = document.getElementById("rp-models-selector");
  const btnSaveRouterPool = document.getElementById("btn-save-router-pool");

  // Providers & Models Drill-Down DOM
  const btnAddRouterProvider = document.getElementById("btn-add-router-provider");
  const routerProvidersGrid = document.getElementById("router-providers-grid");
  const routerAddProviderPanel = document.getElementById("router-add-provider-panel");
  const btnCancelAddProvider = document.getElementById("btn-cancel-add-provider");
  const routerProviderPresets = document.getElementById("router-provider-presets");
  const routerProviderForm = document.getElementById("router-provider-form");
  const btnCancelRouterProvider = document.getElementById("btn-cancel-router-provider");
  const rprovIdInput = document.getElementById("rprov-id");
  const rprovTypeSelect = document.getElementById("rprov-type");
  const rprovBaseUrlInput = document.getElementById("rprov-base-url");
  const rprovApiKeyEnvInput = document.getElementById("rprov-api-key-env");
  const rprovAdvancedDetails = document.getElementById("rprov-advanced-details");
  const rprovTimeoutInput = document.getElementById("rprov-timeout");
  const rprovResetTzInput = document.getElementById("rprov-reset-tz");
  const rprovResetTimeInput = document.getElementById("rprov-reset-time");
  const rprovExtraHeadersInput = document.getElementById("rprov-extra-headers");
  const rprovExtraBodyInput = document.getElementById("rprov-extra-body");
  const btnSaveRouterProvider = document.getElementById("btn-save-router-provider");

  const routerProviderDetail = document.getElementById("router-provider-detail");
  const routerProviderDetailHeader = document.getElementById("router-provider-detail-header");
  const routerProviderPingBanner = document.getElementById("router-provider-ping-banner");
  const routerProviderDeleteConfirm = document.getElementById("router-provider-delete-confirm");

  const routerProviderModelsView = document.getElementById("router-provider-models-view");
  const routerProviderModelsTitle = document.getElementById("router-provider-models-title");
  const btnProviderVerifyModels = document.getElementById("btn-provider-verify-models");
  const btnProviderFetchModels = document.getElementById("btn-provider-fetch-models");
  const btnProviderAddModel = document.getElementById("btn-provider-add-model");
  const routerProviderDiscoveredBox = document.getElementById("router-provider-discovered-box");
  const routerDiscoveredFilter = document.getElementById("router-discovered-filter");
  const btnProbeDiscovered = document.getElementById("btn-probe-discovered");
  const chkShowFailedDiscovered = document.getElementById("chk-show-failed-discovered");
  const btnCloseDiscovered = document.getElementById("btn-close-discovered");
  const routerDiscoveredList = document.getElementById("router-discovered-list");
  const routerProviderModelsList = document.getElementById("router-provider-models-list");

  const routerProviderAddModelView = document.getElementById("router-provider-add-model-view");
  const rmodProviderBadge = document.getElementById("rmod-provider-badge");
  const btnCancelRouterModel = document.getElementById("btn-cancel-router-model");
  const btnCancelRouterModel2 = document.getElementById("btn-cancel-router-model-2");
  const routerModelForm = document.getElementById("router-model-form");
  const rmodNameInput = document.getElementById("rmod-name");
  const rmodIdInput = document.getElementById("rmod-id");
  const rmodPoolsPills = document.getElementById("rmod-pools-pills");
  const btnRmodUnlimited = document.getElementById("btn-rmod-unlimited");
  const rmodRpmInput = document.getElementById("rmod-rpm");
  const rmodTpmInput = document.getElementById("rmod-tpm");
  const rmodRpdInput = document.getElementById("rmod-rpd");
  const rmodMaxInput = document.getElementById("rmod-max-input");
  const rmodVisionCheckbox = document.getElementById("rmod-vision");
  const btnSaveRouterModel = document.getElementById("btn-save-router-model");

  const routerProviderSettingsView = document.getElementById("router-provider-settings-view");
  const rprovEditBadge = document.getElementById("rprov-edit-badge");
  const btnCancelProviderEdit = document.getElementById("btn-cancel-provider-edit");
  const btnBackProviderModels = document.getElementById("btn-back-provider-models");
  const routerProviderEditForm = document.getElementById("router-provider-edit-form");
  const rprovEditTypeSelect = document.getElementById("rprov-edit-type");
  const rprovEditApiKeyEnvInput = document.getElementById("rprov-edit-api-key-env");
  const rprovEditBaseUrlInput = document.getElementById("rprov-edit-base-url");
  const rprovEditAdvancedDetails = document.getElementById("rprov-edit-advanced-details");
  const rprovEditTimeoutInput = document.getElementById("rprov-edit-timeout");
  const rprovEditResetTzInput = document.getElementById("rprov-edit-reset-tz");
  const rprovEditResetTimeInput = document.getElementById("rprov-edit-reset-time");
  const rprovEditExtraHeadersInput = document.getElementById("rprov-edit-extra-headers");
  const rprovEditExtraBodyInput = document.getElementById("rprov-edit-extra-body");
  const btnSaveProviderEdit = document.getElementById("btn-save-provider-edit");

  // Soul & Memory DOM
  const soulIdentityPill = document.getElementById("soul-identity-pill");
  const soulMemoriesCountTag = document.getElementById("soul-memories-count-tag");
  const soulSectionPyramid = document.getElementById("soul-section-pyramid");
  const soulStatsStrip = document.getElementById("soul-stats-strip");
  const soulVoiceSummary = document.getElementById("soul-voice-summary");
  const soulTraitBars = document.getElementById("soul-trait-bars");
  const soulMemoriesList = document.getElementById("soul-memories-list");
  const timelinePyramidStats = document.getElementById("timeline-pyramid-stats");
  const timelinePyramidTree = document.getElementById("timeline-pyramid-tree");
  const btnTimelineRefresh = document.getElementById("btn-timeline-refresh");
  const btnTimelineCollapseAll = document.getElementById("btn-timeline-collapse-all");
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
  const evolutionWishForm = document.getElementById("evolution-wish-form");
  const evolutionWishInput = document.getElementById("evolution-wish-input");
  const btnAddEvolutionWish = document.getElementById("btn-add-evolution-wish");
  const evolutionWishesList = document.getElementById("evolution-wishes-list");
  const evolutionRulesList = document.getElementById("evolution-rules-list");
  const evolutionRulesCountTag = document.getElementById("evolution-rules-count-tag");
  const proposalsList = document.getElementById("proposals-list");
  const btnGenerateProposal = document.getElementById("btn-generate-proposal");

  const pluginHubOverview = document.getElementById("plugin-hub-overview");
  const pluginHubGrid = document.getElementById("plugin-hub-grid");
  const pluginDetailView = document.getElementById("plugin-detail-view");
  const hubFilterBar = document.getElementById("hub-filter-bar");
  const hubZipUpload = document.getElementById("hub-zip-upload");
  const hubZipUploadLabel = document.getElementById("hub-zip-upload-label");
  const registryMetaStrip = document.getElementById("registry-meta-strip");
  const registryStatusTag = document.getElementById("registry-status-tag");
  const btnUpdateAllPlugins = document.getElementById("btn-update-all-plugins");
  const btnCheckRegistry = document.getElementById("btn-check-registry");

  // Generic Dynamic Plugin Panels DOM
  const dynamicPluginTabs = document.getElementById("dynamic-plugin-tabs");
  const dynamicPluginPanels = document.getElementById("dynamic-plugin-panels");

  const btnRefresh = document.getElementById("btn-refresh");
  const btnReloadHistory = document.getElementById("btn-reload-history");
  const spotlightCadenceSelect = document.getElementById("spotlight-cadence-select");
  const rotationSlotTag = document.getElementById("rotation-slot-tag");
  const btnToggleMotion = document.getElementById("btn-toggle-motion");
  const frameIndicator = document.getElementById("frame-indicator");
  const speedSlider = document.getElementById("anim-speed-slider");
  const speedReadout = document.getElementById("anim-speed-readout");
  const btnCadenceWeb = document.getElementById("btn-cadence-web");
  const btnCadenceEink = document.getElementById("btn-cadence-eink");

  const historyList = document.getElementById("history-list");
  const historyCountTag = document.getElementById("history-count-tag");
  const toastEl = document.getElementById("toast");

  let pluginsCache = [];
  let hubPackagesCache = [];
  let remoteRegistryCache = null;
  let hubFilter = "all";
  let selectedPluginId = null;
  let poolRouterCache = null;
  let poolDraftModels = [];
  let isDraggingPoolModel = false;
  let openPoolChipMenuKey = null;
  let lastHubSignature = "";
  let lastModelsSignature = "";
  let lastEvolutionSignature = "";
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
  const timelineExpandedNodes = new Set();
  const timelineExpandedDrilldowns = new Set();
  const timelineChildrenCache = new Map();
  const timelineLoadingKeys = new Set();
  let timelineLoaded = false;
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

  function selectElementText(el) {
    if (!el) return;
    try {
      const range = document.createRange();
      range.selectNodeContents(el);
      const sel = window.getSelection();
      if (sel) {
        sel.removeAllRanges();
        sel.addRange(range);
      }
    } catch (_) {}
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
    ta.style.cssText =
      "position:fixed;top:0;left:0;width:2px;height:2px;padding:0;border:0;outline:none;box-shadow:none;background:transparent;font-size:16px;";
    document.body.appendChild(ta);

    const selection = document.getSelection();
    const prevRange = selection && selection.rangeCount > 0 ? selection.getRangeAt(0) : null;
    try {
      ta.focus({ preventScroll: true });
    } catch (_) {
      ta.focus();
    }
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

  const ACTIVE_TAB_STORAGE_KEY = "bytesloth.activeTab";
  let pendingRestoreTab = null;

  function readSavedTab() {
    try {
      const hashTab = decodeURIComponent((window.location.hash || "").replace(/^#/, "")).trim();
      if (hashTab) return hashTab;
    } catch (_) {
      // Ignore malformed hash
    }
    try {
      const stored = (window.localStorage.getItem(ACTIVE_TAB_STORAGE_KEY) || "").trim();
      if (stored) return stored;
    } catch (_) {
      // Ignore storage errors (private mode, etc.)
    }
    return "screen";
  }

  function persistActiveTab(tabName) {
    try {
      window.localStorage.setItem(ACTIVE_TAB_STORAGE_KEY, tabName);
    } catch (_) {
      // Ignore storage errors
    }
    try {
      const targetHash = `#${encodeURIComponent(tabName)}`;
      if (window.location.hash !== targetHash) {
        window.history.replaceState(null, "", targetHash);
      }
    } catch (_) {
      // Ignore history errors
    }
  }

  function switchTab(tabName, { persist = true } = {}) {
    if (!tabName || !document.getElementById(`tab-${tabName}`)) return;
    const prevTab = activeTabName;
    activeTabName = tabName;
    if (persist) persistActiveTab(tabName);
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
    if (tabName === "hub" && prevTab === "hub" && selectedPluginId) {
      selectedPluginId = null;
      renderPluginHub({ forceDomRefresh: true });
    }
    if (tabName === "soul" && !timelineLoaded) {
      loadTimelineTree();
    }
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  const initialTab = readSavedTab();
  if (initialTab && initialTab !== "screen") {
    if (document.getElementById(`tab-${initialTab}`)) {
      switchTab(initialTab, { persist: false });
    } else if (initialTab.startsWith("plugin-")) {
      pendingRestoreTab = initialTab;
    }
  }
  window.addEventListener("hashchange", () => {
    try {
      const hashTab = decodeURIComponent((window.location.hash || "").replace(/^#/, "")).trim();
      if (hashTab && document.getElementById(`tab-${hashTab}`)) {
        switchTab(hashTab, { persist: false });
      }
    } catch (_) {
      // Ignore malformed hash
    }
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
      if (!isDraggingPoolModel && !openPoolChipMenuKey && (forceDomRefresh || modelsSig !== lastModelsSignature)) {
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

  function buildUnifiedHubItems() {
    const installedMap = new Map();
    for (const p of pluginsCache || []) {
      installedMap.set(p.id, p);
    }
    const remoteMap = new Map();
    for (const r of remoteRegistryCache?.plugins || []) {
      remoteMap.set(r.id, r);
    }
    const hubMap = new Map();
    for (const h of hubPackagesCache || []) {
      hubMap.set(h.id, h);
    }

    const ids = new Set([...installedMap.keys(), ...remoteMap.keys(), ...hubMap.keys()]);
    const items = [];
    for (const id of ids) {
      const installed = installedMap.get(id) || null;
      const remote = remoteMap.get(id) || null;
      const localHub = hubMap.get(id) || null;
      const hasLocalSprites =
        installed && Object.keys(installed.sprites || {}).length > 0;
      const previewUrl = hasLocalSprites
        ? `/api/plugins/${encodeURIComponent(id)}/preview.png?v=${encodeURIComponent(installed.version || "")}`
        : remote?.preview_sprite_url || null;
      const localOverride = Boolean(
        remote?.local_override || installed?.source === "local_evolved"
      );
      const compatible = remote ? Boolean(remote.compatible) : true;
      const updateAvailable = Boolean(
        remote?.update_available && compatible && !localOverride
      );

      items.push({
        id,
        installed,
        remote,
        localHub,
        name: installed?.name || remote?.name || localHub?.name || id,
        description: installed?.description || remote?.description || localHub?.description || "",
        version: installed?.version || remote?.version || localHub?.version || "0.0.0",
        priority: installed?.priority ?? remote?.priority ?? localHub?.priority ?? 0,
        previewUrl,
        localOverride,
        compatible,
        updateAvailable,
      });
    }

    items.sort((a, b) => {
      const score = (x) => {
        if (x.installed?.is_active) return 0;
        if (x.updateAvailable) return 1;
        if (x.installed?.enabled) return 2;
        if (x.installed) return 3;
        return 4;
      };
      const diff = score(a) - score(b);
      if (diff !== 0) return diff;
      if (b.priority !== a.priority) return b.priority - a.priority;
      return a.name.localeCompare(b.name);
    });
    return items;
  }

  function updateRegistryHeader(reg) {
    const sources = reg?.sources || [];
    const primaryUrl = sources[0]?.url || "Not configured";
    const plugins = reg?.plugins || [];
    const updatesCount = reg?.updates_available ?? 0;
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
      if (reg?.last_error) {
        registryStatusTag.textContent = "Fetch Error";
        registryStatusTag.className = "tag status-cooldown";
      } else if (!reg?.last_checked_at) {
        registryStatusTag.textContent = "Ready to Check";
        registryStatusTag.className = "tag";
      } else if (updatesCount > 0) {
        registryStatusTag.textContent = `${updatesCount} Update(s) Available`;
        registryStatusTag.className = "tag tag-frame";
      } else {
        registryStatusTag.textContent = `${plugins.length} Remote Synced`;
        registryStatusTag.className = "tag status-online";
      }
    }

    if (registryMetaStrip) {
      const checkedStr = reg?.last_checked_at
        ? reg.last_checked_at.replace("T", " ")
        : "Not checked yet";
      const errHtml = reg?.last_error
        ? `<span class="vitals-warn"><strong>Error:</strong> ${escapeHtml(reg.last_error)}</span>`
        : "";
      registryMetaStrip.innerHTML = `
        <span><strong>Registry:</strong> <code>${escapeHtml(primaryUrl)}</code></span>
        <span><strong>Last Checked:</strong> ${escapeHtml(checkedStr)}</span>
        <span><strong>Auth:</strong> ${reg?.token_configured ? "GitHub Token Set" : "Public Raw"}</span>
        ${errHtml}
      `;
    }
  }

  function updateHubFilterBar(allItems) {
    if (!hubFilterBar) return;
    const counts = {
      all: allItems.length,
      installed: allItems.filter((x) => Boolean(x.installed)).length,
      updates: allItems.filter((x) => x.updateAvailable).length,
      available: allItems.filter((x) => !x.installed).length,
    };
    const labels = {
      all: "All",
      installed: "Installed",
      updates: "Updates",
      available: "Available",
    };
    hubFilterBar.querySelectorAll(".hub-filter-btn").forEach((btn) => {
      const f = btn.dataset.filter || "all";
      btn.classList.toggle("active", f === hubFilter);
      btn.textContent = `${labels[f] || f} (${counts[f] ?? 0})`;
    });
  }

  function installOrUpdatePluginItem(item, button, mode = "auto") {
    const pid = item.id;
    if (item.remote && mode !== "local") {
      const busyLabel =
        mode === "update"
          ? "Updating..."
          : mode === "reinstall"
            ? "Reinstalling..."
            : "Installing...";
      const verb =
        mode === "update"
          ? "Updated"
          : mode === "reinstall"
            ? "Reinstalled"
            : "Installed";
      return runAction(
        () => apiJson(`/api/registry/install/${encodeURIComponent(pid)}`, { method: "POST" }),
        `${verb} ${pid} & auto hot-reloaded!`,
        { button, busyLabel }
      );
    }
    return runAction(
      () => apiJson(`/api/hub/install/${encodeURIComponent(pid)}`, { method: "POST" }),
      `Installed & auto hot-reloaded ${pid}!`,
      { button, busyLabel: "Installing..." }
    );
  }

  function renderPluginHubGrid(allItems) {
    if (!pluginHubGrid) return;
    const filtered = allItems.filter((item) => {
      if (hubFilter === "installed") return Boolean(item.installed);
      if (hubFilter === "updates") return item.updateAvailable;
      if (hubFilter === "available") return !item.installed;
      return true;
    });

    if (!filtered.length) {
      pluginHubGrid.innerHTML =
        hubFilter === "updates"
          ? '<p class="muted">No updates available right now. Click &ldquo;Check for Updates&rdquo; to refresh from GitHub.</p>'
          : '<p class="muted">No plugins match this filter.</p>';
      return;
    }

    pluginHubGrid.innerHTML = filtered
      .map((item) => {
        const inst = item.installed;
        const remote = item.remote;
        const classes = [
          "hub-card",
          "plugin-hub-card",
          inst?.is_active ? "active-plugin" : "",
          item.updateAvailable ? "has-update" : "",
          inst && !inst.enabled ? "disabled-plugin" : "",
        ]
          .filter(Boolean)
          .join(" ");

        const previewHtml = item.previewUrl
          ? `<img class="registry-preview-img" src="${escapeHtml(item.previewUrl)}" alt="${escapeHtml(item.name)} sprite" loading="lazy" onerror="this.style.display='none'" />`
          : "";

        const tags = [
          `<span class="tag">v${escapeHtml(item.version)}</span>`,
          `<span class="tag">priority: ${escapeHtml(item.priority)}</span>`,
        ];
        if (inst?.is_active) tags.push('<span class="tag tag-active">ACTIVE</span>');
        if (item.localOverride) {
          tags.push('<span class="tag status-online">LOCAL EVOLVED</span>');
        } else if (item.updateAvailable) {
          tags.push(
            `<span class="tag tag-frame">UPDATE &rarr; v${escapeHtml(remote.version)}</span>`
          );
        } else if (inst) {
          tags.push(
            inst.enabled
              ? '<span class="tag status-online">ENABLED</span>'
              : '<span class="tag">DISABLED</span>'
          );
        } else {
          tags.push('<span class="tag">AVAILABLE</span>');
        }
        if (inst?.last_error) {
          tags.push(`<span class="tag status-cooldown" title="${escapeHtml(inst.last_error)}">ERROR</span>`);
        }

        const spriteCount = Object.keys(inst?.sprites || {}).length;
        const settingsCount = (inst?.settings_schema || []).length;
        const metaText = inst
          ? `${spriteCount} sprites &middot; ${settingsCount} setting${settingsCount === 1 ? "" : "s"}`
          : remote
            ? "GitHub Registry"
            : "Local Hub (.zip)";

        let quickBtnHtml = '<span class="tag">Open Setup &rarr;</span>';
        if (item.updateAvailable) {
          quickBtnHtml = `<button type="button" class="btn btn-primary btn-sm btn-card-quick-action" data-action="update" data-plugin-id="${escapeHtml(item.id)}">Update &amp; Reload</button>`;
        } else if (!inst) {
          const disabledAttr = item.compatible ? "" : "disabled";
          const lbl = item.compatible
            ? "Install &amp; Reload"
            : `Core >= ${escapeHtml(remote?.min_core_version || "?")}`;
          quickBtnHtml = `<button type="button" class="btn btn-primary btn-sm btn-card-quick-action" data-action="install" data-plugin-id="${escapeHtml(item.id)}" ${disabledAttr}>${lbl}</button>`;
        }

        return `
          <article class="${classes}" data-plugin-id="${escapeHtml(item.id)}" tabindex="0" role="button" aria-label="Open ${escapeHtml(item.name)} setup">
            <div class="registry-card-head">
              ${previewHtml}
              <div style="min-width:0;flex:1;">
                <div class="plugin-title-row">
                  <h3>${escapeHtml(item.name)}</h3>
                  ${tags.join("")}
                </div>
                <p class="plugin-desc-clamp">${escapeHtml(item.description)}</p>
              </div>
            </div>
            <div class="plugin-card-footer">
              <span class="muted" style="font-size:0.78rem;">${metaText}</span>
              <div class="btn-row">${quickBtnHtml}</div>
            </div>
          </article>
        `;
      })
      .join("");

    const itemById = new Map(filtered.map((x) => [x.id, x]));
    pluginHubGrid.querySelectorAll(".plugin-hub-card").forEach((card) => {
      const openDetail = () => {
        const pid = card.dataset.pluginId;
        if (!pid) return;
        selectedPluginId = pid;
        renderPluginHub({ forceDomRefresh: true });
      };
      card.addEventListener("click", (e) => {
        if (e.target.closest("button")) return;
        openDetail();
      });
      card.addEventListener("keydown", (e) => {
        if (e.target.closest("button")) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openDetail();
        }
      });
    });

    pluginHubGrid.querySelectorAll(".btn-card-quick-action").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const item = itemById.get(btn.dataset.pluginId);
        if (!item) return;
        installOrUpdatePluginItem(item, btn, btn.dataset.action || "install");
      });
    });
  }

  function renderPluginDetailView(item) {
    if (!pluginDetailView) return;
    const p = item.installed;
    const remote = item.remote;
    const localHub = item.localHub;
    const spriteCount = Object.keys(p?.sprites || {}).length;
    const settingsSchema = p?.settings_schema || [];

    const previewHtml = item.previewUrl
      ? `<img class="plugin-detail-preview" src="${escapeHtml(item.previewUrl)}" alt="${escapeHtml(item.name)} sprite" onerror="this.style.display='none'" />`
      : "";

    const statusTags = [
      `<span class="tag">${escapeHtml(item.id)}</span>`,
      `<span class="tag">v${escapeHtml(item.version)}</span>`,
      `<span class="tag">priority: ${escapeHtml(item.priority)}</span>`,
    ];
    if (p) {
      statusTags.push(`<span class="tag">${spriteCount} sprites</span>`);
      if (p.source) statusTags.push(`<span class="tag">${escapeHtml(p.source)}</span>`);
      if (p.is_active) statusTags.push('<span class="tag tag-active">ACTIVE</span>');
      if (p.last_error) {
        statusTags.push(`<span class="tag status-cooldown" title="${escapeHtml(p.last_error)}">ERROR</span>`);
      }
    } else if (remote) {
      statusTags.push('<span class="tag">GitHub Registry</span>');
    } else if (localHub) {
      statusTags.push('<span class="tag">Local Hub</span>');
    }

    const actions = [];
    if (p) {
      if (p.ui_panel) {
        actions.push(
          `<button type="button" class="btn btn-primary btn-sm btn-open-plugin-panel" data-plugin-id="${escapeHtml(p.id)}">Open ${escapeHtml(p.ui_panel.tab_label || p.name)} &rarr;</button>`
        );
      }
      actions.push(`
        <label class="toggle-label">
          <input type="checkbox" class="plugin-enable-toggle" data-plugin-id="${escapeHtml(p.id)}" ${p.enabled ? "checked" : ""} />
          <span>${p.enabled ? "Enabled" : "Disabled"}</span>
        </label>
      `);
      actions.push(
        `<button type="button" class="btn btn-secondary btn-sm btn-test-plugin" data-plugin-id="${escapeHtml(p.id)}">Test Now</button>`
      );
    }

    if (item.localOverride) {
      actions.push(
        `<button type="button" class="btn btn-secondary btn-sm" disabled title="Protected local evolution in ./data/local_plugins/ — never overwritten by remote updates.">Protected Local Evolution</button>`
      );
    } else if (remote) {
      const btnClass = !p || item.updateAvailable ? "btn-primary" : "btn-secondary";
      const mode = item.updateAvailable ? "update" : p ? "reinstall" : "install";
      const label = !item.compatible
        ? `Requires Core >= ${escapeHtml(remote.min_core_version)}`
        : item.updateAvailable
          ? `Update to v${escapeHtml(remote.version)} & Reload`
          : p
            ? `Reinstall v${escapeHtml(remote.version)}`
            : `Install v${escapeHtml(remote.version)} & Reload`;
      actions.push(
        `<button type="button" class="btn ${btnClass} btn-sm btn-detail-pkg-action" data-mode="${mode}" ${item.compatible ? "" : "disabled"}>${label}</button>`
      );
    } else if (localHub) {
      actions.push(
        `<button type="button" class="btn ${p ? "btn-secondary" : "btn-primary"} btn-sm btn-detail-pkg-action" data-mode="${p ? "reinstall" : "install"}">${p ? "Reinstall from Local Hub" : "Install & Hot-Reload"}</button>`
      );
    }

    const guideHtml = p?.setup_guide
      ? `
        <details class="plugin-settings-box plugin-guide-box plugin-detail-section" data-plugin-id="${escapeHtml(p.id)}" ${openGuidePlugins.has(p.id) ? "open" : ""}>
          <summary>Quick Setup Guide</summary>
          <div class="plugin-guide-md">${renderMarkdownSafe(p.setup_guide)}</div>
        </details>
      `
      : "";

    const settingsHtml = p
      ? settingsSchema.length
        ? `
          <div class="plugin-settings-box plugin-detail-section">
            <h3 style="margin:0 0 10px;font-size:0.95rem;">Configure Plugin (${settingsSchema.length})</h3>
            <form class="plugin-settings-form" data-plugin-id="${escapeHtml(p.id)}">
              <div class="settings-grid">
                ${settingsSchema
                  .map((f) => renderSettingInput(p.id, f, p.settings?.[f.key] ?? f.default))
                  .join("")}
              </div>
              <button type="submit" class="btn btn-primary btn-sm">Save Settings</button>
            </form>
          </div>
        `
        : '<p class="muted plugin-detail-section">This plugin has no configurable settings.</p>'
      : '<p class="muted plugin-detail-section">Install this plugin first to enable, test, and configure its settings.</p>';

    const errorBanner = p?.last_error
      ? `<div class="context-strip vitals-warn" style="margin-bottom:12px;"><strong>Last Error:</strong> ${escapeHtml(p.last_error)}</div>`
      : "";
    const changelogHtml = remote?.changelog
      ? `<p class="registry-changelog"><strong>Latest Changelog:</strong> ${escapeHtml(remote.changelog)}</p>`
      : "";

    pluginDetailView.innerHTML = `
      <div class="btn-row" style="justify-content:space-between;margin-bottom:14px;">
        <button type="button" class="btn btn-secondary btn-sm" id="btn-hub-back">&larr; All Plugins</button>
        <span class="muted" style="font-size:0.78rem;">Updates &amp; installs auto hot-reload</span>
      </div>
      <div class="plugin-detail-head">
        <div class="plugin-detail-identity">
          ${previewHtml}
          <div style="min-width:0;flex:1;">
            <div class="plugin-title-row">
              <h2 style="margin:0;">${escapeHtml(item.name)}</h2>
              ${statusTags.join("")}
            </div>
            <p class="plugin-desc">${escapeHtml(item.description)}</p>
            ${changelogHtml}
          </div>
        </div>
        <div class="plugin-detail-actions">${actions.join("")}</div>
      </div>
      ${errorBanner}
      ${guideHtml}
      ${settingsHtml}
    `;

    pluginDetailView.querySelector("#btn-hub-back")?.addEventListener("click", () => {
      selectedPluginId = null;
      renderPluginHub({ forceDomRefresh: true });
    });

    pluginDetailView.querySelector(".btn-detail-pkg-action")?.addEventListener("click", (e) => {
      const btn = e.currentTarget;
      installOrUpdatePluginItem(item, btn, btn.dataset.mode || "install");
    });

    pluginDetailView.querySelector(".plugin-enable-toggle")?.addEventListener("change", (e) => {
      const chk = e.currentTarget;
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

    pluginDetailView.querySelector(".btn-test-plugin")?.addEventListener("click", (e) => {
      const btn = e.currentTarget;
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

    pluginDetailView.querySelector(".plugin-guide-box")?.addEventListener("toggle", (e) => {
      const det = e.currentTarget;
      const pid = det.dataset.pluginId;
      if (!pid) return;
      if (det.open) openGuidePlugins.add(pid);
      else openGuidePlugins.delete(pid);
    });

    pluginDetailView.querySelector(".btn-open-plugin-panel")?.addEventListener("click", (e) => {
      const pid = e.currentTarget.dataset.pluginId;
      if (pid) switchTab(`plugin-${pid}`);
    });

    bindCopyCodeButtons(pluginDetailView);

    pluginDetailView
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

    pluginDetailView.querySelectorAll(".btn-add-date-event").forEach((btn) => {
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

    pluginDetailView.querySelectorAll(".btn-delete-date-event").forEach((btn) => {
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

    pluginDetailView.querySelectorAll(".btn-preview-date-event").forEach((btn) => {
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

    pluginDetailView.querySelectorAll(".btn-goto-evolution").forEach((btn) => {
      btn.addEventListener("click", () => switchTab("evolution"));
    });

    pluginDetailView.querySelectorAll(".plugin-settings-form").forEach((form) => {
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

  function renderPluginHub({ forceDomRefresh = false } = {}) {
    updateRegistryHeader(remoteRegistryCache);
    const allItems = buildUnifiedHubItems();
    updateHubFilterBar(allItems);

    if (selectedPluginId && !allItems.some((x) => x.id === selectedPluginId)) {
      selectedPluginId = null;
    }

    const sig = JSON.stringify({
      selectedPluginId,
      hubFilter,
      plugins: pluginsCache,
      hub: hubPackagesCache,
      reg: remoteRegistryCache,
      lastEventAiResult,
    });

    if (selectedPluginId) {
      if (pluginHubOverview) pluginHubOverview.style.display = "none";
      if (pluginDetailView) pluginDetailView.style.display = "";
      if (!forceDomRefresh && (isEditingInside(pluginDetailView) || sig === lastHubSignature)) {
        return;
      }
      lastHubSignature = sig;
      const item = allItems.find((x) => x.id === selectedPluginId);
      if (item) renderPluginDetailView(item);
      return;
    }

    if (pluginHubOverview) pluginHubOverview.style.display = "";
    if (pluginDetailView) pluginDetailView.style.display = "none";
    if (!forceDomRefresh && sig === lastHubSignature) {
      return;
    }
    lastHubSignature = sig;
    renderPluginHubGrid(allItems);
  }

  // ---- Unified Generic LLM Router Manager ----

  const PROTOCOL_LABELS = {
    openai_compatible: "OpenAI-Compatible",
    openai_compat: "OpenAI-Compatible",
    gemini: "Google GenAI",
    anthropic_compatible: "Anthropic-Compatible",
    anthropic: "Anthropic-Compatible",
  };

  function formatProtocolLabel(ptype) {
    return PROTOCOL_LABELS[String(ptype || "").toLowerCase()] || String(ptype || "unknown");
  }

  function parseExtraHeadersText(raw) {
    const headers = {};
    String(raw || "")
      .split(/\r?\n/)
      .forEach((line) => {
        const idx = line.indexOf(":");
        if (idx <= 0) return;
        const k = line.slice(0, idx).trim();
        const v = line.slice(idx + 1).trim();
        if (k) headers[k] = v;
      });
    return headers;
  }

  function formatExtraHeadersText(headersObj) {
    if (!headersObj || typeof headersObj !== "object") return "";
    return Object.entries(headersObj)
      .map(([k, v]) => `${k}: ${v}`)
      .join("\n");
  }

  function parseExtraBodyJson(raw) {
    const clean = String(raw || "").trim();
    if (!clean) return {};
    let parsed;
    try {
      parsed = JSON.parse(clean);
    } catch (err) {
      throw new Error(`Invalid Extra Body JSON: ${err.message}`);
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("Extra Body must be a JSON object (e.g. {\"reasoning\": {\"effort\": \"low\"}}).");
    }
    return parsed;
  }

  function formatExtraBodyJson(bodyObj) {
    if (!bodyObj || typeof bodyObj !== "object" || !Object.keys(bodyObj).length) return "";
    return JSON.stringify(bodyObj, null, 2);
  }

  let selectedProviderId = null;
  let providerPanelMode = "models"; // "models" | "add-model" | "settings"
  let showAddProviderPanel = false;
  let activeProviderPreset = "";
  let expandedModelId = null;
  let confirmDeleteProviderId = null;
  let confirmDeleteModelId = null;
  const providerPingResults = {};
  const providerDiscoveredModels = {};
  const providerDiscoveredMeta = {};
  const showFailedModelsByProvider = new Set();
  let showFailedDiscovered = false;
  let lastVisibleDiscoveredNames = [];
  let discoveredFilterText = "";
  let addModelIdTouched = false;

  const PROVIDER_PRESETS = [
    {
      id: "ollama",
      label: "Local Ollama / LM Studio",
      hint: "Keyless local OpenAI API",
      slug: "local_ollama",
      type: "openai_compatible",
      base_url: "http://host.docker.internal:11434/v1",
      api_key_env: "",
      reset_tz: "",
      reset_time: "",
      extra_body: {},
    },
    {
      id: "openrouter",
      label: "OpenRouter",
      hint: "Multi-vendor OpenAI endpoint",
      slug: "openrouter",
      type: "openai_compatible",
      base_url: "https://openrouter.ai/api/v1",
      api_key_env: "OPENROUTER_API_KEY",
      reset_tz: "UTC",
      reset_time: "00:00",
      extra_body: { reasoning: { effort: "low" } },
    },
    {
      id: "groq",
      label: "Groq",
      hint: "Fast OpenAI-compatible inference",
      slug: "groq",
      type: "openai_compatible",
      base_url: "https://api.groq.com/openai/v1",
      api_key_env: "GROQ_API_KEY",
      reset_tz: "UTC",
      reset_time: "00:00",
    },
    {
      id: "gemini",
      label: "Google Gemini",
      hint: "Google GenAI SDK",
      slug: "gemini",
      type: "gemini",
      base_url: "",
      api_key_env: "GEMINI_API_KEY",
      reset_tz: "America/Los_Angeles",
      reset_time: "00:00",
    },
    {
      id: "anthropic",
      label: "Anthropic",
      hint: "Claude /v1/messages API",
      slug: "anthropic",
      type: "anthropic_compatible",
      base_url: "https://api.anthropic.com/v1",
      api_key_env: "ANTHROPIC_API_KEY",
      reset_tz: "",
      reset_time: "",
    },
    {
      id: "custom",
      label: "Custom Endpoint",
      hint: "Any compatible host URL",
      slug: "custom_provider",
      type: "openai_compatible",
      base_url: "",
      api_key_env: "",
      reset_tz: "",
      reset_time: "",
    },
  ];

  function nextUniqueProviderSlug(baseSlug) {
    const existing = poolRouterCache?.providers || {};
    const clean = String(baseSlug || "provider").replace(/[^a-zA-Z0-9_-]+/g, "_");
    if (!existing[clean]) return clean;
    let idx = 2;
    while (existing[`${clean}_${idx}`]) idx += 1;
    return `${clean}_${idx}`;
  }

  function suggestModelSlug(remoteName) {
    let clean = String(remoteName || "").trim();
    if (clean.includes("/")) clean = clean.split("/").pop();
    clean = clean
      .replace(/^models\//, "")
      .replace(/[^a-zA-Z0-9._-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .toLowerCase();
    return clean;
  }

  function renderProviderPresets() {
    if (!routerProviderPresets) return;
    routerProviderPresets.innerHTML = PROVIDER_PRESETS.map(
      (preset) => `
        <button type="button" class="provider-preset-btn ${activeProviderPreset === preset.id ? "active" : ""}" data-preset="${escapeHtml(preset.id)}">
          <span>${escapeHtml(preset.label)}</span>
          <small>${escapeHtml(preset.hint)}</small>
        </button>`
    ).join("");

    routerProviderPresets.querySelectorAll(".provider-preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => applyProviderPreset(btn.dataset.preset));
    });
  }

  function applyProviderPreset(presetId) {
    const preset = PROVIDER_PRESETS.find((p) => p.id === presetId);
    if (!preset) return;
    activeProviderPreset = presetId;
    if (rprovIdInput) rprovIdInput.value = nextUniqueProviderSlug(preset.slug);
    if (rprovTypeSelect) rprovTypeSelect.value = preset.type;
    if (rprovBaseUrlInput) rprovBaseUrlInput.value = preset.base_url;
    if (rprovApiKeyEnvInput) rprovApiKeyEnvInput.value = preset.api_key_env;
    if (rprovTimeoutInput) rprovTimeoutInput.value = "15";
    if (rprovResetTzInput) rprovResetTzInput.value = preset.reset_tz || "";
    if (rprovResetTimeInput) rprovResetTimeInput.value = preset.reset_time || "";
    if (rprovExtraHeadersInput) rprovExtraHeadersInput.value = "";
    if (rprovExtraBodyInput) rprovExtraBodyInput.value = formatExtraBodyJson(preset.extra_body);
    if (rprovAdvancedDetails) {
      rprovAdvancedDetails.open = Boolean(
        preset.reset_tz || (preset.extra_body && Object.keys(preset.extra_body).length)
      );
    }
    updateProtocolPlaceholders(preset.type, rprovBaseUrlInput, rprovApiKeyEnvInput);
    renderProviderPresets();
  }

  function updateProtocolPlaceholders(ptype, baseInput, keyInput) {
    if (!baseInput || !keyInput) return;
    if (ptype === "openai_compatible") {
      baseInput.placeholder = "http://host.docker.internal:11434/v1";
      keyInput.placeholder = "e.g. OPENROUTER_API_KEY, GROQ_API_KEY (or blank)";
    } else if (ptype === "anthropic_compatible") {
      baseInput.placeholder = "https://api.anthropic.com/v1 (or custom proxy URL)";
      keyInput.placeholder = "e.g. ANTHROPIC_API_KEY";
    } else {
      baseInput.placeholder = "Leave blank for default Google GenAI host";
      keyInput.placeholder = "e.g. GEMINI_API_KEY";
    }
  }

  function openAddProviderPanel() {
    showAddProviderPanel = true;
    selectedProviderId = null;
    confirmDeleteProviderId = null;
    confirmDeleteModelId = null;
    if (routerProviderDetail) routerProviderDetail.style.display = "none";
    if (routerAddProviderPanel) routerAddProviderPanel.style.display = "block";
    if (!activeProviderPreset) {
      applyProviderPreset(poolRouterCache?.providers?.local_ollama ? "custom" : "ollama");
    } else {
      renderProviderPresets();
    }
    renderProvidersGrid(poolRouterCache);
    routerAddProviderPanel?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function closeAddProviderPanel() {
    showAddProviderPanel = false;
    activeProviderPreset = "";
    if (routerAddProviderPanel) routerAddProviderPanel.style.display = "none";
    renderProvidersGrid(poolRouterCache);
  }

  function renderAddModelPoolPills(checkedPools = null) {
    if (!rmodPoolsPills) return;
    const poolNames = Object.keys(poolRouterCache?.pools || {});
    if (!poolNames.length) {
      rmodPoolsPills.innerHTML = '<span class="muted">No pools configured yet.</span>';
      return;
    }
    const activeSet =
      checkedPools !== null
        ? new Set(checkedPools)
        : new Set(
            Array.from(rmodPoolsPills.querySelectorAll('input[type="checkbox"]:checked')).map(
              (el) => el.value
            )
          );
    rmodPoolsPills.innerHTML = poolNames
      .map(
        (pname) => `
          <label class="pool-pill-toggle">
            <input type="checkbox" value="${escapeHtml(pname)}" ${activeSet.has(pname) ? "checked" : ""} />
            <code>${escapeHtml(pname)}</code>
          </label>`
      )
      .join("");
  }

  function resetAddModelForm(prefillName = "") {
    if (!routerModelForm) return;
    addModelIdTouched = false;
    const cleanName = String(prefillName || "").trim();
    if (rmodNameInput) rmodNameInput.value = cleanName;
    if (rmodIdInput) rmodIdInput.value = cleanName ? suggestModelSlug(cleanName) : "";
    if (rmodRpmInput) rmodRpmInput.value = "";
    if (rmodTpmInput) rmodTpmInput.value = "";
    if (rmodRpdInput) rmodRpdInput.value = "";
    if (rmodMaxInput) rmodMaxInput.value = "";
    if (rmodVisionCheckbox) rmodVisionCheckbox.checked = true;
    const defaultPools = poolRouterCache?.pools?.pulse ? ["pulse"] : [];
    renderAddModelPoolPills(defaultPools);
  }

  function openAddModelView(prefillName = "") {
    if (!selectedProviderId) return;
    providerPanelMode = "add-model";
    if (rmodProviderBadge) rmodProviderBadge.textContent = selectedProviderId;
    resetAddModelForm(prefillName);
    renderProviderDetail(poolRouterCache, { preserveEditing: false });
    rmodNameInput?.focus();
  }

  function populateProviderEditForm(providerId) {
    const prov = poolRouterCache?.providers?.[providerId];
    if (!prov || !routerProviderEditForm) return;
    if (rprovEditBadge) rprovEditBadge.textContent = providerId;
    if (rprovEditTypeSelect) rprovEditTypeSelect.value = prov.type || "openai_compatible";
    if (rprovEditBaseUrlInput) rprovEditBaseUrlInput.value = prov.base_url || "";
    if (rprovEditApiKeyEnvInput) rprovEditApiKeyEnvInput.value = prov.api_key_env || "";
    if (rprovEditTimeoutInput) rprovEditTimeoutInput.value = String(prov.timeout_sec ?? 15);
    if (rprovEditResetTzInput) rprovEditResetTzInput.value = prov.reset_policy?.timezone || "";
    if (rprovEditResetTimeInput) rprovEditResetTimeInput.value = prov.reset_policy?.reset_time || "";
    if (rprovEditExtraHeadersInput) rprovEditExtraHeadersInput.value = formatExtraHeadersText(prov.extra_headers);
    if (rprovEditExtraBodyInput) rprovEditExtraBodyInput.value = formatExtraBodyJson(prov.extra_body);
    if (rprovEditAdvancedDetails) {
      rprovEditAdvancedDetails.open = Boolean(
        prov.reset_policy?.timezone ||
          (prov.extra_headers && Object.keys(prov.extra_headers).length) ||
          (prov.extra_body && Object.keys(prov.extra_body).length) ||
          (prov.timeout_sec && prov.timeout_sec !== 15)
      );
    }
    updateProtocolPlaceholders(prov.type || "openai_compatible", rprovEditBaseUrlInput, rprovEditApiKeyEnvInput);
  }

  function selectRouterProvider(providerId, mode = "models", focusModelId = null) {
    showAddProviderPanel = false;
    if (routerAddProviderPanel) routerAddProviderPanel.style.display = "none";
    selectedProviderId = providerId || null;
    providerPanelMode = mode;
    confirmDeleteProviderId = null;
    confirmDeleteModelId = null;
    expandedModelId = focusModelId;
    if (providerId && mode === "settings") {
      populateProviderEditForm(providerId);
    } else if (providerId && mode === "add-model") {
      if (rmodProviderBadge) rmodProviderBadge.textContent = providerId;
      resetAddModelForm("");
    }
    renderProvidersGrid(poolRouterCache);
    renderProviderDetail(poolRouterCache, { preserveEditing: false });
    if (providerId && routerProviderDetail) {
      routerProviderDetail.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function renderProvidersGrid(poolRouter) {
    if (!routerProvidersGrid) return;
    const providersMap = poolRouter?.providers || {};
    const modelsMap = poolRouter?.models || {};
    const poolsMap = poolRouter?.pools || {};
    const provEntries = Object.entries(providersMap);

    if (!provEntries.length) {
      routerProvidersGrid.innerHTML =
        '<p class="muted">No providers configured yet. Click <strong>+ Add Provider</strong> above to connect Gemini, Ollama, OpenRouter, or any custom endpoint.</p>';
      return;
    }

    routerProvidersGrid.innerHTML = provEntries
      .map(([pid, p]) => {
        const provModels = Object.entries(modelsMap).filter(([_mid, m]) => m.provider === pid);
        const provModelIds = new Set(provModels.map(([mid]) => mid));
        const readyCount = provModels.filter(
          ([_mid, m]) => m.enabled !== false && m.credentials_ready !== false && (m.status || "ready") === "ready"
        ).length;
        const usedInPools = Object.entries(poolsMap)
          .filter(([_pname, pool]) => (pool.models || []).some((mid) => provModelIds.has(mid)))
          .map(([pname]) => pname);

        const credTag = !p.api_key_env
          ? '<span class="tag status-online">KEYLESS</span>'
          : p.credentials_ready
            ? `<span class="tag status-online">${escapeHtml(p.api_key_env)} ready</span>`
            : `<span class="tag status-disabled">Missing ${escapeHtml(p.api_key_env)}</span>`;
        const disabledTag = p.enabled ? "" : '<span class="tag status-disabled">Disabled</span>';
        const isSelected = selectedProviderId === pid;
        const poolSummary = usedInPools.length ? `pools: ${usedInPools.join(", ")}` : "not in pools";

        return `
          <button type="button" class="provider-tile ${p.enabled ? "" : "disabled-plugin"} ${isSelected ? "provider-tile-selected" : ""}" data-id="${escapeHtml(pid)}">
            <div class="provider-tile-top">
              <div class="provider-tile-title">
                <strong><code>${escapeHtml(pid)}</code></strong>
                <span class="tag">${escapeHtml(formatProtocolLabel(p.type))}</span>
              </div>
              <span class="provider-tile-chevron">${isSelected ? "&#9660; Open" : "Configure &rsaquo;"}</span>
            </div>
            <div class="provider-tile-title">
              ${credTag}
              ${disabledTag}
            </div>
            <div class="provider-tile-meta">
              <span>${escapeHtml(readyCount)}/${escapeHtml(provModels.length)} models ready</span>
              <span>&middot;</span>
              <span>${escapeHtml(poolSummary)}</span>
            </div>
          </button>`;
      })
      .join("");

    routerProvidersGrid.querySelectorAll(".provider-tile").forEach((tile) => {
      tile.addEventListener("click", () => {
        const pid = tile.dataset.id;
        if (selectedProviderId === pid && !showAddProviderPanel) {
          selectRouterProvider(null);
        } else {
          selectRouterProvider(pid, "models");
        }
      });
    });
  }

  function renderDiscoveredModelsBox(providerId) {
    if (!routerProviderDiscoveredBox || !routerDiscoveredList) return;
    const discovered = providerDiscoveredModels[providerId];
    if (!Array.isArray(discovered) || !discovered.length) {
      routerProviderDiscoveredBox.style.display = "none";
      lastVisibleDiscoveredNames = [];
      return;
    }
    routerProviderDiscoveredBox.style.display = "block";
    if (routerDiscoveredFilter && routerDiscoveredFilter.value !== discoveredFilterText) {
      routerDiscoveredFilter.value = discoveredFilterText;
    }
    if (chkShowFailedDiscovered) {
      chkShowFailedDiscovered.checked = showFailedDiscovered;
    }
    const existingByRemote = new Map();
    Object.values(poolRouterCache?.models || {})
      .filter((m) => m.provider === providerId)
      .forEach((m) => {
        existingByRemote.set(String(m.model_name || "").trim(), m);
      });
    const probesMap = poolRouterCache?.discovered_probes || {};
    const q = discoveredFilterText.trim().toLowerCase();
    const matched = q
      ? discovered.filter((name) => String(name).toLowerCase().includes(q))
      : discovered;

    let hiddenFailedCount = 0;
    const visible = [];
    for (const name of matched) {
      const existing = existingByRemote.get(name);
      const probe = probesMap[`${providerId}::${name}`];
      const isFailed =
        existing ? existing.status === "unverified_failed" || existing.verified_ok === false : probe?.ok === false;
      if (isFailed && !showFailedDiscovered) {
        hiddenFailedCount += 1;
        continue;
      }
      visible.push({ name, existing, probe, isFailed });
    }
    lastVisibleDiscoveredNames = visible.slice(0, 10).map((x) => x.name);

    if (!visible.length) {
      routerDiscoveredList.innerHTML =
        hiddenFailedCount > 0
          ? `<p class="muted" style="margin:4px 0;">All ${hiddenFailedCount} matching model(s) failed smoke tests. Enable <strong>Show Failed</strong> to inspect.</p>`
          : '<p class="muted" style="margin:4px 0;">No discovered models match that filter.</p>';
      return;
    }

    routerDiscoveredList.innerHTML = visible
      .slice(0, 80)
      .map(({ name, existing, probe, isFailed }) => {
        let statusTag = "";
        if (existing?.verified_ok === true || (!isFailed && probe?.ok === true)) {
          statusTag = '<span class="tag status-online">Verified</span>';
        } else if (isFailed) {
          const errTip = existing?.verified_error || probe?.error || "Smoke test failed";
          statusTag = `<span class="tag status-disabled" title="${escapeHtml(errTip)}">Failed</span>`;
        }
        const probeBtnLabel = probe || existing?.verified_ok != null ? "Re-test" : "Test";
        const probeBtn = `<button type="button" class="btn btn-secondary btn-sm btn-probe-single-discovered" data-name="${escapeHtml(name)}">${probeBtnLabel}</button>`;
        const discMeta = providerDiscoveredMeta[providerId]?.[name];
        const discScore = existing?.intelligence ?? discMeta?.score;
        const discLabel = existing?.intelligence_label ?? discMeta?.label ?? "";
        const discSource = existing?.intelligence_source ?? "auto";
        const brainHtml =
          discScore != null
            ? renderBrainMeter(discScore, { label: discLabel, source: discSource, compact: true })
            : "";
        const addBtnHtml = existing
          ? '<span class="tag status-online">Added</span>'
          : `<button type="button" class="btn btn-secondary btn-sm btn-pick-discovered-model" data-name="${escapeHtml(name)}">+ Add</button>`;
        return `
          <div class="discovered-model-row">
            <span style="display:inline-flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0;">
              <code>${escapeHtml(name)}</code>
              ${brainHtml}
            </span>
            <div class="btn-row">${statusTag}${probeBtn}${addBtnHtml}</div>
          </div>`;
      })
      .join("");

    routerDiscoveredList.querySelectorAll(".btn-pick-discovered-model").forEach((btn) => {
      btn.addEventListener("click", () => openAddModelView(btn.dataset.name));
    });
    routerDiscoveredList.querySelectorAll(".btn-probe-single-discovered").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mname = btn.dataset.name;
        runAction(
          async () => {
            const res = await apiJson(
              `/api/llm-router/providers/${encodeURIComponent(providerId)}/probe-discovered`,
              {
                method: "POST",
                body: JSON.stringify({ models: [mname], force: true }),
              }
            );
            const first = (res.results || [])[0] || {};
            return first;
          },
          `Tested '${mname}'`,
          { button: btn, busyLabel: "Testing..." }
        );
      });
    });
  }

  function renderProviderModelsList(providerId, poolRouter) {
    if (!routerProviderModelsList) return;
    const modelsMap = poolRouter?.models || {};
    const poolEntries = Object.entries(poolRouter?.pools || {});
    const provModels = Object.entries(modelsMap).filter(([_mid, m]) => m.provider === providerId);
    const failedModels = provModels.filter(
      ([_mid, m]) => m.status === "unverified_failed" || m.verified_ok === false
    );
    const showFailed = showFailedModelsByProvider.has(providerId);
    const displayedModels = showFailed
      ? provModels
      : provModels.filter(
          ([_mid, m]) => !(m.status === "unverified_failed" || m.verified_ok === false)
        );

    if (routerProviderModelsTitle) {
      const hiddenNote = failedModels.length
        ? ` · ${failedModels.length} failed`
        : "";
      routerProviderModelsTitle.textContent = `Models for ${providerId} (${displayedModels.length}${hiddenNote})`;
    }

    if (!provModels.length) {
      routerProviderModelsList.innerHTML =
        '<p class="muted">No models bound to this provider yet. Click <strong>Fetch Available Models</strong> or <strong>+ Add Model</strong> above.</p>';
      return;
    }

    const failedToggleBar =
      failedModels.length > 0
        ? `
          <div class="btn-row" style="justify-content:space-between;align-items:center;">
            <span class="muted" style="font-size:0.8rem;">${failedModels.length} model(s) failed the 1-letter smoke test and are excluded from routing.</span>
            <button type="button" class="btn btn-secondary btn-sm btn-toggle-failed-models">${showFailed ? `Hide Failed (${failedModels.length})` : `Show Failed (${failedModels.length})`}</button>
          </div>`
        : "";

    const cardsHtml = displayedModels
      .map(([mid, m]) => {
        const lim = m.limits || {};
        const st =
          m.enabled === false
            ? "disabled"
            : m.credentials_ready === false
              ? "no-key"
              : m.status || "ready";
        const statusCls =
          st === "ready"
            ? "status-online"
            : st === "cooldown"
              ? "status-cooldown"
              : "status-disabled";
        const statusLabel = st === "unverified_failed" ? "failed test" : st;
        const verifyTag =
          m.verified_ok === true
            ? '<span class="tag status-online">verified</span>'
            : m.verified_ok === false
              ? ""
              : '<span class="tag">untested</span>';
        const rel = m.reliability || {};
        const quotaParts = [
          lim.rpm != null ? `${lim.rpm} RPM` : "RPM unlim",
          lim.tpm != null ? `${Math.round(lim.tpm / 1000)}K TPM` : "TPM unlim",
          lim.rpd != null
            ? `${m.remaining_rpd != null ? m.remaining_rpd : lim.rpd}/${lim.rpd} RPD`
            : "RPD unlim",
        ];
        const tokPrefix = (m.last_usage?.source || rel.usage_source) === "provider" ? "" : "~";
        if (Number(m.tokens_today ?? 0) > 0) {
          quotaParts.push(`${tokPrefix}${formatTokensShort(m.tokens_today)} tok today`);
        } else if (Number(rel.total_tokens_est ?? 0) > 0) {
          quotaParts.push(`${tokPrefix}${formatTokensShort(rel.total_tokens_est)} tok total`);
        }
        const memberPoolNames = poolEntries
          .filter(([_pname, p]) => (p.models || []).includes(mid))
          .map(([pname]) => pname);
        const memberPoolsHtml = memberPoolNames
          .map((pname) => `<span class="tag">${escapeHtml(pname)}</span>`)
          .join("");
        const errText = m.verified_ok === false ? m.verified_error || m.last_error : m.last_error;
        const relFailures = Number(rel.failures ?? 0);
        const failBreakdown = Object.entries(rel.failure_counts || {})
          .map(([k, v]) => `${k}: ${v}`)
          .join(", ");
        const relHistErr =
          !errText && relFailures > 0 && rel.last_failure_error
            ? `Last failure (${rel.last_failure_utc || "recent"}): ${rel.last_failure_error}`
            : "";
        const errLine = errText
          ? `<div class="date-event-reason vitals-warn">Last error: ${escapeHtml(errText)}${failBreakdown ? ` (${escapeHtml(failBreakdown)})` : ""}</div>`
          : relHistErr
            ? `<div class="date-event-reason muted">${escapeHtml(relHistErr)}${failBreakdown ? ` [${escapeHtml(failBreakdown)}]` : ""}</div>`
            : "";
        const relBadgeHtml = formatReliabilityBadge(m);
        const isExpanded = expandedModelId === mid;

        let editorHtml = "";
        if (isExpanded) {
          const poolPillsHtml = poolEntries.length
            ? poolEntries
                .map(([pname]) => {
                  const checked = memberPoolNames.includes(pname) ? "checked" : "";
                  return `
                    <label class="pool-pill-toggle">
                      <input type="checkbox" class="im-pool-check" value="${escapeHtml(pname)}" ${checked} />
                      <code>${escapeHtml(pname)}</code>
                    </label>`;
                })
                .join("")
            : '<span class="muted">No pools configured.</span>';

          const deleteConfirmHtml =
            confirmDeleteModelId === mid
              ? `
                <div class="provider-confirm-banner" style="margin-top:8px;">
                  <span>Remove model <code>${escapeHtml(mid)}</code> from provider and all pools?</span>
                  <div class="btn-row">
                    <button type="button" class="btn btn-danger btn-sm btn-confirm-delete-model" data-id="${escapeHtml(mid)}">Confirm Remove</button>
                    <button type="button" class="btn btn-ghost btn-sm btn-cancel-delete-model">Cancel</button>
                  </div>
                </div>`
              : "";

          editorHtml = `
            <form class="provider-model-editor" data-id="${escapeHtml(mid)}">
              <div class="form-row">
                <label>Assigned Pools</label>
                <div class="pool-pill-group">${poolPillsHtml}</div>
              </div>
              <div class="settings-grid" style="margin-top:8px;">
                <div class="form-row" style="grid-column: 1 / -1;">
                  <label>Remote / Local Model Name</label>
                  <input type="text" class="im-model-name" value="${escapeHtml(m.model_name || mid)}" required />
                </div>
                <div class="form-row">
                  <label>RPM Limit <span class="muted">(blank = unlim)</span></label>
                  <input type="number" class="im-rpm" min="1" step="1" placeholder="Unlimited" value="${lim.rpm != null ? escapeHtml(lim.rpm) : ""}" />
                </div>
                <div class="form-row">
                  <label>TPM Limit <span class="muted">(blank = unlim)</span></label>
                  <input type="number" class="im-tpm" min="1000" step="1000" placeholder="Unlimited" value="${lim.tpm != null ? escapeHtml(lim.tpm) : ""}" />
                </div>
                <div class="form-row">
                  <label>RPD Limit <span class="muted">(blank = unlim)</span></label>
                  <input type="number" class="im-rpd" min="1" step="1" placeholder="Unlimited" value="${lim.rpd != null ? escapeHtml(lim.rpd) : ""}" />
                </div>
                <div class="form-row">
                  <label>Max Input Tokens</label>
                  <input type="number" class="im-max-input" min="100" step="500" placeholder="Auto (85% TPM)" value="${lim.max_input_tokens != null ? escapeHtml(lim.max_input_tokens) : ""}" />
                </div>
                <div class="form-row">
                  <label>429 Cooldown (seconds)</label>
                  <input type="number" class="im-cooldown" min="1" max="3600" step="1" value="${escapeHtml(m.default_cooldown_sec ?? 60)}" required />
                </div>
                <div class="form-row">
                  <label>Smartness <span class="muted">(brains, 0.5&ndash;5.0)</span></label>
                  <select class="im-intelligence">
                    <option value="" ${m.intelligence_override == null ? "selected" : ""}>Auto (${escapeHtml((m.intelligence ?? 3.0).toFixed ? Number(m.intelligence ?? 3.0).toFixed(1) : m.intelligence)} &middot; ${escapeHtml(m.intelligence_label || "est.")})</option>
                    ${[0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0]
                      .map((v) => {
                        const sel = m.intelligence_override != null && Math.abs(Number(m.intelligence_override) - v) < 0.01 ? "selected" : "";
                        return `<option value="${v.toFixed(1)}" ${sel}>${v.toFixed(1)} brains</option>`;
                      })
                      .join("")}
                  </select>
                </div>
                <div class="form-row" style="justify-content:flex-end;">
                  <label class="toggle-label" style="margin-top:6px;">
                    <input type="checkbox" class="im-vision" ${m.supports_vision !== false ? "checked" : ""} />
                    <span>Supports Vision</span>
                  </label>
                </div>
              </div>
              <div class="plugin-card-top" style="margin-top:10px;">
                <div class="btn-row">
                  <button type="submit" class="btn btn-primary btn-sm">Save Settings</button>
                  <button type="button" class="btn btn-secondary btn-sm btn-im-unlimited">Set Unlimited</button>
                  <button type="button" class="btn btn-ghost btn-sm btn-im-close">Close</button>
                </div>
                <button type="button" class="btn btn-danger btn-sm btn-im-ask-delete" data-id="${escapeHtml(mid)}">Remove Model</button>
              </div>
              ${deleteConfirmHtml}
            </form>`;
        }

        const relTier = getReliabilityTier(m);
        const testBtnLabel = m.verified_ok === false ? "Re-test" : "Test";
        return `
          <article class="plugin-card card-rel-${escapeHtml(relTier)} ${m.enabled === false || m.verified_ok === false ? "disabled-plugin" : ""}">
            <div class="plugin-card-top">
              <div>
                <div class="plugin-title-row">
                  <h3><code>${escapeHtml(mid)}</code></h3>
                  <span class="tag tag-frame">${escapeHtml(m.model_name || mid)}</span>
                  <span class="tag ${statusCls}">${escapeHtml(statusLabel)}</span>
                  ${verifyTag}
                  ${renderBrainMeter(m.intelligence ?? 3.0, { label: m.intelligence_label, source: m.intelligence_source })}
                  ${relBadgeHtml}
                  ${m.supports_vision !== false ? '<span class="tag">vision</span>' : ""}
                </div>
                <p class="plugin-desc">
                  ${escapeHtml(quotaParts.join(" · "))}
                  ${memberPoolsHtml ? ` &middot; Pools: ${memberPoolsHtml}` : " &middot; Not in any pool"}
                </p>
                ${errLine}
              </div>
              <div class="plugin-actions">
                <button type="button" class="btn btn-secondary btn-sm btn-verify-model" data-id="${escapeHtml(mid)}">${testBtnLabel}</button>
                <label class="toggle-label">
                  <input type="checkbox" class="router-model-enable-toggle" data-id="${escapeHtml(mid)}" ${m.model_enabled !== false ? "checked" : ""} />
                  <span>${m.model_enabled !== false ? "Enabled" : "Disabled"}</span>
                </label>
                <button type="button" class="btn ${isExpanded ? "btn-primary" : "btn-secondary"} btn-sm btn-toggle-model-settings" data-id="${escapeHtml(mid)}">${isExpanded ? "Hide Settings" : "Settings"}</button>
              </div>
            </div>
            ${editorHtml}
          </article>`;
      })
      .join("");

    routerProviderModelsList.innerHTML =
      failedToggleBar +
      (cardsHtml ||
        '<p class="muted">All configured models on this provider failed smoke tests. Click <strong>Show Failed</strong> above to inspect or re-test them.</p>');

    routerProviderModelsList.querySelector(".btn-toggle-failed-models")?.addEventListener("click", () => {
      if (showFailedModelsByProvider.has(providerId)) {
        showFailedModelsByProvider.delete(providerId);
      } else {
        showFailedModelsByProvider.add(providerId);
      }
      renderProviderModelsList(providerId, poolRouterCache);
    });

    routerProviderModelsList.querySelectorAll(".btn-verify-model").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mid = btn.dataset.id;
        withButtonLoading(
          btn,
          async () => {
            setBusy(true);
            try {
              const res = await apiJson(
                `/api/llm-router/models/${encodeURIComponent(mid)}/verify?force=true`,
                { method: "POST" }
              );
              await syncAll({ forceDomRefresh: true });
              const r = res.result || {};
              const usageSuffix =
                r.usage && Number(r.usage.total_tokens) > 0
                  ? ` · ${r.usage.total_tokens} tok (${r.usage.source || "estimated"})`
                  : "";
              showToast(
                r.ok
                  ? `Smoke test OK '${mid}': ${r.latency_ms}ms ("${r.sample || "A"}")${usageSuffix}`
                  : `Smoke test FAILED '${mid}': ${r.error || "failed"}`
              );
            } catch (err) {
              showToast(`Verify failed: ${err.message}`);
            } finally {
              setBusy(false);
            }
          },
          "Testing..."
        );
      });
    });

    routerProviderModelsList.querySelectorAll(".router-model-enable-toggle").forEach((chk) => {
      chk.addEventListener("change", () => {
        const mid = chk.dataset.id;
        const m = poolRouterCache?.models?.[mid];
        if (!m) return;
        const lim = m.limits || {};
        runAction(
          () =>
            apiJson(`/api/llm-router/models/${encodeURIComponent(mid)}`, {
              method: "PUT",
              body: JSON.stringify({
                provider: m.provider,
                model_name: m.model_name,
                rpm: lim.rpm ?? null,
                tpm: lim.tpm ?? null,
                rpd: lim.rpd ?? null,
                max_input_tokens: lim.max_input_tokens ?? null,
                supports_vision: m.supports_vision !== false,
                default_cooldown_sec: m.default_cooldown_sec ?? 60,
                enabled: chk.checked,
                pools: null,
                extra_body: m.extra_body || {},
                intelligence: m.intelligence_override ?? null,
              }),
            }),
          `Model '${mid}' ${chk.checked ? "enabled" : "disabled"}`
        );
      });
    });

    routerProviderModelsList.querySelectorAll(".btn-toggle-model-settings").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mid = btn.dataset.id;
        expandedModelId = expandedModelId === mid ? null : mid;
        confirmDeleteModelId = null;
        renderProviderModelsList(providerId, poolRouterCache);
      });
    });

    routerProviderModelsList.querySelectorAll(".btn-im-close").forEach((btn) => {
      btn.addEventListener("click", () => {
        expandedModelId = null;
        confirmDeleteModelId = null;
        renderProviderModelsList(providerId, poolRouterCache);
      });
    });

    routerProviderModelsList.querySelectorAll(".btn-im-unlimited").forEach((btn) => {
      btn.addEventListener("click", () => {
        const form = btn.closest(".provider-model-editor");
        if (!form) return;
        form.querySelector(".im-rpm").value = "";
        form.querySelector(".im-tpm").value = "";
        form.querySelector(".im-rpd").value = "";
        form.querySelector(".im-max-input").value = "";
        showToast("Cleared limits (Unlimited) — click Save Settings to apply.");
      });
    });

    routerProviderModelsList.querySelectorAll(".btn-im-ask-delete").forEach((btn) => {
      btn.addEventListener("click", () => {
        confirmDeleteModelId = btn.dataset.id;
        renderProviderModelsList(providerId, poolRouterCache);
      });
    });

    routerProviderModelsList.querySelectorAll(".btn-cancel-delete-model").forEach((btn) => {
      btn.addEventListener("click", () => {
        confirmDeleteModelId = null;
        renderProviderModelsList(providerId, poolRouterCache);
      });
    });

    routerProviderModelsList.querySelectorAll(".btn-confirm-delete-model").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mid = btn.dataset.id;
        runAction(
          async () => {
            await apiJson(`/api/llm-router/models/${encodeURIComponent(mid)}`, { method: "DELETE" });
            if (expandedModelId === mid) expandedModelId = null;
            confirmDeleteModelId = null;
          },
          `Removed model '${mid}'`,
          { button: btn, busyLabel: "Removing..." }
        );
      });
    });

    routerProviderModelsList.querySelectorAll(".provider-model-editor").forEach((form) => {
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const mid = form.dataset.id;
        const m = poolRouterCache?.models?.[mid];
        if (!m) return;
        const saveBtn = form.querySelector('button[type="submit"]');
        const pools = Array.from(form.querySelectorAll(".im-pool-check:checked")).map((el) => el.value);
        const rpmRaw = form.querySelector(".im-rpm").value.trim();
        const tpmRaw = form.querySelector(".im-tpm").value.trim();
        const rpdRaw = form.querySelector(".im-rpd").value.trim();
        const maxInRaw = form.querySelector(".im-max-input").value.trim();
        const cdRaw = form.querySelector(".im-cooldown").value.trim();
        const intelRaw = form.querySelector(".im-intelligence")?.value.trim() || "";
        runAction(
          async () => {
            await apiJson(`/api/llm-router/models/${encodeURIComponent(mid)}`, {
              method: "PUT",
              body: JSON.stringify({
                provider: m.provider,
                model_name: form.querySelector(".im-model-name").value.trim(),
                rpm: rpmRaw ? Number(rpmRaw) : null,
                tpm: tpmRaw ? Number(tpmRaw) : null,
                rpd: rpdRaw ? Number(rpdRaw) : null,
                max_input_tokens: maxInRaw ? Number(maxInRaw) : null,
                supports_vision: Boolean(form.querySelector(".im-vision").checked),
                default_cooldown_sec: cdRaw ? Number(cdRaw) : 60,
                enabled: m.model_enabled !== false,
                pools,
                extra_body: m.extra_body || {},
                intelligence: intelRaw ? Number(intelRaw) : null,
              }),
            });
            expandedModelId = null;
          },
          `Saved settings for '${mid}'`,
          { button: saveBtn, busyLabel: "Saving..." }
        );
      });
    });
  }

  function renderProviderDetail(poolRouter, { preserveEditing = true } = {}) {
    if (!routerProviderDetail) return;
    const providersMap = poolRouter?.providers || {};
    if (!selectedProviderId || !providersMap[selectedProviderId] || showAddProviderPanel) {
      routerProviderDetail.style.display = "none";
      return;
    }

    const pid = selectedProviderId;
    const p = providersMap[pid];
    const provModels = Object.entries(poolRouter?.models || {}).filter(([_mid, m]) => m.provider === pid);
    routerProviderDetail.style.display = "block";

    // Header + Common Actions bar
    if (routerProviderDetailHeader) {
      const credTag = !p.api_key_env
        ? '<span class="tag status-online">KEYLESS</span>'
        : p.credentials_ready
          ? `<span class="tag status-online">ENV READY (${escapeHtml(p.api_key_env)})</span>`
          : `<span class="tag status-disabled">MISSING ENV (${escapeHtml(p.api_key_env)})</span>`;
      const rpNote = p.reset_policy
        ? ` &middot; Reset: ${escapeHtml(p.reset_policy.reset_time)} ${escapeHtml(p.reset_policy.timezone)}`
        : "";
      routerProviderDetailHeader.innerHTML = `
        <div class="provider-detail-header">
          <div>
            <div class="plugin-title-row">
              <h3 style="margin:0;"><code>${escapeHtml(pid)}</code></h3>
              <span class="tag">${escapeHtml(formatProtocolLabel(p.type))}</span>
              ${credTag}
              ${p.enabled ? "" : '<span class="tag status-disabled">Disabled</span>'}
            </div>
            <p class="plugin-desc" style="margin:4px 0 0;">
              <code>${escapeHtml(p.base_url || "(protocol default endpoint)")}</code>
              &middot; Timeout: ${escapeHtml(p.timeout_sec ?? 15)}s${rpNote}
            </p>
          </div>
          <div class="provider-common-actions">
            <label class="toggle-label">
              <input type="checkbox" id="chk-detail-provider-enabled" ${p.enabled ? "checked" : ""} />
              <span>${p.enabled ? "Enabled" : "Disabled"}</span>
            </label>
            <button type="button" class="btn btn-secondary btn-sm" id="btn-detail-ping-provider">Test Connection</button>
            <button type="button" class="btn ${providerPanelMode === "settings" ? "btn-primary" : "btn-secondary"} btn-sm" id="btn-detail-provider-settings">Connection Settings</button>
            <button type="button" class="btn btn-danger btn-sm" id="btn-detail-delete-provider">Remove Provider</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-close-provider-detail">Close</button>
          </div>
        </div>
      `;

      const chkEnabled = document.getElementById("chk-detail-provider-enabled");
      chkEnabled?.addEventListener("change", () => {
        runAction(
          () =>
            apiJson(`/api/llm-router/providers/${encodeURIComponent(pid)}`, {
              method: "PUT",
              body: JSON.stringify({
                type: p.type,
                base_url: p.base_url || "",
                api_key_env: p.api_key_env || "",
                timeout_sec: p.timeout_sec ?? 15,
                extra_headers: p.extra_headers || {},
                extra_body: p.extra_body || {},
                reset_policy: p.reset_policy || null,
                enabled: chkEnabled.checked,
              }),
            }),
          `Provider '${pid}' ${chkEnabled.checked ? "enabled" : "disabled"}`
        );
      });

      const btnPing = document.getElementById("btn-detail-ping-provider");
      btnPing?.addEventListener("click", () => {
        withButtonLoading(
          btnPing,
          async () => {
            setBusy(true);
            try {
              const res = await apiJson(`/api/llm-router/providers/${encodeURIComponent(pid)}/ping`, {
                method: "POST",
              });
              providerPingResults[pid] = res;
              renderProviderDetail(poolRouterCache);
              showToast(
                res.ok
                  ? `Ping '${pid}' OK: ${res.latency_ms} ms (${res.models_count} models)`
                  : `Ping '${pid}' failed: ${res.error || "Unreachable"}`
              );
            } catch (err) {
              providerPingResults[pid] = { ok: false, latency_ms: 0, error: err.message };
              renderProviderDetail(poolRouterCache);
              showToast(`Ping error: ${err.message}`);
            } finally {
              setBusy(false);
            }
          },
          "Testing..."
        );
      });

      document.getElementById("btn-detail-provider-settings")?.addEventListener("click", () => {
        confirmDeleteProviderId = null;
        if (providerPanelMode === "settings") {
          providerPanelMode = "models";
        } else {
          providerPanelMode = "settings";
          populateProviderEditForm(pid);
        }
        renderProviderDetail(poolRouterCache, { preserveEditing: false });
      });

      document.getElementById("btn-detail-delete-provider")?.addEventListener("click", () => {
        confirmDeleteProviderId = confirmDeleteProviderId === pid ? null : pid;
        renderProviderDetail(poolRouterCache);
      });

      document.getElementById("btn-close-provider-detail")?.addEventListener("click", () => {
        selectRouterProvider(null);
      });
    }

    // Ping banner
    if (routerProviderPingBanner) {
      const ping = providerPingResults[pid];
      if (!ping) {
        routerProviderPingBanner.style.display = "none";
      } else {
        routerProviderPingBanner.style.display = "flex";
        routerProviderPingBanner.className = `provider-ping-banner ${ping.ok ? "ping-ok" : "ping-err"}`;
        const msg = ping.ok
          ? `Connection OK (${ping.latency_ms} ms) — discovered ${ping.models_count} model(s).`
          : `Connection failed (${ping.latency_ms ?? 0} ms): ${ping.error || "Unreachable"}`;
        routerProviderPingBanner.innerHTML = `
          <span>${escapeHtml(msg)}</span>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dismiss-ping-banner">Dismiss</button>`;
        document.getElementById("btn-dismiss-ping-banner")?.addEventListener("click", () => {
          delete providerPingResults[pid];
          renderProviderDetail(poolRouterCache);
        });
      }
    }

    // Delete confirmation banner
    if (routerProviderDeleteConfirm) {
      if (confirmDeleteProviderId !== pid) {
        routerProviderDeleteConfirm.style.display = "none";
      } else {
        routerProviderDeleteConfirm.style.display = "flex";
        routerProviderDeleteConfirm.innerHTML = `
          <span>Remove provider <code>${escapeHtml(pid)}</code>? This will also delete its <strong>${escapeHtml(provModels.length)}</strong> model(s) and remove them from all pools.</span>
          <div class="btn-row">
            <button type="button" class="btn btn-danger btn-sm" id="btn-confirm-delete-provider">Confirm Remove</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-cancel-delete-provider">Cancel</button>
          </div>`;
        const btnConfirmDel = document.getElementById("btn-confirm-delete-provider");
        btnConfirmDel?.addEventListener("click", () => {
          runAction(
            async () => {
              await apiJson(`/api/llm-router/providers/${encodeURIComponent(pid)}`, { method: "DELETE" });
              delete providerPingResults[pid];
              delete providerDiscoveredModels[pid];
              selectedProviderId = null;
              confirmDeleteProviderId = null;
              expandedModelId = null;
            },
            `Removed provider '${pid}'`,
            { button: btnConfirmDel, busyLabel: "Removing..." }
          );
        });
        document.getElementById("btn-cancel-delete-provider")?.addEventListener("click", () => {
          confirmDeleteProviderId = null;
          renderProviderDetail(poolRouterCache);
        });
      }
    }

    // Sub-view visibility
    if (routerProviderModelsView) {
      routerProviderModelsView.style.display = providerPanelMode === "models" ? "block" : "none";
    }
    if (routerProviderAddModelView) {
      routerProviderAddModelView.style.display = providerPanelMode === "add-model" ? "block" : "none";
    }
    if (routerProviderSettingsView) {
      routerProviderSettingsView.style.display = providerPanelMode === "settings" ? "block" : "none";
    }

    if (providerPanelMode === "models") {
      renderDiscoveredModelsBox(pid);
      const typingInsideModelEditor =
        preserveEditing &&
        expandedModelId !== null &&
        routerProviderModelsList &&
        routerProviderModelsList.contains(document.activeElement);
      if (!typingInsideModelEditor) {
        renderProviderModelsList(pid, poolRouter);
      }
    } else if (providerPanelMode === "add-model") {
      if (rmodProviderBadge) rmodProviderBadge.textContent = pid;
      const typingInsideAddForm =
        preserveEditing && routerModelForm && routerModelForm.contains(document.activeElement);
      if (!typingInsideAddForm) {
        renderAddModelPoolPills(null);
      }
    } else if (providerPanelMode === "settings") {
      if (rprovEditBadge) rprovEditBadge.textContent = pid;
      const typingInsideSettings =
        preserveEditing &&
        routerProviderEditForm &&
        routerProviderEditForm.contains(document.activeElement);
      if (!typingInsideSettings) {
        populateProviderEditForm(pid);
      }
    }
  }

  function openModelFromPoolChip(providerId, modelId) {
    if (!providerId) return;
    selectRouterProvider(providerId, "models", modelId);
  }

  function closeAllPoolChipMenus() {
    document.querySelectorAll(".pool-chip-menu").forEach((menu) => {
      menu.hidden = true;
    });
    document.querySelectorAll('.pool-chip-menu-btn[aria-expanded="true"]').forEach((btn) => {
      btn.setAttribute("aria-expanded", "false");
    });
    document.querySelectorAll(".pool-chip-menu-open").forEach((card) => {
      card.classList.remove("pool-chip-menu-open");
    });
    openPoolChipMenuKey = null;
  }

  document.addEventListener("click", (e) => {
    if (!openPoolChipMenuKey) return;
    if (!e.target.closest?.(".pool-chip-menu, .pool-chip-menu-btn")) {
      closeAllPoolChipMenus();
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && openPoolChipMenuKey) {
      closeAllPoolChipMenus();
    }
  });

  function formatLatencyShort(ms) {
    if (ms == null || Number.isNaN(Number(ms))) return "";
    const n = Number(ms);
    return n >= 1000 ? `${(n / 1000).toFixed(1)}s` : `${Math.round(n)}ms`;
  }

  function formatTokensShort(n) {
    const val = Number(n ?? 0);
    if (!Number.isFinite(val) || val <= 0) return "0";
    if (val >= 1000000) return `${(val / 1000000).toFixed(1)}M`;
    if (val >= 1000) return `${(val / 1000).toFixed(1)}K`;
    return String(Math.round(val));
  }

  const BRAIN_SVG_PATH =
    "M9.5 2C7.4 2 5.7 3.4 5.2 5.3 3.4 5.8 2 7.5 2 9.5c0 1.3.6 2.5 1.5 3.3C3.2 13.4 3 14.2 3 15c0 2.2 1.6 4 3.7 4.4.5 1.5 1.9 2.6 3.5 2.6.7 0 1.3-.2 1.8-.6V2.6c-.6-.4-1.5-.6-2.5-.6zm5 0c-1 0-1.9.2-2.5.6v18.8c.5.4 1.1.6 1.8.6 1.6 0 3-1.1 3.5-2.6 2.1-.4 3.7-2.2 3.7-4.4 0-.8-.2-1.6-.5-2.2.9-.8 1.5-2 1.5-3.3 0-2-1.4-3.7-3.2-4.2-.5-1.9-2.2-3.3-4.3-3.3z";

  function renderBrainMeter(score, { label = "", source = "auto", compact = false, showNumber = true } = {}) {
    const raw = Number(score);
    const clamped = Number.isFinite(raw) ? Math.max(0.5, Math.min(5.0, Math.round(raw * 2) / 2)) : 3.0;
    const slots = [];
    for (let i = 1; i <= 5; i += 1) {
      if (clamped >= i) {
        slots.push(
          `<span class="brain-slot"><svg class="brain-svg brain-svg-full" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="${BRAIN_SVG_PATH}"/></svg></span>`
        );
      } else if (clamped >= i - 0.5) {
        slots.push(
          `<span class="brain-slot"><svg class="brain-svg brain-svg-empty" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="${BRAIN_SVG_PATH}"/></svg><span class="brain-half-clip"><svg class="brain-svg brain-svg-full" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="${BRAIN_SVG_PATH}"/></svg></span></span>`
        );
      } else {
        slots.push(
          `<span class="brain-slot"><svg class="brain-svg brain-svg-empty" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="${BRAIN_SVG_PATH}"/></svg></span>`
        );
      }
    }
    const tip = `Smartness: ${clamped.toFixed(1)} / 5 brains (${label || "Estimated"} · ${source})`;
    const numHtml = showNumber ? `<span class="brain-score-num">${clamped.toFixed(1)}</span>` : "";
    return `<span class="brain-meter${compact ? " brain-meter-sm" : ""}" title="${escapeHtml(tip)}" aria-label="${escapeHtml(tip)}">${slots.join("")}${numHtml}</span>`;
  }

  function formatRelativeAgo(isoStr) {
    if (!isoStr) return "";
    const ts = Date.parse(isoStr);
    if (!Number.isFinite(ts)) return "";
    const sec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (sec < 60) return "just now";
    const mins = Math.floor(sec / 60);
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    return `${Math.floor(hours / 24)}d ago`;
  }

  function formatReliabilityTooltip(m) {
    const rel = m?.reliability || {};
    const attempts = Number(rel.attempts ?? 0);
    if (!attempts) return "Reliability: no runs yet";
    const parts = [
      `Reliability: ${rel.successes ?? 0}/${attempts} succeeded (${rel.success_rate_pct ?? 0}% total, ${rel.failure_rate_pct ?? 0}% fail)`,
    ];
    if (rel.recent_attempts > 0 && rel.recent_success_rate_pct != null) {
      parts.push(`Recent (${rel.recent_attempts}): ${rel.recent_success_rate_pct}%`);
    }
    if (Number(rel.total_tokens_est ?? 0) > 0) {
      const tokPrefix = (m?.last_usage?.source || rel.usage_source) === "provider" ? "" : "~";
      const todayNote = Number(m?.tokens_today ?? 0) > 0 ? ` (${formatTokensShort(m.tokens_today)} today)` : "";
      parts.push(`Tokens: ${tokPrefix}${formatTokensShort(rel.total_tokens_est)} total${todayNote}`);
    }
    if (m?.last_usage && m.last_usage.total_tokens != null) {
      const u = m.last_usage;
      const inPart = u.input_tokens != null ? `${u.input_tokens} in` : "? in";
      const outPart = u.output_tokens != null ? `${u.output_tokens} out` : "? out";
      const thPart = Number(u.thought_tokens ?? 0) > 0 ? ` (+${u.thought_tokens} think)` : "";
      parts.push(`Last call: ${inPart} + ${outPart}${thPart} = ${u.total_tokens} tok (${u.source || "estimated"})`);
    }
    if (rel.avg_latency_ms != null) {
      parts.push(`Avg latency: ${formatLatencyShort(rel.avg_latency_ms)}`);
    }
    const counts = Object.entries(rel.failure_counts || {});
    if (counts.length) {
      parts.push(`Failures: ${counts.map(([k, v]) => `${k}=${v}`).join(", ")}`);
    }
    if (rel.last_failure_error) {
      parts.push(`Last failure: ${String(rel.last_failure_error).slice(0, 140)}`);
    }
    return parts.join(" | ");
  }

  const RELIABILITY_TIERS = new Set(["excellent", "good", "fair", "poor", "bad", "critical"]);

  function getReliabilityTier(m) {
    const tier = m?.reliability?.tier;
    return RELIABILITY_TIERS.has(tier) ? tier : "untested";
  }

  function formatReliabilityBadge(m, { compact = false } = {}) {
    const rel = m?.reliability || {};
    const attempts = Number(rel.attempts ?? 0);
    const tip = escapeHtml(formatReliabilityTooltip(m));
    const tier = getReliabilityTier(m);
    const dotHtml = `<span class="rel-dot rel-dot-${escapeHtml(tier)}" aria-hidden="true"></span>`;
    if (!attempts) {
      return compact ? "" : `<span class="rel-pill rel-untested" title="${tip}">${dotHtml}no runs</span>`;
    }
    const rate = rel.recent_success_rate_pct ?? rel.success_rate_pct ?? 0;
    if (compact) {
      return `<span class="rel-pill rel-${escapeHtml(tier)}" title="${tip}">${dotHtml}${Math.round(rate)}%</span>`;
    }
    const lat = formatLatencyShort(rel.avg_latency_ms);
    return `<span class="rel-pill rel-${escapeHtml(tier)}" title="${tip}">${dotHtml}${Math.round(rate)}% ok (${escapeHtml(rel.successes ?? 0)}/${escapeHtml(attempts)}${lat ? ` &middot; ${escapeHtml(lat)}` : ""})</span>`;
  }

  function renderPoolModelsSelector() {
    if (!rpModelsSelector) return;
    const allModelIds = Object.keys(poolRouterCache?.models || {});
    if (!allModelIds.length) {
      rpModelsSelector.innerHTML = '<span class="muted">No models configured yet. Add models below first.</span>';
      return;
    }
    const ordered = [
      ...poolDraftModels.filter((mid) => allModelIds.includes(mid)),
      ...allModelIds.filter((mid) => !poolDraftModels.includes(mid)),
    ];
    const selectedSet = new Set(poolDraftModels);
    rpModelsSelector.innerHTML = ordered
      .map((mid) => {
        const m = poolRouterCache.models[mid] || {};
        const checked = selectedSet.has(mid);
        const selIdx = poolDraftModels.indexOf(mid);
        const gripHtml = checked ? '<span class="drag-grip" aria-hidden="true">&#8942;&#8942;</span>' : "";
        const rankHtml = checked ? `<span class="pool-rank-num">#${selIdx + 1}</span>` : "";
        const relTier = getReliabilityTier(m);
        const relHtml = formatReliabilityBadge(m);
        return `
          <div class="pool-model-pick-row row-rel-${escapeHtml(relTier)}" ${checked ? `draggable="true" data-mid="${escapeHtml(mid)}"` : ""}>
            <label class="toggle-label">
              ${gripHtml}
              <input type="checkbox" class="rp-model-toggle" value="${escapeHtml(mid)}" ${checked ? "checked" : ""} />
              ${rankHtml}
              <span><code>${escapeHtml(mid)}</code> <span class="muted">(${escapeHtml(m.provider || "")} / ${escapeHtml(m.model_name || mid)})</span></span>
              ${renderBrainMeter(m.intelligence ?? 3.0, { label: m.intelligence_label, source: m.intelligence_source, compact: true })}
              ${relHtml}
            </label>
            <div class="btn-row">
              <button type="button" class="btn btn-secondary btn-icon rp-move-model" data-mid="${escapeHtml(mid)}" data-dir="up" ${!checked || selIdx <= 0 ? "disabled" : ""} title="Move Up">&#9650;</button>
              <button type="button" class="btn btn-secondary btn-icon rp-move-model" data-mid="${escapeHtml(mid)}" data-dir="down" ${!checked || selIdx >= poolDraftModels.length - 1 ? "disabled" : ""} title="Move Down">&#9660;</button>
            </div>
          </div>`;
      })
      .join("");

    let draggedDraftMid = null;
    rpModelsSelector.querySelectorAll('.pool-model-pick-row[draggable="true"]').forEach((row) => {
      row.addEventListener("dragstart", (e) => {
        draggedDraftMid = row.dataset.mid || null;
        isDraggingPoolModel = true;
        row.classList.add("dragging");
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("text/plain", draggedDraftMid || "");
        }
      });
      row.addEventListener("dragover", (e) => {
        if (!draggedDraftMid || row.dataset.mid === draggedDraftMid) return;
        e.preventDefault();
        row.classList.add("drag-over");
      });
      row.addEventListener("dragleave", () => {
        row.classList.remove("drag-over");
      });
      row.addEventListener("drop", (e) => {
        e.preventDefault();
        row.classList.remove("drag-over");
        const targetMid = row.dataset.mid;
        if (!draggedDraftMid || !targetMid || draggedDraftMid === targetMid) return;
        const fromIdx = poolDraftModels.indexOf(draggedDraftMid);
        const toIdx = poolDraftModels.indexOf(targetMid);
        if (fromIdx < 0 || toIdx < 0) return;
        const [moved] = poolDraftModels.splice(fromIdx, 1);
        poolDraftModels.splice(toIdx, 0, moved);
        draggedDraftMid = null;
        isDraggingPoolModel = false;
        renderPoolModelsSelector();
      });
      row.addEventListener("dragend", () => {
        row.classList.remove("dragging");
        rpModelsSelector.querySelectorAll(".drag-over").forEach((el) => el.classList.remove("drag-over"));
        draggedDraftMid = null;
        isDraggingPoolModel = false;
      });
    });

    rpModelsSelector.querySelectorAll(".rp-model-toggle").forEach((chk) => {
      chk.addEventListener("change", () => {
        const mid = chk.value;
        if (chk.checked) {
          if (!poolDraftModels.includes(mid)) poolDraftModels.push(mid);
        } else {
          poolDraftModels = poolDraftModels.filter((x) => x !== mid);
        }
        renderPoolModelsSelector();
      });
    });

    rpModelsSelector.querySelectorAll(".rp-move-model").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mid = btn.dataset.mid;
        const dir = btn.dataset.dir;
        const idx = poolDraftModels.indexOf(mid);
        if (idx < 0) return;
        const swapIdx = dir === "up" ? idx - 1 : idx + 1;
        if (swapIdx < 0 || swapIdx >= poolDraftModels.length) return;
        const tmp = poolDraftModels[swapIdx];
        poolDraftModels[swapIdx] = poolDraftModels[idx];
        poolDraftModels[idx] = tmp;
        renderPoolModelsSelector();
      });
    });
  }

  function closeRouterPoolForm() {
    if (!routerPoolForm) return;
    routerPoolForm.style.display = "none";
    rpOrigNameInput.value = "";
    rpNameInput.value = "";
    rpNameInput.readOnly = false;
    rpDescriptionInput.value = "";
    if (rpStrategySelect) rpStrategySelect.value = "priority";
    poolDraftModels = [];
    if (routerPoolFormTitle) routerPoolFormTitle.textContent = "Create / Edit Routing Pool";
    if (btnCancelRouterPool) btnCancelRouterPool.style.display = "none";
  }

  function openRouterPoolForm(poolName = null) {
    if (!routerPoolForm) return;
    const pools = poolRouterCache?.pools || {};
    const editing = Boolean(poolName && pools[poolName]);
    const pool = editing ? pools[poolName] : null;
    rpOrigNameInput.value = editing ? poolName : "";
    rpNameInput.value = editing ? poolName : "";
    rpNameInput.readOnly = editing;
    rpDescriptionInput.value = pool?.description || "";
    poolDraftModels = editing ? [...(pool.models || [])] : [];

    if (rpFallbackSelect) {
      const candidates = Object.keys(pools).filter((n) => n !== poolName);
      rpFallbackSelect.innerHTML =
        '<option value="">(None &mdash; terminal pool)</option>' +
        candidates.map((n) => `<option value="${escapeHtml(n)}">${escapeHtml(n)}</option>`).join("");
      rpFallbackSelect.value = pool?.fallback_pool || "";
    }
    if (rpStrategySelect) {
      rpStrategySelect.value = pool?.strategy || (poolName === "evolution" ? "priority" : "round_robin");
    }

    renderPoolModelsSelector();
    if (routerPoolFormTitle) {
      routerPoolFormTitle.textContent = editing ? `Edit Pool: ${poolName}` : "Create New Routing Pool";
    }
    if (btnCancelRouterPool) btnCancelRouterPool.style.display = "inline-flex";
    routerPoolForm.style.display = "block";
    routerPoolForm.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function renderPoolRouter(poolRouter) {
    poolRouterCache = poolRouter || null;
    if (!llmRouterPools) return;
    if (!poolRouter || !poolRouter.pools) {
      if (llmRouterMeta) {
        llmRouterMeta.textContent = "Config-driven LLM Pool Router is disabled or no config file was found.";
      }
      if (btnResetLlmRouter) btnResetLlmRouter.style.display = "none";
      llmRouterPools.innerHTML =
        '<p class="muted">Click <strong>+ Add Provider</strong> below or <strong>Edit YAML</strong> to create <code>./data/config/llm_router.yaml</code>.</p>';
      if (routerProvidersGrid) routerProvidersGrid.innerHTML = '<p class="muted">No providers configured.</p>';
      if (routerProviderDetail) routerProviderDetail.style.display = "none";
      return;
    }

    const sched = poolRouter.scheduler || {};
    const reset = poolRouter.reset_policy || {};
    const effMin = poolRouter.effective_pulse_interval_minutes ?? sched.pulse_interval_minutes ?? 5;
    if (btnResetLlmRouter) {
      btnResetLlmRouter.style.display = poolRouter.is_override ? "inline-flex" : "none";
    }
    if (legacyChainNotice) {
      legacyChainNotice.style.display = poolRouter.has_legacy_chain_overrides ? "flex" : "none";
    }
    if (llmRouterMeta) {
      llmRouterMeta.innerHTML = `
        <span><strong>Config:</strong> <code>${escapeHtml(poolRouter.config_path || "config/llm_router.yaml")}</code>${poolRouter.is_override ? ' <span class="tag tag-active">LOCAL OVERRIDE</span>' : ""}</span>
        <span><strong>Pulse Cadence:</strong> ${escapeHtml(effMin)}m ${sched.adaptive_cadence ? "(adaptive)" : "(fixed)"}</span>
        <span><strong>Smart Cadence:</strong> ${escapeHtml(sched.smart_interval_minutes ?? 15)}m</span>
        <span><strong>Reflection Target:</strong> ~${escapeHtml(sched.reflection_target_minutes ?? 90)}m</span>
        <span><strong>Evolution Window:</strong> ${escapeHtml(sched.evolution_window || "00:05")} ${escapeHtml(sched.timezone || "")} (every ${escapeHtml(sched.evolution_interval_hours ?? 24)}h)</span>
        <span><strong>Quota Reset:</strong> ${escapeHtml(reset.reset_time || "00:00")} ${escapeHtml(reset.timezone || "")} (+${escapeHtml(reset.buffer_minutes ?? 1)}m)</span>
      `;
    }

    const modelsMap = poolRouter.models || {};
    const providersMap = poolRouter.providers || {};
    const poolEntries = Object.entries(poolRouter.pools);
    if (!poolEntries.length) {
      llmRouterPools.innerHTML = '<p class="muted">No pools configured in llm_router.yaml.</p>';
    } else {
      llmRouterPools.innerHTML = poolEntries
        .map(([name, pool]) => {
          const budget = pool.budget || {};
          const fallbackBadge = pool.fallback_pool
            ? `<span class="tag">&rarr; ${escapeHtml(pool.fallback_pool)}</span>`
            : '<span class="tag">terminal pool</span>';
          let failedPoolModels = 0;
          const failedPoolProviders = [];
          let visibleRank = 0;
          const strategyBadge =
            pool.strategy === "priority"
              ? '<span class="tag tag-frame" title="Priority order: always tries #1 first and fails over down the list">PRIORITY</span>'
              : '<span class="tag" title="Round-robin: rotates evenly across models">ROUND-ROBIN</span>';
          const lastOk = pool.last_success || null;
          let lastOkHtml = '<div class="pool-last-ok pool-last-ok-empty">Last OK: <span class="muted">none yet</span></div>';
          if (lastOk && lastOk.model_id) {
            const viaTag =
              lastOk.resolved_pool && lastOk.resolved_pool !== name
                ? ` <span class="muted">(via ${escapeHtml(lastOk.resolved_pool)})</span>`
                : "";
            const metaBits = [];
            const ago = formatRelativeAgo(lastOk.timestamp_utc);
            if (ago) metaBits.push(escapeHtml(ago));
            if (lastOk.latency_ms != null) metaBits.push(escapeHtml(formatLatencyShort(lastOk.latency_ms)));
            if (Number(lastOk.tokens ?? 0) > 0) {
              const tokPrefix = lastOk.usage_source === "provider" ? "" : "~";
              metaBits.push(`${tokPrefix}${escapeHtml(formatTokensShort(lastOk.tokens))} tok`);
            }
            const metaStr = metaBits.length ? ` <span class="muted">&middot; ${metaBits.join(" &middot; ")}</span>` : "";
            const tipBits = [lastOk.provider ? `Provider: ${lastOk.provider}` : "", lastOk.timestamp_utc ? `At: ${lastOk.timestamp_utc}` : ""].filter(Boolean);
            lastOkHtml = `<div class="pool-last-ok" title="${escapeHtml(tipBits.join(" | "))}"><span class="pool-last-ok-check" aria-hidden="true">&#10003;</span> Last OK: <code>${escapeHtml(lastOk.model_id)}</code>${viaTag}${metaStr}</div>`;
          }
          const chips = (pool.models || [])
            .map((mid) => {
              const m = modelsMap[mid] || {};
              if (m.status === "unverified_failed" || m.verified_ok === false) {
                failedPoolModels += 1;
                if (m.provider && !failedPoolProviders.includes(m.provider)) {
                  failedPoolProviders.push(m.provider);
                }
                return "";
              }
              visibleRank += 1;
              const st = m.enabled === false ? "disabled" : m.credentials_ready === false ? "no-key" : m.status || "ready";
              const rel = m.reliability || {};
              const relTier = getReliabilityTier(m);
              const chipCls =
                st === "disabled" || st === "no-key" || st === "exhausted"
                  ? "chip-disabled"
                  : st === "cooldown"
                    ? `chip-rel-${relTier} chip-cooldown`
                    : `chip-rel-${relTier}`;
              const lim = m.limits || {};
              const tpmTag = lim.tpm && lim.tpm <= 32000 ? ` &middot; ${Math.round(lim.tpm / 1000)}K TPM` : "";
              const rpdStr =
                lim.rpd == null
                  ? "unlimited"
                  : m.remaining_rpd != null
                    ? `${m.remaining_rpd}/${lim.rpd} RPD`
                    : `${lim.rpd} RPD`;
              const note =
                st === "no-key"
                  ? "no key"
                  : st === "cooldown" && m.cooldown_remaining_sec > 0
                    ? `${m.cooldown_remaining_sec}s cd`
                    : st;
              const tipParts = [
                `Drag to reorder | Click to configure ${mid} under ${m.provider || "provider"}`,
                `Smartness: ${Number(m.intelligence ?? 3.0).toFixed(1)}/5 (${m.intelligence_label || "Estimated"})`,
                formatReliabilityTooltip(m),
              ];
              if (m.last_error) {
                tipParts.push(`Last error: ${String(m.last_error).slice(0, 140)}`);
              }
              if (st === "exhausted" && m.exhausted_until_utc) {
                tipParts.push(`Resets: ${m.exhausted_until_utc}`);
              }
              const relText =
                Number(rel.attempts ?? 0) > 0
                  ? `${Math.round(rel.recent_success_rate_pct ?? rel.success_rate_pct ?? 0)}% (${escapeHtml(rel.successes ?? 0)}/${escapeHtml(rel.attempts)})`
                  : "new";
              const stateBadge = st !== "ready" ? ` [${escapeHtml(note)}]` : "";
              const brainsHtml = renderBrainMeter(m.intelligence ?? 3.0, {
                label: m.intelligence_label,
                source: m.intelligence_source,
                compact: true,
              });
              const isPoolLastOk = Boolean(lastOk && lastOk.model_id === mid);
              const lastUsedCls = isPoolLastOk ? " pool-chip-last-used" : "";
              const lastUsedBadge = isPoolLastOk
                ? '<span class="pool-chip-last-badge" title="Latest successful model for this pool">LAST OK</span>'
                : "";
              return `<div role="button" tabindex="0" draggable="true" class="router-pool-chip-btn ${escapeHtml(chipCls)}${lastUsedCls}" data-pool="${escapeHtml(name)}" data-provider="${escapeHtml(m.provider || "")}" data-model="${escapeHtml(mid)}" title="${escapeHtml(tipParts.join(" | "))}"><span class="pool-chip-head"><span class="drag-grip" aria-hidden="true">&#8942;&#8942;</span><span class="pool-rank-num">#${visibleRank}</span><span class="rel-dot rel-dot-${escapeHtml(relTier)}" aria-hidden="true"></span><span class="pool-chip-name">${escapeHtml(mid)}</span><button type="button" class="pool-chip-menu-btn" draggable="false" aria-label="Actions for ${escapeHtml(mid)}" aria-haspopup="menu" aria-expanded="false" title="Model actions">&#8943;</button></span><span class="pool-chip-brains">${brainsHtml}${lastUsedBadge}</span><span class="pool-chip-meta"><span>${escapeHtml(rpdStr)}${tpmTag}</span><span class="pool-chip-score">${relText}${stateBadge}</span></span><div class="pool-chip-menu" role="menu" hidden><button type="button" class="pool-chip-menu-item" role="menuitem" data-action="test">Test model</button><button type="button" class="pool-chip-menu-item" role="menuitem" data-action="settings">Model settings</button><button type="button" class="pool-chip-menu-item" role="menuitem" data-action="reset-stats">Reset model stats</button><button type="button" class="pool-chip-menu-item pool-chip-menu-danger" role="menuitem" data-action="remove">Remove from pool</button></div></div>`;
            })
            .filter(Boolean)
            .join("") +
            (failedPoolModels > 0
              ? `<button type="button" class="router-pool-chip-btn chip-disabled router-pool-failed-btn" data-provider="${escapeHtml(failedPoolProviders[0] || "")}" title="Click to inspect or re-test failed models">+${failedPoolModels} failed &rarr;</button>`
              : "");

          const readyCount = Number(pool.ready_models ?? 0);
          const totalCount = Number(pool.total_models ?? 0);
          const activeCount = Math.max(0, totalCount - failedPoolModels);
          const readyBadgeCls =
            readyCount <= 0
              ? "status-disabled"
              : activeCount > 0 && readyCount < activeCount
                ? "status-cooldown"
                : "tag-active";
          const readyBadgeTitle =
            failedPoolModels > 0
              ? `${readyCount} ready out of ${activeCount} verified/active (${failedPoolModels} hidden failed)`
              : `${readyCount} ready out of ${totalCount}`;
          const thinkTag = pool.thinking_level
            ? ` &middot; think: ${escapeHtml(pool.thinking_level)}`
            : "";

          const delBtn =
            poolEntries.length > 1
              ? `<button type="button" class="btn btn-danger btn-sm btn-delete-router-pool" data-pool="${escapeHtml(name)}">Delete</button>`
              : "";

          return `
            <article class="plugin-card">
              <div class="plugin-card-top">
                <div>
                  <div class="plugin-title-row">
                    <h3><code>${escapeHtml(name)}</code></h3>
                    <span class="tag ${readyBadgeCls}" title="${escapeHtml(readyBadgeTitle)}">${escapeHtml(readyCount)}/${escapeHtml(activeCount)} ready</span>
                    ${strategyBadge}
                    ${fallbackBadge}
                    <span class="tag">${escapeHtml(budget.memory_limit ?? 10)} mem &middot; ${escapeHtml(budget.max_output_tokens ?? 320)} tok &middot; ${escapeHtml(budget.shared_sprite_limit ?? 24)} sprites${thinkTag}</span>
                  </div>
                  ${pool.description ? `<p class="plugin-desc">${escapeHtml(pool.description)}</p>` : ""}
                  ${lastOkHtml}
                </div>
                <div class="plugin-actions">
                  <button type="button" class="btn btn-secondary btn-sm btn-edit-router-pool" data-pool="${escapeHtml(name)}">Edit Pool</button>
                  ${delBtn}
                </div>
              </div>
              <div class="router-model-chips" data-pool="${escapeHtml(name)}">${chips || '<span class="muted">No models assigned yet.</span>'}</div>
            </article>
          `;
        })
        .join("");

      llmRouterPools.querySelectorAll(".router-model-chips[data-pool]").forEach((container) => {
        const poolName = container.dataset.pool;
        let draggedPool = null;
        let draggedModelId = null;
        let wasDragged = false;
        container.querySelectorAll('.router-pool-chip-btn[draggable="true"]').forEach((chip) => {
          const mid = chip.dataset.model;
          const provId = chip.dataset.provider;
          const menuBtn = chip.querySelector(".pool-chip-menu-btn");
          const menuEl = chip.querySelector(".pool-chip-menu");

          chip.addEventListener("click", (e) => {
            if (wasDragged) return;
            if (e.target.closest?.(".pool-chip-menu-btn, .pool-chip-menu")) return;
            closeAllPoolChipMenus();
            openModelFromPoolChip(provId, mid);
          });
          chip.addEventListener("keydown", (e) => {
            if (e.target !== chip) return;
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              closeAllPoolChipMenus();
              openModelFromPoolChip(provId, mid);
            }
          });
          menuBtn?.addEventListener("click", (e) => {
            e.stopPropagation();
            if (!menuEl) return;
            const isOpening = menuEl.hidden;
            closeAllPoolChipMenus();
            if (isOpening) {
              menuEl.hidden = false;
              menuBtn.setAttribute("aria-expanded", "true");
              chip.classList.add("pool-chip-menu-open");
              openPoolChipMenuKey = `${poolName}::${mid}`;
            }
          });
          menuEl?.querySelectorAll(".pool-chip-menu-item").forEach((itemBtn) => {
            itemBtn.addEventListener("click", async (e) => {
              e.stopPropagation();
              const action = itemBtn.dataset.action;
              closeAllPoolChipMenus();
              if (action === "settings") {
                openModelFromPoolChip(provId, mid);
                return;
              }
              if (action === "test") {
                const scoreEl = chip.querySelector(".pool-chip-score");
                const prevScoreText = scoreEl ? scoreEl.textContent : "";
                chip.classList.add("pool-chip-testing");
                if (scoreEl) scoreEl.textContent = "Testing...";
                setBusy(true);
                try {
                  const res = await apiJson(
                    `/api/llm-router/models/${encodeURIComponent(mid)}/verify?force=true`,
                    { method: "POST" }
                  );
                  await syncAll({ forceDomRefresh: true });
                  const r = res.result || {};
                  const usageSuffix =
                    r.usage && Number(r.usage.total_tokens) > 0
                      ? ` · ${r.usage.total_tokens} tok (${r.usage.source || "estimated"})`
                      : "";
                  showToast(
                    r.ok
                      ? `Smoke test OK '${mid}': ${r.latency_ms}ms ("${r.sample || "A"}")${usageSuffix}`
                      : `Smoke test FAILED '${mid}': ${r.error || "failed"}`
                  );
                } catch (err) {
                  chip.classList.remove("pool-chip-testing");
                  if (scoreEl) scoreEl.textContent = prevScoreText;
                  showToast(`Verify failed: ${err.message}`);
                } finally {
                  setBusy(false);
                }
                return;
              }
              if (action === "reset-stats") {
                runAction(
                  () =>
                    apiJson(`/api/llm-router/stats/reset?model_id=${encodeURIComponent(mid)}`, {
                      method: "POST",
                    }),
                  `Cleared reliability stats for '${mid}'`
                );
                return;
              }
              if (action === "remove") {
                const poolObj = poolRouterCache?.pools?.[poolName];
                if (!poolObj) return;
                const nextModels = (poolObj.models || []).filter((x) => x !== mid);
                const nextWeights = {};
                Object.entries(poolObj.weights || {}).forEach(([k, v]) => {
                  if (k !== mid) nextWeights[k] = v;
                });
                runAction(
                  () =>
                    apiJson(`/api/llm-router/pools/${encodeURIComponent(poolName)}`, {
                      method: "PUT",
                      body: JSON.stringify({
                        models: nextModels,
                        weights: nextWeights,
                        strategy: poolObj.strategy || null,
                        fallback_pool: poolObj.fallback_pool || null,
                        description: poolObj.description || "",
                      }),
                    }),
                  `Removed '${mid}' from '${poolName}'`
                );
              }
            });
          });
          chip.addEventListener("dragstart", (e) => {
            if (e.target.closest?.(".pool-chip-menu-btn, .pool-chip-menu")) {
              e.preventDefault();
              return;
            }
            closeAllPoolChipMenus();
            draggedPool = chip.dataset.pool || null;
            draggedModelId = chip.dataset.model || null;
            wasDragged = true;
            isDraggingPoolModel = true;
            chip.classList.add("dragging");
            if (e.dataTransfer) {
              e.dataTransfer.effectAllowed = "move";
              e.dataTransfer.setData("text/plain", draggedModelId || "");
            }
          });
          chip.addEventListener("dragover", (e) => {
            if (!draggedModelId || draggedPool !== chip.dataset.pool || chip.dataset.model === draggedModelId) {
              return;
            }
            e.preventDefault();
            chip.classList.add("drag-over");
          });
          chip.addEventListener("dragleave", () => {
            chip.classList.remove("drag-over");
          });
          chip.addEventListener("drop", (e) => {
            e.preventDefault();
            chip.classList.remove("drag-over");
            const targetModelId = chip.dataset.model;
            if (!draggedModelId || draggedPool !== poolName || !targetModelId || draggedModelId === targetModelId) {
              return;
            }
            const visibleIds = Array.from(
              container.querySelectorAll('.router-pool-chip-btn[draggable="true"]')
            ).map((el) => el.dataset.model);
            const fromIdx = visibleIds.indexOf(draggedModelId);
            const toIdx = visibleIds.indexOf(targetModelId);
            if (fromIdx < 0 || toIdx < 0) return;
            const newOrder = [...visibleIds];
            const [moved] = newOrder.splice(fromIdx, 1);
            newOrder.splice(toIdx, 0, moved);
            isDraggingPoolModel = false;
            runAction(
              () =>
                apiJson(`/api/llm-router/pools/${encodeURIComponent(poolName)}/reorder`, {
                  method: "POST",
                  body: JSON.stringify({ models: newOrder }),
                }),
              `Reordered '${poolName}' pool (#1: ${newOrder[0]})`
            );
          });
          chip.addEventListener("dragend", () => {
            chip.classList.remove("dragging");
            container.querySelectorAll(".drag-over").forEach((el) => el.classList.remove("drag-over"));
            draggedPool = null;
            draggedModelId = null;
            isDraggingPoolModel = false;
            setTimeout(() => {
              wasDragged = false;
            }, 0);
          });
        });
      });
      llmRouterPools.querySelectorAll(".router-pool-failed-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const pid = btn.dataset.provider;
          if (!pid) return;
          showFailedModelsByProvider.add(pid);
          selectRouterProvider(pid, "models");
        });
      });
      llmRouterPools.querySelectorAll(".btn-edit-router-pool").forEach((btn) => {
        btn.addEventListener("click", () => openRouterPoolForm(btn.dataset.pool));
      });
      llmRouterPools.querySelectorAll(".btn-delete-router-pool").forEach((btn) => {
        btn.addEventListener("click", () => {
          const pname = btn.dataset.pool;
          runAction(
            () => apiJson(`/api/llm-router/pools/${encodeURIComponent(pname)}`, { method: "DELETE" }),
            `Deleted pool '${pname}'`,
            { button: btn, busyLabel: "Deleting..." }
          );
        });
      });
    }

    if (selectedProviderId && !providersMap[selectedProviderId]) {
      selectedProviderId = null;
      expandedModelId = null;
      confirmDeleteProviderId = null;
      confirmDeleteModelId = null;
      providerPanelMode = "models";
    }
    if (expandedModelId && !modelsMap[expandedModelId]) {
      expandedModelId = null;
      confirmDeleteModelId = null;
    }

    renderProvidersGrid(poolRouter);
    if (showAddProviderPanel) {
      renderProviderPresets();
    }
    renderProviderDetail(poolRouter, { preserveEditing: true });
  }

  function renderModelsChain(chain) {
    if (!chain) return;
    const poolRouter = chain.pool_router || null;
    renderPoolRouter(poolRouter);
    const totalModels = Object.keys(poolRouter?.models || {}).length;
    if (modelCountBadge) modelCountBadge.textContent = String(totalModels);
    if (modelsActivePill) {
      const isLlm = chain.active_brain?.mode === "llm";
      modelsActivePill.classList.toggle("tag-llm", isLlm);
      modelsActivePill.classList.toggle("status-cooldown", !isLlm);
      modelsActivePill.textContent = chain.active_brain?.banner || "Fallback: On-Device Autonomous Soul";
    }
  }

  // ---- v2.0 Soul & Memory Inspector ----

  function renderSoul(soul) {
    if (!soul || !soulTraitBars) return;
    const id = soul.identity || {};
    const memories = soul.memories || [];
    const episodic = soul.recent_episodic || [];
    const deck = soul.offline_deck || {};

    if (memoryCountBadge) memoryCountBadge.textContent = String(memories.length);
    if (soulIdentityPill) {
      soulIdentityPill.textContent = `Day ${id.days_alive ?? 0} · ${id.total_thoughts ?? 0} thoughts`;
    }
    if (soulMemoriesCountTag) {
      soulMemoriesCountTag.textContent =
        memories.length === 1 ? "1 memory" : `${memories.length} memories`;
    }

    if (soulStatsStrip) {
      const tc = soul.timeline_stats?.counts_by_tier || {};
      const timelineParts = [`${tc.hour ?? 0}h`, `${tc.day ?? 0}d`, `${tc.week ?? 0}w`];
      if (tc.month) timelineParts.push(`${tc.month}m`);
      if (tc.year) timelineParts.push(`${tc.year}y`);
      soulStatsStrip.innerHTML = `
        <span><strong>Days Alive:</strong> ${escapeHtml(id.days_alive ?? 0)} (born ${escapeHtml(id.birth_date || "--")})</span>
        <span><strong>Total Thoughts:</strong> ${escapeHtml(id.total_thoughts ?? 0)}</span>
        <span><strong>Offline Streak:</strong> ${escapeHtml(id.offline_minutes ?? 0)} min</span>
        <span><strong>Reflection Cycle:</strong> ${escapeHtml(id.llm_cycles_since_reflection ?? 0)} / ${escapeHtml(soul.reflection_interval ?? 6)}</span>
        <span><strong>Timeline:</strong> ${escapeHtml(timelineParts.join(" · "))}</span>
        <span><strong>Last Brain:</strong> ${escapeHtml(id.last_provider_name ? `${id.last_provider_name} [${id.last_model}]` : "On-Device Autonomous Soul")}</span>
      `;
    }
    if (soul.timeline_stats) {
      updateTimelineStatsBadge(soul.timeline_stats);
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

  // ---- Collapsible Memory Pyramid Explorer ----

  const TIMELINE_PARENT_TIER = {
    month: "year",
    week: "month",
    day: "week",
    hour: "day",
  };

  function pluralizeTimelineTier(tier, count) {
    const n = Number(count || 0);
    if (n === 1) return tier;
    return `${tier}s`;
  }

  function updateTimelineStatsBadge(stats) {
    if (!timelinePyramidStats || !stats) return;
    const tc = stats.counts_by_tier || {};
    const parts = [`${tc.hour ?? 0}h`, `${tc.day ?? 0}d`, `${tc.week ?? 0}w`];
    if (tc.month) parts.push(`${tc.month}m`);
    if (tc.year) parts.push(`${tc.year}y`);
    timelinePyramidStats.textContent = parts.join(" · ");
  }

  function findCachedTimelineItem(nodeKey) {
    const colonIdx = nodeKey.indexOf(":");
    if (colonIdx <= 0) return null;
    const targetTier = nodeKey.slice(0, colonIdx);
    const targetPeriod = nodeKey.slice(colonIdx + 1);
    for (const items of timelineChildrenCache.values()) {
      if (!Array.isArray(items)) continue;
      for (const item of items) {
        if (item.tier === targetTier && item.period_key === targetPeriod) {
          return item;
        }
      }
    }
    return null;
  }

  async function fetchTimelineLevel(tier, parentKey = null) {
    const parentTier = TIMELINE_PARENT_TIER[tier];
    const cacheKey = parentKey && parentTier ? `${parentTier}:${parentKey}` : "root";
    timelineLoadingKeys.add(cacheKey);
    renderTimelineTree();
    try {
      const qs = new URLSearchParams({ tier });
      if (parentKey) qs.set("parent_key", parentKey);
      const data = await apiJson(`/api/soul/timeline/tree?${qs.toString()}`);
      timelineChildrenCache.set(cacheKey, Array.isArray(data.items) ? data.items : []);
      if (data.stats) updateTimelineStatsBadge(data.stats);
      if (cacheKey === "root") timelineLoaded = true;
      return data.items || [];
    } catch (err) {
      showToast(`Timeline load failed: ${err.message}`);
      return null;
    } finally {
      timelineLoadingKeys.delete(cacheKey);
      renderTimelineTree();
    }
  }

  async function loadTimelineTree({ forceRefresh = false } = {}) {
    if (!timelinePyramidTree) return;
    if (forceRefresh) {
      const openBranchKeys = new Set();
      for (const key of timelineExpandedNodes) {
        const item = findCachedTimelineItem(key);
        if (item && !item.summarized && item.child_tier && item.child_count > 0) {
          openBranchKeys.add(key);
        }
      }
      for (const key of timelineExpandedDrilldowns) {
        openBranchKeys.add(key);
      }
      timelineChildrenCache.clear();
      await fetchTimelineLevel("year", null);
      for (const key of openBranchKeys) {
        const item = findCachedTimelineItem(key);
        if (item && item.child_tier && item.child_count > 0) {
          await fetchTimelineLevel(item.child_tier, item.period_key);
        }
      }
      return;
    }
    if (!timelineLoaded && !timelineLoadingKeys.has("root")) {
      await fetchTimelineLevel("year", null);
    } else {
      renderTimelineTree();
    }
  }

  function renderTimelineSummaryCard(item) {
    const s = item.summary || {};
    const facts = Array.isArray(s.facts) ? s.facts : [];
    const topics = Array.isArray(s.topics) ? s.topics : [];
    const plugins = Array.isArray(s.top_plugins) ? s.top_plugins : [];
    const vitals = s.vitals || {};

    const vitalsBits = [];
    if (vitals.morale_avg !== undefined) vitalsBits.push(`Morale avg ${vitals.morale_avg}%`);
    if (vitals.restfulness_min !== undefined) vitalsBits.push(`Min rest ${vitals.restfulness_min}%`);
    if (vitals.stress_max !== undefined) vitalsBits.push(`Peak stress ${vitals.stress_max}%`);

    const reflectionHtml = s.reflection
      ? `<blockquote class="tl-reflection">&ldquo;${escapeHtml(s.reflection)}&rdquo;</blockquote>`
      : "";
    const factsHtml = facts.length
      ? `<ul class="tl-facts">${facts.map((f) => `<li>${escapeHtml(f)}</li>`).join("")}</ul>`
      : "";
    const chips = [
      ...topics.map((t) => `<span class="tag">#${escapeHtml(t)}</span>`),
      ...plugins.map((p) => `<span class="tag tag-frame">${escapeHtml(p)}</span>`),
    ].join("");
    const metaFooter = [
      vitalsBits.join(" · "),
      s.model_used ? `via ${s.model_used}` : "",
    ]
      .filter(Boolean)
      .join(" · ");

    return `
      <div class="tl-summary-card">
        ${reflectionHtml}
        ${factsHtml}
        ${chips ? `<div class="tl-chips">${chips}</div>` : ""}
        ${metaFooter ? `<div class="tl-summary-foot muted">${escapeHtml(metaFooter)}</div>` : ""}
      </div>
    `;
  }

  function renderTimelineChildrenBlock(item, nodeKey) {
    if (timelineLoadingKeys.has(nodeKey) && !timelineChildrenCache.has(nodeKey)) {
      return '<div class="tl-children"><p class="muted tl-empty-hint">Loading...</p></div>';
    }
    const children = timelineChildrenCache.get(nodeKey);
    if (!children) {
      return '<div class="tl-children"><p class="muted tl-empty-hint">Loading...</p></div>';
    }
    if (!children.length) {
      return '<div class="tl-children"><p class="muted tl-empty-hint">No child periods found yet.</p></div>';
    }
    return `<div class="tl-children">${children.map((ch) => renderTimelineNode(ch)).join("")}</div>`;
  }

  function renderTimelineNode(item) {
    const nodeKey = `${item.tier}:${item.period_key}`;
    const isExpanded = timelineExpandedNodes.has(nodeKey);
    const tierUpper = String(item.tier || "").toUpperCase();
    const keyDiff = item.label && item.label !== item.period_key
      ? `<span class="tl-key">${escapeHtml(item.period_key)}</span>`
      : "";

    let metaHtml = "";
    if (item.summarized && item.summary) {
      const s = item.summary;
      metaHtml = `
        <span class="tl-badge-summarized">summarized</span>
        <span class="tag">${escapeHtml(s.mood || "idle")}</span>
        <span class="tag">${escapeHtml(s.source_count ?? 0)} src</span>
      `;
    } else if (item.tier === "hour") {
      metaHtml = `
        <span class="tl-badge-open">in progress</span>
        <span class="tag">${escapeHtml(item.event_count ?? 0)} ${pluralizeTimelineTier("event", item.event_count ?? 0)}</span>
      `;
    } else {
      const childNoun = pluralizeTimelineTier(item.child_tier || "child", item.child_count ?? 0);
      metaHtml = `
        <span class="tl-badge-open">in progress</span>
        <span class="tag">${escapeHtml(item.child_count ?? 0)} ${escapeHtml(childNoun)}</span>
      `;
    }

    let bodyHtml = "";
    if (isExpanded) {
      if (item.summarized) {
        const drillOpen = timelineExpandedDrilldowns.has(nodeKey);
        const drillHtml = item.child_tier && item.child_count > 0
          ? `
            <button
              type="button"
              class="tl-drilldown-btn"
              data-drilldown-key="${escapeHtml(nodeKey)}"
              data-child-tier="${escapeHtml(item.child_tier)}"
              data-period-key="${escapeHtml(item.period_key)}"
            >${drillOpen ? "▾ Hide" : "▸ Show"} ${escapeHtml(item.child_count)} ${escapeHtml(pluralizeTimelineTier(item.child_tier, item.child_count))}</button>
            ${drillOpen ? renderTimelineChildrenBlock(item, nodeKey) : ""}
          `
          : "";
        bodyHtml = `
          <div class="tl-node-body">
            ${renderTimelineSummaryCard(item)}
            ${drillHtml}
          </div>
        `;
      } else if (item.child_tier && item.child_count > 0) {
        bodyHtml = `
          <div class="tl-node-body">
            ${renderTimelineChildrenBlock(item, nodeKey)}
          </div>
        `;
      } else if (item.tier === "hour") {
        const events = Array.isArray(item.recent_events) ? item.recent_events : [];
        const eventsHtml = events.length
          ? `<div class="tl-live-events">${events
              .map((ev) => {
                const hhmm = String(ev.ts_iso || "").slice(11, 16) || "--:--";
                const notePart = ev.memory_note
                  ? ` <span class="muted">· ${escapeHtml(ev.memory_note)}</span>`
                  : "";
                return `
                  <div class="tl-live-event">
                    <span class="tl-ev-time">${escapeHtml(hhmm)}</span>
                    <span class="tag">${escapeHtml(ev.plugin_id)}/${escapeHtml(ev.emotion)}</span>
                    <span class="tl-ev-caption">${escapeHtml(ev.caption)}${notePart}</span>
                  </div>
                `;
              })
              .join("")}</div>`
          : "";
        bodyHtml = `
          <div class="tl-node-body">
            <p class="muted tl-empty-hint">Live hour in progress &middot; ${escapeHtml(item.event_count ?? 0)} raw event(s) buffered &mdash; summarizes after this hour closes.</p>
            ${eventsHtml}
          </div>
        `;
      } else {
        bodyHtml = `
          <div class="tl-node-body">
            <p class="muted tl-empty-hint">No child entries recorded yet.</p>
          </div>
        `;
      }
    }

    return `
      <div class="tl-node ${isExpanded ? "is-expanded" : ""}">
        <button
          type="button"
          class="tl-node-toggle"
          data-node-key="${escapeHtml(nodeKey)}"
          data-child-tier="${escapeHtml(item.child_tier || "")}"
          data-period-key="${escapeHtml(item.period_key)}"
          data-child-count="${escapeHtml(item.child_count ?? 0)}"
          data-summarized="${item.summarized ? "1" : "0"}"
          aria-expanded="${isExpanded ? "true" : "false"}"
        >
          <span class="tl-caret">${isExpanded ? "▾" : "▸"}</span>
          <span class="tl-tier-badge tl-tier-${escapeHtml(item.tier)}">${escapeHtml(tierUpper)}</span>
          <span class="tl-label">${escapeHtml(item.label || item.period_key)}</span>
          ${keyDiff}
          <span class="tl-meta">${metaHtml}</span>
        </button>
        ${bodyHtml}
      </div>
    `;
  }

  function renderTimelineTree() {
    if (!timelinePyramidTree) return;
    if (btnTimelineCollapseAll) {
      btnTimelineCollapseAll.style.display = timelineExpandedNodes.size > 0 ? "" : "none";
    }
    const roots = timelineChildrenCache.get("root");
    if (timelineLoadingKeys.has("root") && !roots) {
      timelinePyramidTree.innerHTML = '<p class="muted">Loading memory hierarchy...</p>';
      return;
    }
    if (!roots || !roots.length) {
      timelinePyramidTree.innerHTML =
        '<p class="muted">No timeline history recorded yet. As hours pass, ByteSloth summarizes Hour &rarr; Day &rarr; Week &rarr; Month &rarr; Year here.</p>';
      return;
    }
    timelinePyramidTree.innerHTML = roots.map((item) => renderTimelineNode(item)).join("");
  }

  if (timelinePyramidTree) {
    timelinePyramidTree.addEventListener("click", (ev) => {
      const drillBtn = ev.target.closest(".tl-drilldown-btn");
      if (drillBtn) {
        const key = drillBtn.dataset.drilldownKey;
        const childTier = drillBtn.dataset.childTier;
        const periodKey = drillBtn.dataset.periodKey;
        if (timelineExpandedDrilldowns.has(key)) {
          timelineExpandedDrilldowns.delete(key);
          renderTimelineTree();
        } else {
          timelineExpandedDrilldowns.add(key);
          if (!timelineChildrenCache.has(key) && childTier && periodKey) {
            fetchTimelineLevel(childTier, periodKey);
          } else {
            renderTimelineTree();
          }
        }
        return;
      }

      const toggleBtn = ev.target.closest(".tl-node-toggle");
      if (!toggleBtn) return;
      const key = toggleBtn.dataset.nodeKey;
      const isSummarized = toggleBtn.dataset.summarized === "1";
      const childTier = toggleBtn.dataset.childTier;
      const periodKey = toggleBtn.dataset.periodKey;
      const childCount = Number(toggleBtn.dataset.childCount || 0);

      if (timelineExpandedNodes.has(key)) {
        timelineExpandedNodes.delete(key);
        renderTimelineTree();
        return;
      }

      timelineExpandedNodes.add(key);
      if (!isSummarized && childTier && childCount > 0 && !timelineChildrenCache.has(key)) {
        fetchTimelineLevel(childTier, periodKey);
      } else {
        renderTimelineTree();
      }
    });
  }

  if (btnTimelineRefresh) {
    btnTimelineRefresh.addEventListener("click", () => {
      withButtonLoading(
        btnTimelineRefresh,
        () => loadTimelineTree({ forceRefresh: true }),
        "Refreshing..."
      );
    });
  }

  if (btnTimelineCollapseAll) {
    btnTimelineCollapseAll.addEventListener("click", () => {
      timelineExpandedNodes.clear();
      timelineExpandedDrilldowns.clear();
      renderTimelineTree();
    });
  }

  if (soulSectionPyramid) {
    soulSectionPyramid.addEventListener("toggle", () => {
      if (soulSectionPyramid.open && !timelineLoaded) {
        loadTimelineTree();
      }
    });
  }

  // ---- History ----

  function renderHistory(items) {
    const count = Array.isArray(items) ? items.length : 0;
    if (historyCountTag) {
      historyCountTag.textContent = `${count} ${count === 1 ? "entry" : "entries"}`;
    }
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

  function renderAutoPatchPreview(patch) {
    if (!patch || typeof patch !== "object") return "";
    const items = [];
    (patch.custom_stats || []).forEach((cs) => {
      items.push(
        `<li><strong>New Custom Stat:</strong> <code>${escapeHtml(cs.key)}</code> (${escapeHtml(cs.label)} &middot; ${escapeHtml(cs.kind)}, default ${escapeHtml(cs.default)})</li>`
      );
    });
    Object.entries(patch.vital_mappings || {}).forEach(([pid, emMap]) => {
      const emSummary = Object.entries(emMap || {})
        .map(([em, deltas]) => {
          const dStr = Object.entries(deltas || {})
            .map(([k, v]) => `${k} ${v >= 0 ? "+" : ""}${v}`)
            .join(", ");
          return `${em}: ${dStr}`;
        })
        .join("; ");
      items.push(`<li><strong>Vital Mapping (<code>${escapeHtml(pid)}</code>):</strong> ${escapeHtml(emSummary)}</li>`);
    });
    (patch.dialogue_rules || []).forEach((dr) => {
      const conds = [
        dr.plugin_id ? `plugin=${dr.plugin_id}` : "",
        dr.time_block ? `time=${dr.time_block}` : "",
        dr.min_sarcasm != null ? `sarcasm>=${dr.min_sarcasm}` : "",
        dr.max_restfulness != null ? `restfulness<=${dr.max_restfulness}` : "",
        dr.min_stress != null ? `stress>=${dr.min_stress}` : "",
      ]
        .filter(Boolean)
        .join(", ");
      items.push(
        `<li><strong>Dialogue Rule <code>${escapeHtml(dr.id)}</code>${conds ? ` (${escapeHtml(conds)})` : ""}:</strong> ${escapeHtml(dr.directive)}</li>`
      );
    });
    (patch.offline_quips || []).forEach((oq) => {
      items.push(
        `<li><strong>Offline Quips (<code>${escapeHtml(oq.bucket)}</code>):</strong> +${escapeHtml((oq.quips || []).length)} caption(s)</li>`
      );
    });
    (patch.settings_tweaks || []).forEach((tw) => {
      const targetLabel =
        tw.target === "spotlight_every_n_cycles"
          ? "spotlight_every_n_cycles"
          : `${tw.plugin_id}.${tw.key}`;
      items.push(
        `<li><strong>Setting Tweak (<code>${escapeHtml(targetLabel)}</code>):</strong> &rarr; <code>${escapeHtml(String(tw.value))}</code></li>`
      );
    });
    if (!items.length) return "";
    const summaryLine = patch.summary
      ? `<p class="plugin-desc" style="margin:0;"><strong>Tier-1 Patch Preview:</strong> ${escapeHtml(patch.summary)}</p>`
      : '<p class="plugin-desc" style="margin:0;"><strong>Tier-1 Patch Preview:</strong></p>';
    return `<div class="patch-preview-box">${summaryLine}<ul class="patch-preview-list">${items.join("")}</ul></div>`;
  }

  function renderEvolutionWishes(wishes) {
    if (!evolutionWishesList) return;
    if (!wishes || !wishes.length) {
      evolutionWishesList.innerHTML = '<p class="muted">No steering wishes queued yet.</p>';
      return;
    }
    evolutionWishesList.innerHTML = wishes
      .map((w) => {
        const badge =
          w.status === "consumed"
            ? `<span class="tag">CONSUMED${w.consumed_by_proposal_id ? ` (${escapeHtml(w.consumed_by_proposal_id)})` : ""}</span>`
            : '<span class="tag tag-active">ACTIVE</span>';
        return `
          <div class="wish-item-row">
            <div>
              ${badge}
              <span style="margin-left:6px;">${escapeHtml(w.text)}</span>
            </div>
            <button type="button" class="btn btn-ghost btn-sm btn-delete-wish" data-id="${escapeHtml(w.id)}">Remove</button>
          </div>
        `;
      })
      .join("");

    evolutionWishesList.querySelectorAll(".btn-delete-wish").forEach((btn) => {
      btn.addEventListener("click", () => {
        const wid = btn.dataset.id;
        runAction(
          () => apiJson(`/api/evolution/wishes/${encodeURIComponent(wid)}`, { method: "DELETE" }),
          "Removed steering wish",
          { button: btn, busyLabel: "Removing..." }
        );
      });
    });
  }

  function renderEvolutionRules(rules) {
    const list = Array.isArray(rules) ? rules : [];
    if (evolutionRulesCountTag) {
      evolutionRulesCountTag.textContent = list.length === 1 ? "1 rule" : `${list.length} rules`;
    }
    if (!evolutionRulesList) return;
    if (!list.length) {
      evolutionRulesList.innerHTML = '<p class="muted">No micro-evolved dialogue rules active yet.</p>';
      return;
    }
    evolutionRulesList.innerHTML = list
      .map((r) => {
        const condTags = [
          r.plugin_id ? `plugin:${r.plugin_id}` : "",
          r.time_block ? `time:${r.time_block}` : "",
          r.min_sarcasm != null ? `sarcasm>=${r.min_sarcasm}` : "",
          r.max_restfulness != null ? `restfulness<=${r.max_restfulness}` : "",
          r.min_stress != null ? `stress>=${r.min_stress}` : "",
        ]
          .filter(Boolean)
          .map((t) => `<span class="tag">${escapeHtml(t)}</span>`)
          .join("");
        const quipCount = (r.offline_quips || []).length;
        return `
          <article class="plugin-card">
            <div class="plugin-card-top">
              <div>
                <div class="plugin-title-row">
                  <h3><code>${escapeHtml(r.id)}</code></h3>
                  ${condTags || '<span class="tag">always</span>'}
                  ${quipCount ? `<span class="tag tag-frame">+${escapeHtml(quipCount)} offline quip(s)</span>` : ""}
                </div>
                <p class="plugin-desc">${escapeHtml(r.directive)}</p>
              </div>
              <div class="plugin-actions">
                <button type="button" class="btn btn-danger btn-sm btn-delete-evolved-rule" data-id="${escapeHtml(r.id)}">Delete</button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    evolutionRulesList.querySelectorAll(".btn-delete-evolved-rule").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rid = btn.dataset.id;
        runAction(
          () => apiJson(`/api/evolution/rules/${encodeURIComponent(rid)}`, { method: "DELETE" }),
          `Removed evolved rule '${rid}'`,
          { button: btn, busyLabel: "Removing..." }
        );
      });
    });
  }

  function renderEvolution(evo, { forceDomRefresh = false } = {}) {
    if (!evo) return;
    const evoSig = JSON.stringify(evo);
    if (!forceDomRefresh && evoSig === lastEvolutionSignature) {
      return;
    }
    const prevSig = lastEvolutionSignature;
    lastEvolutionSignature = evoSig;

    const m = evo.today_metrics || {};
    const b7 = m.baseline_7d || {};
    const proposals = evo.proposals || [];
    const pendingCount = proposals.filter((p) => p.status === "pending").length;
    if (proposalCountBadge) proposalCountBadge.textContent = String(pendingCount);

    const topPlugins = Object.entries(m.top_plugins || {})
      .map(([k, v]) => `${k}(${v})`)
      .join(", ") || "None yet";
    const topTrans = (m.top_transitions || [])[0];
    const topTransStr = topTrans
      ? `${topTrans.from} -> ${topTrans.to} (${topTrans.count}x)`
      : "Gathering...";

    let baselineHtml = "";
    if (b7.days_covered > 0) {
      const bDelta = Number(b7.boredom_vs_baseline || 0);
      const bDeltaStr = `${bDelta >= 0 ? "+" : ""}${bDelta.toFixed(1)}`;
      baselineHtml = `<span><strong>7d Baseline:</strong> ${escapeHtml(b7.avg_boredom_score ?? 0)}/100 (${escapeHtml(bDeltaStr)} vs avg, ${escapeHtml(b7.days_covered)}d)</span>`;
    }

    if (evolutionMetrics) {
      const lastErrHtml = evo.last_error
        ? `<span class="tag tag-warn" title="${escapeHtml(evo.last_error)}${evo.last_error_at_iso ? ` (${escapeHtml(evo.last_error_at_iso)})` : ""}"><strong>Last Failed Evolution:</strong> ${escapeHtml(String(evo.last_error).slice(0, 180))}</span>`
        : "";
      evolutionMetrics.innerHTML = `
        <span><strong>Schedule:</strong> Daily at ${String(evo.scheduled_hour ?? 23).padStart(2, "0")}:00</span>
        <span><strong>Transitions:</strong> ${escapeHtml(m.total_transitions ?? 0)}</span>
        <span><strong>Boredom:</strong> ${escapeHtml(m.boredom_score ?? 0)}/100</span>
        ${baselineHtml}
        <span><strong>Max Streak:</strong> ${escapeHtml(m.longest_same_emotion_streak ?? 0)}x</span>
        <span><strong>Memories Fed:</strong> ${escapeHtml(evo.memories_fed ?? 0)}</span>
        <span><strong>Snapshots:</strong> ${escapeHtml(evo.snapshots_today ?? 0)} / ${escapeHtml(evo.max_snapshots_per_day ?? 4)}</span>
        <span><strong>Top Loop:</strong> ${escapeHtml(topTransStr)}</span>
        <span><strong>Top Plugins:</strong> ${escapeHtml(topPlugins)}</span>
        ${lastErrHtml}
      `;
    }

    if (evolutionSheetImg && evolutionSheetEmpty) {
      if ((evo.snapshots_today ?? 0) > 0) {
        if (forceDomRefresh || !prevSig || !evolutionSheetImg.src) {
          evolutionSheetImg.src = `/api/evolution/snapshot-sheet.png?t=${Date.now()}`;
        }
        evolutionSheetImg.style.display = "block";
        evolutionSheetEmpty.style.display = "none";
      } else {
        evolutionSheetImg.style.display = "none";
        evolutionSheetEmpty.style.display = "block";
      }
    }

    renderEvolutionWishes(evo.wishes || []);
    renderEvolutionRules(evo.evolved_rules || []);

    if (!proposalsList) return;
    if (!forceDomRefresh && isEditingInside(proposalsList)) {
      return;
    }

    if (!proposals.length) {
      proposalsList.innerHTML =
        '<p class="muted">No proposals generated yet. Click "Generate Proposal Now" to review today\'s logs &amp; snapshots.</p>';
      return;
    }

    // Show pending proposals first (expanded), then applied/dismissed/rolled_back collapsed by default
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
        const isResolved = ["applied", "dismissed", "rolled_back"].includes(p.status);
        const statusTag =
          p.status === "applied"
            ? '<span class="tag tag-active">APPLIED</span>'
            : p.status === "rolled_back"
              ? '<span class="tag tag-warn">ROLLED BACK</span>'
              : p.status === "dismissed"
                ? '<span class="tag">DISMISSED</span>'
                : '<span class="tag tag-frame">PENDING</span>';
        const tierTag =
          p.tier === "micro"
            ? '<span class="tag tag-micro">TIER 1 &middot; MICRO</span>'
            : '<span class="tag">TIER 2 &middot; CODE</span>';
        const scopeTag =
          p.target_scope === "local"
            ? '<span class="tag tag-warn">LOCAL</span>'
            : '<span class="tag">REGISTRY</span>';

        let impactBadgeHtml = "";
        if (p.impact_report && typeof p.impact_report === "object") {
          const ir = p.impact_report;
          const v = String(ir.verdict || "neutral").toLowerCase();
          const vCls = v === "improved" ? "impact-improved" : v === "regressed" ? "impact-regressed" : "";
          const bd = Number(ir.boredom_delta || 0);
          const dd = Number(ir.diversity_delta || 0);
          const bdStr = `${bd >= 0 ? "+" : ""}${bd}`;
          const ddStr = `${dd >= 0 ? "+" : ""}${dd.toFixed(2)}`;
          impactBadgeHtml = `<span class="tag ${vCls}" title="Evaluated ${escapeHtml(ir.window_hours)}h post-apply (${escapeHtml(ir.post_entries)} cycles)">IMPACT: ${escapeHtml(v.toUpperCase())} (boredom ${escapeHtml(bdStr)}, div ${escapeHtml(ddStr)})</span>`;
        }

        const inspiredList = p.inspired_by || [];
        const inspiredHtml = inspiredList.length
          ? `<div class="proposal-inspired"><span class="muted">Inspired by:</span> ${inspiredList
              .map((s) => `<span class="tag">${escapeHtml(s)}</span>`)
              .join("")}</div>`
          : "";
        const patchHtml = p.tier === "micro" && p.auto_patch ? renderAutoPatchPreview(p.auto_patch) : "";
        const reasonLine = p.dismissed_reason
          ? `<div class="date-event-reason">Reason: ${escapeHtml(p.dismissed_reason)}</div>`
          : "";

        const canApplyPatch = p.tier === "micro" && p.auto_patch && !p.patch_applied && p.status === "pending";
        const canRollback = Boolean(p.rollback_available);
        const canMarkApplied = p.status !== "applied" && !(p.tier === "micro" && p.auto_patch);
        const canDismiss = p.status !== "dismissed" && p.status !== "rolled_back";

        const actionsHtml = `
          <div class="plugin-actions">
            ${
              canApplyPatch
                ? `<button type="button" class="btn btn-primary btn-sm btn-apply-patch" data-id="${escapeHtml(p.id)}">Apply on Pi</button>`
                : ""
            }
            ${
              canRollback
                ? `<button type="button" class="btn btn-danger btn-sm btn-rollback-patch" data-id="${escapeHtml(p.id)}">Rollback Patch</button>`
                : ""
            }
            <button type="button" class="btn btn-secondary btn-sm btn-copy-prompt" data-id="${escapeHtml(p.id)}">Copy Prompt</button>
            ${
              canMarkApplied
                ? `<button type="button" class="btn btn-secondary btn-sm btn-mark-prop" data-id="${escapeHtml(p.id)}" data-status="applied">Mark Applied</button>`
                : ""
            }
            ${
              canDismiss
                ? `<button type="button" class="btn btn-ghost btn-sm btn-open-dismiss" data-id="${escapeHtml(p.id)}">Dismiss</button>`
                : ""
            }
          </div>
        `;
        const dismissBoxHtml = canDismiss
          ? `
            <div class="dismiss-reason-row" id="dismiss-box-${escapeHtml(p.id)}" style="display:none;">
              <input type="text" id="dismiss-reason-${escapeHtml(p.id)}" maxlength="200" placeholder="Optional reason (feeds into next Evolution)..." />
              <button type="button" class="btn btn-danger btn-sm btn-confirm-dismiss" data-id="${escapeHtml(p.id)}">Confirm Dismiss</button>
              <button type="button" class="btn btn-ghost btn-sm btn-cancel-dismiss" data-id="${escapeHtml(p.id)}">Cancel</button>
            </div>
          `
          : "";

        if (isResolved) {
          const isOpen = openResolvedProposals.has(p.id);
          return `
            <article class="plugin-card proposal-resolved">
              <details class="proposal-collapsed" data-proposal-id="${escapeHtml(p.id)}" ${isOpen ? "open" : ""}>
                <summary class="proposal-summary-row">
                  <div class="plugin-title-row">
                    <h3>${escapeHtml(p.title)}</h3>
                    ${tierTag}
                    <span class="tag">${escapeHtml(p.category)}</span>
                    ${scopeTag}
                    ${statusTag}
                    ${impactBadgeHtml}
                    <span class="tag">${escapeHtml(p.date_key || "")}</span>
                  </div>
                </summary>
                <div class="proposal-collapsed-body">
                  <div class="plugin-card-top">
                    <p class="plugin-desc">${escapeHtml(p.expected_impact)}</p>
                    ${actionsHtml}
                  </div>
                  ${dismissBoxHtml}
                  ${reasonLine}
                  ${inspiredHtml}
                  ${patchHtml}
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
                  ${tierTag}
                  <span class="tag">${escapeHtml(p.category)}</span>
                  ${scopeTag}
                  ${statusTag}
                  ${impactBadgeHtml}
                  <span class="tag">${escapeHtml(p.model || "local")}</span>
                </div>
                <p class="plugin-desc">${escapeHtml(p.expected_impact)}</p>
              </div>
              ${actionsHtml}
            </div>
            ${dismissBoxHtml}
            ${reasonLine}
            ${inspiredHtml}
            ${patchHtml}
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

    proposalsList.querySelectorAll(".btn-apply-patch").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        runAction(
          () => apiJson(`/api/evolution/proposals/${encodeURIComponent(id)}/apply-patch`, { method: "POST" }),
          (res) => {
            const n = Array.isArray(res?.skipped_tweaks) ? res.skipped_tweaks.length : 0;
            return n > 0
              ? `Applied Tier-1 patch (skipped ${n} invalid setting tweak${n === 1 ? "" : "s"})`
              : "Applied Tier-1 micro-evolution live!";
          },
          { button: btn, busyLabel: "Applying..." }
        );
      });
    });

    proposalsList.querySelectorAll(".btn-rollback-patch").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        runAction(
          () => apiJson(`/api/evolution/proposals/${encodeURIComponent(id)}/rollback`, { method: "POST" }),
          "Rolled back Tier-1 patch cleanly",
          { button: btn, busyLabel: "Rolling back..." }
        );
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
          selectElementText(pre);
          showToast("Selected prompt - press Cmd/Ctrl+C");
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

    proposalsList.querySelectorAll(".btn-open-dismiss").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        const box = document.getElementById(`dismiss-box-${id}`);
        if (!box) return;
        const show = box.style.display === "none";
        box.style.display = show ? "flex" : "none";
        if (show) {
          const inp = document.getElementById(`dismiss-reason-${id}`);
          inp?.focus();
        }
      });
    });

    proposalsList.querySelectorAll(".btn-cancel-dismiss").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        const box = document.getElementById(`dismiss-box-${id}`);
        if (box) box.style.display = "none";
      });
    });

    proposalsList.querySelectorAll(".btn-confirm-dismiss").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        const reasonEl = document.getElementById(`dismiss-reason-${id}`);
        const reason = reasonEl ? reasonEl.value.trim() : "";
        runAction(
          () =>
            apiJson(`/api/evolution/proposals/${encodeURIComponent(id)}`, {
              method: "PATCH",
              body: JSON.stringify({ status: "dismissed", reason }),
            }),
          "Proposal dismissed",
          { button: btn, busyLabel: "Dismissing..." }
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
          selectElementText(codeEl);
          showToast("Selected command - press Cmd/Ctrl+C");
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
                .filter(Boolean)
            .join("") +
            (failedPoolModels > 0
              ? `<span class="tag status-disabled" title="Hidden failed smoke-test models (inspect inside Provider panel)">+${failedPoolModels} failed</span>`
              : "");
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

    if (msg.type === "bytesloth:copy") {
      const ok = await copyTextToClipboard(String(msg.text || ""));
      reply({ type: "bytesloth:response", reqId: msg.reqId, ok });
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
        syncAll({ forceDomRefresh: false }).catch(() => {});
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

    if (pendingRestoreTab) {
      if (document.getElementById(`tab-${pendingRestoreTab}`)) {
        switchTab(pendingRestoreTab, { persist: false });
      }
      pendingRestoreTab = null;
    }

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
      hubPackagesCache = hub.packages || [];
      remoteRegistryCache = reg || null;
      renderPluginHub({ forceDomRefresh });
      renderEvolution(evo, { forceDomRefresh });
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
          const result = await actionFn();
          await syncAll({ forceDomRefresh: true });
          const msg = typeof successMsg === "function" ? successMsg(result) : successMsg;
          if (msg) showToast(msg);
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
  btnRefresh.addEventListener("click", () => {
    runAction(
      () => apiJson("/api/refresh", { method: "POST" }),
      "Screen refreshed with live plugin context!",
      { button: btnRefresh, busyLabel: "Refreshing..." }
    );
  });

  if (btnReloadHistory) {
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
  }

  if (hubFilterBar) {
    hubFilterBar.querySelectorAll(".hub-filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        hubFilter = btn.dataset.filter || "all";
        renderPluginHub({ forceDomRefresh: true });
      });
    });
  }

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
            remoteRegistryCache = reg;
            renderPluginHub({ forceDomRefresh: true });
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
              if (res.registry) remoteRegistryCache = res.registry;
              await syncAll({ forceDomRefresh: true });
              const okN = res.updated_count ?? 0;
              const failN = res.failed_count ?? 0;
              if (okN === 0 && failN === 0) {
                showToast("All installed plugins are already up to date.");
              } else if (failN > 0) {
                const failIds = (res.failed || []).map((f) => f.id).join(", ");
                showToast(`Updated ${okN} plugin(s); ${failN} failed (${failIds}).`);
              } else {
                showToast(`Updated all ${okN} plugin(s) & auto hot-reloaded!`);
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

  if (evolutionWishForm && evolutionWishInput) {
    evolutionWishForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const text = evolutionWishInput.value.trim();
      if (!text) return;
      runAction(
        async () => {
          await apiJson("/api/evolution/wishes", {
            method: "POST",
            body: JSON.stringify({ text }),
          });
          evolutionWishInput.value = "";
        },
        "Added steering wish for next Evolution cycle!",
        { button: btnAddEvolutionWish, busyLabel: "Adding..." }
      );
    });
  }

  if (btnGenerateProposal) {
    btnGenerateProposal.addEventListener("click", () => {
      runAction(
        async () => {
          try {
            return await apiJson("/api/evolution/propose", { method: "POST" });
          } catch (err) {
            await syncAll({ forceDomRefresh: true });
            throw err;
          }
        },
        "Generated new daily evolution proposal!",
        { button: btnGenerateProposal, busyLabel: "Generating..." }
      );
    });
  }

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
          if (data.installed && data.kind === "plugin") {
            selectedPluginId = data.installed;
          }
          await syncAll({ forceDomRefresh: true });
          if (data.kind === "vital_mappings") {
            showToast(
              `Uploaded vital mappings (${(data.plugins || []).length} plugin(s), ${(data.registered_stats || []).length} stat(s))`
            );
          } else if (data.plugin?.source === "local_evolved") {
            showToast(`Uploaded & auto hot-reloaded local evolution plugin: ${data.installed}`);
          } else {
            showToast(`Uploaded, installed & auto hot-reloaded plugin: ${data.installed}`);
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

  if (btnResetLlmRouter) {
    btnResetLlmRouter.addEventListener("click", () => {
      runAction(
        async () => {
          await apiJson("/api/llm-router/reset", { method: "POST" });
          if (llmRouterYamlBox) llmRouterYamlBox.style.display = "none";
        },
        "Reset router override to default config",
        { button: btnResetLlmRouter, busyLabel: "Resetting..." }
      );
    });
  }

  if (btnToggleYamlEditor && llmRouterYamlBox) {
    btnToggleYamlEditor.addEventListener("click", () => {
      const opening = llmRouterYamlBox.style.display === "none";
      if (!opening) {
        llmRouterYamlBox.style.display = "none";
        return;
      }
      withButtonLoading(
        btnToggleYamlEditor,
        async () => {
          setBusy(true);
          try {
            const res = await apiJson("/api/llm-router/yaml");
            if (llmRouterYamlPath) llmRouterYamlPath.textContent = res.path || "./data/config/llm_router.yaml";
            if (llmRouterYamlText) llmRouterYamlText.value = res.yaml_text || "";
            llmRouterYamlBox.style.display = "block";
          } catch (err) {
            showToast(`Failed to load YAML: ${err.message}`);
          } finally {
            setBusy(false);
          }
        },
        "Loading..."
      );
    });
  }

  if (btnCancelLlmYaml && llmRouterYamlBox) {
    btnCancelLlmYaml.addEventListener("click", () => {
      llmRouterYamlBox.style.display = "none";
    });
  }

  if (btnSaveLlmYaml && llmRouterYamlText) {
    btnSaveLlmYaml.addEventListener("click", () => {
      const yaml_text = llmRouterYamlText.value;
      runAction(
        async () => {
          await apiJson("/api/llm-router/yaml", {
            method: "PUT",
            body: JSON.stringify({ yaml_text }),
          });
          if (llmRouterYamlBox) llmRouterYamlBox.style.display = "none";
        },
        "Validated & saved llm_router.yaml override!",
        { button: btnSaveLlmYaml, busyLabel: "Saving..." }
      );
    });
  }

  if (btnResetLlmStats) {
    btnResetLlmStats.addEventListener("click", () => {
      runAction(
        () => apiJson("/api/llm-router/stats/reset", { method: "POST" }),
        "Cleared historical model reliability stats",
        { button: btnResetLlmStats, busyLabel: "Resetting..." }
      );
    });
  }

  if (btnNewRouterPool) {
    btnNewRouterPool.addEventListener("click", () => openRouterPoolForm(null));
  }
  if (btnCancelRouterPool) {
    btnCancelRouterPool.addEventListener("click", () => closeRouterPoolForm());
  }
  if (routerPoolForm) {
    routerPoolForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const poolName = (rpOrigNameInput.value.trim() || rpNameInput.value.trim());
      if (!poolName) return;
      const existingWeights = poolRouterCache?.pools?.[poolName]?.weights || {};
      const keptWeights = {};
      poolDraftModels.forEach((mid) => {
        if (existingWeights[mid] != null) keptWeights[mid] = existingWeights[mid];
      });
      runAction(
        async () => {
          await apiJson(`/api/llm-router/pools/${encodeURIComponent(poolName)}`, {
            method: "PUT",
            body: JSON.stringify({
              models: poolDraftModels,
              weights: keptWeights,
              strategy: rpStrategySelect?.value || null,
              fallback_pool: rpFallbackSelect?.value || null,
              description: rpDescriptionInput?.value.trim() || "",
            }),
          });
          closeRouterPoolForm();
        },
        `Saved pool '${poolName}'`,
        { button: btnSaveRouterPool, busyLabel: "Saving..." }
      );
    });
  }

  if (btnAddRouterProvider) {
    btnAddRouterProvider.addEventListener("click", () => {
      if (showAddProviderPanel) {
        closeAddProviderPanel();
      } else {
        openAddProviderPanel();
      }
    });
  }
  if (btnCancelAddProvider) {
    btnCancelAddProvider.addEventListener("click", () => closeAddProviderPanel());
  }
  if (btnCancelRouterProvider) {
    btnCancelRouterProvider.addEventListener("click", () => closeAddProviderPanel());
  }
  if (rprovTypeSelect) {
    rprovTypeSelect.addEventListener("change", () => {
      updateProtocolPlaceholders(rprovTypeSelect.value, rprovBaseUrlInput, rprovApiKeyEnvInput);
    });
  }
  if (routerProviderForm) {
    routerProviderForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const pid = rprovIdInput.value.trim();
      if (!pid) return;
      const tz = rprovResetTzInput?.value.trim() || "";
      const rt = rprovResetTimeInput?.value.trim() || "";
      const reset_policy = tz
        ? { timezone: tz, reset_time: rt || "00:00", buffer_minutes: 1 }
        : null;
      let extra_body = {};
      try {
        extra_body = parseExtraBodyJson(rprovExtraBodyInput?.value || "");
      } catch (err) {
        showToast(err.message);
        return;
      }
      runAction(
        async () => {
          await apiJson(`/api/llm-router/providers/${encodeURIComponent(pid)}`, {
            method: "PUT",
            body: JSON.stringify({
              type: rprovTypeSelect.value,
              base_url: rprovBaseUrlInput.value.trim(),
              api_key_env: rprovApiKeyEnvInput.value.trim(),
              timeout_sec: Number(rprovTimeoutInput.value || 15),
              extra_headers: parseExtraHeadersText(rprovExtraHeadersInput?.value || ""),
              extra_body,
              reset_policy,
              enabled: true,
            }),
          });
          showAddProviderPanel = false;
          activeProviderPreset = "";
          if (routerAddProviderPanel) routerAddProviderPanel.style.display = "none";
          selectedProviderId = pid;
          providerPanelMode = "models";
        },
        `Saved provider '${pid}'`,
        { button: btnSaveRouterProvider, busyLabel: "Saving..." }
      );
    });
  }

  if (rprovEditTypeSelect) {
    rprovEditTypeSelect.addEventListener("change", () => {
      updateProtocolPlaceholders(rprovEditTypeSelect.value, rprovEditBaseUrlInput, rprovEditApiKeyEnvInput);
    });
  }
  if (btnCancelProviderEdit) {
    btnCancelProviderEdit.addEventListener("click", () => {
      providerPanelMode = "models";
      renderProviderDetail(poolRouterCache, { preserveEditing: false });
    });
  }
  if (btnBackProviderModels) {
    btnBackProviderModels.addEventListener("click", () => {
      providerPanelMode = "models";
      renderProviderDetail(poolRouterCache, { preserveEditing: false });
    });
  }
  if (routerProviderEditForm) {
    routerProviderEditForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const pid = selectedProviderId;
      if (!pid) return;
      const tz = rprovEditResetTzInput?.value.trim() || "";
      const rt = rprovEditResetTimeInput?.value.trim() || "";
      const reset_policy = tz
        ? { timezone: tz, reset_time: rt || "00:00", buffer_minutes: 1 }
        : null;
      const existingEnabled = poolRouterCache?.providers?.[pid]?.enabled;
      let extra_body = {};
      try {
        extra_body = parseExtraBodyJson(rprovEditExtraBodyInput?.value || "");
      } catch (err) {
        showToast(err.message);
        return;
      }
      runAction(
        async () => {
          await apiJson(`/api/llm-router/providers/${encodeURIComponent(pid)}`, {
            method: "PUT",
            body: JSON.stringify({
              type: rprovEditTypeSelect.value,
              base_url: rprovEditBaseUrlInput.value.trim(),
              api_key_env: rprovEditApiKeyEnvInput.value.trim(),
              timeout_sec: Number(rprovEditTimeoutInput.value || 15),
              extra_headers: parseExtraHeadersText(rprovEditExtraHeadersInput?.value || ""),
              extra_body,
              reset_policy,
              enabled: existingEnabled !== undefined ? existingEnabled : true,
            }),
          });
          providerPanelMode = "models";
        },
        `Updated connection for '${pid}'`,
        { button: btnSaveProviderEdit, busyLabel: "Saving..." }
      );
    });
  }

  if (btnProviderFetchModels) {
    btnProviderFetchModels.addEventListener("click", () => {
      const pid = selectedProviderId;
      const prov = pid ? poolRouterCache?.providers?.[pid] : null;
      if (!pid || !prov) {
        showToast("Select a provider first.");
        return;
      }
      withButtonLoading(
        btnProviderFetchModels,
        async () => {
          setBusy(true);
          try {
            const res = await apiJson("/api/llm-router/providers/fetch-models", {
              method: "POST",
              body: JSON.stringify({
                provider_type: prov.type || "openai_compatible",
                base_url: prov.base_url || "",
                api_key_env: prov.api_key_env || "",
                provider_id: pid,
                extra_headers: prov.extra_headers || {},
              }),
            });
            const models = res.models || [];
            if (!models.length) {
              showToast("Endpoint responded but returned 0 models.");
              return;
            }
            providerDiscoveredModels[pid] = models;
            providerDiscoveredMeta[pid] = res.intelligence_map || {};
            discoveredFilterText = "";
            renderDiscoveredModelsBox(pid);
            showToast(`Fetched ${models.length} model(s) from '${pid}'!`);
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

  if (btnProviderVerifyModels) {
    btnProviderVerifyModels.addEventListener("click", () => {
      const pid = selectedProviderId;
      if (!pid) {
        showToast("Select a provider first.");
        return;
      }
      withButtonLoading(
        btnProviderVerifyModels,
        async () => {
          setBusy(true);
          try {
            const res = await apiJson(
              `/api/llm-router/providers/${encodeURIComponent(pid)}/verify-models?force=false`,
              { method: "POST" }
            );
            await syncAll({ forceDomRefresh: true });
            const sum = res.summary || {};
            showToast(
              `Verified '${pid}': ${sum.passed ?? 0} passed, ${sum.failed ?? 0} failed, ${sum.skipped ?? 0} skipped`
            );
          } catch (err) {
            showToast(`Verify failed: ${err.message}`);
          } finally {
            setBusy(false);
          }
        },
        "Verifying..."
      );
    });
  }

  if (btnProbeDiscovered) {
    btnProbeDiscovered.addEventListener("click", () => {
      const pid = selectedProviderId;
      if (!pid || !lastVisibleDiscoveredNames.length) {
        showToast("Fetch models first so visible models can be tested.");
        return;
      }
      withButtonLoading(
        btnProbeDiscovered,
        async () => {
          setBusy(true);
          try {
            const res = await apiJson(
              `/api/llm-router/providers/${encodeURIComponent(pid)}/probe-discovered`,
              {
                method: "POST",
                body: JSON.stringify({ models: lastVisibleDiscoveredNames.slice(0, 10), force: false }),
              }
            );
            await syncAll({ forceDomRefresh: true });
            const results = res.results || [];
            const okCount = results.filter((r) => r.ok).length;
            const failCount = results.filter((r) => !r.ok && !r.skipped && !r.transient).length;
            showToast(
              `Probed ${results.length} model(s): ${okCount} OK, ${failCount} failed`
            );
          } catch (err) {
            showToast(`Probe failed: ${err.message}`);
          } finally {
            setBusy(false);
          }
        },
        "Testing..."
      );
    });
  }

  if (chkShowFailedDiscovered) {
    chkShowFailedDiscovered.addEventListener("change", () => {
      showFailedDiscovered = chkShowFailedDiscovered.checked;
      if (selectedProviderId) renderDiscoveredModelsBox(selectedProviderId);
    });
  }

  if (routerDiscoveredFilter) {
    routerDiscoveredFilter.addEventListener("input", () => {
      discoveredFilterText = routerDiscoveredFilter.value || "";
      if (selectedProviderId) renderDiscoveredModelsBox(selectedProviderId);
    });
  }
  if (btnCloseDiscovered) {
    btnCloseDiscovered.addEventListener("click", () => {
      if (selectedProviderId) delete providerDiscoveredModels[selectedProviderId];
      if (routerProviderDiscoveredBox) routerProviderDiscoveredBox.style.display = "none";
    });
  }
  if (btnProviderAddModel) {
    btnProviderAddModel.addEventListener("click", () => openAddModelView(""));
  }
  if (btnCancelRouterModel) {
    btnCancelRouterModel.addEventListener("click", () => {
      providerPanelMode = "models";
      renderProviderDetail(poolRouterCache, { preserveEditing: false });
    });
  }
  if (btnCancelRouterModel2) {
    btnCancelRouterModel2.addEventListener("click", () => {
      providerPanelMode = "models";
      renderProviderDetail(poolRouterCache, { preserveEditing: false });
    });
  }
  if (rmodIdInput) {
    rmodIdInput.addEventListener("input", () => {
      addModelIdTouched = Boolean(rmodIdInput.value.trim());
    });
  }
  if (rmodNameInput) {
    rmodNameInput.addEventListener("input", () => {
      if (!addModelIdTouched && rmodIdInput) {
        rmodIdInput.value = suggestModelSlug(rmodNameInput.value);
      }
    });
  }
  if (btnRmodUnlimited) {
    btnRmodUnlimited.addEventListener("click", () => {
      if (rmodRpmInput) rmodRpmInput.value = "";
      if (rmodTpmInput) rmodTpmInput.value = "";
      if (rmodRpdInput) rmodRpdInput.value = "";
      if (rmodMaxInput) rmodMaxInput.value = "";
      showToast("Limits set to Unlimited.");
    });
  }
  if (routerModelForm) {
    routerModelForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const pid = selectedProviderId;
      const mid = rmodIdInput?.value.trim() || "";
      if (!pid || !mid) return;
      const checkedPools = rmodPoolsPills
        ? Array.from(rmodPoolsPills.querySelectorAll('input[type="checkbox"]:checked')).map(
            (el) => el.value
          )
        : [];
      const rpmVal = rmodRpmInput?.value.trim() ? Number(rmodRpmInput.value.trim()) : null;
      const tpmVal = rmodTpmInput?.value.trim() ? Number(rmodTpmInput.value.trim()) : null;
      const rpdVal = rmodRpdInput?.value.trim() ? Number(rmodRpdInput.value.trim()) : null;
      const maxInVal = rmodMaxInput?.value.trim() ? Number(rmodMaxInput.value.trim()) : null;
      withButtonLoading(
        btnSaveRouterModel,
        async () => {
          setBusy(true);
          try {
            const res = await apiJson(`/api/llm-router/models/${encodeURIComponent(mid)}`, {
              method: "PUT",
              body: JSON.stringify({
                provider: pid,
                model_name: rmodNameInput.value.trim(),
                rpm: rpmVal,
                tpm: tpmVal,
                rpd: rpdVal,
                max_input_tokens: maxInVal,
                supports_vision: rmodVisionCheckbox ? rmodVisionCheckbox.checked : true,
                default_cooldown_sec: 60,
                enabled: true,
                pools: checkedPools,
                verify: true,
              }),
            });
            providerPanelMode = "models";
            expandedModelId = mid;
            await syncAll({ forceDomRefresh: true });
            const v = res.verification;
            if (v && !v.skipped) {
              showToast(
                v.ok
                  ? `Added & verified '${mid}' (${v.latency_ms}ms)`
                  : `Added '${mid}', smoke test failed: ${v.error || "check model"}`
              );
            } else {
              showToast(`Added model '${mid}' to '${pid}'`);
            }
          } catch (err) {
            showToast(`Error: ${err.message}`);
          } finally {
            setBusy(false);
          }
        },
        "Saving & Testing..."
      );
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
