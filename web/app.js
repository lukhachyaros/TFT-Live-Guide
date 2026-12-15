(() => {
  "use strict";

  const BOARD_ROWS = 4;
  const BOARD_COLS = 7;
  const BOARD_SIZE = BOARD_ROWS * BOARD_COLS;
  const MAX_AUGMENTS = 6;

  const svgFallbackCache = new Map();

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function normalizeText(value) {
    return String(value ?? "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D")
      .toLowerCase()
      .trim();
  }

  function safeCost(cost) {
    const num = Number(cost) || 1;
    return Math.min(7, Math.max(1, Math.round(num)));
  }

  function costClass(cost) {
    return `cost-${safeCost(cost)}`;
  }

  function tierClass(tier) {
    const t = String(tier || "C").trim().toUpperCase();
    if (t === "S+") return "tier-sp";
    if (t === "S") return "tier-s";
    if (t === "A") return "tier-a";
    if (t === "B") return "tier-b";
    return "tier-c";
  }

  function fallbackSvg(label, hueSeed) {
    const key = `${label}|${hueSeed || ""}`;
    if (svgFallbackCache.has(key)) {
      return svgFallbackCache.get(key);
    }
    const text = String(label || "?").trim();
    let hash = 0;
    for (const ch of text) {
      hash = (hash * 31 + ch.charCodeAt(0)) % 360;
    }
    const initials = text
      .split(/\s+/)
      .filter(Boolean)
      .map((w) => w[0])
      .join("")
      .slice(0, 2)
      .toUpperCase() || "?";

    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="8" fill="hsl(${hash},48%,28%)"/><circle cx="32" cy="24" r="11" fill="#F1F5F9" fill-opacity="0.16"/><text x="32" y="40" text-anchor="middle" font-family="system-ui,sans-serif" font-weight="800" font-size="22" fill="#F1F5F9">${escapeHtml(initials)}</text></svg>`;
    const uri = `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
    svgFallbackCache.set(key, uri);
    return uri;
  }

  function safeIconUrl(url, fallbackLabel) {
    if (typeof url === "string" && url.trim()) {
      const trimmed = url.trim();
      if (trimmed.startsWith("/")) {
        return `.${trimmed}`;
      }
      if (trimmed.startsWith("./")) {
        return trimmed;
      }
      if (trimmed.startsWith("static/")) {
        return `./${trimmed}`;
      }
    }
    return fallbackSvg(fallbackLabel);
  }

  function formatDateTime(isoOrText) {
    if (!isoOrText) return "—";
    const dt = new Date(isoOrText);
    if (Number.isNaN(dt.getTime())) {
      return String(isoOrText);
    }
    return dt.toLocaleString("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      day: "2-digit",
      month: "2-digit",
    });
  }

  function formatPercent(val, decimals = 1) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return `${Number(val).toFixed(decimals)}%`;
  }

  function formatNumber(val, decimals = 2) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return Number(val).toFixed(decimals);
  }

  const state = {
    champions: [],
    champById: new Map(),
    champLookup: new Map(),
    traits: [],
    traitById: new Map(),
    traitLookup: new Map(),
    items: [],
    itemById: new Map(),
    itemLookup: new Map(),
    augments: [],
    health: null,
    baseComps: [],
    suggestResponse: null,
    board: Array(BOARD_SIZE).fill(null),
    level: 7,
    ownedItems: new Set(),
    ownedAugments: new Set(),
    searchQuery: "",
    costFilter: "all",
    traitFilter: "all",
    itemQuery: "",
    augmentQuery: "",
    minMatchScore: 0,
    selectedHex: null,
    previewCompId: null,
    modalCompId: null,
    modalOpener: null,
    activeMobileTab: "panelCatalog",
    isLoadingInitial: true,
    isSuggestLoading: false,
    staticMode: false,
    lastError: null,
    playerAnalysis: null,
    isPlayerLoading: false,
    playerError: null,
    lastSearchedRiotId: "",
    lastSearchedRegion: "vn",
  };

  let suggestTimer = null;
  let suggestAbortController = null;
  let dragSession = null;
  let suppressNextClickUntil = 0;

  const dom = {
    headerSubtitle: document.getElementById("headerSubtitle"),
    healthBtn: document.getElementById("healthBtn"),
    healthLabel: document.getElementById("healthLabel"),
    healthPopover: document.getElementById("healthPopover"),
    closeHealthBtn: document.getElementById("closeHealthBtn"),
    healthMeta: document.getElementById("healthMeta"),
    healthSourcesList: document.getElementById("healthSourcesList"),
    refreshBtn: document.getElementById("refreshBtn"),
    globalError: document.getElementById("globalError"),
    globalErrorMsg: document.getElementById("globalErrorMsg"),
    retryBtn: document.getElementById("retryBtn"),
    mobileTabBtns: Array.from(document.querySelectorAll(".mobile-tab-btn")),
    mobileBadgeCatalog: document.getElementById("mobileBadgeCatalog"),
    mobileBadgeBoard: document.getElementById("mobileBadgeBoard"),
    mobileBadgeComps: document.getElementById("mobileBadgeComps"),
    panels: {
      panelCatalog: document.getElementById("panelCatalog"),
      panelBoard: document.getElementById("panelBoard"),
      panelComps: document.getElementById("panelComps"),
    },
    catalogCount: document.getElementById("catalogCount"),
    champSearch: document.getElementById("champSearch"),
    clearSearchBtn: document.getElementById("clearSearchBtn"),
    costChipBtns: Array.from(document.querySelectorAll(".cost-chips .chip-btn")),
    traitFilter: document.getElementById("traitFilter"),
    championGrid: document.getElementById("championGrid"),
    ownedToggle: document.getElementById("ownedToggle"),
    ownedSummaryPill: document.getElementById("ownedSummaryPill"),
    ownedDrawer: document.getElementById("ownedDrawer"),
    clearOwnedBtn: document.getElementById("clearOwnedBtn"),
    itemSearch: document.getElementById("itemSearch"),
    itemsPicker: document.getElementById("itemsPicker"),
    augmentSearch: document.getElementById("augmentSearch"),
    augmentCountLabel: document.getElementById("augmentCountLabel"),
    augmentsPicker: document.getElementById("augmentsPicker"),
    traitsSummaryCount: document.getElementById("traitsSummaryCount"),
    activeTraitsList: document.getElementById("activeTraitsList"),
    boardCounter: document.getElementById("boardCounter"),
    levelDownBtn: document.getElementById("levelDownBtn"),
    levelSelect: document.getElementById("levelSelect"),
    levelUpBtn: document.getElementById("levelUpBtn"),
    autoPositionBtn: document.getElementById("autoPositionBtn"),
    clearBoardBtn: document.getElementById("clearBoardBtn"),
    overLevelBanner: document.getElementById("overLevelBanner"),
    overLevelText: document.getElementById("overLevelText"),
    previewBanner: document.getElementById("previewBanner"),
    previewBannerText: document.getElementById("previewBannerText"),
    clearPreviewBtn: document.getElementById("clearPreviewBtn"),
    hexBoard: document.getElementById("hexBoard"),
    positioningTips: document.getElementById("positioningTips"),
    compsCountLabel: document.getElementById("compsCountLabel"),
    matchTabBtns: Array.from(document.querySelectorAll(".match-tabs .tab-btn")),
    compsList: document.getElementById("compsList"),
    champTooltip: document.getElementById("champTooltip"),
    compModal: document.getElementById("compModal"),
    modalTierBadge: document.getElementById("modalTierBadge"),
    modalTitle: document.getElementById("modalTitle"),
    modalMatchPill: document.getElementById("modalMatchPill"),
    modalPreviewBtn: document.getElementById("modalPreviewBtn"),
    closeModalBtn: document.getElementById("closeModalBtn"),
    modalBody: document.getElementById("modalBody"),
    playerSearchForm: document.getElementById("playerSearchForm"),
    playerRegion: document.getElementById("playerRegion"),
    riotIdInput: document.getElementById("riotIdInput"),
    analyzePlayerBtn: document.getElementById("analyzePlayerBtn"),
    playerCoachSection: document.getElementById("playerCoachSection"),
    playerIdentity: document.getElementById("playerIdentity"),
    refreshPlayerBtn: document.getElementById("refreshPlayerBtn"),
    closePlayerBtn: document.getElementById("closePlayerBtn"),
    playerCoachStatus: document.getElementById("playerCoachStatus"),
    playerCoachBody: document.getElementById("playerCoachBody"),
    playerRanksCard: document.getElementById("playerRanksCard"),
    playerMetricsCard: document.getElementById("playerMetricsCard"),
    playerTipsCard: document.getElementById("playerTipsCard"),
    playerRecsCard: document.getElementById("playerRecsCard"),
    playerMatchesCard: document.getElementById("playerMatchesCard"),
  };

  // Global capture-phase image error handler (never uses external fallback URLs)
  document.addEventListener(
    "error",
    (event) => {
      const target = event.target;
      if (!(target instanceof HTMLImageElement)) return;
      if (target.dataset.fallbackApplied === "1") return;
      target.dataset.fallbackApplied = "1";
      target.src = fallbackSvg(target.dataset.fallback || target.alt || "?");
    },
    true
  );

  function indexCatalog(champions, traits, items, augmentsRaw, comps) {
    state.champions = Array.isArray(champions) ? champions : [];
    state.champById.clear();
    state.champLookup.clear();

    for (const champ of state.champions) {
      state.champById.set(champ.id, champ);
      const keys = [champ.id, champ.name, champ.name_en, champ.name_vi];
      for (const k of keys) {
        if (!k) continue;
        state.champLookup.set(String(k).toLowerCase(), champ);
        state.champLookup.set(normalizeText(k), champ);
      }
    }

    state.traits = Array.isArray(traits) ? traits : [];
    state.traitById.clear();
    state.traitLookup.clear();

    for (const trait of state.traits) {
      state.traitById.set(trait.id, trait);
      const keys = [trait.id, trait.name, trait.name_en, trait.name_vi];
      for (const k of keys) {
        if (!k) continue;
        state.traitLookup.set(String(k).toLowerCase(), trait);
        state.traitLookup.set(normalizeText(k), trait);
      }
    }

    state.items = Array.isArray(items) ? items : [];
    const catOrder = { component: 0, craftable: 1, emblem: 2, artifact: 3 };
    state.items.sort((a, b) => {
      const ca = catOrder[a.category] ?? 4;
      const cb = catOrder[b.category] ?? 4;
      if (ca !== cb) return ca - cb;
      return itemDisplayName(a).localeCompare(itemDisplayName(b), "vi");
    });
    state.itemById.clear();
    state.itemLookup.clear();

    for (const item of state.items) {
      state.itemById.set(item.id, item);
      const keys = [item.id, item.name, item.name_en, item.name_vi];
      for (const k of keys) {
        if (!k) continue;
        state.itemLookup.set(String(k).toLowerCase(), item);
        state.itemLookup.set(normalizeText(k), item);
      }
    }

    const augmentMap = new Map();
    if (Array.isArray(augmentsRaw)) {
      for (const entry of augmentsRaw) {
        if (typeof entry === "string" && entry.trim()) {
          const label = entry.trim();
          augmentMap.set(label, { name: label, searchText: normalizeText(label) });
        } else if (entry && typeof entry === "object") {
          const label = String(entry.name_vi || entry.name || entry.name_en || entry.id || "").trim();
          if (label) {
            const extra = [label, entry.name_en, entry.name, entry.id].filter(Boolean).join(" ");
            augmentMap.set(label, { name: label, searchText: normalizeText(extra) });
          }
        }
      }
    } else if (augmentsRaw && typeof augmentsRaw === "object") {
      for (const [aid, val] of Object.entries(augmentsRaw)) {
        if (typeof val === "string" && val.trim()) {
          const label = val.trim();
          augmentMap.set(label, { name: label, searchText: normalizeText(`${label} ${aid}`) });
        }
      }
    }

    if (Array.isArray(comps)) {
      for (const comp of comps) {
        for (const aug of comp.augments_suggested || []) {
          const label = String(aug || "").trim();
          if (label && !augmentMap.has(label)) {
            augmentMap.set(label, { name: label, searchText: normalizeText(label) });
          }
        }
      }
    }
    state.augments = Array.from(augmentMap.values()).sort((a, b) => a.name.localeCompare(b.name, "vi"));
  }

  function resolveChamp(ref) {
    if (!ref) return null;
    if (state.champById.has(ref)) return state.champById.get(ref);
    const low = String(ref).toLowerCase();
    return state.champLookup.get(low) || state.champLookup.get(normalizeText(ref)) || null;
  }

  function resolveTrait(ref) {
    if (!ref) return null;
    if (state.traitById.has(ref)) return state.traitById.get(ref);
    const low = String(ref).toLowerCase();
    return state.traitLookup.get(low) || state.traitLookup.get(normalizeText(ref)) || null;
  }

  function resolveItem(ref) {
    if (!ref) return null;
    if (state.itemById.has(ref)) return state.itemById.get(ref);
    const low = String(ref).toLowerCase();
    return state.itemLookup.get(low) || state.itemLookup.get(normalizeText(ref)) || null;
  }

  function champDisplayName(champOrId) {
    const c = typeof champOrId === "string" ? resolveChamp(champOrId) : champOrId;
    if (!c) return String(champOrId || "");
    return c.name_vi || c.name || c.name_en || c.id;
  }

  function traitDisplayName(traitOrId) {
    const t = typeof traitOrId === "string" ? resolveTrait(traitOrId) : traitOrId;
    if (!t) return String(traitOrId || "");
    return t.name_vi || t.name || t.name_en || t.id;
  }

  function itemDisplayName(itemOrId) {
    const it = typeof itemOrId === "string" ? resolveItem(itemOrId) : itemOrId;
    if (!it) return String(itemOrId || "");
    return it.name_vi || it.name || it.name_en || it.id;
  }

  function getBoardChampIds() {
    return state.board.filter(Boolean);
  }

  function getUniqueBoardChampIds() {
    return Array.from(new Set(getBoardChampIds()));
  }

  function classifyRole(champ) {
    if (!champ) return 2;
    const role = String(champ.role || "").toLowerCase();
    const traits = (champ.trait_names || champ.traits || []).join(" ").toLowerCase();
    if (
      role.includes("tank") ||
      role.includes("front") ||
      /tank|defender|vanguard|bastion|warden|bruiser|brawler|juggernaut|sentinel|knight/.test(traits)
    ) {
      return 0; // Front row 0
    }
    if ((champ.range != null && champ.range <= 1) || role.includes("fighter") || role.includes("assassin")) {
      return 1; // Front/mid melee row 1
    }
    return 2; // Ranged / backline row 3 -> 2
  }

  function findOptimalEmptySlot(champId) {
    const champ = resolveChamp(champId);
    const roleTier = classifyRole(champ);
    const candidateOrder =
      roleTier === 0
        ? [3, 2, 4, 1, 5, 0, 6, 10, 9, 11, 8, 12, 7, 13]
        : roleTier === 1
        ? [10, 9, 11, 8, 12, 7, 13, 3, 2, 4, 1, 5, 0, 6]
        : [21, 27, 22, 26, 23, 25, 24, 14, 20, 15, 19, 16, 18, 17];

    for (const idx of candidateOrder) {
      if (!state.board[idx]) return idx;
    }
    return state.board.indexOf(null);
  }

  function computeLocalTraits(champIds) {
    const counts = new Map();
    const uniqueChamps = Array.from(new Set(champIds));
    for (const cid of uniqueChamps) {
      const champ = resolveChamp(cid);
      if (!champ) continue;
      for (const tid of new Set(champ.traits || [])) {
        counts.set(tid, (counts.get(tid) || 0) + 1);
      }
    }

    const list = [];
    for (const [tid, count] of counts.entries()) {
      const t = resolveTrait(tid);
      const breakpoints = (t?.breakpoints || []).slice().sort((a, b) => a - b);
      const reached = breakpoints.filter((bp) => count >= bp);
      list.push({
        id: t ? t.id : tid,
        name: t ? traitDisplayName(t) : tid,
        count,
        active_breakpoint: reached.length ? reached[reached.length - 1] : null,
        breakpoints,
        icon_url: t?.icon_url || "",
      });
    }

    list.sort((a, b) => {
      const aActive = a.active_breakpoint ? 1 : 0;
      const bActive = b.active_breakpoint ? 1 : 0;
      if (bActive !== aActive) return bActive - aActive;
      if ((b.active_breakpoint || 0) !== (a.active_breakpoint || 0)) {
        return (b.active_breakpoint || 0) - (a.active_breakpoint || 0);
      }
      if (b.count !== a.count) return b.count - a.count;
      return a.name.localeCompare(b.name, "vi");
    });
    return list;
  }

  function buildCompPreviewPositions(comp) {
    const out = Array(BOARD_SIZE).fill(null);
    if (!comp) return out;

    const assigned = new Set();
    const posMap = comp.positioning || {};
    for (const [cidRaw, hexIdxRaw] of Object.entries(posMap)) {
      const hexIdx = Number(hexIdxRaw);
      const champ = resolveChamp(cidRaw);
      const cid = champ ? champ.id : cidRaw;
      if (Number.isInteger(hexIdx) && hexIdx >= 0 && hexIdx < BOARD_SIZE && !out[hexIdx]) {
        out[hexIdx] = cid;
        assigned.add(cid);
      }
    }

    const remaining = (comp.champions || [])
      .map((cid) => resolveChamp(cid)?.id || cid)
      .filter((cid) => !assigned.has(cid))
      .sort((a, b) => classifyRole(resolveChamp(a)) - classifyRole(resolveChamp(b)));

    for (const cid of remaining) {
      const roleTier = classifyRole(resolveChamp(cid));
      const order =
        roleTier === 0
          ? [3, 2, 4, 1, 5, 0, 6, 10, 9, 11, 8, 12, 7, 13]
          : roleTier === 1
          ? [10, 9, 11, 8, 12, 7, 13, 3, 2, 4, 1, 5, 0, 6]
          : [21, 27, 22, 26, 23, 25, 24, 14, 20, 15, 19, 16, 18, 17];
      let slot = order.find((idx) => !out[idx]);
      if (slot === undefined) slot = out.indexOf(null);
      if (slot !== -1) out[slot] = cid;
    }
    return out;
  }

  function getActiveCompsList() {
    if (state.suggestResponse && Array.isArray(state.suggestResponse.results)) {
      return state.suggestResponse.results;
    }
    return state.baseComps;
  }

  function findCompById(compId) {
    if (!compId) return null;
    return (
      getActiveCompsList().find((c) => c.id === compId) ||
      state.baseComps.find((c) => c.id === compId) ||
      null
    );
  }

  // Rendering functions
  function renderHeaderHealth() {
    const h = state.health;
    if (!h) {
      dom.healthBtn.className = "status-btn";
      dom.healthLabel.textContent = state.lastError ? "Mất kết nối" : "Đang kiểm tra…";
      return;
    }

    dom.headerSubtitle.textContent = `Set ${h.set} · ${h.set_name || "Prismatic Tour"} · Patch ${h.patch || "19.1c"}`;

    const sources = Object.values(h.sources || {});
    const okCount = sources.filter((s) => s.ok).length;
    const totalCount = sources.length;

    dom.healthBtn.classList.remove("is-ok", "is-warn", "is-danger");
    if (state.staticMode && h.ok) {
      dom.healthBtn.classList.add("is-ok");
      dom.healthLabel.textContent =
        totalCount > 0
          ? `Web Tĩnh (${okCount}/${totalCount} nguồn)`
          : `Web Tĩnh · Patch ${h.patch || "19.1c"}`;
    } else if (!h.ok || (okCount === 0 && !h.using_snapshot)) {
      dom.healthBtn.classList.add("is-danger");
      dom.healthLabel.textContent = `Lỗi dữ liệu (${okCount}/${totalCount})`;
    } else if (h.using_snapshot || okCount < totalCount) {
      dom.healthBtn.classList.add("is-warn");
      dom.healthLabel.textContent = h.using_snapshot
        ? `Snapshot (${okCount}/${totalCount} nguồn)`
        : `Giảm tải (${okCount}/${totalCount} nguồn)`;
    } else {
      dom.healthBtn.classList.add("is-ok");
      dom.healthLabel.textContent = `Live (${okCount}/${totalCount} nguồn)`;
    }

    const updatedStr = formatDateTime(h.updated_at);
    const ttlMinutes = Math.round((h.cache_ttl_seconds || 1800) / 60);
    const modeLabel = state.staticMode
      ? "Web Tĩnh (GitHub Pages)"
      : h.using_snapshot
      ? "Snapshot dự phòng"
      : "Trực tiếp";
    dom.healthMeta.innerHTML = `
      <div><strong>Patch:</strong> ${escapeHtml(h.patch || "19.1c")} · <strong>Cập nhật:</strong> ${escapeHtml(updatedStr)}</div>
      <div><strong>Chế độ:</strong> ${modeLabel} · <strong>Cache TTL:</strong> ${ttlMinutes} phút</div>
      <div><strong>Assets:</strong> ${h.assets_verified ? "Đã xác minh 100% nội bộ" : "Đang kiểm tra"}</div>
    `;

    dom.healthSourcesList.innerHTML = sources.length
      ? sources
          .map((src) => {
            const statusText = src.ok ? "Hoạt động" : "Lỗi";
            const statusCls = src.ok ? "ok" : "fail";
            const metaText = src.ok
              ? `${src.comps_count} đội hình · ${src.latency_ms ?? "—"} ms · ${formatDateTime(src.fetched_at)}`
              : src.error || "Không phản hồi";
            return `
              <div class="source-status-item">
                <div>
                  <div class="source-status-name">${escapeHtml(src.name)}</div>
                  <div class="source-status-detail">${escapeHtml(metaText)}</div>
                </div>
                <span class="source-pill ${statusCls}">${statusText}</span>
              </div>
            `;
          })
          .join("")
      : '<div class="panel-meta">Chưa có thông tin nguồn dữ liệu.</div>';
  }

  function renderErrorBanner() {
    if (!state.lastError) {
      dom.globalError.hidden = true;
      return;
    }
    dom.globalErrorMsg.textContent = state.lastError;
    dom.globalError.hidden = false;
  }

  function populateTraitFilter() {
    const prev = state.traitFilter;
    const sorted = state.traits
      .slice()
      .sort((a, b) => traitDisplayName(a).localeCompare(traitDisplayName(b), "vi"));

    dom.traitFilter.innerHTML =
      '<option value="all">Tất cả Tộc/Hệ</option>' +
      sorted
        .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(traitDisplayName(t))}</option>`)
        .join("");
    if (prev && sorted.some((t) => t.id === prev)) {
      dom.traitFilter.value = prev;
    } else {
      state.traitFilter = "all";
    }
  }

  function getFilteredChampions() {
    const qNorm = normalizeText(state.searchQuery);
    return state.champions.filter((champ) => {
      if (state.costFilter === "5+") {
        if ((champ.cost || 1) < 5) return false;
      } else if (state.costFilter !== "all") {
        if (Number(champ.cost) !== Number(state.costFilter)) return false;
      }

      if (state.traitFilter !== "all") {
        if (!(champ.traits || []).includes(state.traitFilter)) return false;
      }

      if (qNorm) {
        const traitText = (champ.traits || [])
          .map((tid) => {
            const t = resolveTrait(tid);
            return t ? `${t.name_vi} ${t.name_en} ${t.name} ${t.id}` : tid;
          })
          .concat(champ.trait_names || [])
          .join(" ");
        const haystack = normalizeText(
          `${champ.name} ${champ.name_vi} ${champ.name_en} ${champ.id} ${traitText}`
        );
        if (!haystack.includes(qNorm)) return false;
      }
      return true;
    });
  }

  function renderChampionGrid() {
    hideChampionTooltip();
    if (state.isLoadingInitial) {
      dom.championGrid.innerHTML = Array.from({ length: 18 })
        .map(() => '<div class="skeleton-box" aria-hidden="true"></div>')
        .join("");
      dom.catalogCount.textContent = "Đang tải…";
      return;
    }

    const filtered = getFilteredChampions();
    const boardSet = new Set(getBoardChampIds());
    dom.catalogCount.textContent = `${filtered.length}/${state.champions.length} tướng`;
    dom.mobileBadgeCatalog.textContent = String(filtered.length);

    if (!filtered.length) {
      dom.championGrid.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <span>Không tìm thấy tướng nào phù hợp với bộ lọc hiện tại.</span>
          <button type="button" class="btn btn-sm" id="resetCatalogFiltersBtn" aria-label="Đặt lại bộ lọc tìm tướng">
            Đặt lại bộ lọc
          </button>
        </div>
      `;
      const resetBtn = document.getElementById("resetCatalogFiltersBtn");
      if (resetBtn) {
        resetBtn.addEventListener("click", () => {
          state.searchQuery = "";
          state.costFilter = "all";
          state.traitFilter = "all";
          dom.champSearch.value = "";
          dom.clearSearchBtn.hidden = true;
          dom.traitFilter.value = "all";
          for (const btn of dom.costChipBtns) {
            btn.setAttribute("aria-pressed", btn.dataset.cost === "all" ? "true" : "false");
          }
          renderChampionGrid();
        });
      }
      return;
    }

    const sorted = filtered.slice().sort((a, b) => (a.cost - b.cost) || champDisplayName(a).localeCompare(champDisplayName(b), "vi"));

    dom.championGrid.innerHTML = sorted
      .map((champ) => {
        const displayName = champDisplayName(champ);
        const onBoard = boardSet.has(champ.id);
        const iconUrl = safeIconUrl(champ.icon_url, displayName);
        const traitsLabel = (champ.traits || []).map((tid) => traitDisplayName(tid)).join(", ");
        const ariaLabel = `${displayName}, ${champ.cost} vàng, ${traitsLabel}${champ.is_unlockable ? ", Tướng mở khóa" : ""}${onBoard ? ", Đã có trên bàn cờ (nhấn để gỡ)" : " (nhấn hoặc kéo để thêm lên bàn cờ)"}`;

        return `
          <button
            type="button"
            class="champ-card ${costClass(champ.cost)}${onBoard ? " is-on-board" : ""}"
            data-champ-id="${escapeHtml(champ.id)}"
            aria-label="${escapeHtml(ariaLabel)}"
            aria-pressed="${onBoard ? "true" : "false"}"
          >
            <div class="champ-card-img-wrap">
              <img
                src="${escapeHtml(iconUrl)}"
                alt="${escapeHtml(displayName)}"
                width="48"
                height="48"
                loading="lazy"
                draggable="false"
                data-fallback="${escapeHtml(displayName)}"
              >
              <span class="champ-cost-badge">${escapeHtml(champ.cost)}</span>
              ${champ.is_unlockable ? '<span class="champ-unlock-badge" title="Tướng mở khóa">Mở</span>' : ""}
              ${onBoard ? '<span class="champ-board-badge" aria-hidden="true">✓</span>' : ""}
            </div>
            <span class="champ-name">${escapeHtml(displayName)}</span>
          </button>
        `;
      })
      .join("");
  }

  function renderOwnedPickers() {
    const totalSelected = state.ownedItems.size + state.ownedAugments.size;
    dom.ownedSummaryPill.textContent = `${totalSelected} đã chọn`;
    dom.augmentCountLabel.textContent = `${state.ownedAugments.size}/${MAX_AUGMENTS}`;

    const itemQ = normalizeText(state.itemQuery);
    const craftableOrAll = state.items.filter((it) => {
      if (!itemQ) return true;
      return normalizeText(`${it.name} ${it.name_vi} ${it.name_en} ${it.id}`).includes(itemQ);
    });

    dom.itemsPicker.innerHTML = craftableOrAll.length
      ? craftableOrAll
          .slice(0, 180)
          .map((item) => {
            const name = itemDisplayName(item);
            const selected = state.ownedItems.has(item.id);
            const iconUrl = safeIconUrl(item.icon_url, name);
            return `
              <button
                type="button"
                class="item-pick-btn"
                data-item-id="${escapeHtml(item.id)}"
                aria-pressed="${selected ? "true" : "false"}"
                aria-label="Trang bị ${escapeHtml(name)}"
                title="${escapeHtml(name)}${item.desc ? " — " + escapeHtml(item.desc) : ""}"
              >
                <img
                  src="${escapeHtml(iconUrl)}"
                  alt="${escapeHtml(name)}"
                  width="28"
                  height="28"
                  loading="lazy"
                  draggable="false"
                  data-fallback="${escapeHtml(name)}"
                >
              </button>
            `;
          })
          .join("")
      : '<span class="panel-meta">Không tìm thấy trang bị phù hợp.</span>';

    const augQ = normalizeText(state.augmentQuery);
    const filteredAugs = state.augments.filter((aug) => !augQ || aug.searchText.includes(augQ));

    dom.augmentsPicker.innerHTML = filteredAugs.length
      ? filteredAugs
          .slice(0, 80)
          .map((aug) => {
            const selected = state.ownedAugments.has(aug.name);
            return `
              <button
                type="button"
                class="augment-pick-btn"
                data-augment="${escapeHtml(aug.name)}"
                aria-pressed="${selected ? "true" : "false"}"
                aria-label="Lõi nâng cấp ${escapeHtml(aug.name)}"
              >
                ${escapeHtml(aug.name)}
              </button>
            `;
          })
          .join("")
      : '<span class="panel-meta">Không có lõi nâng cấp phù hợp.</span>';
  }

  function renderActiveTraits() {
    const boardIds = getUniqueBoardChampIds();
    const traitsList =
      state.suggestResponse &&
      state.suggestResponse.board_count === getBoardChampIds().length &&
      Array.isArray(state.suggestResponse.active_traits) &&
      boardIds.length > 0
        ? state.suggestResponse.active_traits
        : computeLocalTraits(boardIds);

    const activeCount = traitsList.filter((t) => t.active_breakpoint != null).length;
    dom.traitsSummaryCount.textContent = `${activeCount}/${traitsList.length} kích hoạt`;

    if (!traitsList.length) {
      dom.activeTraitsList.innerHTML = `
        <div class="empty-state">
          <span>Thêm tướng lên bàn cờ để xem Tộc/Hệ và các mốc kích hoạt.</span>
        </div>
      `;
      return;
    }

    dom.activeTraitsList.innerHTML = traitsList
      .map((tr) => {
        const meta = resolveTrait(tr.id);
        const iconUrl = safeIconUrl(tr.icon_url || meta?.icon_url, tr.name);
        const bps = (tr.breakpoints && tr.breakpoints.length ? tr.breakpoints : meta?.breakpoints) || [];
        const isActive = tr.active_breakpoint != null;
        const nextBp = bps.find((bp) => bp > tr.count);

        const bpsHtml = bps
          .map((bp) => {
            let cls = "bp-step";
            if (bp === tr.active_breakpoint) cls += " is-current";
            else if (tr.count >= bp) cls += " is-reached";
            else if (bp === nextBp) cls += " is-next";
            return `<span class="${cls}">${bp}</span>`;
          })
          .join("");

        const cleanDesc = (meta?.description || tr.name).replace(/\{[^}]+\}/g, "").replace(/\n{3,}/g, "\n\n").trim();

        return `
          <div class="trait-row${isActive ? " is-active" : ""}" title="${escapeHtml(cleanDesc)}">
            <img
              class="trait-icon"
              src="${escapeHtml(iconUrl)}"
              alt=""
              width="20"
              height="20"
              loading="lazy"
              draggable="false"
              data-fallback="${escapeHtml(tr.name)}"
            >
            <span class="trait-count-pill">${tr.count}</span>
            <div class="trait-info">
              <span class="trait-name">${escapeHtml(tr.name)}</span>
              <div class="trait-bps">${bpsHtml || '<span class="panel-meta">Không có mốc</span>'}</div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderHexBoard() {
    const activeHexBtn = document.activeElement?.closest?.("[data-hex-index]");
    const focusedHexIdx = activeHexBtn ? Number(activeHexBtn.dataset.hexIndex) : null;

    const boardCount = getBoardChampIds().length;
    const isOver = boardCount > state.level;

    dom.boardCounter.textContent = `${boardCount} / ${state.level} tướng`;
    dom.boardCounter.classList.toggle("is-over", isOver);
    dom.boardCounter.classList.toggle("is-ok", !isOver);
    dom.mobileBadgeBoard.textContent = `${boardCount}/${state.level}`;

    dom.overLevelBanner.hidden = !isOver;
    if (isOver) {
      dom.overLevelText.textContent = `Vượt giới hạn cấp độ! Bàn cờ đang có ${boardCount} tướng nhưng Level ${state.level} chỉ đặt tối đa ${state.level} tướng.`;
    }

    const previewComp = state.previewCompId ? findCompById(state.previewCompId) : null;
    const ghostSlots = previewComp ? buildCompPreviewPositions(previewComp) : null;
    const boardSet = new Set(getBoardChampIds());

    if (previewComp) {
      const resolvedIds = (previewComp.champions || []).map((cid) => resolveChamp(cid)?.id || cid);
      const missingCount = resolvedIds.filter((cid) => !boardSet.has(cid)).length;
      dom.previewBanner.hidden = false;
      dom.previewBannerText.textContent = `Lắp thử "${previewComp.name}": ảnh mờ là vị trí đề xuất, còn thiếu ${missingCount}/${resolvedIds.length} tướng (không làm thay đổi bàn cờ của bạn).`;
    } else {
      dom.previewBanner.hidden = true;
    }

    const rowsHtml = [];

    for (let r = 0; r < BOARD_ROWS; r++) {
      const rowRoleClass = r <= 1 ? "hex-cell--front" : "hex-cell--back";
      const rowCls = r % 2 === 1 ? "hex-row hex-row--offset" : "hex-row";
      const cellsHtml = [];

      for (let c = 0; c < BOARD_COLS; c++) {
        const idx = r * BOARD_COLS + c;
        const champId = state.board[idx];
        const champ = champId ? resolveChamp(champId) : null;
        const ghostId = ghostSlots ? ghostSlots[idx] : null;
        const ghostChamp = ghostId ? resolveChamp(ghostId) : null;
        const isSelected = state.selectedHex === idx;

        const cellClasses = ["hex-cell", rowRoleClass];
        if (champ) {
          cellClasses.push("is-occupied", costClass(champ.cost));
        }
        if (isSelected) {
          cellClasses.push("is-selected");
        }

        let innerContent = "";
        if (champ) {
          const name = champDisplayName(champ);
          const iconUrl = safeIconUrl(champ.icon_url, name);
          innerContent = `
            <button
              type="button"
              class="hex-unit-btn"
              data-hex-index="${idx}"
              data-champ-id="${escapeHtml(champ.id)}"
              aria-label="Ô hàng ${r + 1} cột ${c + 1}: ${escapeHtml(name)} (${champ.cost} vàng). Nhấn để chọn đổi vị trí hoặc Delete để gỡ."
              aria-pressed="${isSelected ? "true" : "false"}"
            >
              <img
                src="${escapeHtml(iconUrl)}"
                alt="${escapeHtml(name)}"
                width="64"
                height="64"
                loading="lazy"
                draggable="false"
                data-fallback="${escapeHtml(name)}"
              >
              <span class="hex-unit-name">${escapeHtml(name)}</span>
            </button>
          `;
        } else {
          const roleHint = r <= 1 ? "Hàng trước" : "Hàng sau";
          innerContent = `
            <button
              type="button"
              class="hex-slot-btn"
              data-hex-index="${idx}"
              aria-label="Ô trống hàng ${r + 1} cột ${c + 1} (${roleHint})${state.selectedHex !== null ? " — nhấn để đặt tướng đang chọn vào đây" : ""}"
            >
              <span aria-hidden="true">${state.selectedHex !== null ? "+" : ""}</span>
            </button>
          `;
        }

        let ghostHtml = "";
        if (ghostChamp) {
          const gName = champDisplayName(ghostChamp);
          const gIcon = safeIconUrl(ghostChamp.icon_url, gName);
          const owned = boardSet.has(ghostChamp.id);
          ghostHtml = `
            <div class="hex-ghost" title="Gợi ý vị trí: ${escapeHtml(gName)}">
              <img
                src="${escapeHtml(gIcon)}"
                alt="Gợi ý ${escapeHtml(gName)}"
                width="48"
                height="48"
                loading="lazy"
                draggable="false"
                data-fallback="${escapeHtml(gName)}"
              >
              <span class="hex-ghost-badge ${owned ? "owned" : "missing"}">${owned ? "✓" : "+"}</span>
            </div>
          `;
        }

        const removeBtnHtml = champ
          ? `<button type="button" class="hex-remove-btn" data-remove-hex="${idx}" aria-label="Gỡ ${escapeHtml(champDisplayName(champ))} khỏi bàn cờ">×</button>`
          : "";

        cellsHtml.push(`
          <div class="${cellClasses.join(" ")}" data-hex-index="${idx}" role="gridcell">
            <div class="hex-outer">
              <div class="hex-inner">
                ${innerContent}
                ${ghostHtml}
              </div>
            </div>
            ${removeBtnHtml}
          </div>
        `);
      }
      rowsHtml.push(`<div class="${rowCls}" role="row">${cellsHtml.join("")}</div>`);
    }

    dom.hexBoard.innerHTML = rowsHtml.join("");
    if (focusedHexIdx !== null && Number.isInteger(focusedHexIdx)) {
      const btn = dom.hexBoard.querySelector(`.hex-cell[data-hex-index="${focusedHexIdx}"] button`);
      if (btn) btn.focus();
    }
    renderPositioningTips();
  }

  function renderPositioningTips() {
    const boardIds = getUniqueBoardChampIds();
    const tips = [];

    if (!boardIds.length) {
      tips.push("Kéo thả hoặc nhấn vào tướng ở bảng bên trái để đặt lên bàn cờ 4x7 và nhận gợi ý đội hình theo Win Rate.");
    } else {
      const tanks = [];
      const fighters = [];
      const carries = [];
      for (const cid of boardIds) {
        const c = resolveChamp(cid);
        if (!c) continue;
        const role = classifyRole(c);
        if (role === 0) tanks.push(champDisplayName(c));
        else if (role === 1) fighters.push(champDisplayName(c));
        else carries.push(champDisplayName(c));
      }

      if (tanks.length) {
        tips.push(`Hàng 1 (Chống chịu): đặt ${tanks.join(", ")} ở phía trước để hút sát thương.`);
      } else if (boardIds.length >= 3) {
        tips.push("Đội hình đang thiếu tướng Chống chịu hàng trước — cân nhắc bổ sung Đấu sĩ / Vệ binh.");
      }

      if (fighters.length) {
        tips.push(`Hàng 2 (Cận chiến): đặt ${fighters.join(", ")} ở rìa hoặc sau tanker để tiếp cận mục tiêu an toàn.`);
      }
      if (carries.length) {
        tips.push(`Hàng 3–4 (Chủ lực tầm xa): xếp ${carries.join(", ")} ở góc sau và che chắn bằng tướng phụ.`);
      }
    }

    dom.positioningTips.innerHTML = tips.map((t) => `<li>${escapeHtml(t)}</li>`).join("");
  }

  function renderCompsList() {
    if (state.isLoadingInitial) {
      dom.compsList.innerHTML = Array.from({ length: 4 })
        .map(() => '<div class="skeleton-card" aria-hidden="true"></div>')
        .join("");
      dom.compsCountLabel.textContent = "Đang tải…";
      return;
    }

    const comps = getActiveCompsList();
    const totalCandidates = state.suggestResponse?.total_candidates ?? state.baseComps.length;
    dom.compsCountLabel.textContent = `Hiển thị ${comps.length} / ${totalCandidates} đội hình`;
    dom.mobileBadgeComps.textContent = String(comps.length);

    if (!comps.length) {
      dom.compsList.innerHTML = `
        <div class="empty-state">
          <span>Không có đội hình nào đạt ngưỡng khớp hiện tại (${state.minMatchScore}%).</span>
          <button type="button" class="btn btn-sm" id="resetCompsFilterBtn" aria-label="Xem tất cả đội hình">
            Xem tất cả đội hình
          </button>
        </div>
      `;
      const btn = document.getElementById("resetCompsFilterBtn");
      if (btn) {
        btn.addEventListener("click", () => {
          setMinMatchScore(0);
        });
      }
      return;
    }

    const boardSet = new Set(getBoardChampIds());

    dom.compsList.innerHTML = comps
      .map((comp) => {
        const isPreview = state.previewCompId === comp.id;
        const matchScore = comp.match_score ?? 0;
        const matchLevel = comp.match_level || "none";
        const ownedSet = new Set(comp.owned_champions || []);
        const sources = comp.sources_contributing && comp.sources_contributing.length
          ? comp.sources_contributing
          : [comp.source || "Meta"];

        const traitsHtml = (comp.traits || [])
          .slice(0, 5)
          .map((tr) => {
            const meta = resolveTrait(tr.id);
            const iconUrl = safeIconUrl(tr.icon_url || meta?.icon_url, tr.name);
            return `
              <span class="comp-trait-pill${tr.active_breakpoint ? " is-active" : ""}">
                <img
                  src="${escapeHtml(iconUrl)}"
                  alt=""
                  width="16"
                  height="16"
                  loading="lazy"
                  draggable="false"
                  data-fallback="${escapeHtml(tr.name)}"
                >
                <span>${escapeHtml(tr.count)} ${escapeHtml(tr.name)}</span>
              </span>
            `;
          })
          .join("");

        const rosterHtml = (comp.champions || [])
          .map((cid) => {
            const champ = resolveChamp(cid);
            const name = champ ? champDisplayName(champ) : cid;
            const cost = champ?.cost || 1;
            const iconUrl = safeIconUrl(champ?.icon_url, name);
            const isOwned = ownedSet.has(cid) || boardSet.has(cid);
            const coreItems = (comp.core_items && (comp.core_items[cid] || (champ && comp.core_items[champ.id]))) || [];

            const itemsHtml = coreItems
              .slice(0, 3)
              .map((iid) => {
                const it = resolveItem(iid);
                const iName = it ? itemDisplayName(it) : iid;
                const iUrl = safeIconUrl(it?.icon_url, iName);
                return `
                  <img
                    class="roster-item-icon"
                    src="${escapeHtml(iUrl)}"
                    alt="${escapeHtml(iName)}"
                    title="${escapeHtml(iName)}"
                    width="18"
                    height="18"
                    loading="lazy"
                    draggable="false"
                    data-fallback="${escapeHtml(iName)}"
                  >
                `;
              })
              .join("");

            return `
              <div class="roster-unit${isOwned ? "" : " is-missing"}">
                <div class="roster-avatar ${costClass(cost)}" title="${escapeHtml(name)} (${cost} vàng)${isOwned ? " · Đã có" : " · Còn thiếu"}">
                  <img
                    src="${escapeHtml(iconUrl)}"
                    alt="${escapeHtml(name)}"
                    width="42"
                    height="42"
                    loading="lazy"
                    draggable="false"
                    data-fallback="${escapeHtml(name)}"
                  >
                  ${isOwned ? '<span class="roster-owned-dot" aria-hidden="true">✓</span>' : ""}
                </div>
                ${itemsHtml ? `<div class="roster-core-items">${itemsHtml}</div>` : ""}
                <span class="roster-unit-name">${escapeHtml(name)}</span>
              </div>
            `;
          })
          .join("");

        const reasonsHtml = (comp.reasons || [])
          .slice(0, 3)
          .map((r) => `<span class="reason-pill">${escapeHtml(r)}</span>`)
          .join("");

        return `
          <article class="comp-card${isPreview ? " is-previewing" : ""}" data-comp-id="${escapeHtml(comp.id)}">
            <div class="comp-card-top">
              <div class="comp-title-wrap">
                <span class="tier-badge ${tierClass(comp.tier)}">${escapeHtml(comp.tier || "A")}</span>
                <h3 class="comp-name">${escapeHtml(comp.name)}</h3>
                <span class="patch-pill">Patch ${escapeHtml(comp.patch || "19.1c")}</span>
              </div>
              <span class="match-pill ${escapeHtml(matchLevel)}">Khớp ${Math.round(matchScore)}%</span>
            </div>

            <div class="comp-stats">
              <div class="stat-cell">
                <span class="stat-label">Win Rate</span>
                <span class="stat-value is-winrate">${formatPercent(comp.win_rate, 1)}</span>
              </div>
              <div class="stat-cell">
                <span class="stat-label">Top 4</span>
                <span class="stat-value">${formatPercent(comp.top4_rate, 1)}</span>
              </div>
              <div class="stat-cell">
                <span class="stat-label">Hạng TB</span>
                <span class="stat-value">${formatNumber(comp.avg_placement, 2)}</span>
              </div>
              <div class="stat-cell">
                <span class="stat-label">Tỷ lệ chọn</span>
                <span class="stat-value">${formatPercent(comp.pick_rate, 2)}</span>
              </div>
            </div>

            ${traitsHtml ? `<div class="comp-traits">${traitsHtml}</div>` : ""}
            <div class="comp-roster">${rosterHtml}</div>
            ${reasonsHtml ? `<div class="comp-reasons">${reasonsHtml}</div>` : ""}

            <div class="comp-footer">
              <div class="comp-sources">
                ${sources.map((s) => `<span class="source-tag">${escapeHtml(s)}</span>`).join("")}
                <span>· ${escapeHtml(formatDateTime(comp.fetched_at))}</span>
              </div>
              <div class="comp-actions">
                <button
                  type="button"
                  class="btn btn-sm${isPreview ? " is-active" : ""}"
                  data-preview-comp="${escapeHtml(comp.id)}"
                  aria-pressed="${isPreview ? "true" : "false"}"
                  aria-label="${isPreview ? "Tắt lắp thử đội hình" : "Lắp thử đội hình"} ${escapeHtml(comp.name)}"
                >
                  ${isPreview ? "Đang lắp thử" : "Lắp thử"}
                </button>
                <button
                  type="button"
                  class="btn btn-sm btn-primary"
                  data-detail-comp="${escapeHtml(comp.id)}"
                  aria-label="Xem chi tiết đội hình ${escapeHtml(comp.name)}"
                >
                  Xem chi tiết
                </button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  // Rich Champion Tooltip
  function showChampionTooltip(champId, anchorEl) {
    const champ = resolveChamp(champId);
    if (!champ || !anchorEl || dragSession?.active) return;

    const name = champDisplayName(champ);
    const enLabel = champ.name_en && champ.name_en !== name ? ` (${champ.name_en})` : "";
    const traitsText = (champ.traits || []).map((tid) => traitDisplayName(tid)).join(" · ");
    const skill = champ.skill || {};
    const manaText =
      skill.mana_max != null
        ? `Mana: ${skill.mana_start ?? 0}/${skill.mana_max}`
        : "Nội tại";

    dom.champTooltip.innerHTML = `
      <div class="tt-head">
        <span class="tt-name">${escapeHtml(name)}${escapeHtml(enLabel)}</span>
        <span class="tt-cost ${costClass(champ.cost)}">${escapeHtml(champ.cost)} vàng</span>
      </div>
      <div class="tt-sub">
        ${escapeHtml(traitsText || "—")} · Tầm đánh ${escapeHtml(champ.range ?? 1)}${champ.is_unlockable ? " · Tướng mở khóa" : ""}
      </div>
      <div class="tt-skill">
        <div class="tt-skill-head">
          <span class="tt-skill-name">${escapeHtml(skill.name || "Kỹ năng")}</span>
          <span class="tt-mana">${escapeHtml(manaText)}</span>
        </div>
        <p class="tt-skill-desc">${escapeHtml(skill.desc || "Chưa có mô tả kỹ năng.")}</p>
      </div>
    `;
    dom.champTooltip.hidden = false;

    const rect = anchorEl.getBoundingClientRect();
    const ttRect = dom.champTooltip.getBoundingClientRect();
    const margin = 10;

    let left = rect.right + margin;
    if (left + ttRect.width > window.innerWidth - margin) {
      left = Math.max(margin, rect.left - ttRect.width - margin);
    }
    let top = rect.top;
    if (top + ttRect.height > window.innerHeight - margin) {
      top = Math.max(margin, window.innerHeight - ttRect.height - margin);
    }

    dom.champTooltip.style.left = `${left}px`;
    dom.champTooltip.style.top = `${top}px`;
  }

  function hideChampionTooltip() {
    dom.champTooltip.hidden = true;
  }

  // Comp Detail Modal
  function openCompModal(compId, openerEl) {
    const comp = findCompById(compId);
    if (!comp) return;

    state.modalCompId = comp.id;
    state.modalOpener = openerEl || document.activeElement;

    dom.modalTierBadge.className = `tier-badge ${tierClass(comp.tier)}`;
    dom.modalTierBadge.textContent = comp.tier || "A";
    dom.modalTitle.textContent = comp.name;

    const matchScore = Math.round(comp.match_score ?? 0);
    const matchLevel = comp.match_level || "none";
    dom.modalMatchPill.className = `match-pill ${matchLevel}`;
    dom.modalMatchPill.textContent = `Khớp ${matchScore}%`;

    const isPreviewing = state.previewCompId === comp.id;
    dom.modalPreviewBtn.textContent = isPreviewing ? "Đang lắp thử · Tắt" : "Lắp thử";
    dom.modalPreviewBtn.setAttribute("aria-pressed", isPreviewing ? "true" : "false");

    const coreEntries = Object.entries(comp.core_items || {});
    const coreItemsHtml = coreEntries.length
      ? coreEntries
          .map(([cid, itemIds]) => {
            const champ = resolveChamp(cid);
            const cName = champ ? champDisplayName(champ) : cid;
            const cIcon = safeIconUrl(champ?.icon_url, cName);
            const itemsListHtml = (itemIds || [])
              .map((iid) => {
                const it = resolveItem(iid);
                const iName = it ? itemDisplayName(it) : iid;
                const iIcon = safeIconUrl(it?.icon_url, iName);
                return `
                  <div class="core-item-row">
                    <img
                      src="${escapeHtml(iIcon)}"
                      alt="${escapeHtml(iName)}"
                      width="22"
                      height="22"
                      loading="lazy"
                      draggable="false"
                      data-fallback="${escapeHtml(iName)}"
                    >
                    <span>${escapeHtml(iName)}</span>
                  </div>
                `;
              })
              .join("");

            return `
              <div class="core-item-champ">
                <div class="core-item-champ-head">
                  <img
                    class="${costClass(champ?.cost || 1)}"
                    src="${escapeHtml(cIcon)}"
                    alt="${escapeHtml(cName)}"
                    width="32"
                    height="32"
                    loading="lazy"
                    draggable="false"
                    data-fallback="${escapeHtml(cName)}"
                  >
                  <strong>${escapeHtml(cName)}</strong>
                </div>
                <div class="core-item-list">${itemsListHtml || '<span class="panel-meta">Linh hoạt</span>'}</div>
              </div>
            `;
          })
          .join("")
      : '<span class="panel-meta">Không có ràng buộc trang bị cố định.</span>';

    const earlyUnitsHtml = (comp.early_champions || [])
      .map((cid) => {
        const champ = resolveChamp(cid);
        const cName = champ ? champDisplayName(champ) : cid;
        const cIcon = safeIconUrl(champ?.icon_url, cName);
        return `
          <span class="early-unit-pill">
            <img
              src="${escapeHtml(cIcon)}"
              alt="${escapeHtml(cName)}"
              width="24"
              height="24"
              loading="lazy"
              draggable="false"
              data-fallback="${escapeHtml(cName)}"
            >
            <span>${escapeHtml(cName)}</span>
          </span>
        `;
      })
      .join("");

    const levelRowsHtml = (comp.level_up_plan || []).length
      ? comp.level_up_plan
          .map(
            (step) => `
            <tr>
              <td><strong>${escapeHtml(step.level)}</strong></td>
              <td>${escapeHtml(step.stage || "—")}</td>
              <td>${escapeHtml(step.gold_plan || "—")}</td>
              <td>${escapeHtml(step.notes || "—")}</td>
            </tr>
          `
          )
          .join("")
      : '<tr><td colspan="4">Lên cấp theo nhịp chuẩn của lobby.</td></tr>';

    const augmentsHtml = (comp.augments_suggested || []).length
      ? comp.augments_suggested
          .map((aug) => {
            const owned = state.ownedAugments.has(aug);
            return `<span class="reason-pill">${owned ? "✓ " : ""}${escapeHtml(aug)}</span>`;
          })
          .join("")
      : '<span class="panel-meta">Chọn lõi chiến đấu hoặc kinh tế phù hợp.</span>';

    const breakdownEntries = Object.entries(comp.match_breakdown || {});
    const breakdownMeta = {
      champions: { label: "Tướng cốt lõi", max: 45 },
      core_champions: { label: "Tướng cốt lõi", max: 45 },
      traits: { label: "Tộc / Hệ", max: 20 },
      synergy: { label: "Tộc / Hệ", max: 20 },
      level_fit: { label: "Nhịp cấp độ", max: 15 },
      level: { label: "Nhịp cấp độ", max: 15 },
      items_augments_pivot: { label: "Trang bị & Lõi", max: 20 },
      items_augments: { label: "Trang bị & Lõi", max: 20 },
    };

    const breakdownHtml = breakdownEntries.length
      ? breakdownEntries
          .map(([key, val]) => {
            const num = Math.max(0, Number(val) || 0);
            const info = breakdownMeta[key] || { label: key, max: 100 };
            const pct = Math.min(100, Math.round((num / info.max) * 100));
            return `
              <div class="breakdown-row">
                <span>${escapeHtml(info.label)}</span>
                <div class="breakdown-bar">
                  <div class="breakdown-fill" style="width: ${pct}%"></div>
                </div>
                <strong>${num.toFixed(1)}/${info.max}</strong>
              </div>
            `;
          })
          .join("")
      : '<span class="panel-meta">Đặt tướng lên bàn cờ để xem phân tích độ khớp chi tiết.</span>';

    const sources = (comp.sources_contributing && comp.sources_contributing.length
      ? comp.sources_contributing
      : [comp.source || "Meta"]
    ).join(", ");

    dom.modalBody.innerHTML = `
      <div class="comp-stats">
        <div class="stat-cell"><span class="stat-label">Win Rate</span><span class="stat-value is-winrate">${formatPercent(comp.win_rate, 1)}</span></div>
        <div class="stat-cell"><span class="stat-label">Top 4</span><span class="stat-value">${formatPercent(comp.top4_rate, 1)}</span></div>
        <div class="stat-cell"><span class="stat-label">Hạng TB</span><span class="stat-value">${formatNumber(comp.avg_placement, 2)}</span></div>
        <div class="stat-cell"><span class="stat-label">Tỷ lệ chọn</span><span class="stat-value">${formatPercent(comp.pick_rate, 2)}</span></div>
      </div>

      <section aria-label="Trang bị chuẩn theo tướng">
        <h3 class="modal-section-title">Trang bị cốt lõi (Core Items)</h3>
        <div class="core-items-grid">${coreItemsHtml}</div>
      </section>

      <section class="modal-box" aria-label="Hướng dẫn đầu trận">
        <h3 class="modal-section-title">Đầu trận &amp; Giữ máu (Early Game)</h3>
        <p style="margin: 0; font-size: 13px;">${escapeHtml(comp.early_game || "Giữ máu bằng khung tướng 2 sao rẻ tiền cầm tạm trang bị cho chủ lực.")}</p>
        ${earlyUnitsHtml ? `<div class="early-units-row">${earlyUnitsHtml}</div>` : ""}
      </section>

      <section class="modal-box" aria-label="Lộ trình lên cấp theo vòng đấu">
        <h3 class="modal-section-title">Lộ trình lên cấp (Level-up Plan)</h3>
        <div class="plan-table-wrap">
          <table class="plan-table">
            <thead>
              <tr>
                <th>Cấp</th>
                <th>Vòng</th>
                <th>Kinh tế / Roll</th>
                <th>Ghi chú</th>
              </tr>
            </thead>
            <tbody>${levelRowsHtml}</tbody>
          </table>
        </div>
      </section>

      <section class="modal-box" aria-label="Lõi nâng cấp đề xuất">
        <h3 class="modal-section-title">Lõi nâng cấp gợi ý</h3>
        <div class="comp-reasons">${augmentsHtml}</div>
      </section>

      <section class="modal-box" aria-label="Phân tích điểm khớp">
        <h3 class="modal-section-title">Chi tiết điểm khớp</h3>
        <div class="breakdown-grid">${breakdownHtml}</div>
        ${(comp.reasons || []).length ? `<div class="comp-reasons" style="margin-top:10px">${comp.reasons.map((r) => `<span class="reason-pill">${escapeHtml(r)}</span>`).join("")}</div>` : ""}
      </section>

      <section class="modal-box formula-box" aria-label="Nguồn dữ liệu và công thức tổng hợp">
        <h3 class="modal-section-title">Nguồn dữ liệu &amp; Công thức</h3>
        <div><strong>Nguồn đóng góp:</strong> ${escapeHtml(sources)} · <strong>Patch:</strong> ${escapeHtml(comp.patch || "19.1c")} · <strong>Cập nhật:</strong> ${escapeHtml(formatDateTime(comp.fetched_at))}</div>
        <div style="margin-top: 4px;"><strong>Công thức tổng hợp:</strong> ${escapeHtml(comp.stats_formula || "Tổng hợp theo trọng số pick_rate từ các nguồn dữ liệu trực tiếp.")}</div>
      </section>
    `;

    dom.compModal.hidden = false;
    dom.closeModalBtn.focus();
  }

  function closeCompModal() {
    if (dom.compModal.hidden) return;
    dom.compModal.hidden = true;
    state.modalCompId = null;
    if (state.modalOpener && typeof state.modalOpener.focus === "function") {
      state.modalOpener.focus();
    }
    state.modalOpener = null;
  }

  // Static-Mode Client Suggestion Engine & Bundle Loader (GitHub Pages / offline fallback)
  const TFT_SHOP_ODDS = {
    1: [100, 0, 0, 0, 0],
    2: [100, 0, 0, 0, 0],
    3: [75, 25, 0, 0, 0],
    4: [55, 30, 15, 0, 0],
    5: [45, 33, 20, 2, 0],
    6: [30, 40, 25, 5, 0],
    7: [19, 30, 40, 10, 1],
    8: [17, 24, 32, 24, 3],
    9: [15, 18, 25, 30, 12],
    10: [5, 10, 20, 40, 25],
    11: [1, 2, 12, 50, 35],
  };
  const TARGET_ODDS_BY_BUCKET = [45, 33, 32, 24, 12];

  function isStaticPagesHost() {
    const host = window.location.hostname || "";
    return host.endsWith(".github.io") || window.location.protocol === "file:";
  }

  function classifyMatchLevel(score) {
    if (score >= 55) return "high";
    if (score >= 25) return "medium";
    if (score > 0) return "low";
    return "none";
  }

  function computeStaticCompTempoProfile(compChamps, coreSet) {
    let carryCosts = [];
    for (const cid of coreSet) {
      const ch = resolveChamp(cid);
      if (ch) carryCosts.push(Number(ch.cost) || 1);
    }
    if (!carryCosts.length) {
      for (const cid of compChamps) {
        const ch = resolveChamp(cid);
        if (ch) carryCosts.push(Number(ch.cost) || 1);
      }
    }
    if (!carryCosts.length) {
      return { idealLevel: 8, tierLabel: "4", carryCosts: [4] };
    }

    const avgCost = carryCosts.reduce((sum, c) => sum + c, 0) / carryCosts.length;
    const highFiveCount = carryCosts.filter((c) => c >= 5).length;
    const maxCost = Math.max(...carryCosts);

    if (avgCost <= 1.6 && maxCost <= 2) return { idealLevel: 5, tierLabel: "1–2", carryCosts };
    if (avgCost <= 2.4 && maxCost <= 3) return { idealLevel: 6, tierLabel: "2", carryCosts };
    if (avgCost <= 3.3 && maxCost <= 3) return { idealLevel: 7, tierLabel: "3", carryCosts };
    if (highFiveCount >= 2 || avgCost >= 4.5) return { idealLevel: 9, tierLabel: "5", carryCosts };
    if (maxCost >= 4) return { idealLevel: 8, tierLabel: "4", carryCosts };
    return { idealLevel: 7, tierLabel: "3", carryCosts };
  }

  function scoreCompStatic(comp, uniqueBoardIds, boardTraits, ownedItemCounts, ownedItemNames, ownedAugMap) {
    const compChamps = [];
    for (const rawCid of comp.champions || []) {
      const cid = resolveChamp(rawCid)?.id || rawCid;
      if (cid && !compChamps.includes(cid)) compChamps.push(cid);
    }

    const compCoreItems = {};
    for (const [rawCid, itemList] of Object.entries(comp.core_items || {})) {
      const cid = resolveChamp(rawCid)?.id || rawCid;
      if (Array.isArray(itemList) && itemList.length) {
        compCoreItems[cid] = itemList.slice();
      }
    }
    const coreSet = new Set(Object.keys(compCoreItems));
    const ownedSet = new Set(uniqueBoardIds);

    // 1. 45% Core champions overlap (core units weight 2.0, others weight 1.0)
    let totalWeight = 0;
    let matchedWeight = 0;
    let ownedCoreCount = 0;
    const ownedChampions = [];
    const missingPairs = [];

    compChamps.forEach((cid, idx) => {
      const isCore = coreSet.has(cid);
      const weight = isCore ? 2.0 : 1.0;
      totalWeight += weight;
      if (ownedSet.has(cid)) {
        matchedWeight += weight;
        ownedChampions.push(cid);
        if (isCore) ownedCoreCount += 1;
      } else {
        missingPairs.push([isCore ? 0 : 1, idx, cid]);
      }
    });
    missingPairs.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const missingChampions = missingPairs.map((p) => p[2]);
    const champScore = totalWeight > 0 ? 45 * (matchedWeight / totalWeight) : 0;

    // 2. 20% Active/partial trait overlap
    const compTraitsAll = comp.traits && comp.traits.length ? comp.traits : computeLocalTraits(compChamps);
    let compActive = compTraitsAll.filter((t) => t.active_breakpoint != null);
    if (!compActive.length) compActive = compTraitsAll.filter((t) => (t.count || 0) > 0);

    let traitScore = 0;
    const activatedTraits = [];
    const sharedTraits = [];
    if (compActive.length && boardTraits.length) {
      const compActiveMap = new Map(compActive.map((t) => [t.id, t]));
      let tMatchedWeight = 0;
      for (const bt of boardTraits) {
        const target = compActiveMap.get(bt.id);
        if (!target) continue;
        const targetCount = Math.max(1, target.count || 1);
        const progress = Math.min(1, (bt.count || 0) / targetCount);
        if (bt.active_breakpoint != null) {
          tMatchedWeight += 0.7 + 0.3 * progress;
          activatedTraits.push(bt.name);
          sharedTraits.push(bt.name);
        } else if ((bt.count || 0) > 0) {
          tMatchedWeight += 0.35 * progress;
          sharedTraits.push(bt.name);
        }
      }
      traitScore = 20 * Math.min(1, tMatchedWeight / compActiveMap.size);
    }

    // 3. 15% Level & cost-tier shop odds fit
    const { idealLevel, tierLabel, carryCosts } = computeStaticCompTempoProfile(compChamps, coreSet);
    const odds = TFT_SHOP_ODDS[state.level] || TFT_SHOP_ODDS[7];
    const oddsRatios = carryCosts.map((cost) => {
      const bucket = Math.min(Math.max(cost, 1), 5) - 1;
      return Math.min(1, odds[bucket] / TARGET_ODDS_BY_BUCKET[bucket]);
    });
    const avgOddsRatio = oddsRatios.length
      ? oddsRatios.reduce((s, v) => s + v, 0) / oddsRatios.length
      : 0.5;
    let levelFit = 0;
    if (idealLevel <= 7) {
      const tempoFactor = Math.max(0.15, 1 - 0.2 * Math.abs(state.level - idealLevel));
      levelFit = 0.5 * avgOddsRatio + 0.5 * tempoFactor;
    } else {
      const tempoFactor =
        state.level >= idealLevel ? 1 : Math.max(0, 1 - 0.25 * (idealLevel - state.level));
      levelFit = 0.6 * avgOddsRatio + 0.4 * tempoFactor;
    }
    const levelScore = 15 * Math.min(1, Math.max(0, levelFit));

    // 4. 20% Item/component (10) + Augment (5) + Pivot ease (5)
    const requiredItems = [];
    for (const itemList of Object.values(compCoreItems)) {
      for (const rawItem of itemList) {
        const itemObj = resolveItem(rawItem);
        requiredItems.push(itemObj ? itemObj.id : rawItem);
      }
    }

    const remainingOwned = new Map(ownedItemCounts);
    const matchedItems = [];
    const matchedComponents = [];
    const unmatchedRequired = [];
    let itemCredits = 0;

    for (const reqId of requiredItems) {
      if ((remainingOwned.get(reqId) || 0) > 0) {
        remainingOwned.set(reqId, remainingOwned.get(reqId) - 1);
        itemCredits += 1;
        const itemObj = resolveItem(reqId);
        const label = itemObj ? itemDisplayName(itemObj) : ownedItemNames.get(reqId) || reqId;
        if (!matchedItems.includes(label)) matchedItems.push(label);
      } else {
        const normReq = normalizeText(reqId);
        if ((remainingOwned.get(normReq) || 0) > 0) {
          remainingOwned.set(normReq, remainingOwned.get(normReq) - 1);
          itemCredits += 1;
          const label = ownedItemNames.get(normReq) || reqId;
          if (!matchedItems.includes(label)) matchedItems.push(label);
        } else {
          unmatchedRequired.push(reqId);
        }
      }
    }

    for (const reqId of unmatchedRequired) {
      const itemObj = resolveItem(reqId);
      if (!itemObj || !Array.isArray(itemObj.components) || !itemObj.components.length) continue;
      let compHits = 0;
      for (const compRef of itemObj.components) {
        const compObj = resolveItem(compRef);
        const compId = compObj ? compObj.id : compRef;
        if ((remainingOwned.get(compId) || 0) > 0) {
          remainingOwned.set(compId, remainingOwned.get(compId) - 1);
          compHits += 1;
          const compLabel = compObj ? itemDisplayName(compObj) : ownedItemNames.get(compId) || compId;
          if (!matchedComponents.includes(compLabel)) matchedComponents.push(compLabel);
        }
      }
      if (compHits > 0) {
        itemCredits += Math.min(0.9, 0.45 * compHits);
      }
    }

    const itemDenom = Math.max(1, Math.min(requiredItems.length, 6));
    const itemScore = requiredItems.length && ownedItemCounts.size
      ? 10 * Math.min(1, itemCredits / itemDenom)
      : 0;

    const matchedAugments = [];
    if (Array.isArray(comp.augments_suggested) && comp.augments_suggested.length && ownedAugMap.size) {
      const compAugMap = new Map();
      for (const aug of comp.augments_suggested) {
        compAugMap.set(normalizeText(aug), aug);
      }
      for (const [normAug, displayAug] of ownedAugMap.entries()) {
        if (compAugMap.has(normAug)) {
          matchedAugments.push(compAugMap.get(normAug));
        } else if (normAug.length >= 4) {
          for (const cand of compAugMap.keys()) {
            if (cand.length >= 4 && (normAug.includes(cand) || cand.includes(normAug))) {
              matchedAugments.push(displayAug);
              break;
            }
          }
        }
      }
    }
    const augDenom = Math.max(1, Math.min(ownedAugMap.size, 3));
    const augmentScore = matchedAugments.length ? 5 * Math.min(1, matchedAugments.length / augDenom) : 0;

    const missingCoreCosts = missingChampions
      .filter((cid) => coreSet.has(cid))
      .map((cid) => resolveChamp(cid)?.cost)
      .filter((c) => c != null);
    let lowCostPivot = false;
    let pivotScore = 0;

    if (!missingCoreCosts.length && ownedSet.size) {
      pivotScore += 2.5;
    } else if (missingCoreCosts.length) {
      const avgMissingCost = missingCoreCosts.reduce((s, c) => s + c, 0) / missingCoreCosts.length;
      if (missingCoreCosts.every((c) => c <= 2)) {
        pivotScore += 2.5;
        lowCostPivot = true;
      } else if (avgMissingCost <= 3) {
        pivotScore += 1.25;
      }
    }

    if (sharedTraits.length > 0) {
      pivotScore += 2.5 * Math.min(1, sharedTraits.length / 2);
    }

    const earlyMatches = [];
    for (const rawEarly of comp.early_champions || []) {
      const earlyChamp = resolveChamp(rawEarly);
      if (earlyChamp && ownedSet.has(earlyChamp.id)) {
        earlyMatches.push(champDisplayName(earlyChamp));
      }
    }
    if (earlyMatches.length) {
      pivotScore += Math.min(1.5, 0.75 * earlyMatches.length);
    }
    pivotScore = Math.min(5, pivotScore);
    const compatScore = Math.min(20, itemScore + augmentScore + pivotScore);

    const hasOverlap = Boolean(
      ownedChampions.length ||
        sharedTraits.length ||
        matchedItems.length ||
        matchedComponents.length ||
        matchedAugments.length ||
        earlyMatches.length
    );

    let totalScore = 0;
    let breakdown = { champions: 0, traits: 0, level_fit: 0, items_augments_pivot: 0 };
    const reasons = [];

    if (hasOverlap) {
      const rawSum = champScore + traitScore + levelScore + compatScore;
      totalScore = Math.round(Math.min(100, Math.max(rawSum > 0 ? 0.1 : 0, rawSum)) * 10) / 10;
      breakdown = {
        champions: Math.round(champScore * 10) / 10,
        traits: Math.round(traitScore * 10) / 10,
        level_fit: Math.round(levelScore * 10) / 10,
        items_augments_pivot: Math.round(compatScore * 10) / 10,
      };

      if (ownedChampions.length > 0) {
        reasons.push(
          ownedCoreCount > 0
            ? `Đã có ${ownedChampions.length}/${compChamps.length} tướng (${ownedCoreCount} chủ lực cốt lõi)`
            : `Đã có ${ownedChampions.length}/${compChamps.length} tướng trong đội hình`
        );
      }
      if (activatedTraits.length) {
        reasons.push(`Kích hoạt trùng tộc hệ ${activatedTraits.slice(0, 4).join(", ")}`);
      } else if (sharedTraits.length) {
        reasons.push(`Có sẵn tộc hệ chuyển bài: ${sharedTraits.slice(0, 4).join(", ")}`);
      }
      if (matchedItems.length) {
        reasons.push(`Khớp đồ chủ lực: ${matchedItems.slice(0, 3).join(", ")}`);
      } else if (matchedComponents.length) {
        reasons.push(`Có mảnh ghép đồ chủ lực: ${matchedComponents.slice(0, 3).join(", ")}`);
      }
      if (matchedAugments.length) {
        reasons.push(`Trùng lõi nâng cấp gợi ý: ${matchedAugments.slice(0, 2).join(", ")}`);
      }
      if (levelScore >= 11) {
        reasons.push(`Phù hợp cấp ${state.level} (tỷ lệ tướng ${tierLabel} vàng tối ưu)`);
      } else if (levelScore < 6 && idealLevel > state.level) {
        reasons.push(`Đội hình hướng cấp ${idealLevel} (cần lên cấp roll tướng ${tierLabel} vàng)`);
      }
      if (earlyMatches.length) {
        reasons.push(`Có tướng giữ máu đầu trận: ${earlyMatches.slice(0, 3).join(", ")}`);
      } else if (lowCostPivot && ownedChampions.length > 0) {
        reasons.push("Dễ xoay bài (tướng cốt lõi còn thiếu giá ≤ 2 vàng)");
      }
    }

    return {
      ...comp,
      match_score: totalScore,
      match_level: classifyMatchLevel(totalScore),
      match_breakdown: breakdown,
      reasons,
      owned_champions: ownedChampions,
      missing_champions: missingChampions,
    };
  }

  function computeStaticSuggest() {
    const slotIds = getBoardChampIds();
    const uniqueBoardIds = getUniqueBoardChampIds();
    const activeTraits = uniqueBoardIds.length ? computeLocalTraits(uniqueBoardIds) : [];

    const ownedItemCounts = new Map();
    const ownedItemNames = new Map();
    for (const ref of state.ownedItems) {
      const it = resolveItem(ref);
      if (it) {
        ownedItemCounts.set(it.id, (ownedItemCounts.get(it.id) || 0) + 1);
        ownedItemNames.set(it.id, itemDisplayName(it));
      } else if (String(ref || "").trim()) {
        const key = normalizeText(ref);
        ownedItemCounts.set(key, (ownedItemCounts.get(key) || 0) + 1);
        ownedItemNames.set(key, String(ref).trim());
      }
    }

    const ownedAugMap = new Map();
    for (const ref of state.ownedAugments) {
      const label = String(ref || "").trim();
      if (label) ownedAugMap.set(normalizeText(label), label);
    }

    const scored = state.baseComps.map((comp) =>
      scoreCompStatic(comp, uniqueBoardIds, activeTraits, ownedItemCounts, ownedItemNames, ownedAugMap)
    );
    const filtered = scored.filter((item) => item.match_score >= state.minMatchScore);
    filtered.sort(
      (a, b) =>
        (b.win_rate || 0) - (a.win_rate || 0) ||
        (b.match_score || 0) - (a.match_score || 0) ||
        (a.avg_placement || 9) - (b.avg_placement || 9)
    );

    return {
      patch: state.health?.patch || "19.1c",
      level: state.level,
      board_count: slotIds.length,
      over_level_limit: slotIds.length > state.level,
      active_traits: activeTraits,
      total_candidates: scored.length,
      results: filtered,
    };
  }

  async function loadStaticDataBundle(cacheBust = false) {
    const suffix = cacheBust ? `?v=${Date.now()}` : "";
    const [champions, traits, items, compsRaw, augments, healthRaw] = await Promise.all([
      fetchJson(`./data/champions.json${suffix}`),
      fetchJson(`./data/traits.json${suffix}`),
      fetchJson(`./data/items.json${suffix}`),
      fetchJson(`./data/comps.json${suffix}`),
      fetchJson(`./data/augments.json${suffix}`).catch(() => []),
      fetchJson(`./data/health.json${suffix}`).catch(() => null),
    ]);

    const compsList = Array.isArray(compsRaw) ? compsRaw : Array.isArray(compsRaw?.comps) ? compsRaw.comps : [];
    const patch = (!Array.isArray(compsRaw) && compsRaw?.patch) || healthRaw?.patch || "19.1c";
    const updatedAt = (!Array.isArray(compsRaw) && compsRaw?.updated_at) || healthRaw?.updated_at || "";
    const sources =
      (healthRaw && healthRaw.sources) ||
      (!Array.isArray(compsRaw) && compsRaw?.sources) ||
      {};

    const health =
      healthRaw && typeof healthRaw === "object"
        ? { ...healthRaw, sources: healthRaw.sources || sources }
        : {
            ok: Boolean(Array.isArray(champions) && champions.length && compsList.length),
            set: (!Array.isArray(compsRaw) && compsRaw?.set) || 19,
            set_name: (!Array.isArray(compsRaw) && compsRaw?.set_name) || "Prismatic Tour",
            patch,
            updated_at: updatedAt,
            cache_ttl_seconds: 21600,
            using_snapshot: false,
            assets_verified: true,
            counts: {
              champions: Array.isArray(champions) ? champions.length : 0,
              traits: Array.isArray(traits) ? traits.length : 0,
              items: Array.isArray(items) ? items.length : 0,
              augments: Array.isArray(augments) ? augments.length : 0,
              comps: compsList.length,
            },
            sources,
          };

    return { health, champions, traits, items, comps: compsList, augments };
  }

  // API Calls
  async function fetchJson(url, options) {
    const res = await fetch(url, options);
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const body = await res.json();
        if (body?.detail) detail = String(body.detail);
      } catch {
        // Ignore JSON parse errors on non-JSON error pages
      }
      throw new Error(detail);
    }
    return res.json();
  }

  async function requestSuggest() {
    if (state.staticMode) {
      state.suggestResponse = computeStaticSuggest();
      state.lastError = null;
      renderErrorBanner();
      renderActiveTraits();
      renderHexBoard();
      renderCompsList();
      return;
    }

    if (suggestAbortController) {
      suggestAbortController.abort();
    }
    suggestAbortController = new AbortController();
    state.isSuggestLoading = true;

    try {
      const payload = {
        champions: getBoardChampIds(),
        items: Array.from(state.ownedItems),
        augments: Array.from(state.ownedAugments),
        level: state.level,
        min_match_score: state.minMatchScore,
      };
      const data = await fetchJson("/api/suggest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: suggestAbortController.signal,
      });
      state.suggestResponse = data;
      state.lastError = null;
      renderErrorBanner();
      renderActiveTraits();
      renderHexBoard();
      renderCompsList();
    } catch (err) {
      if (err.name === "AbortError") return;
      state.lastError = `Không thể cập nhật gợi ý đội hình: ${err.message}`;
      renderErrorBanner();
      renderCompsList();
    } finally {
      state.isSuggestLoading = false;
    }
  }

  function scheduleSuggest(immediate = false) {
    clearTimeout(suggestTimer);
    if (immediate) {
      requestSuggest();
    } else {
      suggestTimer = setTimeout(() => {
        requestSuggest();
      }, 110);
    }
  }

  async function loadInitialData() {
    state.isLoadingInitial = true;
    state.lastError = null;
    renderErrorBanner();
    renderChampionGrid();
    renderCompsList();

    try {
      let bundle;
      if (isStaticPagesHost()) {
        state.staticMode = true;
        bundle = await loadStaticDataBundle(false);
      } else {
        try {
          const [health, champions, traits, items, comps, augments] = await Promise.all([
            fetchJson("/api/health"),
            fetchJson("/api/champions"),
            fetchJson("/api/traits"),
            fetchJson("/api/items"),
            fetchJson("/api/comps"),
            fetchJson("/api/augments").catch(() => []),
          ]);
          state.staticMode = false;
          bundle = { health, champions, traits, items, comps, augments };
        } catch {
          state.staticMode = true;
          bundle = await loadStaticDataBundle(false);
        }
      }

      state.health = bundle.health;
      state.baseComps = Array.isArray(bundle.comps) ? bundle.comps : [];
      indexCatalog(bundle.champions, bundle.traits, bundle.items, bundle.augments, state.baseComps);
      state.isLoadingInitial = false;

      populateTraitFilter();
      renderHeaderHealth();
      renderChampionGrid();
      renderOwnedPickers();
      renderActiveTraits();
      renderHexBoard();

      await requestSuggest();
    } catch (err) {
      state.isLoadingInitial = false;
      state.lastError = `Không thể tải dữ liệu Set 19 từ máy chủ: ${err.message}`;
      renderHeaderHealth();
      renderErrorBanner();
      renderChampionGrid();
      renderCompsList();
    }
  }

  async function handleRefreshData() {
    dom.refreshBtn.disabled = true;
    dom.refreshBtn.textContent = "Đang làm mới…";
    try {
      if (state.staticMode) {
        const bundle = await loadStaticDataBundle(true);
        state.health = bundle.health;
        state.baseComps = Array.isArray(bundle.comps) ? bundle.comps : [];
        indexCatalog(bundle.champions, bundle.traits, bundle.items, bundle.augments, state.baseComps);
      } else {
        const health = await fetchJson("/api/refresh", { method: "POST" });
        state.health = health;
        const [comps, augments] = await Promise.all([
          fetchJson("/api/comps"),
          fetchJson("/api/augments").catch(() => state.augments),
        ]);
        state.baseComps = Array.isArray(comps) ? comps : [];
        indexCatalog(state.champions, state.traits, state.items, augments, state.baseComps);
      }
      state.lastError = null;
      renderHeaderHealth();
      renderOwnedPickers();
      renderErrorBanner();
      await requestSuggest();
    } catch (err) {
      state.lastError = `Làm mới dữ liệu thất bại: ${err.message}`;
      renderErrorBanner();
    } finally {
      dom.refreshBtn.disabled = false;
      dom.refreshBtn.textContent = "Làm mới dữ liệu";
    }
  }

  // State Mutations
  function onBoardChanged() {
    renderChampionGrid();
    renderActiveTraits();
    renderHexBoard();
    scheduleSuggest();
  }

  function setLevel(nextLevel) {
    const clamped = Math.min(10, Math.max(3, Number(nextLevel) || 7));
    if (clamped === state.level) return;
    state.level = clamped;
    dom.levelSelect.value = String(clamped);
    renderHexBoard();
    scheduleSuggest(true);
  }

  function setMinMatchScore(score) {
    state.minMatchScore = Number(score) || 0;
    for (const btn of dom.matchTabBtns) {
      btn.setAttribute("aria-selected", Number(btn.dataset.minMatch) === state.minMatchScore ? "true" : "false");
    }
    scheduleSuggest(true);
  }

  function togglePreviewComp(compId) {
    state.previewCompId = state.previewCompId === compId ? null : compId;
    renderHexBoard();
    renderCompsList();

    if (state.modalCompId === compId) {
      const active = state.previewCompId === compId;
      dom.modalPreviewBtn.textContent = active ? "Đang lắp thử · Tắt" : "Lắp thử";
      dom.modalPreviewBtn.setAttribute("aria-pressed", active ? "true" : "false");
    }

    if (state.previewCompId && window.innerWidth < 768) {
      switchMobileTab("panelBoard");
    }
  }

  function switchMobileTab(panelId) {
    state.activeMobileTab = panelId;
    for (const btn of dom.mobileTabBtns) {
      btn.setAttribute("aria-selected", btn.dataset.panel === panelId ? "true" : "false");
    }
    for (const [id, el] of Object.entries(dom.panels)) {
      el.classList.toggle("is-mobile-active", id === panelId);
    }
  }

  function autoArrangeBoard() {
    const units = getUniqueBoardChampIds().sort((a, b) => {
      const ca = resolveChamp(a);
      const cb = resolveChamp(b);
      const ra = classifyRole(ca);
      const rb = classifyRole(cb);
      if (ra !== rb) return ra - rb;
      return (cb?.cost || 1) - (ca?.cost || 1);
    });
    state.board.fill(null);
    state.selectedHex = null;
    for (const cid of units) {
      const slot = findOptimalEmptySlot(cid);
      if (slot !== -1) state.board[slot] = cid;
    }
    onBoardChanged();
  }

  // Pointer Events Drag & Drop (supports mouse + touch across Panel 1 <-> Panel 2)
  function startPointerTracking(e, champId, fromHex) {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (!resolveChamp(champId)) return;

    dragSession = {
      champId,
      fromHex,
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      active: false,
      ghostEl: null,
      hoveredCell: null,
    };
  }

  function updateDragGhostPosition(x, y) {
    if (!dragSession?.ghostEl) return;
    dragSession.ghostEl.style.left = `${x}px`;
    dragSession.ghostEl.style.top = `${y}px`;
  }

  function clearDropTarget() {
    if (dragSession?.hoveredCell) {
      dragSession.hoveredCell.classList.remove("is-drop-target");
      dragSession.hoveredCell = null;
    }
  }

  function endDragSession(e, committed) {
    if (!dragSession) return;
    const session = dragSession;
    dragSession = null;

    if (session.hoveredCell) {
      session.hoveredCell.classList.remove("is-drop-target");
    }
    if (session.ghostEl) {
      session.ghostEl.remove();
    }

    if (!session.active) return;

    suppressNextClickUntil = Date.now() + 80;

    if (committed && e) {
      const stack = document.elementsFromPoint(e.clientX, e.clientY);
      const hexCell = stack.find((el) => el.classList && el.classList.contains("hex-cell"));
      if (hexCell) {
        const toHex = Number(hexCell.dataset.hexIndex);
        if (Number.isInteger(toHex) && toHex >= 0 && toHex < BOARD_SIZE) {
          if (session.fromHex >= 0) {
            const temp = state.board[toHex];
            state.board[toHex] = session.champId;
            state.board[session.fromHex] = temp;
          } else {
            const existingIdx = state.board.indexOf(session.champId);
            if (existingIdx !== -1 && existingIdx !== toHex) {
              const temp = state.board[toHex];
              state.board[toHex] = session.champId;
              state.board[existingIdx] = temp;
            } else {
              state.board[toHex] = session.champId;
            }
          }
          state.selectedHex = null;
          onBoardChanged();
        }
      }
    }
  }

  window.addEventListener("pointermove", (e) => {
    if (!dragSession || e.pointerId !== dragSession.pointerId) return;

    if (!dragSession.active) {
      const dist = Math.hypot(e.clientX - dragSession.startX, e.clientY - dragSession.startY);
      if (dist < 6) return;

      dragSession.active = true;
      hideChampionTooltip();

      const champ = resolveChamp(dragSession.champId);
      const name = champDisplayName(champ);
      const ghost = document.createElement("div");
      ghost.className = `drag-ghost ${costClass(champ?.cost || 1)}`;
      ghost.innerHTML = `<img src="${escapeHtml(safeIconUrl(champ?.icon_url, name))}" alt="" width="56" height="56" loading="lazy" draggable="false">`;
      document.body.appendChild(ghost);
      dragSession.ghostEl = ghost;
    }

    updateDragGhostPosition(e.clientX, e.clientY);
    const stack = document.elementsFromPoint(e.clientX, e.clientY);
    const cell = stack.find((el) => el.classList && el.classList.contains("hex-cell")) || null;
    if (cell !== dragSession.hoveredCell) {
      clearDropTarget();
      if (cell) {
        cell.classList.add("is-drop-target");
        dragSession.hoveredCell = cell;
      }
    }
  });

  window.addEventListener("pointerup", (e) => {
    if (dragSession && e.pointerId === dragSession.pointerId) {
      endDragSession(e, true);
    }
  });

  window.addEventListener("pointercancel", (e) => {
    if (dragSession && e.pointerId === dragSession.pointerId) {
      endDragSession(e, false);
    }
  });

  // Event Bindings
  dom.healthBtn.addEventListener("click", () => {
    const nextHidden = !dom.healthPopover.hidden;
    dom.healthPopover.hidden = nextHidden;
    dom.healthBtn.setAttribute("aria-expanded", nextHidden ? "false" : "true");
  });

  dom.closeHealthBtn.addEventListener("click", () => {
    dom.healthPopover.hidden = true;
    dom.healthBtn.setAttribute("aria-expanded", "false");
    dom.healthBtn.focus();
  });

  document.addEventListener("click", (e) => {
    if (
      !dom.healthPopover.hidden &&
      !dom.healthPopover.contains(e.target) &&
      !dom.healthBtn.contains(e.target)
    ) {
      dom.healthPopover.hidden = true;
      dom.healthBtn.setAttribute("aria-expanded", "false");
    }
  });

  dom.refreshBtn.addEventListener("click", handleRefreshData);
  dom.retryBtn.addEventListener("click", loadInitialData);

  for (const btn of dom.mobileTabBtns) {
    btn.addEventListener("click", () => switchMobileTab(btn.dataset.panel));
  }

  dom.champSearch.addEventListener("input", () => {
    state.searchQuery = dom.champSearch.value;
    dom.clearSearchBtn.hidden = !state.searchQuery;
    renderChampionGrid();
  });

  dom.clearSearchBtn.addEventListener("click", () => {
    state.searchQuery = "";
    dom.champSearch.value = "";
    dom.clearSearchBtn.hidden = true;
    dom.champSearch.focus();
    renderChampionGrid();
  });

  for (const btn of dom.costChipBtns) {
    btn.addEventListener("click", () => {
      state.costFilter = btn.dataset.cost || "all";
      for (const b of dom.costChipBtns) {
        b.setAttribute("aria-pressed", b === btn ? "true" : "false");
      }
      renderChampionGrid();
    });
  }

  dom.traitFilter.addEventListener("change", () => {
    state.traitFilter = dom.traitFilter.value || "all";
    renderChampionGrid();
  });

  // Champion grid pointerdown, click, hover/focus tooltip
  dom.championGrid.addEventListener("pointerdown", (e) => {
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (!card) return;
    startPointerTracking(e, card.dataset.champId, -1);
  });

  dom.championGrid.addEventListener("click", (e) => {
    if (Date.now() < suppressNextClickUntil) return;
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (!card) return;
    const cid = card.dataset.champId;
    const existingIdx = state.board.indexOf(cid);
    if (existingIdx !== -1) {
      state.board[existingIdx] = null;
      onBoardChanged();
      return;
    }
    const slot = findOptimalEmptySlot(cid);
    if (slot !== -1) {
      state.board[slot] = cid;
      onBoardChanged();
    }
  });

  dom.championGrid.addEventListener("mouseover", (e) => {
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (card) showChampionTooltip(card.dataset.champId, card);
  });

  dom.championGrid.addEventListener("mouseout", (e) => {
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (card && !card.contains(e.relatedTarget)) hideChampionTooltip();
  });

  dom.championGrid.addEventListener("focusin", (e) => {
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (card) showChampionTooltip(card.dataset.champId, card);
  });

  dom.championGrid.addEventListener("focusout", (e) => {
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (card && !card.contains(e.relatedTarget)) hideChampionTooltip();
  });

  // Collapsible Owned Items & Augments
  dom.ownedToggle.addEventListener("click", () => {
    const isExpanded = dom.ownedToggle.getAttribute("aria-expanded") === "true";
    dom.ownedToggle.setAttribute("aria-expanded", isExpanded ? "false" : "true");
    dom.ownedDrawer.hidden = isExpanded;
  });

  dom.itemSearch.addEventListener("input", () => {
    state.itemQuery = dom.itemSearch.value;
    renderOwnedPickers();
  });

  dom.augmentSearch.addEventListener("input", () => {
    state.augmentQuery = dom.augmentSearch.value;
    renderOwnedPickers();
  });

  dom.itemsPicker.addEventListener("click", (e) => {
    const btn = e.target.closest(".item-pick-btn[data-item-id]");
    if (!btn) return;
    const iid = btn.dataset.itemId;
    if (state.ownedItems.has(iid)) state.ownedItems.delete(iid);
    else state.ownedItems.add(iid);
    renderOwnedPickers();
    scheduleSuggest();
  });

  dom.augmentsPicker.addEventListener("click", (e) => {
    const btn = e.target.closest(".augment-pick-btn[data-augment]");
    if (!btn) return;
    const aug = btn.dataset.augment;
    if (state.ownedAugments.has(aug)) {
      state.ownedAugments.delete(aug);
    } else if (state.ownedAugments.size < MAX_AUGMENTS) {
      state.ownedAugments.add(aug);
    }
    renderOwnedPickers();
    scheduleSuggest();
  });

  dom.clearOwnedBtn.addEventListener("click", () => {
    state.ownedItems.clear();
    state.ownedAugments.clear();
    renderOwnedPickers();
    scheduleSuggest(true);
  });

  // Board controls & Hex Grid interactions
  dom.levelSelect.addEventListener("change", () => setLevel(dom.levelSelect.value));
  dom.levelDownBtn.addEventListener("click", () => setLevel(state.level - 1));
  dom.levelUpBtn.addEventListener("click", () => setLevel(state.level + 1));
  dom.autoPositionBtn.addEventListener("click", autoArrangeBoard);
  dom.clearBoardBtn.addEventListener("click", () => {
    state.board.fill(null);
    state.selectedHex = null;
    onBoardChanged();
  });
  dom.clearPreviewBtn.addEventListener("click", () => {
    state.previewCompId = null;
    renderHexBoard();
    renderCompsList();
  });

  dom.hexBoard.addEventListener("pointerdown", (e) => {
    if (e.target.closest(".hex-remove-btn")) return;
    const unitBtn = e.target.closest(".hex-unit-btn[data-hex-index]");
    if (!unitBtn) return;
    startPointerTracking(e, unitBtn.dataset.champId, Number(unitBtn.dataset.hexIndex));
  });

  dom.hexBoard.addEventListener("click", (e) => {
    if (Date.now() < suppressNextClickUntil) return;

    const removeBtn = e.target.closest(".hex-remove-btn[data-remove-hex]");
    if (removeBtn) {
      const idx = Number(removeBtn.dataset.removeHex);
      state.board[idx] = null;
      if (state.selectedHex === idx) state.selectedHex = null;
      onBoardChanged();
      return;
    }

    const slotEl = e.target.closest("[data-hex-index]");
    if (!slotEl) return;
    const idx = Number(slotEl.dataset.hexIndex);

    if (state.selectedHex === null) {
      if (state.board[idx]) {
        state.selectedHex = idx;
        renderHexBoard();
      }
      return;
    }

    if (state.selectedHex === idx) {
      state.selectedHex = null;
      renderHexBoard();
      return;
    }

    const temp = state.board[idx];
    state.board[idx] = state.board[state.selectedHex];
    state.board[state.selectedHex] = temp;
    state.selectedHex = null;
    onBoardChanged();
  });

  dom.hexBoard.addEventListener("keydown", (e) => {
    const target = e.target.closest("[data-hex-index]");
    if (!target) return;
    const idx = Number(target.dataset.hexIndex);
    const r = Math.floor(idx / BOARD_COLS);
    const c = idx % BOARD_COLS;

    let nextIdx = null;
    if (e.key === "ArrowRight") nextIdx = r * BOARD_COLS + Math.min(BOARD_COLS - 1, c + 1);
    else if (e.key === "ArrowLeft") nextIdx = r * BOARD_COLS + Math.max(0, c - 1);
    else if (e.key === "ArrowDown") nextIdx = Math.min(BOARD_ROWS - 1, r + 1) * BOARD_COLS + c;
    else if (e.key === "ArrowUp") nextIdx = Math.max(0, r - 1) * BOARD_COLS + c;
    else if (e.key === "Delete" || e.key === "Backspace") {
      if (state.board[idx]) {
        e.preventDefault();
        state.board[idx] = null;
        if (state.selectedHex === idx) state.selectedHex = null;
        onBoardChanged();
        const refocus = dom.hexBoard.querySelector(`.hex-cell[data-hex-index="${idx}"] button`);
        if (refocus) refocus.focus();
      }
      return;
    } else if (e.key === "Escape" && state.selectedHex !== null) {
      e.preventDefault();
      state.selectedHex = null;
      renderHexBoard();
      return;
    }

    if (nextIdx !== null) {
      e.preventDefault();
      const nextBtn = dom.hexBoard.querySelector(`.hex-cell[data-hex-index="${nextIdx}"] button`);
      if (nextBtn) nextBtn.focus();
    }
  });

  dom.hexBoard.addEventListener("mouseover", (e) => {
    const unitBtn = e.target.closest(".hex-unit-btn[data-champ-id]");
    if (unitBtn) showChampionTooltip(unitBtn.dataset.champId, unitBtn);
  });

  dom.hexBoard.addEventListener("mouseout", (e) => {
    const unitBtn = e.target.closest(".hex-unit-btn[data-champ-id]");
    if (unitBtn && !unitBtn.contains(e.relatedTarget)) hideChampionTooltip();
  });

  // Panel 3: Match tabs & comp cards actions
  for (const btn of dom.matchTabBtns) {
    btn.addEventListener("click", () => setMinMatchScore(btn.dataset.minMatch));
  }

  dom.compsList.addEventListener("click", (e) => {
    const previewBtn = e.target.closest("[data-preview-comp]");
    if (previewBtn) {
      togglePreviewComp(previewBtn.dataset.previewComp);
      return;
    }
    const detailBtn = e.target.closest("[data-detail-comp]");
    if (detailBtn) {
      openCompModal(detailBtn.dataset.detailComp, detailBtn);
    }
  });

  // Modal controls & focus trap
  dom.closeModalBtn.addEventListener("click", closeCompModal);
  dom.modalPreviewBtn.addEventListener("click", () => {
    if (state.modalCompId) togglePreviewComp(state.modalCompId);
  });

  dom.compModal.addEventListener("click", (e) => {
    if (e.target === dom.compModal) closeCompModal();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      hideChampionTooltip();
      if (!dom.healthPopover.hidden) {
        dom.healthPopover.hidden = true;
        dom.healthBtn.setAttribute("aria-expanded", "false");
        dom.healthBtn.focus();
      }
      if (!dom.compModal.hidden) {
        closeCompModal();
      }
      return;
    }

    if (e.key === "Tab" && !dom.compModal.hidden) {
      const focusables = Array.from(
        dom.compModal.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')
      ).filter((el) => !el.disabled && el.offsetParent !== null);
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  });

  // Player Profile Lookup, History & AI/Statistical Coach
  const STATIC_REGION_TO_MT = {
    vn: "VN2",
    sg: "SG2",
    tw: "TW2",
    ph: "PH2",
    th: "TH2",
    kr: "KR",
    na: "NA1",
    euw: "EUW1",
    eune: "EUN1",
    jp: "JP1",
    oce: "OC1",
  };

  function parseRiotIdClient(raw) {
    const cleaned = String(raw || "").trim();
    if (!cleaned.includes("#")) {
      throw new Error("Riot ID phải có định dạng Tên#Tag (ví dụ: baokho#2811).");
    }
    const parts = cleaned.split("#");
    if (parts.length !== 2) {
      throw new Error("Riot ID chỉ được chứa duy nhất một dấu '#'.");
    }
    const name = parts[0].trim();
    const tag = parts[1].trim();
    if (!name || name.length > 32 || !tag || tag.length > 10 || /\s/.test(tag)) {
      throw new Error("Riot ID không hợp lệ (ví dụ hợp lệ: baokho#2811).");
    }
    return { name, tag };
  }

  async function fetchStaticPlayerFromMetaTFT(name, tag, region, forceRefresh = false) {
    const regionsToTry = region === "auto" ? ["vn", "sg", "kr", "na", "euw", "tw", "jp", "oce"] : [region];
    const qName = encodeURIComponent(name);
    const qTag = encodeURIComponent(tag);

    for (const reg of regionsToTry) {
      const server = STATIC_REGION_TO_MT[reg] || "VN2";
      const lookupUrl = `https://api.metatft.com/public/profile/lookup_by_riotid/${server}/${qName}/${qTag}?source=full_profile&tft_set=TFTSet19`;
      const refreshUrl = `https://api.metatft.com/public/profile/refresh_by_riotid/${server}/${qName}/${qTag}`;
      if (forceRefresh) {
        await fetch(refreshUrl).catch(() => null);
        await new Promise((res) => setTimeout(res, 1100));
      }
      for (let attempt = 0; attempt < 2; attempt += 1) {
        const resp = await fetch(lookupUrl);
        if (resp.ok) {
          const data = await resp.json();
          if (data && data.summoner) {
            return buildStaticPlayerAnalysis(data, reg, name, tag);
          }
        }
        if (resp.status === 404 && attempt === 0) {
          await fetch(refreshUrl).catch(() => null);
          await new Promise((res) => setTimeout(res, 1400));
          continue;
        }
        break;
      }
    }
    throw new Error(`Không tìm thấy tài khoản Riot ID '${name}#${tag}'.`);
  }

  function buildStaticPlayerAnalysis(mtData, region, fallbackName, fallbackTag) {
    const summoner = mtData.summoner || {};
    const riotIdRaw = String(summoner.riot_id || `${fallbackName}#${fallbackTag}`);
    const [gName, gTag] = riotIdRaw.includes("#") ? riotIdRaw.split("#", 2) : [fallbackName, fallbackTag];
    const ranked = mtData.ranked || {};
    const seasonStats = (mtData.ranked_season_stats && mtData.ranked_season_stats["1100"]) || {};
    const placements = Array.isArray(seasonStats.placements) && seasonStats.placements.length === 8 ? seasonStats.placements : [];
    const totalGames = Number(seasonStats.total || ranked.num_games || 0);

    const matches = (mtData.matches || [])
      .filter((m) => !m.tft_set || m.tft_set === "TFTSet19")
      .slice(0, 20)
      .map((m) => {
        const summary = m.summary || {};
        const units = (summary.units || []).map((u) => {
          const champ = resolveChamp(u.character_id);
          const itemIds = [];
          const itemNames = [];
          const itemIcons = [];
          for (const rawIt of u.itemNames || []) {
            const it = resolveItem(rawIt);
            itemIds.push(it ? it.id : rawIt);
            itemNames.push(it ? itemDisplayName(it) : rawIt);
            itemIcons.push(it ? it.icon_url : "");
          }
          return {
            id: champ ? champ.id : u.character_id,
            name: champ ? champDisplayName(champ) : u.character_id,
            cost: champ ? champ.cost : 1,
            star: Math.min(3, Math.max(1, Number(u.tier || 1))),
            icon_url: champ ? champ.icon_url : "",
            items: itemIds,
            item_names: itemNames,
            item_icons: itemIcons,
          };
        });
        const unitSet = new Set(units.map((u) => u.id));
        let matchedComp = null;
        let bestOverlap = 0;
        for (const c of state.baseComps) {
          const cSet = new Set((c.champions || []).map((cid) => resolveChamp(cid)?.id || cid));
          const hits = Array.from(unitSet).filter((id) => cSet.has(id)).length;
          const jaccard = cSet.size ? hits / new Set([...unitSet, ...cSet]).size : 0;
          if (jaccard > bestOverlap) {
            bestOverlap = jaccard;
            matchedComp = c;
          }
        }
        return {
          id: m.riot_match_id || String(m.match_timestamp || ""),
          played_at: m.match_timestamp ? new Date(m.match_timestamp).toISOString() : "",
          placement: Number(m.placement || 8),
          level: Number(summary.level || 7),
          last_round: Number(summary.last_round || 0),
          gold_left: 0,
          damage_dealt: Number(summary.total_damage_to_players || 0),
          duration_seconds: Math.round(Number(m.game_duration || summary.time_eliminated || 0)),
          queue_name: m.queue_id === 1100 ? "Xếp hạng" : "Đấu thường",
          patch: m.patch || "19.1c",
          matched_comp_id: bestOverlap >= 0.35 && matchedComp ? matchedComp.id : null,
          matched_comp_name: bestOverlap >= 0.35 && matchedComp ? matchedComp.name : null,
          bis_alignment: null,
          units,
          traits: [],
          augments: (summary.augments || []).map((a) => String(a)),
        };
      });

    let winRate = 0;
    let top4Rate = 0;
    let bot2Rate = 0;
    let avgPlace = 0;
    if (totalGames > 0 && placements.length === 8) {
      winRate = Math.round((placements[0] / totalGames) * 1000) / 10;
      top4Rate = Math.round(((placements[0] + placements[1] + placements[2] + placements[3]) / totalGames) * 1000) / 10;
      bot2Rate = Math.round(((placements[6] + placements[7]) / totalGames) * 1000) / 10;
      avgPlace = Math.round((placements.reduce((s, c, i) => s + (i + 1) * c, 0) / totalGames) * 100) / 100;
    } else if (matches.length) {
      winRate = Math.round((matches.filter((m) => m.placement === 1).length / matches.length) * 1000) / 10;
      top4Rate = Math.round((matches.filter((m) => m.placement <= 4).length / matches.length) * 1000) / 10;
      bot2Rate = Math.round((matches.filter((m) => m.placement >= 7).length / matches.length) * 1000) / 10;
      avgPlace = Math.round((matches.reduce((s, m) => s + m.placement, 0) / matches.length) * 100) / 100;
    }

    const ranks = [];
    if (ranked.rating_text || totalGames > 0) {
      const rm = String(ranked.rating_text || "").match(/^([A-Z]+)(?:\s+(I|II|III|IV))?(?:\s+(-?\d+)\s*LP)?/);
      ranks.push({
        queue_type: "RANKED_TFT",
        queue_label: "Xếp hạng Đơn/Đôi",
        tier: rm ? rm[1] : null,
        division: rm ? rm[2] || null : null,
        lp: rm && rm[3] ? Number(rm[3]) : 0,
        games: totalGames,
        top4_count: placements.length === 8 ? placements[0] + placements[1] + placements[2] + placements[3] : 0,
        win_count: placements.length === 8 ? placements[0] : 0,
        win_rate: winRate,
        top4_rate: top4Rate,
        avg_placement: avgPlace || null,
        rank_position: null,
        peak_rating: ranked.peak_rating || null,
      });
    }

    const avgLevel = matches.length
      ? Math.round((matches.reduce((s, m) => s + m.level, 0) / matches.length) * 10) / 10
      : 0;
    const isFresh = totalGames === 0 && !matches.length;
    const starterComps = state.baseComps
      .slice()
      .sort((a, b) => (b.top4_rate || 50) - (a.top4_rate || 50) || b.win_rate - a.win_rate)
      .slice(0, 4)
      .map((c, idx) => ({
        category: isFresh ? "starter" : idx < 2 ? "comfort" : "remedy",
        category_label: isFresh ? "Khuyên dùng khởi đầu" : idx < 2 ? "Đội hình Tủ leo rank" : "Ổn định Top 4",
        fit_score: Math.round(Math.min(98, 68 + c.win_rate * 1.3) * 10) / 10,
        rationale: `Tier ${c.tier} · Win Rate ${formatPercent(c.win_rate, 1)} · Hạng TB ${formatNumber(c.avg_placement, 2)}.`,
        comp: c,
      }));

    const tips = isFresh
      ? [
          {
            severity: "info",
            category: "Nhịp lên cấp",
            title: "Giữ mốc kinh tế chuẩn Set 19",
            metric: "Cấp 4 (2-1) → Cấp 6 (3-2) → Cấp 8 (4-2)",
            advice: "Tích 50 vàng ở Stage 3 để giữ lợi tức tối đa trước khi hoàn thiện đội hình ở vòng 4-2.",
          },
          {
            severity: "strength",
            category: "Trang bị",
            title: "Ghép đồ sớm giữ máu",
            metric: "1 đồ Thủ + 1 đồ Sát thương",
            advice: "Ưu tiên ghép trang bị đa dụng sớm cho tướng 2 sao giữ hộ để bảo toàn lượng máu.",
          },
        ]
      : [
          {
            severity: top4Rate >= 50 ? "strength" : "warning",
            category: "Ổn định Top 4",
            title: top4Rate >= 50 ? "Tỷ lệ vào Top 4 tốt" : "Cần cải thiện giữ máu Stage 3–4",
            metric: `Top 4 ${top4Rate}% · Hạng TB ${avgPlace}`,
            advice: top4Rate >= 50
              ? "Duy trì khả năng giữ máu và ưu tiên nâng cấp lên Level 8/9 để tăng tỷ lệ Top 1."
              : "Chú ý roll nhẹ ở 3-2 (Lv 6) hoặc 4-1 (Lv 7) để ổn định hàng thủ 2 sao.",
          },
        ];

    return {
      found: true,
      riot_id: `${gName}#${gTag}`,
      game_name: gName,
      tag_line: gTag,
      region,
      summoner_level: Number(summoner.summoner_level || 1),
      profile_icon_id: Number(summoner.profile_icon_id || 29),
      updated_at: new Date().toISOString(),
      sources_used: ["metatft"],
      ranks,
      previous_seasons: [],
      stats_summary: {
        games: totalGames,
        recent_games_analyzed: matches.length,
        win_rate: winRate,
        top4_rate: top4Rate,
        bot2_rate: bot2Rate,
        avg_placement: avgPlace,
        avg_level: avgLevel,
        avg_bis_alignment: 0,
        placements,
      },
      playstyle_tag: isFresh ? "Tài khoản mới / Chưa có trận Mùa 19" : avgLevel >= 8.2 ? "Fast 8/9 Linh Hoạt" : "Cân Bằng Đa Dạng",
      playstyle_summary: isFresh
        ? `Đã xác thực tài khoản ${gName}#${gTag} tại máy chủ ${region.toUpperCase()} (Cấp ${summoner.summoner_level || 1}). Tài khoản hiện chưa có trận Mùa 19.`
        : `${gName}#${gTag} (${region.toUpperCase()}) có ${totalGames} trận Mùa 19 · Top 4 ${top4Rate}% · Win Rate ${winRate}%.`,
      playstyle_metrics: [
        { key: "win_conversion", label: "Chốt Top 1", score: isFresh ? 50 : Math.min(100, Math.round(winRate * 4.5)), benchmark: `${winRate}%`, summary: "" },
        { key: "top4_stability", label: "Giữ Top 4", score: isFresh ? 50 : Math.min(100, Math.round(top4Rate * 1.3)), benchmark: `${top4Rate}%`, summary: "" },
        { key: "econ_tempo", label: "Nhịp cấp độ", score: isFresh ? 50 : Math.min(100, Math.round(avgLevel * 10)), benchmark: `Lv ${avgLevel || "—"}`, summary: "" },
      ],
      coaching_tips: tips,
      recommended_comps: starterComps,
      matches,
      coach_method: "Phân tích định lượng phía trình duyệt (MetaTFT Profile API)",
    };
  }

  function renderPlayerCoach() {
    if (!dom.playerCoachSection) return;
    if (!state.isPlayerLoading && !state.playerError && !state.playerAnalysis) {
      dom.playerCoachSection.hidden = true;
      return;
    }

    dom.playerCoachSection.hidden = false;

    if (state.isPlayerLoading) {
      dom.playerIdentity.innerHTML = `
        <div class="player-avatar-badge">…</div>
        <div>
          <h2 class="player-id-title">Đang phân tích ${escapeHtml(state.lastSearchedRiotId)}…</h2>
          <p class="player-id-sub">Đang đối chiếu hồ sơ & lịch sử đấu Mùa 19 từ OP.GG và MetaTFT…</p>
        </div>
      `;
      dom.playerCoachStatus.className = "player-coach-status";
      dom.playerCoachStatus.textContent = "Đang tải dữ liệu tài khoản và tính toán gợi ý cải thiện…";
      dom.playerCoachStatus.hidden = false;
      dom.playerCoachBody.hidden = true;
      return;
    }

    if (state.playerError) {
      dom.playerIdentity.innerHTML = `
        <div class="player-avatar-badge">!</div>
        <div>
          <h2 class="player-id-title">Không thể tra cứu ${escapeHtml(state.lastSearchedRiotId || "Riot ID")}</h2>
          <p class="player-id-sub">Kiểm tra lại định dạng Tên#Tag (vd: baokho#2811) hoặc thử chọn khu vực Tự động.</p>
        </div>
      `;
      dom.playerCoachStatus.className = "player-coach-status is-error";
      dom.playerCoachStatus.textContent = state.playerError;
      dom.playerCoachStatus.hidden = false;
      dom.playerCoachBody.hidden = true;
      return;
    }

    const p = state.playerAnalysis;
    if (!p) return;

    dom.playerCoachStatus.hidden = true;
    dom.playerCoachBody.hidden = false;

    const initials = (p.game_name || "TT").slice(0, 2).toUpperCase();
    const sourcesLabel = (p.sources_used || []).join(" + ").toUpperCase() || "API";
    dom.playerIdentity.innerHTML = `
      <div class="player-avatar-badge" aria-hidden="true">${escapeHtml(initials)}</div>
      <div>
        <h2 class="player-id-title">
          <span>${escapeHtml(p.riot_id)}</span>
          <span class="player-tag-pill">${escapeHtml(p.region.toUpperCase())} · Lv.${escapeHtml(p.summoner_level)}</span>
          <span class="player-tag-pill">${escapeHtml(p.playstyle_tag)}</span>
        </h2>
        <p class="player-id-sub">${escapeHtml(p.playstyle_summary)}</p>
        <p class="player-id-sub">Nguồn: ${escapeHtml(sourcesLabel)} · Phương pháp: ${escapeHtml(p.coach_method)}</p>
      </div>
    `;

    // 1. Ranks & Placement Distribution
    const primaryRank = (p.ranks || [])[0] || null;
    const sum = p.stats_summary || {};
    const placements = Array.isArray(sum.placements) && sum.placements.length === 8 ? sum.placements : [0, 0, 0, 0, 0, 0, 0, 0];
    const maxHist = Math.max(1, ...placements);
    const rankTitle = primaryRank && primaryRank.tier
      ? `${primaryRank.tier}${primaryRank.division ? " " + primaryRank.division : ""} · ${primaryRank.lp} LP`
      : "Chưa xếp hạng (Unranked)";
    const rankMeta = primaryRank && primaryRank.games > 0
      ? `${primaryRank.games} trận · Top 4 ${formatPercent(primaryRank.top4_rate, 1)} · Win ${formatPercent(primaryRank.win_rate, 1)}`
      : `0 trận Xếp hạng Mùa 19`;

    const histHtml = placements
      .map((cnt, idx) => {
        const pct = Math.round((cnt / maxHist) * 100);
        const cls = idx === 0 ? "hist-col is-win" : idx < 4 ? "hist-col is-top4" : "hist-col";
        return `
          <div class="${cls}" title="Hạng ${idx + 1}: ${cnt} trận">
            <span>${cnt}</span>
            <div class="hist-bar-track"><div class="hist-bar-fill" style="height:${pct}%"></div></div>
            <span>#${idx + 1}</span>
          </div>
        `;
      })
      .join("");

    dom.playerRanksCard.innerHTML = `
      <h3 class="coach-card-title">
        <span>Hạng &amp; Thống kê Mùa 19</span>
        <span class="panel-meta">${escapeHtml(sum.games || 0)} trận</span>
      </h3>
      <div class="rank-summary-box">
        <div>
          <div class="rank-tier-main">${escapeHtml(rankTitle)}</div>
          <div class="rank-sub-meta">${escapeHtml(rankMeta)}</div>
        </div>
        ${primaryRank?.rank_position ? `<span class="player-tag-pill">Top #${escapeHtml(primaryRank.rank_position)}</span>` : ""}
      </div>
      <div class="comp-stats">
        <div class="stat-cell"><span class="stat-label">Win Rate</span><span class="stat-value is-winrate">${formatPercent(sum.win_rate, 1)}</span></div>
        <div class="stat-cell"><span class="stat-label">Top 4</span><span class="stat-value">${formatPercent(sum.top4_rate, 1)}</span></div>
        <div class="stat-cell"><span class="stat-label">Hạng TB</span><span class="stat-value">${sum.games ? formatNumber(sum.avg_placement, 2) : "—"}</span></div>
        <div class="stat-cell"><span class="stat-label">Cấp TB</span><span class="stat-value">${sum.avg_level ? formatNumber(sum.avg_level, 1) : "—"}</span></div>
      </div>
      <div class="placement-hist" aria-label="Biểu đồ phân bố thứ hạng từ 1 đến 8">${histHtml}</div>
    `;

    // 2. 5-axis Playstyle Metrics
    const metricsHtml = (p.playstyle_metrics || [])
      .map((m) => {
        const sc = Math.max(0, Math.min(100, Number(m.score) || 0));
        const cls = sc >= 65 ? "is-high" : sc >= 45 ? "is-mid" : "is-low";
        return `
          <div class="metric-row" title="${escapeHtml(m.summary || "")}">
            <div class="metric-row-head">
              <strong>${escapeHtml(m.label)} (${Math.round(sc)}/100)</strong>
              <span>${escapeHtml(m.benchmark)}</span>
            </div>
            <div class="metric-bar-track"><div class="metric-bar-fill ${cls}" style="width:${sc}%"></div></div>
          </div>
        `;
      })
      .join("");
    dom.playerMetricsCard.innerHTML = `
      <h3 class="coach-card-title"><span>Chỉ số Lối chơi (AI Coach)</span></h3>
      ${metricsHtml}
    `;

    // 3. Coaching Tips
    const tipsHtml = (p.coaching_tips || [])
      .map(
        (tip) => `
        <div class="coach-tip-item sev-${escapeHtml(tip.severity)}">
          <div class="coach-tip-head">
            <span>${escapeHtml(tip.title)}</span>
            <span class="coach-tip-metric">${escapeHtml(tip.metric)}</span>
          </div>
          <p class="coach-tip-advice">${escapeHtml(tip.advice)}</p>
        </div>
      `
      )
      .join("");
    dom.playerTipsCard.innerHTML = `
      <h3 class="coach-card-title">
        <span>Gợi ý cải thiện cụ thể</span>
        <span class="panel-meta">${(p.coaching_tips || []).length} nhận xét</span>
      </h3>
      ${tipsHtml}
    `;

    // 4. Personalized Comps Recommendations
    const recsHtml = (p.recommended_comps || [])
      .map((rec) => {
        const comp = rec.comp;
        return `
          <div class="player-rec-item">
            <div class="player-rec-top">
              <div class="comp-title-wrap">
                <span class="tier-badge ${tierClass(comp.tier)}">${escapeHtml(comp.tier)}</span>
                <strong>${escapeHtml(comp.name)}</strong>
              </div>
              <span class="rec-cat-pill">${escapeHtml(rec.category_label)} · ${Math.round(rec.fit_score)}%</span>
            </div>
            <p class="rec-rationale">${escapeHtml(rec.rationale)}</p>
            <div class="comp-actions">
              <button
                type="button"
                class="btn btn-sm"
                data-coach-preview="${escapeHtml(comp.id)}"
                aria-label="Lắp thử đội hình ${escapeHtml(comp.name)} lên bàn cờ"
              >
                Lắp thử lên bàn cờ
              </button>
              <button
                type="button"
                class="btn btn-sm btn-primary"
                data-coach-detail="${escapeHtml(comp.id)}"
                aria-label="Xem chi tiết đội hình ${escapeHtml(comp.name)}"
              >
                Xem chi tiết
              </button>
            </div>
          </div>
        `;
      })
      .join("");
    dom.playerRecsCard.innerHTML = `
      <h3 class="coach-card-title"><span>Đội hình phù hợp nhất</span></h3>
      ${recsHtml || '<div class="empty-state"><span>Chưa có đề xuất đội hình.</span></div>'}
    `;

    // 5. Match History
    const matches = p.matches || [];
    const matchesHtml = matches.length
      ? matches
          .map((m, idx) => {
            const pCls = m.placement === 1 ? "is-win" : m.placement <= 4 ? "is-top4" : "";
            const unitsStrip = (m.units || [])
              .map((u) => {
                const cIcon = safeIconUrl(u.icon_url, u.name);
                const itemsHtml = (u.item_icons || [])
                  .slice(0, 3)
                  .map((icon, iIdx) => {
                    const iName = (u.item_names && u.item_names[iIdx]) || "Trang bị";
                    return `
                      <img
                        src="${escapeHtml(safeIconUrl(icon, iName))}"
                        alt="${escapeHtml(iName)}"
                        title="${escapeHtml(iName)}"
                        width="12"
                        height="12"
                        loading="lazy"
                        draggable="false"
                        data-fallback="${escapeHtml(iName)}"
                      >
                    `;
                  })
                  .join("");
                return `
                  <div class="match-unit-chip" title="${escapeHtml(u.name)} (${u.star}★)">
                    <div class="match-unit-avatar ${costClass(u.cost)}">
                      <img
                        src="${escapeHtml(cIcon)}"
                        alt="${escapeHtml(u.name)}"
                        width="34"
                        height="34"
                        loading="lazy"
                        draggable="false"
                        data-fallback="${escapeHtml(u.name)}"
                      >
                      <span class="match-unit-star">${escapeHtml(u.star)}★</span>
                    </div>
                    ${itemsHtml ? `<div class="match-unit-items">${itemsHtml}</div>` : ""}
                  </div>
                `;
              })
              .join("");

            return `
              <div class="match-row">
                <div class="match-row-head">
                  <div class="comp-title-wrap">
                    <span class="match-place-pill ${pCls}">Top #${escapeHtml(m.placement)}</span>
                    <span class="match-meta-text">Lv.${escapeHtml(m.level)} · ${escapeHtml(m.queue_name)}</span>
                    ${m.matched_comp_name ? `<span class="patch-pill">${escapeHtml(m.matched_comp_name)}</span>` : ""}
                    ${m.bis_alignment != null ? `<span class="match-meta-text">BIS ${Math.round(m.bis_alignment)}%</span>` : ""}
                  </div>
                  <button
                    type="button"
                    class="btn btn-sm"
                    data-load-match="${idx}"
                    aria-label="Đưa đội hình trận hạng ${escapeHtml(m.placement)} lên bàn cờ 4x7"
                  >
                    Đưa lên bàn cờ
                  </button>
                </div>
                <div class="match-units-strip">${unitsStrip}</div>
              </div>
            `;
          })
          .join("")
      : `<div class="empty-state"><span>Tài khoản ${escapeHtml(p.riot_id)} chưa có trận Đấu Trường Chân Lý Mùa 19 nào. Hãy chọn một đội hình ở cột giữa để Lắp thử lên bàn cờ 4×7!</span></div>`;

    dom.playerMatchesCard.innerHTML = `
      <h3 class="coach-card-title">
        <span>Lịch sử đấu Mùa 19</span>
        <span class="panel-meta">${matches.length} trận gần nhất</span>
      </h3>
      <div class="player-matches-list">${matchesHtml}</div>
    `;
  }

  async function handlePlayerLookup(forceRefresh = false) {
    const rawId = dom.riotIdInput ? dom.riotIdInput.value : "";
    const region = dom.playerRegion ? dom.playerRegion.value : "vn";
    let parsed;
    try {
      parsed = parseRiotIdClient(rawId);
    } catch (err) {
      state.lastSearchedRiotId = rawId.trim();
      state.playerError = err.message;
      state.isPlayerLoading = false;
      renderPlayerCoach();
      return;
    }

    const formattedId = `${parsed.name}#${parsed.tag}`;
    state.lastSearchedRiotId = formattedId;
    state.lastSearchedRegion = region;
    state.isPlayerLoading = true;
    state.playerError = null;
    if (dom.analyzePlayerBtn) dom.analyzePlayerBtn.disabled = true;
    if (dom.refreshPlayerBtn) dom.refreshPlayerBtn.disabled = true;
    renderPlayerCoach();

    try {
      let result;
      if (state.staticMode) {
        result = await fetchStaticPlayerFromMetaTFT(parsed.name, parsed.tag, region, forceRefresh);
      } else {
        const params = new URLSearchParams({
          riot_id: formattedId,
          region,
          refresh: forceRefresh ? "true" : "false",
        });
        result = await fetchJson(`/api/player?${params.toString()}`);
      }
      state.playerAnalysis = result;
      state.playerError = null;
    } catch (err) {
      state.playerError = err.message || "Không thể tra cứu thông số tài khoản.";
    } finally {
      state.isPlayerLoading = false;
      if (dom.analyzePlayerBtn) dom.analyzePlayerBtn.disabled = false;
      if (dom.refreshPlayerBtn) dom.refreshPlayerBtn.disabled = false;
      renderPlayerCoach();
    }
  }

  function loadMatchOntoBoard(matchIdx) {
    const matches = state.playerAnalysis?.matches || [];
    const match = matches[Number(matchIdx)];
    if (!match) return;

    state.board.fill(null);
    state.selectedHex = null;
    state.previewCompId = null;

    const loadedIds = [];
    for (const u of match.units || []) {
      const champ = resolveChamp(u.id) || resolveChamp(u.name);
      if (champ && !loadedIds.includes(champ.id)) {
        loadedIds.push(champ.id);
      }
    }
    loadedIds.sort((a, b) => classifyRole(resolveChamp(a)) - classifyRole(resolveChamp(b)));
    for (const cid of loadedIds) {
      const slot = findOptimalEmptySlot(cid);
      if (slot !== -1) state.board[slot] = cid;
    }
    state.level = Math.min(10, Math.max(3, Number(match.level) || 7));
    if (dom.levelSelect) dom.levelSelect.value = String(state.level);
    onBoardChanged();

    if (window.innerWidth < 768) {
      switchMobileTab("panelBoard");
    } else if (dom.hexBoard) {
      dom.hexBoard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  // Boot
  if (dom.playerSearchForm) {
    dom.playerSearchForm.addEventListener("submit", (e) => {
      e.preventDefault();
      handlePlayerLookup(false);
    });
  }
  if (dom.refreshPlayerBtn) {
    dom.refreshPlayerBtn.addEventListener("click", () => {
      if (state.lastSearchedRiotId && dom.riotIdInput) {
        dom.riotIdInput.value = state.lastSearchedRiotId;
      }
      handlePlayerLookup(true);
    });
  }
  if (dom.closePlayerBtn) {
    dom.closePlayerBtn.addEventListener("click", () => {
      state.playerAnalysis = null;
      state.playerError = null;
      state.isPlayerLoading = false;
      renderPlayerCoach();
    });
  }
  if (dom.playerRecsCard) {
    dom.playerRecsCard.addEventListener("click", (e) => {
      const prevBtn = e.target.closest("[data-coach-preview]");
      if (prevBtn) {
        togglePreviewComp(prevBtn.dataset.coachPreview);
        if (window.innerWidth >= 768 && dom.hexBoard) {
          dom.hexBoard.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
        return;
      }
      const detBtn = e.target.closest("[data-coach-detail]");
      if (detBtn) {
        openCompModal(detBtn.dataset.coachDetail, detBtn);
      }
    });
  }
  if (dom.playerMatchesCard) {
    dom.playerMatchesCard.addEventListener("click", (e) => {
      const loadBtn = e.target.closest("[data-load-match]");
      if (loadBtn) {
        loadMatchOntoBoard(loadBtn.dataset.loadMatch);
      }
    });
  }

  loadInitialData();
})();
