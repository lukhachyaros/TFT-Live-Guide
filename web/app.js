(() => {
  "use strict";

  const BOARD_ROWS = 4;
  const BOARD_COLS = 7;
  const BOARD_SIZE = BOARD_ROWS * BOARD_COLS;
  const MAX_AUGMENTS = 6;
  const AUTO_SYNC_INTERVAL_MS = 5 * 60 * 1000;
  const AUTO_SYNC_STORAGE_KEY = "tft_live_guide_auto_sync";
  const HIDE_NAMES_STORAGE_KEY = "tft_live_guide_hide_names";
  const PINNED_COMP_STORAGE_KEY = "tft_live_guide_pinned_comp";
  const SHOW_COORDS_STORAGE_KEY = "tft_live_guide_show_coords";

  const TRUSTED_ICON_CDN_PREFIXES = [
    "https://ddragon.leagueoflegends.com/",
    "https://cdn.metatft.com/",
    "https://raw.communitydragon.org/",
  ];

  const DDRAGON_VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json";
  const MT_LIVE_EN_URL = "https://data.metatft.com/lookups/TFTSet19_latest_en_us.json";
  const MT_LIVE_VI_URL = "https://data.metatft.com/lookups/TFTSet19_latest_vi_vn.json";
  const MT_PBE_EN_URL = "https://data.metatft.com/lookups/TFTSet19_pbe_en_us.json";
  const MT_PBE_VI_URL = "https://data.metatft.com/lookups/TFTSet19_pbe_vi_vn.json";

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

  function compactKey(value) {
    return normalizeText(value).replace(/[^a-z0-9]/g, "");
  }

  function safeAssetId(rawId) {
    return String(rawId || "").trim().replace(/[^A-Za-z0-9_-]/g, "_");
  }

  function safeCost(cost) {
    const num = Number(cost) || 1;
    return Math.min(7, Math.max(1, Math.round(num)));
  }

  function costClass(cost) {
    return `cost-${safeCost(cost)}`;
  }

  function clampStarLevel(val, fallback = 1) {
    const n = Number(val);
    if (!Number.isFinite(n)) return fallback;
    return Math.min(3, Math.max(1, Math.round(n)));
  }

  function starGlyphs(star) {
    const s = clampStarLevel(star, 1);
    return s === 3 ? "★★★" : s === 2 ? "★★" : "★";
  }

  function renderPortraitStarBadgeHtml(star, opts = {}) {
    const s = clampStarLevel(star, 1);
    const isReq = Boolean(opts.isReq);
    const extraCls = opts.extraClass ? ` ${opts.extraClass}` : "";
    const title = opts.title || (s === 3 ? "Mục tiêu 3 sao" : s === 2 ? "Mục tiêu 2 sao" : "Cấp 1 sao");
    const aria = opts.ariaLabel || `${s} sao`;
    return `<span class="unit-stars-badge is-star-${s}${isReq ? " is-star-req" : ""}${extraCls}" title="${escapeHtml(title)}" aria-label="${escapeHtml(aria)}">${starGlyphs(s)}</span>`;
  }

  function renderHexStarBadgeHtml(star, opts = {}) {
    const s = clampStarLevel(star, 1);
    const isReq = Boolean(opts.isReq);
    const title = opts.title || (s === 3 ? "Ưu tiên 3 sao" : s === 2 ? "Mục tiêu 2 sao" : "Cấp 1 sao");
    const aria = opts.ariaLabel || `${s} sao`;
    if (opts.interactive) {
      const hexIdx = Number(opts.hexIndex);
      const champId = String(opts.champId || "");
      return `<button type="button" class="hex-unit-stars hex-unit-stars--interactive is-star-${s}${isReq ? " is-star-req" : ""}" data-cycle-star-hex="${hexIdx}" data-champ-id="${escapeHtml(champId)}" title="${escapeHtml(title)}" aria-label="${escapeHtml(aria)}">${starGlyphs(s)}</button>`;
    }
    return `<span class="hex-unit-stars is-star-${s}${isReq ? " is-star-req" : ""}" title="${escapeHtml(title)}" aria-label="${escapeHtml(aria)}">${starGlyphs(s)}</span>`;
  }

  function renderInlineStarPillHtml(star, opts = {}) {
    const s = clampStarLevel(star, 1);
    const title = opts.title || `Cấp sao mục tiêu: ${s} sao`;
    return `<span class="inline-star-pill is-star-${s}" title="${escapeHtml(title)}" aria-label="${s} sao">${s}★</span>`;
  }

  function computeCompStarLevelsClient(comp, stage = "final") {
    const out = {};
    if (!comp) return out;
    const rawMap = comp.star_levels && typeof comp.star_levels === "object" ? comp.star_levels : {};
    const starSet = new Set(Array.isArray(comp.star_targets) ? comp.star_targets : []);
    const coreMap = comp.core_items && typeof comp.core_items === "object" ? comp.core_items : {};
    const psLow = String(comp.playstyle || "").toLowerCase();
    const isFast9 = psLow.includes("fast 9") || psLow.includes("fast 10") || Number(comp.target_level) >= 9 || (comp.champions || []).length >= 9;

    let unitIds = [];
    if (stage === "early" && comp.early_board && Object.keys(comp.early_board).length) {
      unitIds = Object.keys(comp.early_board);
    } else if (stage === "mid" && comp.mid_board && Object.keys(comp.mid_board).length) {
      unitIds = Object.keys(comp.mid_board);
    } else {
      unitIds = Array.isArray(comp.champions) ? comp.champions : Object.keys(comp.positioning || {});
    }

    let earlyCheap2Count = 0;
    for (const rawCid of unitIds) {
      const ch = resolveChamp(rawCid);
      const cid = ch ? ch.id : rawCid;
      const cost = ch ? safeCost(ch.cost) : 1;
      const itemCnt = ((coreMap[rawCid] || coreMap[cid]) || []).length;

      if (stage === "early") {
        if (cost === 1 && (itemCnt > 0 || earlyCheap2Count < 2)) {
          out[cid] = 2;
          earlyCheap2Count += 1;
        } else if (cost === 2 && itemCnt > 0) {
          out[cid] = 2;
        } else {
          out[cid] = 1;
        }
      } else if (stage === "mid") {
        if (cost <= 2) {
          out[cid] = 2;
        } else if (cost === 3 && (itemCnt > 0 || starSet.has(rawCid) || starSet.has(cid))) {
          out[cid] = 2;
        } else {
          out[cid] = 1;
        }
      } else {
        if (rawMap[rawCid] != null) {
          out[cid] = clampStarLevel(rawMap[rawCid], 2);
        } else if (rawMap[cid] != null) {
          out[cid] = clampStarLevel(rawMap[cid], 2);
        } else if (starSet.has(rawCid) || starSet.has(cid)) {
          out[cid] = 3;
        } else if (cost >= 5) {
          out[cid] = itemCnt >= 1 || isFast9 ? 2 : 1;
        } else {
          out[cid] = 2;
        }
      }
    }
    return out;
  }

  function resolveUnitStarFromMap(starMap, rawCid, champ, fallback = 2) {
    if (!starMap || typeof starMap !== "object") return clampStarLevel(fallback, 2);
    if (starMap[rawCid] != null) return clampStarLevel(starMap[rawCid], fallback);
    if (champ && starMap[champ.id] != null) return clampStarLevel(starMap[champ.id], fallback);
    return clampStarLevel(fallback, 2);
  }

  function tierClass(tier) {
    const t = String(tier || "C").trim().toUpperCase();
    if (t === "S+") return "tier-sp";
    if (t === "S") return "tier-s";
    if (t === "A") return "tier-a";
    if (t === "B") return "tier-b";
    return "tier-c";
  }

  function normalizeAugmentTier(rawTier) {
    const low = String(rawTier || "").trim().toLowerCase();
    if (!low) return "";
    if (low.includes("prismatic") || low === "3" || low === "kim cuong" || low === "kim cương") return "Prismatic";
    if (low.includes("gold") || low === "2" || low === "vang" || low === "vàng") return "Gold";
    if (low.includes("silver") || low === "1" || low === "bac" || low === "bạc") return "Silver";
    return "";
  }

  function augmentTierClass(tier) {
    const t = normalizeAugmentTier(tier);
    if (t === "Prismatic") return "aug-tier-prismatic";
    if (t === "Gold") return "aug-tier-gold";
    if (t === "Silver") return "aug-tier-silver";
    return "";
  }

  function augmentTierBadgeMeta(tier) {
    const t = normalizeAugmentTier(tier);
    if (t === "Prismatic") return { cls: "tier-prismatic", label: "Kim Cương", shortLabel: "KC" };
    if (t === "Gold") return { cls: "tier-gold", label: "Vàng", shortLabel: "Vàng" };
    if (t === "Silver") return { cls: "tier-silver", label: "Bạc", shortLabel: "Bạc" };
    return null;
  }

  function augmentTierLabelVi(tier) {
    const t = normalizeAugmentTier(tier);
    if (t === "Prismatic") return "Kim Cương";
    if (t === "Gold") return "Vàng";
    if (t === "Silver") return "Bạc";
    return "Nâng Cấp";
  }

  function augmentTierKickerVi(tier) {
    const t = normalizeAugmentTier(tier);
    if (t === "Prismatic") return "LÕI KIM CƯƠNG";
    if (t === "Gold") return "LÕI VÀNG";
    if (t === "Silver") return "LÕI BẠC";
    return "LÕI NÂNG CẤP";
  }

  const IS_FILE_PROTOCOL = window.location.protocol === "file:";

  function detectAppBase() {
    if (IS_FILE_PROTOCOL) return "./";
    const appScript =
      document.currentScript ||
      Array.from(document.scripts).find((s) => {
        const raw = s.getAttribute("src") || "";
        return /(?:^|\/)app\.js(?:[?#]|$)/.test(raw) || /(?:^|\/)app\.js(?:[?#]|$)/.test(s.src || "");
      });
    if (appScript && appScript.src) {
      try {
        const resolved = new URL(appScript.src, window.location.href);
        const stripped = resolved.pathname.replace(/app\.js$/, "");
        if (stripped) return stripped.endsWith("/") ? stripped : `${stripped}/`;
      } catch {
        // Fallback below
      }
    }
    const segs = (window.location.pathname || "/").split("/").filter(Boolean);
    if ((window.location.hostname || "").endsWith(".github.io") && segs.length > 0) {
      return `/${segs[0]}/`;
    }
    return "/";
  }

  const APP_BASE = detectAppBase();

  function restoreRedirectedRouteFromQuery() {
    if (IS_FILE_PROTOCOL) return;
    const qs = new URLSearchParams(window.location.search || "");
    const route = qs.get("__route");
    if (!route) return;
    const clean = route.replace(/^\/+/, "");
    const targetUrl = `${APP_BASE}${clean}`;
    try {
      const resolved = new URL(targetUrl, window.location.origin);
      if (resolved.origin !== window.location.origin) return;
      const hash = resolved.hash || window.location.hash || "";
      window.history.replaceState(null, "", `${resolved.pathname}${resolved.search}${hash}`);
    } catch {
      // Ignore replaceState restrictions; extractRelativeRoutePath also reads __route directly.
    }
  }

  restoreRedirectedRouteFromQuery();

  function safeDecodeURIComponent(value) {
    try {
      return decodeURIComponent(String(value ?? ""));
    } catch {
      return String(value ?? "");
    }
  }

  function dataUrl(relPath) {
    const clean = String(relPath || "").replace(/^\.?\/+/, "");
    return `${APP_BASE}${clean}`;
  }

  function routeHref(routePath) {
    const clean = String(routePath || "/tier-list").trim();
    const normalized = clean.startsWith("/") ? clean : `/${clean}`;
    if (IS_FILE_PROTOCOL) {
      return `#${normalized}`;
    }
    return `${APP_BASE}${normalized.replace(/^\/+/, "")}`;
  }

  function buildPlayerRoute(region, riotId) {
    const reg = encodeURIComponent(String(region || "vn").trim().toLowerCase() || "vn");
    const raw = String(riotId || "").trim();
    if (!raw) return "/player";
    const hashIdx = raw.lastIndexOf("#");
    if (hashIdx > 0) {
      const gName = raw.slice(0, hashIdx).trim();
      const gTag = raw.slice(hashIdx + 1).trim();
      if (gName && gTag) {
        return `/player/${reg}/${encodeURIComponent(gName)}~${encodeURIComponent(gTag)}`;
      }
    }
    return `/player/${reg}/${encodeURIComponent(raw)}`;
  }

  function parsePlayerRouteSlug(rawSlug) {
    const str = String(rawSlug || "").trim();
    if (!str) return "";
    if (str.includes("~")) {
      const idx = str.lastIndexOf("~");
      const name = safeDecodeURIComponent(str.slice(0, idx));
      const tag = safeDecodeURIComponent(str.slice(idx + 1));
      return name && tag ? `${name}#${tag}` : "";
    }
    if (str.includes("#")) {
      return safeDecodeURIComponent(str);
    }
    const decoded = safeDecodeURIComponent(str);
    if (decoded.includes("#")) {
      return decoded;
    }
    const dashIdx = str.lastIndexOf("-");
    if (dashIdx > 0 && dashIdx < str.length - 1) {
      const name = safeDecodeURIComponent(str.slice(0, dashIdx));
      const tag = safeDecodeURIComponent(str.slice(dashIdx + 1));
      return name && tag ? `${name}#${tag}` : "";
    }
    return decoded;
  }

  function isTrustedCdnUrl(url) {
    if (typeof url !== "string") return false;
    const trimmed = url.trim();
    return TRUSTED_ICON_CDN_PREFIXES.some((prefix) => trimmed.startsWith(prefix));
  }

  function normalizeLocalIconPath(url) {
    if (typeof url !== "string") return "";
    const trimmed = url.trim();
    if (!trimmed) return "";
    if (trimmed.startsWith("/static/assets/")) {
      return `${APP_BASE}${trimmed.slice(1)}`;
    }
    if (trimmed.startsWith("./static/assets/")) {
      return `${APP_BASE}${trimmed.slice(2)}`;
    }
    if (trimmed.startsWith("static/assets/")) {
      return `${APP_BASE}${trimmed}`;
    }
    if (APP_BASE !== "/" && APP_BASE !== "./" && trimmed.startsWith(`${APP_BASE}static/assets/`)) {
      return trimmed;
    }
    return "";
  }

  function buildMetaTftCdnUrl(kind, entityId) {
    const cleanId = String(entityId || "").trim();
    if (!cleanId) return "";
    const low = encodeURIComponent(cleanId.toLowerCase());
    if (kind === "champions") return `https://cdn.metatft.com/file/metatft/champions/${low}.png`;
    if (kind === "items") return `https://cdn.metatft.com/file/metatft/items/${low}.png`;
    if (kind === "traits") return `https://cdn.metatft.com/file/metatft/traits/${low}.png`;
    if (kind === "augments") return `https://cdn.metatft.com/file/metatft/augments/${low}.png`;
    return "";
  }

  function safeIconUrl(url, onlineFallbackUrl = "") {
    const local = normalizeLocalIconPath(url);
    if (local) return local;
    if (isTrustedCdnUrl(url)) return url.trim();
    if (isTrustedCdnUrl(onlineFallbackUrl)) return onlineFallbackUrl.trim();
    const localFallback = normalizeLocalIconPath(onlineFallbackUrl);
    if (localFallback) return localFallback;
    return "";
  }

  function getEntityIcons(entity, kind, rawId = "") {
    const eid = (entity && entity.id) || rawId || "";
    const declaredOnline = entity && isTrustedCdnUrl(entity.online_icon_url) ? entity.online_icon_url.trim() : "";
    const cdnFallback = buildMetaTftCdnUrl(kind, eid);
    const primaryOnline = declaredOnline || cdnFallback;
    const src = safeIconUrl(entity?.icon_url, primaryOnline);
    const onlineSrc = primaryOnline && primaryOnline !== src ? primaryOnline : "";
    const altOnlineSrc = cdnFallback && cdnFallback !== src && cdnFallback !== onlineSrc ? cdnFallback : "";
    return { src, onlineSrc, altOnlineSrc };
  }

  function onlineAttrs(icons) {
    const parts = [];
    if (icons && icons.onlineSrc) {
      parts.push(`data-online-src="${escapeHtml(icons.onlineSrc)}"`);
    }
    if (icons && icons.altOnlineSrc) {
      parts.push(`data-alt-online-src="${escapeHtml(icons.altOnlineSrc)}"`);
    }
    return parts.join(" ");
  }

  function parseReleaseVersion(releaseStr) {
    const raw = String(releaseStr || "").trim();
    if (!raw) return { version: "", patch: "" };
    const m = raw.match(/(\d+\.\d+(?:\.\d+)?[a-z]?)/i);
    if (!m) return { version: "", patch: "" };
    const version = m[1];
    const parts = version.split(".");
    const patch = parts.length >= 3 && parts[2] === "0" ? `${parts[0]}.${parts[1]}` : version;
    return { version, patch };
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

  function formatTimeShort(isoOrText) {
    if (!isoOrText) return "—";
    const dt = new Date(isoOrText);
    if (Number.isNaN(dt.getTime())) {
      return String(isoOrText);
    }
    return dt.toLocaleTimeString("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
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

  function readAutoSyncPreference() {
    try {
      const saved = window.localStorage.getItem(AUTO_SYNC_STORAGE_KEY);
      if (saved === "0") return false;
      return true;
    } catch {
      return true;
    }
  }

  function saveAutoSyncPreference(enabled) {
    try {
      window.localStorage.setItem(AUTO_SYNC_STORAGE_KEY, enabled ? "1" : "0");
    } catch {
      // Ignore storage errors in restricted browsing contexts
    }
  }

  function readBoolPref(key, fallback = false) {
    try {
      const val = window.localStorage.getItem(key);
      if (val === "1") return true;
      if (val === "0") return false;
      return fallback;
    } catch {
      return fallback;
    }
  }

  function saveBoolPref(key, val) {
    try {
      window.localStorage.setItem(key, val ? "1" : "0");
    } catch {
      // Ignore storage errors
    }
  }

  function readStrPref(key, fallback = "") {
    try {
      const val = window.localStorage.getItem(key);
      return val !== null ? String(val) : fallback;
    } catch {
      return fallback;
    }
  }

  function saveStrPref(key, val) {
    try {
      if (!val) window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, String(val));
    } catch {
      // Ignore storage errors
    }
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
    augmentById: new Map(),
    augmentLookup: new Map(),
    health: null,
    baseComps: [],
    suggestResponse: null,
    board: Array(BOARD_SIZE).fill(null),
    boardStars: new Map(),
    builderBoardItems: new Map(),
    level: 7,
    ownedItems: new Set(),
    boardEmblems: [],
    ownedAugments: new Set(),
    searchQuery: "",
    costFilter: "all",
    traitFilter: "all",
    itemQuery: "",
    augmentQuery: "",
    minMatchScore: 0,
    selectedHex: null,
    previewCompId: null,
    activeRoute: "tier-list",
    routeCompId: null,
    tierFilter: "all",
    playstyleFilter: "all",
    tierDamageFilter: "all",
    tierSort: "rating",
    tierSearch: "",
    hideUnitNames: readBoolPref(HIDE_NAMES_STORAGE_KEY, false),
    showHexCoords: readBoolPref(SHOW_COORDS_STORAGE_KEY, false),
    pinnedCompId: readStrPref(PINNED_COMP_STORAGE_KEY, ""),
    pinnedHudCollapsed: false,
    champModal: {
      open: false,
      champId: null,
      star: 2,
      tab: "ability",
      lastTrigger: null,
    },
    augmentModal: {
      open: false,
      augRef: null,
      lastTrigger: null,
    },
    lockedTraitId: null,
    hoveredTraitId: null,
    compDetailStage: "final",
    compDetailMirrored: false,
    compDetailStreakMode: "win",
    compDetailLockedTipKey: null,
    compDetailHighlightedHexes: new Set(),
    builderHighlightedHexes: new Set(),
    builderLockedTipKey: null,
    expandedTierCompIds: new Set(),
    tierExpandBoardState: new Map(),
    selectedEmblems: [],
    emblemTargetLevel: 8,
    emblemFocusMode: "optimal",
    emblemCraftFilter: "all",
    emblemSearch: "",
    emblemAdvice: null,
    emblemAdviceLoading: false,
    expandedEmblemHexIds: new Set(),
    unlockCatalog: null,
    unlockTarget: "smeech",
    unlockLevel: 9,
    unlockEmblems: [],
    unlockCollabGroupId: null,
    unlockCustomCollabMode: false,
    unlockCustomCollabChamps: [],
    unlockCollabSearch: "",
    unlockCustomCollabSearch: "",
    unlockPlanData: null,
    unlockPlanLoading: false,
    unlockPlanBoardView: new Map(),
    expandedUnlockHexIds: new Set(),
    activeMobileTab: "panelCatalog",
    catalogEnv: "live",
    catalogs: {
      live: null,
      pbe: null,
    },
    pbeChanges: null,
    knowledgeBase: null,
    kbItemRefExpanded: false,
    changesTab: "patch",
    changesCatFilter: "all",
    changesTypeFilter: "all",
    changesSearch: "",
    autoSyncEnabled: readAutoSyncPreference(),
    isSyncing: false,
    syncMeta: {
      livePatch: "",
      liveVersion: "",
      pbeVersion: "",
      ddragonVersion: "",
      ddragonPrevVersion: "",
      liveRelease: "",
      pbeRelease: "",
      lastSyncedAt: "",
    },
    isLoadingInitial: true,
    isSuggestLoading: false,
    staticMode: false,
    lastError: null,
    playerAnalysis: null,
    isPlayerLoading: false,
    playerError: null,
    lastSearchedRiotId: "",
    lastSearchedRegion: "vn",
    playerQueueFilter: "all",
    playerLpWindow: 50,
    playerSelectedMostPlayed: null,
    playerSelectedRadarAxis: "flexibility",
    playerMatchesVisible: 15,
    playerHighlightedMatchId: null,
    matchDetailCache: new Map(),
    expandedMatchIds: new Set(),
    matchDetailLoadingIds: new Set(),
    matchDetailErrors: new Map(),
    liveMatchData: null,
    isLiveMatchLoading: false,
    liveWatchActive: false,
    liveWatchCountdown: 45,
    liveWatchChecking: false,
    liveWatchNewMatchAlert: null,
    liveMatchElapsedBaseSec: 0,
    liveMatchFetchedAtMs: 0,
    liveWatchNextPollAtMs: 0,
    spectatorMatchId: null,
    spectatorPlayerIdx: 0,
  };

  let suggestTimer = null;
  let suggestAbortController = null;
  let emblemAbortController = null;
  let unlockAbortController = null;
  let pendingUnlockRoute = null;
  let playerSuggestTimer = null;
  let playerSuggestReqSeq = 0;
  let playerLookupReqSeq = 0;
  let liveWatchTickTimer = null;
  let liveWatchPollSeq = 0;
  let liveWatchInFlightKey = "";
  let dragSession = null;
  let suppressNextClickUntil = 0;
  let autoSyncTimer = null;
  let syncToastTimer = null;
  let lastAutoCheckAt = 0;

  function getCurrentPatchLabel() {
    return (
      state.syncMeta.livePatch ||
      state.health?.patch ||
      state.pbeChanges?.live_patch ||
      state.pbeChanges?.patch_notes?.patch ||
      "Set 19"
    );
  }

  const dom = {
    headerSubtitle: document.getElementById("headerSubtitle"),
    liveStatusPill: document.getElementById("liveStatusPill"),
    liveStatusLabel: document.getElementById("liveStatusLabel"),
    refreshBtn: document.getElementById("refreshBtn"),
    navLinks: Array.from(document.querySelectorAll(".view-tabs .view-tab-btn[data-route]")),
    mobileRouteLinks: Array.from(document.querySelectorAll(".mobile-route-nav .mobile-route-link[data-route]")),
    tierListTabBadge: document.getElementById("tierListTabBadge"),
    emblemsTabBadge: document.getElementById("emblemsTabBadge"),
    patchTabLabel: document.getElementById("patchTabLabel"),
    patchTabBadge: document.getElementById("patchTabBadge"),
    pbeTabLabel: document.getElementById("pbeTabLabel"),
    pbeTabBadge: document.getElementById("pbeTabBadge"),
    envLiveBtn: document.getElementById("envLiveBtn"),
    envPbeBtn: document.getElementById("envPbeBtn"),
    syncLiveBadge: document.getElementById("syncLiveBadge"),
    syncPbeBadge: document.getElementById("syncPbeBadge"),
    syncLastTime: document.getElementById("syncLastTime"),
    autoSyncBtn: document.getElementById("autoSyncBtn"),
    autoSyncLabel: document.getElementById("autoSyncLabel"),
    syncNowBtn: document.getElementById("syncNowBtn"),
    pbeActiveBanner: document.getElementById("pbeActiveBanner"),
    pbeActiveBannerText: document.getElementById("pbeActiveBannerText"),
    switchBackLiveBtn: document.getElementById("switchBackLiveBtn"),
    syncToast: document.getElementById("syncToast"),
    globalError: document.getElementById("globalError"),
    globalErrorMsg: document.getElementById("globalErrorMsg"),
    retryBtn: document.getElementById("retryBtn"),
    builderMobileTabs: document.getElementById("builderMobileTabs"),
    mobileTabBtns: Array.from(document.querySelectorAll(".mobile-tab-btn")),
    mobileBadgeCatalog: document.getElementById("mobileBadgeCatalog"),
    mobileBadgeBoard: document.getElementById("mobileBadgeBoard"),
    mobileBadgeComps: document.getElementById("mobileBadgeComps"),
    mainWorkspace: document.getElementById("mainWorkspace"),
    panels: {
      panelTierList: document.getElementById("panelTierList"),
      panelEmblems: document.getElementById("panelEmblems"),
      panelUnlocks: document.getElementById("panelUnlocks"),
      panelCompDetail: document.getElementById("panelCompDetail"),
      panelCatalog: document.getElementById("panelCatalog"),
      panelBoard: document.getElementById("panelBoard"),
      panelComps: document.getElementById("panelComps"),
      panelChanges: document.getElementById("panelChanges"),
      panelPlayer: document.getElementById("panelPlayer"),
    },
    tierListTitle: document.getElementById("tierListTitle"),
    tierListSubtitle: document.getElementById("tierListSubtitle"),
    tierListCount: document.getElementById("tierListCount"),
    tierFilterBtns: Array.from(document.querySelectorAll("#tierFilterChips .tier-chip-btn")),
    playstyleFilterBtns: Array.from(document.querySelectorAll("#playstyleFilterChips .chip-btn")),
    tierDamageFilters: document.getElementById("tier-damage-filters"),
    tierDamageFilterBtns: Array.from(document.querySelectorAll("#tier-damage-filters .ta-dmg-filter")),
    tierToggleNames: document.getElementById("tier-toggle-names"),
    tierSearch: document.getElementById("tierSearch"),
    clearTierSearchBtn: document.getElementById("clearTierSearchBtn"),
    tierSortSelect: document.getElementById("tierSortSelect"),
    tierListContainer: document.getElementById("tierListContainer"),
    emblemSelectedCountPill: document.getElementById("emblemSelectedCountPill"),
    emblemToUnlocksBtn: document.getElementById("emblemToUnlocksBtn"),
    copyEmblemLinkBtn: document.getElementById("copyEmblemLinkBtn"),
    clearEmblemsBtn: document.getElementById("clearEmblemsBtn"),
    emblemLevelSelect: document.getElementById("emblemLevelSelect"),
    emblemFocusModeBtns: Array.from(document.querySelectorAll("#emblemFocusModeGroup .chip-btn")),
    emblemSelectedSlots: document.getElementById("emblemSelectedSlots"),
    emblemPresetBtns: Array.from(document.querySelectorAll("#emblemPresetsRow [data-emblem-preset]")),
    emblemCraftBtns: Array.from(document.querySelectorAll("#emblemCraftFilters .chip-btn")),
    emblemSearch: document.getElementById("emblemSearch"),
    emblemPickerGrid: document.getElementById("emblemPickerGrid"),
    emblemSummaryBanner: document.getElementById("emblemSummaryBanner"),
    emblemResultsList: document.getElementById("emblemResultsList"),
    copyUnlockLinkBtn: document.getElementById("copyUnlockLinkBtn"),
    unlockTargetsSpecialGrid: document.getElementById("unlockTargetsSpecialGrid"),
    unlockTargetsClassicGrid: document.getElementById("unlockTargetsClassicGrid"),
    unlockTargetBanner: document.getElementById("unlockTargetBanner"),
    unlockCollabBox: document.getElementById("unlockCollabBox"),
    toggleCustomCollabBtn: document.getElementById("toggleCustomCollabBtn"),
    clearCollabSelectionBtn: document.getElementById("clearCollabSelectionBtn"),
    collabPresetPanel: document.getElementById("collabPresetPanel"),
    collabGroupSearch: document.getElementById("collabGroupSearch"),
    collabGroupsGrid: document.getElementById("collabGroupsGrid"),
    customCollabBox: document.getElementById("customCollabBox"),
    customCollabCountLabel: document.getElementById("customCollabCountLabel"),
    customCollabSearch: document.getElementById("customCollabSearch"),
    customCollabSelectedChips: document.getElementById("customCollabSelectedChips"),
    customCollabChampGrid: document.getElementById("customCollabChampGrid"),
    unlockLevelSelect: document.getElementById("unlockLevelSelect"),
    unlockLevelWrap: document.getElementById("unlockLevelWrap"),
    clearUnlockEmblemsBtn: document.getElementById("clearUnlockEmblemsBtn"),
    unlockEmblemChips: document.getElementById("unlockEmblemChips"),
    unlockResultsList: document.getElementById("unlockResultsList"),
    compBreadcrumbName: document.getElementById("compBreadcrumbName"),
    compCopyTeamCodeBtn: document.getElementById("compCopyTeamCodeBtn"),
    compCopyLinkBtn: document.getElementById("compCopyLinkBtn"),
    compDetailPreviewBtn: document.getElementById("compDetailPreviewBtn"),
    compDetailContent: document.getElementById("compDetailContent"),
    navTabIndicator: document.getElementById("navTabIndicator"),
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
    copyBoardTeamCodeBtn: document.getElementById("copyBoardTeamCodeBtn"),
    autoPositionBtn: document.getElementById("autoPositionBtn"),
    clearBoardBtn: document.getElementById("clearBoardBtn"),
    builderMirrorBtn: document.getElementById("builder-mirror-btn"),
    builderCoordsBtn: document.getElementById("builder-coords-btn"),
    builderNamesBtn: document.getElementById("builder-names-btn"),
    builderStarBar: document.getElementById("builder-star-bar"),
    builderUtilityRail: document.getElementById("builder-utility-rail"),
    overLevelBanner: document.getElementById("overLevelBanner"),
    overLevelText: document.getElementById("overLevelText"),
    previewBanner: document.getElementById("previewBanner"),
    previewBannerText: document.getElementById("previewBannerText"),
    clearPreviewBtn: document.getElementById("clearPreviewBtn"),
    hexBoard: document.getElementById("hexBoard"),
    positioningTips: document.getElementById("positioningTips"),
    compsCountLabel: document.getElementById("compsCountLabel"),
    compsSortNote: document.getElementById("compsSortNote"),
    matchTabBtns: Array.from(document.querySelectorAll(".match-tabs .tab-btn")),
    compsList: document.getElementById("compsList"),
    changesMainTitle: document.getElementById("changesMainTitle"),
    changesSubtitle: document.getElementById("changesSubtitle"),
    changesSummaryStats: document.getElementById("changesSummaryStats"),
    subtabPatchNotes: document.getElementById("subtabPatchNotes"),
    subtabPbeDiff: document.getElementById("subtabPbeDiff"),
    subtabPatchLabel: document.getElementById("subtabPatchLabel"),
    subtabPatchCount: document.getElementById("subtabPatchCount"),
    subtabPbeLabel: document.getElementById("subtabPbeLabel"),
    subtabPbeCount: document.getElementById("subtabPbeCount"),
    changesSearch: document.getElementById("changesSearch"),
    changesCatFilterBtns: Array.from(document.querySelectorAll("#changesCatFilters .chip-btn")),
    changesTypeFilterBtns: Array.from(document.querySelectorAll("#changesTypeFilters .chip-btn")),
    changesGrid: document.getElementById("changesGrid"),
    pinnedCompHud: document.getElementById("pinned-comp-hud"),
    champTooltip: document.getElementById("champTooltip"),
    traitTooltip: document.getElementById("trait-tooltip"),
    champDetailModal: document.getElementById("champ-detail-modal"),
    champModalTitle: document.getElementById("champ-modal-title"),
    champModalClose: document.getElementById("champ-modal-close"),
    champModalBody: document.getElementById("champ-modal-body"),
    augmentDetailModal: document.getElementById("augment-detail-modal"),
    augmentModalBody: document.getElementById("augment-modal-body"),
    playerSearchForm: document.getElementById("playerSearchForm"),
    playerRegion: document.getElementById("playerRegion"),
    riotIdInput: document.getElementById("riotIdInput"),
    headerPlayerSuggest: document.getElementById("headerPlayerSuggest"),
    analyzePlayerBtn: document.getElementById("analyzePlayerBtn"),
    playerLandingCard: document.getElementById("playerLandingCard"),
    playerPageSearchForm: document.getElementById("playerPageSearchForm"),
    playerPageRegion: document.getElementById("playerPageRegion"),
    playerPageRiotInput: document.getElementById("playerPageRiotInput"),
    pagePlayerSuggest: document.getElementById("pagePlayerSuggest"),
    playerPageSubmitBtn: document.getElementById("playerPageSubmitBtn"),
    playerQuickExamples: document.getElementById("playerQuickExamples"),
    watchPlayerBtn: document.getElementById("watchPlayerBtn"),
    copyPlayerLinkBtn: document.getElementById("copyPlayerLinkBtn"),
    playerCoachSection: document.getElementById("playerCoachSection"),
    playerIdentity: document.getElementById("playerIdentity"),
    refreshPlayerBtn: document.getElementById("refreshPlayerBtn"),
    closePlayerBtn: document.getElementById("closePlayerBtn"),
    playerCoachStatus: document.getElementById("playerCoachStatus"),
    playerCoachBody: document.getElementById("playerCoachBody"),
    playerAlternativesBar: document.getElementById("playerAlternativesBar"),
    playerQueueTabs: document.getElementById("playerQueueTabs"),
    playerLiveMatchCard: document.getElementById("playerLiveMatchCard"),
    playerSpectatorCard: document.getElementById("playerSpectatorCard"),
    playerHeroRankCard: document.getElementById("playerHeroRankCard"),
    playerRecent20Card: document.getElementById("playerRecent20Card"),
    playerLpChartCard: document.getElementById("playerLpChartCard"),
    playerMostPlayedCard: document.getElementById("playerMostPlayedCard"),
    playerRadarCard: document.getElementById("playerRadarCard"),
    playerDetailStatsCard: document.getElementById("playerDetailStatsCard"),
    playerAiPlaybookCard: document.getElementById("playerAiPlaybookCard"),
    playerTipsCard: document.getElementById("playerTipsCard"),
    playerMatchesCard: document.getElementById("playerMatchesCard"),
  };

  // Global capture-phase image error handler: switches ONCE to authentic official CDN URL (never synthetic SVG)
  document.addEventListener(
    "error",
    (event) => {
      const target = event.target;
      if (!(target instanceof HTMLImageElement)) return;
      const onlineSrc = target.dataset.onlineSrc || "";
      if (target.dataset.onlineApplied !== "1" && isTrustedCdnUrl(onlineSrc) && target.src !== onlineSrc) {
        target.dataset.onlineApplied = "1";
        target.src = onlineSrc;
        return;
      }
      const altOnline = target.dataset.altOnlineSrc || "";
      if (target.dataset.altOnlineApplied !== "1" && isTrustedCdnUrl(altOnline) && target.src !== altOnline) {
        target.dataset.altOnlineApplied = "1";
        target.src = altOnline;
        return;
      }
      target.classList.add("is-img-unavailable");
    },
    true
  );

  function registerAugmentLookupKeys(aug) {
    const keys = [aug.id, aug.name, aug.name_vi, aug.name_en, ...(aug.aliases || [])];
    const tier = normalizeAugmentTier(aug.tier);
    if (tier) {
      if (aug.name_en) keys.push(`${aug.name_en} ${tier}`);
      if (aug.name_vi) keys.push(`${aug.name_vi} ${tier}`);
    }
    for (const rawKey of keys) {
      if (!rawKey) continue;
      const str = String(rawKey).trim();
      if (!str) continue;
      const low = str.toLowerCase();
      const norm = normalizeText(str);
      const compact = compactKey(str);
      if (!state.augmentLookup.has(low)) state.augmentLookup.set(low, aug);
      if (norm && !state.augmentLookup.has(norm)) state.augmentLookup.set(norm, aug);
      if (compact && !state.augmentLookup.has(compact)) state.augmentLookup.set(compact, aug);
    }
  }

  function normalizeAugmentPlainText(raw) {
    if (!raw) return "";
    return String(raw)
      .replace(/\u00a0/g, " ")
      .replace(/\r\n?/g, "\n")
      .split("\n")
      .map((line) => line.replace(/[ \t]+/g, " ").trim())
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  function formatAugmentDescRichJs(rawText) {
    const clean = normalizeAugmentPlainText(rawText);
    if (!clean) return "";
    if (/\[(gold|ad|ap|true|hp|shield|armor|mr|as|mana|crit|kw|stat)\]/i.test(clean)) {
      return clean;
    }

    const wrapUntagged = (str, re, tag) => {
      const parts = str.split(/(\[[a-z]+\][\s\S]*?\[\/[a-z]+\])/g);
      for (let i = 0; i < parts.length; i += 2) {
        if (!parts[i]) continue;
        parts[i] = parts[i].replace(re, (m) => `[${tag}]${m}[/${tag}]`);
      }
      return parts.join("");
    };

    const rules = [
      ["gold", /\+?\d+(?:[.,]\d+)?%?\s*(?:vàng(?:\s+lợi\s+tức)?|lượt\s+đổi(?:\s+miễn\s+phí)?|XP|kinh\s+nghiệm|gold\b|rerolls?\b)/gi],
      ["true", /(?:\+?\d+(?:[.,]\d+)?%?\s*)?(?:Sát\s+Thương\s+Chuẩn|sát\s+thương\s+chuẩn|true\s+damage)/gi],
      ["ad", /\+?\d+(?:[.,]\d+)?%?\s*(?:Sức\s+Mạnh\s+Công\s+Kích|SMCK|sát\s+thương\s+vật\s+lý|AD\b)/gi],
      ["ap", /\+?\d+(?:[.,]\d+)?%?\s*(?:Sức\s+Mạnh\s+Phép\s+Thuật|SMPT|sát\s+thương\s+phép|AP\b)/gi],
      ["as", /\+?\d+(?:[.,]\d+)?%?\s*(?:Tốc\s+Độ\s+Đánh|tốc\s+độ\s+đánh|tốc\s+đánh|AS\b)/gi],
      ["crit", /\+?\d+(?:[.,]\d+)?%?\s*(?:Tỉ\s+Lệ\s+Chí\s+Mạng|Tỷ\s+Lệ\s+Chí\s+Mạng|Sát\s+Thương\s+Chí\s+Mạng|chí\s+mạng|Crit\b)/gi],
      ["shield", /\+?\d+(?:[.,]\d+)?%?\s*(?:Lá\s+Chắn|lá\s+chắn|giá\s+trị\s+lá\s+chắn)/gi],
      ["hp", /\+?\d+(?:[.,]\d+)?%?\s*(?:Máu\s+tối\s+đa|máu\s+tối\s+đa|Máu\s+Linh\s+Thú|máu\s+đã\s+mất|Hút\s+Máu\s+Toàn\s+Phần|hút\s+máu\s+toàn\s+phần|Máu|máu|hồi\s+máu|HP\b)/gi],
      ["armor", /\+?\d+(?:[.,]\d+)?%?\s*(?:Giáp|giáp|Armor\b)/gi],
      ["mr", /\+?\d+(?:[.,]\d+)?%?\s*(?:Kháng\s+Phép|kháng\s+phép|MR\b)/gi],
      ["mana", /\+?\d+(?:[.,]\d+)?%?\s*(?:Hồi\s+Năng\s+Lượng|Năng\s+Lượng|năng\s+lượng|Mana\b)/gi],
      ["kw", /(?:\+?\d+(?:[.,]\d+)?%?\s*)?(?:Khuếch\s+Đại\s+Sát\s+Thương|Chống\s+Chịu|Chuẩn\s+Xác|Thiêu\s+Đốt|Vết\s+Thương\s+Sâu|Cào\s+Xé|Phân\s+Tách|Tê\s+Tái|Làm\s+Choáng|Không\s+Thể\s+Cản\s+Phá|Hút\s+Máu\s+Toàn\s+Phần)/gi],
      ["stat", /(?:\+?\d+(?:[.,]\d+)?%|(?:Vòng\s+)?\b\d+-\d+\b|\+?\d+(?:[.,]\d+)?\s*(?:giây|vòng(?:\s+đấu)?|giao\s+tranh(?:\s+người\s+chơi)?|ô|sao|bậc|cấp|lần)\b)/gi],
    ];

    return clean
      .split("\n")
      .map((line) => {
        if (!line) return "";
        let out = line;
        for (const [tag, re] of rules) {
          out = wrapUntagged(out, re, tag);
        }
        return out;
      })
      .join("\n");
  }

  function normalizeAugmentEntry(entry, fallbackId = "") {
    if (typeof entry === "string") {
      const label = entry.trim();
      if (!label) return null;
      const id = fallbackId || "";
      const onlineUrl = id ? buildMetaTftCdnUrl("augments", id) : "";
      const localUrl = id ? `/static/assets/augments/${safeAssetId(id)}.webp` : "";
      return {
        id,
        name: label,
        name_vi: label,
        name_en: label,
        tier: "",
        desc: "",
        desc_vi: "",
        desc_en: "",
        desc_rich: "",
        rounds: [],
        icon_url: localUrl || onlineUrl,
        online_icon_url: onlineUrl,
        aliases: [],
        searchText: normalizeText(`${label} ${id}`),
      };
    }
    if (!entry || typeof entry !== "object") return null;
    const id = String(entry.id || entry.apiName || fallbackId || "").trim();
    const nameVi = String(entry.name_vi || entry.name || entry.name_en || id).trim();
    const nameEn = String(entry.name_en || entry.name || entry.name_vi || id).trim();
    const name = nameVi || nameEn || id;
    if (!name && !id) return null;
    const tier = normalizeAugmentTier(entry.tier || entry.rarity);
    const descVi = normalizeAugmentPlainText(entry.desc_vi || entry.desc || "");
    const descEn = normalizeAugmentPlainText(entry.desc_en || "");
    const desc = descVi || descEn;
    const rawRich = normalizeAugmentPlainText(entry.desc_rich || "");
    const descRich = rawRich || formatAugmentDescRichJs(desc);
    const rounds = Array.isArray(entry.rounds) ? entry.rounds.map(String) : [];
    const aliases = Array.isArray(entry.aliases) ? entry.aliases.map(String) : [];
    const onlineUrl = isTrustedCdnUrl(entry.online_icon_url)
      ? entry.online_icon_url.trim()
      : id
      ? buildMetaTftCdnUrl("augments", id)
      : "";
    const iconUrl = entry.icon_url || (id ? `/static/assets/augments/${safeAssetId(id)}.webp` : onlineUrl);
    return {
      id,
      name,
      name_vi: nameVi,
      name_en: nameEn,
      tier,
      desc,
      desc_vi: descVi,
      desc_en: descEn,
      desc_rich: descRich,
      rounds,
      icon_url: iconUrl,
      online_icon_url: onlineUrl,
      aliases,
      searchText: normalizeText([id, name, nameVi, nameEn, tier, desc, descEn, ...aliases].join(" ")),
    };
  }

  // ==========================================================================
  // Wave 2: Champion/Trait/Comp Normalization, Rich Spells, Utility & Hex UI
  // ==========================================================================
  const ROLE_VI_MAP = {
    "Magic Caster": "Pháp Sư Phép",
    "Attack Caster": "Pháp Sư Vật Lý",
    "Magic Tank": "Đỡ Đòn Phép",
    "Attack Tank": "Đỡ Đòn Vật Lý",
    "Attack Fighter": "Đấu Sĩ Vật Lý",
    "Magic Fighter": "Đấu Sĩ Phép",
    "Attack Marksman": "Xạ Thủ Vật Lý",
    "Magic Marksman": "Xạ Thủ Phép",
    "Attack Assassin": "Sát Thủ Vật Lý",
    "Magic Assassin": "Sát Thủ Phép",
    "Attack Reaper": "Sát Thủ Vật Lý",
    "Magic Reaper": "Sát Thủ Phép",
    "Hybrid Specialist": "Đặc Thù Hỗn Hợp",
    "Attack Specialist": "Đặc Thù Vật Lý",
    "Magic Specialist": "Đặc Thù Phép",
  };

  const TRAIT_STYLE_RANK = { 4: 5, 3: 4, 2: 3, 1: 2, 5: 1, 0: 0 };
  const TRAIT_STYLE_META = {
    4: { key: "prismatic", cls: "trait-hex--prismatic", label: "Kim Cương" },
    3: { key: "gold", cls: "trait-hex--gold", label: "Vàng" },
    2: { key: "silver", cls: "trait-hex--silver", label: "Bạc" },
    1: { key: "bronze", cls: "trait-hex--bronze", label: "Đồng" },
    5: { key: "unique", cls: "trait-hex--unique", label: "Độc Nhất" },
    0: { key: "inactive", cls: "trait-hex--inactive", label: "Chưa kích hoạt" },
  };

  const BOARD_ROW_LETTERS = ["A", "B", "C", "D"];

  const DEBUFF_GLOSSARY_VI = [
    { key: "Cào Xé", pattern: /cào xé|\bshred\b/i, desc: "Giảm Kháng Phép mục tiêu (thường 30%)." },
    { key: "Phân Tách", pattern: /phân tách|\bsunder\b/i, desc: "Giảm Giáp mục tiêu (thường 30%)." },
    { key: "Vết Thương Sâu", pattern: /vết thương sâu|\bwound/i, desc: "Giảm hiệu quả hồi máu nhận vào đi 33%." },
    { key: "Thiêu Đốt", pattern: /thiêu đốt|\bburn\b/i, desc: "Gây sát thương chuẩn theo % Máu tối đa mỗi giây." },
    { key: "Tê Tái", pattern: /tê tái|\bchill\b/i, desc: "Giảm Tốc Độ Đánh của mục tiêu." },
    { key: "Choáng", pattern: /\bchoáng\b|\bstun\b/i, desc: "Không thể di chuyển, tấn công hoặc tung chiêu." },
    { key: "Hút Máu Toàn Phần", pattern: /hút máu toàn phần|omnivamp/i, desc: "Hồi máu theo % tổng sát thương gây ra." },
  ];

  const UTILITY_SHRED_ITEM_IDS = new Set(["DA_IonicSpark", "DA_VoidStaff", "DA_StatikkShiv"]);
  const UTILITY_SUNDER_ITEM_IDS = new Set(["DA_LastWhisper", "DA_Evenshroud"]);
  const UTILITY_WOUNDS_ITEM_IDS = new Set(["DA_SunfireCape", "DA_Morellonomicon", "DA_RedBuff"]);

  const AD_ITEM_HINT_RE = /infinityedge|deathblade|lastwhisper|bloodthirster|runaans|giantslayer|titans|sterak|edgeofnight|quicksilver|guinsoo|redbuff|kraken|bfsword|recurvebow/i;
  const AP_ITEM_HINT_RE = /jeweledgauntlet|rabadon|archangel|bluebuff|shojin|morello|voidstaff|ionicspark|nashor|adaptivehelm|crownguard|hextechgunblade|needlesslylargerod|tearofthegoddess/i;

  function mapCDragonTraitStyle(rawStyle) {
    const n = Number(rawStyle);
    if (n === 1) return 1; // bronze
    if (n === 2 || n === 3) return 2; // silver
    if (n === 4) return 3; // gold
    if (n === 5) return 4; // prismatic
    if (n === 6) return 5; // unique
    return 0;
  }

  function inferTraitBreakpointStyles(trait) {
    const existing = trait?.breakpoint_styles;
    if (existing && typeof existing === "object" && Object.keys(existing).length > 0) {
      const normalized = {};
      for (const [k, v] of Object.entries(existing)) {
        const s = Number(v);
        if (Number.isFinite(s) && s >= 0 && s <= 5) {
          normalized[String(k)] = s;
        }
      }
      if (Object.keys(normalized).length > 0) return normalized;
    }
    const bps = (trait?.breakpoints || []).map(Number).filter((n) => Number.isFinite(n) && n > 0).sort((a, b) => a - b);
    const out = {};
    if (!bps.length) return out;
    if (bps.length === 1) {
      out[String(bps[0])] = bps[0] === 1 ? 5 : 3;
      return out;
    }
    if (bps.length === 2) {
      out[String(bps[0])] = 1;
      out[String(bps[1])] = bps[1] >= 8 ? 4 : 3;
      return out;
    }
    if (bps.length === 3) {
      out[String(bps[0])] = 1;
      out[String(bps[1])] = bps[2] >= 8 ? 3 : 2;
      out[String(bps[2])] = bps[2] >= 8 ? 4 : 3;
      return out;
    }
    for (let i = 0; i < bps.length; i += 1) {
      if (i === 0) out[String(bps[i])] = 1;
      else if (i === bps.length - 1) out[String(bps[i])] = 4;
      else if (i === bps.length - 2) out[String(bps[i])] = 3;
      else out[String(bps[i])] = 2;
    }
    return out;
  }

  function enrichTraitClientFallback(trait) {
    if (!trait || typeof trait !== "object") return trait;
    const bps = Array.isArray(trait.breakpoints)
      ? trait.breakpoints.map(Number).filter((n) => Number.isFinite(n) && n > 0).sort((a, b) => a - b)
      : [];
    trait.breakpoints = bps;
    const bpStyles = inferTraitBreakpointStyles(trait);
    trait.breakpoint_styles = bpStyles;
    if (typeof trait.is_unique !== "boolean") {
      trait.is_unique = bps.length === 1 && bps[0] === 1 && bpStyles["1"] === 5;
    }
    return trait;
  }

  function resolveTraitStyle(tr) {
    if (!tr) return 0;
    const activeBp = tr.active_breakpoint;
    if (activeBp == null || Number(activeBp) <= 0) return 0;
    const explicit = Number(tr.style);
    if (Number.isFinite(explicit) && explicit >= 1 && explicit <= 5) return explicit;
    const meta = resolveTrait(tr.id);
    const bpStyles =
      (tr.breakpoint_styles && Object.keys(tr.breakpoint_styles).length ? tr.breakpoint_styles : null) ||
      (meta?.breakpoint_styles && Object.keys(meta.breakpoint_styles).length ? meta.breakpoint_styles : null) ||
      inferTraitBreakpointStyles(meta || tr);
    const hit = Number(bpStyles[String(activeBp)]);
    if (Number.isFinite(hit) && hit >= 1 && hit <= 5) return hit;
    const bps = (tr.breakpoints && tr.breakpoints.length ? tr.breakpoints : meta?.breakpoints) || [];
    if (bps.length === 1 && bps[0] === 1) return 5;
    return 1;
  }

  function traitStyleMeta(styleCode) {
    return TRAIT_STYLE_META[Number(styleCode)] || TRAIT_STYLE_META[0];
  }

  function normalizeAndSortTraitSummaries(traitsList) {
    if (!Array.isArray(traitsList)) return [];
    const out = traitsList
      .filter((tr) => tr && (tr.id || tr.name))
      .map((tr) => {
        const meta = resolveTrait(tr.id || tr.name);
        const bps = (
          Array.isArray(tr.breakpoints) && tr.breakpoints.length
            ? tr.breakpoints
            : meta?.breakpoints || []
        )
          .map(Number)
          .filter((n) => Number.isFinite(n) && n > 0)
          .sort((a, b) => a - b);
        const count = Number(tr.count) || 0;
        let activeBp = tr.active_breakpoint != null ? Number(tr.active_breakpoint) : null;
        if (activeBp == null && bps.length && count >= bps[0]) {
          activeBp = activeBpClient(bps, count);
        }
        const bpStyles =
          (tr.breakpoint_styles && Object.keys(tr.breakpoint_styles).length ? tr.breakpoint_styles : null) ||
          (meta?.breakpoint_styles && Object.keys(meta.breakpoint_styles).length ? meta.breakpoint_styles : null) ||
          inferTraitBreakpointStyles(meta || { breakpoints: bps });
        const norm = {
          ...tr,
          id: meta?.id || tr.id,
          name: meta ? traitDisplayName(meta) : tr.name || tr.id,
          count,
          active_breakpoint: activeBp,
          breakpoints: bps,
          breakpoint_styles: bpStyles,
          icon_url: tr.icon_url || meta?.icon_url || "",
          online_icon_url: tr.online_icon_url || meta?.online_icon_url || "",
        };
        norm.style = resolveTraitStyle(norm);
        return norm;
      });

    out.sort((a, b) => {
      const aActive = a.active_breakpoint != null || a.style > 0 ? 1 : 0;
      const bActive = b.active_breakpoint != null || b.style > 0 ? 1 : 0;
      if (bActive !== aActive) return bActive - aActive;
      const rankA = TRAIT_STYLE_RANK[a.style] ?? 0;
      const rankB = TRAIT_STYLE_RANK[b.style] ?? 0;
      if (rankB !== rankA) return rankB - rankA;
      if (b.count !== a.count) return b.count - a.count;
      if (!aActive && !bActive) {
        const minA = a.breakpoints?.[0] || 99;
        const minB = b.breakpoints?.[0] || 99;
        const progA = a.count / Math.max(1, minA);
        const progB = b.count / Math.max(1, minB);
        if (Math.abs(progB - progA) > 0.0001) return progB - progA;
      }
      return String(a.name || "").localeCompare(String(b.name || ""), "vi");
    });
    return out;
  }

  function getRoleVi(champ) {
    if (!champ) return "Chủ Lực";
    if (champ.role_vi) return champ.role_vi;
    const raw = String(champ.role || "").trim();
    if (ROLE_VI_MAP[raw]) return ROLE_VI_MAP[raw];
    const low = raw.toLowerCase();
    if (low.includes("tank")) return low.includes("attack") ? "Đỡ Đòn Vật Lý" : "Đỡ Đòn Phép";
    if (low.includes("marksman")) return low.includes("magic") ? "Xạ Thủ Phép" : "Xạ Thủ Vật Lý";
    if (low.includes("caster")) return low.includes("attack") ? "Pháp Sư Vật Lý" : "Pháp Sư Phép";
    if (low.includes("fighter")) return low.includes("magic") ? "Đấu Sĩ Phép" : "Đấu Sĩ Vật Lý";
    if (low.includes("assassin") || low.includes("reaper")) return low.includes("magic") ? "Sát Thủ Phép" : "Sát Thủ Vật Lý";
    if (low.includes("specialist")) return low.includes("hybrid") ? "Đặc Thù Hỗn Hợp" : low.includes("attack") ? "Đặc Thù Vật Lý" : "Đặc Thù Phép";
    return (Number(champ.range) || 1) <= 1 ? "Đấu Sĩ Cận Chiến" : "Chủ Lực Tầm Xa";
  }

  function getRoleManaHint(champ) {
    const low = String(champ?.role || champ?.role_vi || "").toLowerCase();
    if (low.includes("tank") || low.includes("đỡ đòn")) {
      return "Đỡ Đòn: Hồi năng lượng khi chịu sát thương & ưu tiên hút mục tiêu đối thủ.";
    }
    if (low.includes("caster") || low.includes("pháp sư")) {
      return "Pháp Sư: Tự hồi năng lượng mỗi giây để tung chiêu liên tục.";
    }
    if (low.includes("marksman") || low.includes("xạ thủ")) {
      return "Xạ Thủ: Hồi +10 năng lượng mỗi đòn đánh thường, mạnh về tốc đánh & chí mạng.";
    }
    if (low.includes("fighter") || low.includes("đấu sĩ")) {
      return "Đấu Sĩ: Có Hút Máu Toàn Phần tự nhiên & hồi năng lượng ổn định khi áp sát.";
    }
    if (low.includes("assassin") || low.includes("reaper") || low.includes("sát thủ")) {
      return "Sát Thủ: Áp sát nhanh, ưu tiên dồn sát thương mục tiêu máu thấp.";
    }
    return "Đặc Thù: Cơ chế năng lượng & lối đánh riêng biệt theo bộ kỹ năng.";
  }

  function inferChampDamageType(champ) {
    if (!champ) return "magic";
    const explicit = String(champ.damage_type || "").toLowerCase().trim();
    if (explicit === "physical" || explicit === "magic" || explicit === "hybrid" || explicit === "true") {
      return explicit;
    }
    const roleLow = String(champ.role || "").toLowerCase();
    const rich = String(champ.skill?.desc_rich || "");
    const desc = String(champ.skill?.desc || "").toLowerCase();
    const hasAd = /\[ad\]|sát thương vật lý|physical damage|stvl|smck/i.test(rich + " " + desc);
    const hasAp = /\[ap\]|sát thương phép|magic damage|smpt/i.test(rich + " " + desc);
    const hasTrue = /\[true\]|sát thương chuẩn|true damage/i.test(rich + " " + desc);

    if (roleLow.includes("hybrid")) return "hybrid";
    if (hasTrue && !hasAd && !hasAp) return "true";
    if (hasAd && hasAp) return "hybrid";
    if (roleLow.includes("attack")) return hasAp && !hasAd ? "hybrid" : "physical";
    if (roleLow.includes("magic")) return hasAd && !hasAp ? "hybrid" : "magic";
    if (hasAd) return "physical";
    if (hasAp) return "magic";
    return "magic";
  }

  function damageTypeMeta(rawType) {
    const low = String(rawType || "magic").toLowerCase().trim();
    if (low === "physical" || low === "ad") {
      return { key: "ad", apiKey: "physical", label: "Vật Lý (AD)", shortLabel: "AD", pillCls: "dmg-pill--ad" };
    }
    if (low === "magic" || low === "ap") {
      return { key: "ap", apiKey: "magic", label: "Phép (AP)", shortLabel: "AP", pillCls: "dmg-pill--ap" };
    }
    if (low === "true") {
      return { key: "true", apiKey: "true", label: "Chuẩn", shortLabel: "Chuẩn", pillCls: "dmg-pill--true" };
    }
    return { key: "hybrid", apiKey: "hybrid", label: "Hỗn Hợp", shortLabel: "AD/AP", pillCls: "dmg-pill--hybrid" };
  }

  function extractPassiveActiveSplit(text) {
    const raw = String(text || "").trim();
    if (!raw) return { passive: "", active: "" };
    const passiveRe = /(?:^|[.\n·]\s*)(?:Nội\s*tại|Passive)\s*:\s*/i;
    const activeRe = /(?:^|[.\n·]\s*)(?:Kích\s*hoạt|Active)\s*:\s*/i;
    const pMatch = raw.match(passiveRe);
    const aMatch = raw.match(activeRe);
    if (!pMatch && !aMatch) return { passive: "", active: "" };
    let passive = "";
    let active = "";
    if (pMatch && aMatch) {
      const pStart = pMatch.index + pMatch[0].length;
      const aStart = aMatch.index + aMatch[0].length;
      if (pMatch.index < aMatch.index) {
        passive = raw.slice(pStart, aMatch.index).replace(/[·\s]+$/, "").trim();
        active = raw.slice(aStart).trim();
      } else {
        active = raw.slice(aStart, pMatch.index).replace(/[·\s]+$/, "").trim();
        passive = raw.slice(pStart).trim();
      }
    } else if (pMatch) {
      passive = raw.slice(pMatch.index + pMatch[0].length).trim();
    } else if (aMatch) {
      active = raw.slice(aMatch.index + aMatch[0].length).trim();
    }
    return { passive, active };
  }

  function extractRichSpellFromPlain(plainDesc, damageType = "magic") {
    let text = String(plainDesc || "").trim();
    if (!text) return "";
    const defaultTok = damageType === "physical" ? "ad" : damageType === "true" ? "true" : "ap";

    text = text.replace(
      /(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?){1,2}%?)\s*(sát thương vật lý|STVL|SMCK|physical damage)/gi,
      "[ad]$1 $2[/ad]"
    );
    text = text.replace(
      /(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?){1,2}%?)\s*(sát thương phép|SMPT|magic damage)/gi,
      "[ap]$1 $2[/ap]"
    );
    text = text.replace(
      /(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?){1,2}%?)\s*(sát thương chuẩn|true damage)/gi,
      "[true]$1 $2[/true]"
    );
    text = text.replace(
      /(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?){1,2}%?)\s*(lá chắn|giáp ảo|shield)/gi,
      "[shield]$1 $2[/shield]"
    );
    text = text.replace(
      /(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?){1,2}%?)\s*(Máu tối đa|Máu|hồi máu|health|heal)/gi,
      "[hp]$1 $2[/hp]"
    );
    text = text.replace(
      /(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?){1,2}%?)\s*(Tốc Độ Đánh|tốc đánh|Attack Speed)/gi,
      "[as]$1 $2[/as]"
    );
    text = text.replace(
      /(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?){1,2}%?)\s*(Giáp|Armor)/gi,
      "[armor]$1 $2[/armor]"
    );
    text = text.replace(
      /(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?){1,2}%?)\s*(Kháng Phép|Magic Resist)/gi,
      "[mr]$1 $2[/mr]"
    );
    // Tag remaining standalone 3-star scaling triples (e.g. 220/330/500) using champion primary damage type
    text = text.replace(
      /(?<!\[[a-z]+\])(\b\d+(?:\.\d+)?\/\d+(?:\.\d+)?\/\d+(?:\.\d+)?%?)(?!\s*\[\/)/g,
      `[${defaultTok}]$1[/${defaultTok}]`
    );
    text = text.replace(
      /\b(Cào Xé|Phân Tách|Vết Thương Sâu|Thiêu Đốt|Tê Tái|Choáng|Hất Tung|Hút Máu Toàn Phần)\b/gi,
      "[kw]$1[/kw]"
    );
    return text;
  }

  function parseScalingsFromDesc(descText, damageType = "magic") {
    const text = String(descText || "");
    if (!text) return [];
    const results = [];
    const seen = new Set();
    const re = /(\d+(?:\.\d+)?)\/(\d+(?:\.\d+)?)\/(\d+(?:\.\d+)?)(%?)\s*([^.,·;\n]{0,36})/g;
    let m;
    while ((m = re.exec(text)) !== null && results.length < 5) {
      const vals = [Number(m[1]), Number(m[2]), Number(m[3])];
      if (vals.some((v) => !Number.isFinite(v))) continue;
      const unit = m[4] || "";
      const ctx = String(m[5] || "").trim();
      const ctxLow = ctx.toLowerCase();
      let type = damageType === "physical" ? "ad" : damageType === "true" ? "true" : "ap";
      let label = "Sát thương";
      if (/lá chắn|giáp ảo|shield/.test(ctxLow)) {
        type = "shield";
        label = "Lá chắn";
      } else if (/hồi máu|máu|heal|hp/.test(ctxLow)) {
        type = "hp";
        label = "Hồi máu / Máu";
      } else if (/vật lý|stvl|smck|physical/.test(ctxLow)) {
        type = "ad";
        label = "Sát thương Vật lý";
      } else if (/phép|smpt|magic/.test(ctxLow)) {
        type = "ap";
        label = "Sát thương Phép";
      } else if (/chuẩn|true/.test(ctxLow)) {
        type = "true";
        label = "Sát thương Chuẩn";
      } else if (/tốc đánh|tốc độ đánh|attack speed/.test(ctxLow)) {
        type = "as";
        label = "Tốc độ đánh";
      } else if (/giáp|armor/.test(ctxLow)) {
        type = "armor";
        label = "Giáp";
      } else if (/kháng phép|mr/.test(ctxLow)) {
        type = "mr";
        label = "Kháng phép";
      } else if (/giây|choáng|sec/.test(ctxLow)) {
        type = "utility";
        label = "Thời lượng";
      }
      const sig = `${label}:${vals.join("/")}${unit}`;
      if (seen.has(sig)) continue;
      seen.add(sig);
      results.push({ label, type, values: vals, unit });
    }
    return results;
  }

  function highlightStarTriplesSafe(escapedChunk, activeStar = 2) {
    const idx = Math.min(2, Math.max(0, Number(activeStar) - 1));
    return escapedChunk.replace(
      /\b(\d+(?:\.\d+)?)\/(\d+(?:\.\d+)?)\/(\d+(?:\.\d+)?)(%?)/g,
      (_, v1, v2, v3, unit) => {
        const parts = [v1, v2, v3].map((v, i) =>
          i === idx
            ? `<strong class="spell-star-active">${v}${unit}</strong>`
            : `<span class="spell-star-dim">${v}${unit}</span>`
        );
        return parts.join('<span class="spell-star-sep">/</span>');
      }
    );
  }

  function renderRichSpellHtml(rawRichOrPlain, activeStar = 2) {
    const escaped = escapeHtml(String(rawRichOrPlain || "").trim());
    if (!escaped) return "";
    const allowedTags = ["ad", "ap", "true", "hp", "shield", "armor", "mr", "as", "kw"];
    let html = escaped;
    for (const tag of allowedTags) {
      const re = new RegExp(`\\[${tag}\\]([\\s\\S]*?)\\[\\/${tag}\\]`, "g");
      html = html.replace(re, (_, inner) => {
        const innerStar = highlightStarTriplesSafe(inner, activeStar);
        return `<span class="spell-tok--${tag}">${innerStar}</span>`;
      });
    }
    // Highlight any remaining untagged v1/v2/v3 outside HTML tags
    html = html.replace(/(<[^>]+>)|([^<]+)/g, (full, tagPart, textPart) => {
      if (tagPart) return tagPart;
      return highlightStarTriplesSafe(textPart, activeStar);
    });
    // Bold Nội tại: / Kích hoạt: prefixes nicely
    html = html.replace(
      /(^|[.\n·]\s*)(Nội\s*tại|Passive|Kích\s*hoạt|Active)(\s*:)/gi,
      '$1<strong class="spell-section-label">$2$3</strong>'
    );
    return html;
  }

  const AUGMENT_TOKEN_CLASS_MAP = {
    gold: "aug-tok--gold",
    mana: "aug-tok--mana",
    crit: "aug-tok--crit",
    stat: "aug-tok--stat",
    ad: "spell-tok--ad",
    ap: "spell-tok--ap",
    true: "spell-tok--true",
    hp: "spell-tok--hp",
    shield: "spell-tok--shield",
    armor: "spell-tok--armor",
    mr: "spell-tok--mr",
    as: "spell-tok--as",
    kw: "spell-tok--kw",
  };

  function renderRichAugmentSegment(rawSegment) {
    let html = escapeHtml(String(rawSegment || "").trim());
    if (!html) return "";
    for (const [tag, cls] of Object.entries(AUGMENT_TOKEN_CLASS_MAP)) {
      const re = new RegExp(`\\[${tag}\\]([\\s\\S]*?)\\[\\/${tag}\\]`, "gi");
      html = html.replace(re, (_, inner) => `<span class="${cls}">${inner}</span>`);
    }
    return html.replace(/\n/g, "<br>");
  }

  function renderRichAugmentHtml(aug) {
    const rawRich =
      typeof aug === "string"
        ? formatAugmentDescRichJs(aug)
        : aug?.desc_rich
        ? normalizeAugmentPlainText(aug.desc_rich)
        : formatAugmentDescRichJs(aug?.desc_vi || aug?.desc || aug?.desc_en || "");
    if (!rawRich) {
      return '<p class="aug-modal-para">Chưa có mô tả chi tiết cho lõi nâng cấp này.</p>';
    }

    const paragraphs = rawRich
      .split(/\n{2,}/)
      .map((p) => p.trim())
      .filter(Boolean);

    if (!paragraphs.length) {
      return '<p class="aug-modal-para">Chưa có mô tả chi tiết cho lõi nâng cấp này.</p>';
    }

    const isGlossaryParagraph = (para, idx) => {
      if (idx === 0) return false;
      const plain = para.replace(/\[\/?[a-z]+\]/gi, "").trim();
      if (/^[^:]{2,40}:\s+/.test(plain)) return true;
      if (/^(?:ĐTCL|Giải\s+Vô\s+Địch|Gói\s+trang\s+bị|Lưu\s+ý|Tactician|Nấm\s+có|Cần\s+|Không\s+thể)/i.test(plain)) {
        return true;
      }
      return plain.length <= 95 && !plain.endsWith(".");
    };

    return paragraphs
      .map((para, idx) => {
        const rendered = renderRichAugmentSegment(para);
        if (isGlossaryParagraph(para, idx)) {
          return `<p class="aug-modal-glossary">${rendered}</p>`;
        }
        return `<p class="aug-modal-para">${rendered}</p>`;
      })
      .join("");
  }

  function enrichChampionClientFallback(champ) {
    if (!champ || typeof champ !== "object") return champ;
    champ.role_vi = getRoleVi(champ);
    champ.damage_type = inferChampDamageType(champ);

    const st = champ.stats && typeof champ.stats === "object" ? { ...champ.stats } : {};
    if (st.ap == null) st.ap = 100;
    if (st.critChance == null) st.critChance = 0.25;
    if (st.critMultiplier == null) st.critMultiplier = 1.4;
    if (st.hp != null && (!Array.isArray(st.hp_by_star) || st.hp_by_star.length < 3)) {
      const hp1 = Number(st.hp) || 0;
      st.hp_by_star = [Math.round(hp1), Math.round(hp1 * 1.8), Math.round(hp1 * 3.24)];
    }
    if (st.damage != null && (!Array.isArray(st.ad_by_star) || st.ad_by_star.length < 3)) {
      const ad1 = Number(st.damage) || 0;
      st.ad_by_star = [Math.round(ad1), Math.round(ad1 * 1.5), Math.round(ad1 * 2.25)];
    }
    const asVal = Number(st.attackSpeed);
    if (st.dps == null && st.damage != null && Number.isFinite(asVal) && asVal > 0) {
      st.dps = Math.round(Number(st.damage) * asVal * 10) / 10;
    }
    if (
      (!Array.isArray(st.dps_by_star) || st.dps_by_star.length < 3) &&
      Array.isArray(st.ad_by_star) &&
      st.ad_by_star.length >= 3 &&
      Number.isFinite(asVal) &&
      asVal > 0
    ) {
      st.dps_by_star = st.ad_by_star.map((ad) => Math.round(ad * asVal * 10) / 10);
    }
    champ.stats = st;

    const sk = champ.skill && typeof champ.skill === "object" ? { ...champ.skill } : { name: champ.name, desc: "" };
    if (!sk.desc_rich && sk.desc) {
      sk.desc_rich = extractRichSpellFromPlain(sk.desc, champ.damage_type);
    }
    if (!sk.passive && !sk.active && (sk.desc_rich || sk.desc)) {
      const split = extractPassiveActiveSplit(sk.desc_rich || sk.desc);
      if (split.passive) sk.passive = split.passive;
      if (split.active) sk.active = split.active;
    }
    if (!Array.isArray(sk.scalings) || !sk.scalings.length) {
      sk.scalings = parseScalingsFromDesc(sk.desc || "", champ.damage_type);
    }
    champ.skill = sk;
    return champ;
  }

  function hexIndexToCoord(idx) {
    const n = Number(idx);
    if (!Number.isInteger(n) || n < 0 || n >= BOARD_SIZE) return "";
    const r = Math.floor(n / BOARD_COLS);
    const c = (n % BOARD_COLS) + 1;
    return `${BOARD_ROW_LETTERS[r]}${c}`;
  }

  function coordToHexIndex(coord) {
    const m = String(coord || "").trim().toUpperCase().match(/^([A-D])([1-7])$/);
    if (!m) return -1;
    const r = BOARD_ROW_LETTERS.indexOf(m[1]);
    const c = Number(m[2]) - 1;
    return r * BOARD_COLS + c;
  }

  function parseHexCoordsFromText(text) {
    const raw = String(text || "").toUpperCase();
    if (!raw) return [];
    const found = new Set();
    // Range notation like A1-A7 or C2-C6
    const rangeRe = /\b([A-D])([1-7])\s*[-–]\s*([A-D])([1-7])\b/g;
    let m;
    while ((m = rangeRe.exec(raw)) !== null) {
      const r1 = BOARD_ROW_LETTERS.indexOf(m[1]);
      const c1 = Number(m[2]) - 1;
      const r2 = BOARD_ROW_LETTERS.indexOf(m[3]);
      const c2 = Number(m[4]) - 1;
      if (r1 === r2) {
        for (let c = Math.min(c1, c2); c <= Math.max(c1, c2); c += 1) {
          found.add(r1 * BOARD_COLS + c);
        }
      } else {
        found.add(r1 * BOARD_COLS + c1);
        found.add(r2 * BOARD_COLS + c2);
      }
    }
    // Single coordinates like A2, A6, C2/C6, D7
    const singleRe = /\b([A-D])([1-7])\b/g;
    while ((m = singleRe.exec(raw)) !== null) {
      const idx = coordToHexIndex(`${m[1]}${m[2]}`);
      if (idx >= 0) found.add(idx);
    }

    // Fallback: concrete Vietnamese KB positional hints when no explicit A1..D7 coord is written
    if (found.size === 0) {
      const norm = normalizeText(text);
      if (/hang 1 goc ngoai|o ngoai cung hang 1|tach tank 2 goc|2 goc hang dau/.test(norm)) {
        found.add(0);
        found.add(6);
      } else if (/giua cum tuyen truoc|doi dien solo tank|chech truoc tank chinh/.test(norm)) {
        found.add(2);
        found.add(3);
        found.add(4);
      } else if (/hang 2\s*\/\s*hang 3|hang 2 hoac hang 3|hang 2 hoac 3/.test(norm)) {
        found.add(8);
        found.add(12);
        found.add(15);
        found.add(19);
      } else if (/goc chan duong/.test(norm)) {
        found.add(0);
        found.add(6);
        found.add(21);
        found.add(27);
      } else if (/cheo goc carry|goc cheo doi dien/.test(norm)) {
        found.add(21);
        found.add(27);
      }
    }

    return Array.from(found).sort((a, b) => a - b);
  }

  function mirrorHexIndex(idx) {
    const n = Number(idx);
    if (!Number.isInteger(n) || n < 0 || n >= BOARD_SIZE) return n;
    const r = Math.floor(n / BOARD_COLS);
    const c = n % BOARD_COLS;
    return r * BOARD_COLS + (BOARD_COLS - 1 - c);
  }

  function mirrorSlotsArray(slots) {
    const out = Array(BOARD_SIZE).fill(null);
    for (let idx = 0; idx < BOARD_SIZE; idx += 1) {
      if (slots[idx]) out[mirrorHexIndex(idx)] = slots[idx];
    }
    return out;
  }

  function computeUtilityCoverage(champIds = [], itemIds = []) {
    const shredSources = new Set();
    const sunderSources = new Set();
    const woundsSources = new Set();

    const uniqueChamps = Array.from(new Set((champIds || []).filter(Boolean)));
    let totalGold = 0;
    for (const cid of uniqueChamps) {
      const ch = resolveChamp(cid);
      if (!ch) continue;
      totalGold += Number(ch.cost) || 1;
      const desc = normalizeText(`${ch.skill?.desc || ""} ${ch.skill?.desc_rich || ""}`);
      const cName = champDisplayName(ch);
      if (/\bshred\b|cao xe|giam khang phep/.test(desc)) shredSources.add(cName);
      if (/\bsunder\b|phan tach|giam giap/.test(desc)) sunderSources.add(cName);
      if (/\bwound|vet thuong sau|giam hoi mau/.test(desc)) woundsSources.add(cName);
    }

    for (const iid of itemIds || []) {
      if (!iid) continue;
      const it = resolveItem(iid);
      const id = it?.id || String(iid);
      const label = it ? itemDisplayName(it) : String(iid);
      const blob = normalizeText(`${id} ${it?.name_en || ""} ${it?.name_vi || ""} ${it?.desc_vi || it?.desc || ""}`);
      if (UTILITY_SHRED_ITEM_IDS.has(id) || /ionicspark|voidstaff|statikk|no set|truong hu vo|dao dien|cao xe|\bshred\b/.test(blob)) {
        shredSources.add(label);
      }
      if (UTILITY_SUNDER_ITEM_IDS.has(id) || /lastwhisper|evenshroud|cung xanh|giap vai nguyet than|phan tach|\bsunder\b/.test(blob)) {
        sunderSources.add(label);
      }
      if (UTILITY_WOUNDS_ITEM_IDS.has(id) || /sunfire|morello|redbuff|ao choang lua|quy thu|bua do|vet thuong sau|\bwound/.test(blob)) {
        woundsSources.add(label);
      }
    }

    return {
      shred: shredSources.size > 0,
      sunder: sunderSources.size > 0,
      wounds: woundsSources.size > 0,
      shred_sources: Array.from(shredSources),
      sunder_sources: Array.from(sunderSources),
      wounds_sources: Array.from(woundsSources),
      unit_count: uniqueChamps.length,
      total_gold: totalGold,
    };
  }

  function renderUtilityCoverageRailHtml(cov, { unitCount = null, totalGold = null } = {}) {
    const c = cov || { shred: false, sunder: false, wounds: false, shred_sources: [], sunder_sources: [], wounds_sources: [] };
    const uCount = unitCount != null ? unitCount : (c.unit_count ?? 0);
    const gold = totalGold != null ? totalGold : (c.total_gold ?? 0);

    const chip = (active, modCls, label, sources, missingHint) => {
      const tip = active && sources?.length
        ? `${label}: Đã có từ ${sources.join(", ")}`
        : `${label}: Chưa có (${missingHint})`;
      return `
        <span class="util-chip ${modCls}${active ? " util-chip--active" : ""}" title="${escapeHtml(tip)}">
          <span class="util-chip-dot" aria-hidden="true">${active ? "✓" : "○"}</span>
          <span>${escapeHtml(label)}</span>
        </span>
      `;
    };

    return `
      <div class="utility-coverage-chips">
        ${chip(c.shred, "util-chip--shred", "Giảm KP", c.shred_sources, "Nỏ Sét / Trượng Hư Vô")}
        ${chip(c.sunder, "util-chip--sunder", "Giảm Giáp", c.sunder_sources, "Cung Xanh / Giáp Vai")}
        ${chip(c.wounds, "util-chip--wounds", "Giảm Hồi Máu", c.wounds_sources, "Áo Choàng Lửa / Quỷ Thư / Bùa Đỏ")}
      </div>
      <div class="utility-board-meta">
        <span class="board-gold-pill" title="Tổng số tướng và tổng giá vàng cơ bản trên bàn cờ">
          ${uCount} tướng · ${gold} vàng
        </span>
      </div>
    `;
  }

  function buildStageHexMapClient(champIds, basePositioning = {}) {
    const out = {};
    const usedHex = new Set();
    const uniqueIds = Array.from(new Set((champIds || []).map((cid) => resolveChamp(cid)?.id || cid).filter(Boolean)));
    const remaining = [];

    for (const cid of uniqueIds) {
      const baseSlot = basePositioning && basePositioning[cid] !== undefined ? Number(basePositioning[cid]) : -1;
      if (Number.isInteger(baseSlot) && baseSlot >= 0 && baseSlot < BOARD_SIZE && !usedHex.has(baseSlot)) {
        out[cid] = baseSlot;
        usedHex.add(baseSlot);
      } else {
        remaining.push(cid);
      }
    }

    remaining.sort((a, b) => classifyRole(resolveChamp(a)) - classifyRole(resolveChamp(b)));
    for (const cid of remaining) {
      const roleTier = classifyRole(resolveChamp(cid));
      const order =
        roleTier === 0
          ? [3, 2, 4, 1, 5, 0, 6, 10, 9, 11, 8, 12, 7, 13]
          : roleTier === 1
          ? [10, 9, 11, 8, 12, 7, 13, 3, 2, 4, 1, 5, 0, 6]
          : [21, 27, 22, 26, 23, 25, 24, 14, 20, 15, 19, 16, 18, 17];
      const slot = order.find((idx) => !usedHex.has(idx));
      if (slot !== undefined) {
        out[cid] = slot;
        usedHex.add(slot);
      }
    }
    return out;
  }

  function enrichCompClientFallback(comp) {
    if (!comp || typeof comp !== "object") return comp;
    if (!state.champById.size) return comp;

    // 1. Traits normalized & canonically sorted
    if (Array.isArray(comp.traits) && comp.traits.length) {
      comp.traits = normalizeAndSortTraitSummaries(comp.traits);
    } else if (Array.isArray(comp.champions) && comp.champions.length) {
      comp.traits = computeLocalTraits(comp.champions, false);
    }

    const coreMap = comp.core_items || {};
    const champIds = (comp.champions || []).map((cid) => resolveChamp(cid)?.id || cid).filter(Boolean);
    const allCompItems = Object.values(coreMap).flat().filter(Boolean);

    // 2. Playstyle & difficulty
    if (!comp.playstyle) {
      const inferred = inferCompPlaystyle(comp);
      comp.playstyle = inferred.label.replace("Reroll Lv ", "Reroll Lv");
    }
    const psNorm = normalizeText(comp.playstyle);
    if (!comp.difficulty) {
      const highCostCount = champIds.filter((cid) => (resolveChamp(cid)?.cost || 1) >= 5).length;
      const unlockCount = champIds.filter((cid) => resolveChamp(cid)?.is_unlockable).length;
      if (psNorm.includes("fast 9") || highCostCount >= 2 || unlockCount >= 2) {
        comp.difficulty = "Khó";
      } else if (psNorm.includes("reroll lv5") || psNorm.includes("reroll lv6") || (comp.traits?.[0]?.count || 0) >= 6) {
        comp.difficulty = "Dễ";
      } else {
        comp.difficulty = "Trung bình";
      }
    }

    // 3. Damage profile (physical + magic + true == 100)
    if (!comp.damage_profile || typeof comp.damage_profile.physical !== "number") {
      let adW = 0;
      let apW = 0;
      let trueW = 0;
      for (const cid of champIds) {
        const ch = resolveChamp(cid);
        if (!ch) continue;
        const cItems = coreMap[cid] || [];
        const roleTier = classifyRole(ch);
        const weight = cItems.length >= 2 ? 2.4 : roleTier === 0 ? 0.5 : 1.2;
        const dt = inferChampDamageType(ch);
        if (dt === "physical") adW += weight;
        else if (dt === "magic") apW += weight;
        else if (dt === "true") trueW += weight;
        else {
          adW += weight * 0.5;
          apW += weight * 0.5;
        }
        for (const iid of cItems) {
          const it = resolveItem(iid);
          const ref = `${iid} ${it?.name_en || ""}`;
          if (AD_ITEM_HINT_RE.test(ref)) adW += 0.9;
          if (AP_ITEM_HINT_RE.test(ref)) apW += 0.9;
        }
      }
      const total = adW + apW + trueW;
      if (total > 0) {
        const phys = Math.round((adW / total) * 100);
        const tru = Math.round((trueW / total) * 100);
        const mag = Math.max(0, 100 - phys - tru);
        const tag = phys >= 60 ? "ad" : mag >= 60 ? "ap" : "hybrid";
        comp.damage_profile = { physical: phys, magic: mag, true: tru, tag };
      } else {
        comp.damage_profile = { physical: 50, magic: 50, true: 0, tag: "hybrid" };
      }
    }

    // 4. Star targets (explicit 3-star carries for reroll comps) & per-champion target star levels
    if (!Array.isArray(comp.star_targets)) {
      if (psNorm.includes("reroll")) {
        const targets = champIds
          .filter((cid) => {
            const ch = resolveChamp(cid);
            const cost = ch?.cost || 1;
            const itemCnt = (coreMap[cid] || []).length;
            return cost <= 3 && itemCnt >= 1;
          })
          .sort((a, b) => (coreMap[b]?.length || 0) - (coreMap[a]?.length || 0))
          .slice(0, 3);
        comp.star_targets = targets;
      } else {
        comp.star_targets = [];
      }
    }
    if (!comp.star_levels || typeof comp.star_levels !== "object" || !Object.keys(comp.star_levels).length) {
      comp.star_levels = computeCompStarLevelsClient(comp, "final");
    }

    // 5. Stage boards: early_board (Lv4-5) & mid_board (Lv6-7)
    const earlySource = Array.isArray(comp.early_champions) && comp.early_champions.length
      ? comp.early_champions.map((cid) => resolveChamp(cid)?.id || cid).filter(Boolean)
      : [];

    if (!comp.early_board || !Object.keys(comp.early_board).length) {
      const cheapFromFinal = champIds
        .slice()
        .sort((a, b) => (resolveChamp(a)?.cost || 1) - (resolveChamp(b)?.cost || 1));
      const earlySet = [];
      for (const cid of [...earlySource, ...cheapFromFinal]) {
        if (!earlySet.includes(cid) && (resolveChamp(cid)?.cost || 1) <= 3) {
          earlySet.push(cid);
        }
        if (earlySet.length >= 5) break;
      }
      if (earlySet.length < 4) {
        for (const cid of cheapFromFinal) {
          if (!earlySet.includes(cid)) earlySet.push(cid);
          if (earlySet.length >= 4) break;
        }
      }
      comp.early_board = buildStageHexMapClient(earlySet.slice(0, 5), {});
    }

    if (!comp.mid_board || !Object.keys(comp.mid_board).length) {
      const midCandidates = [];
      const coreSorted = champIds.slice().sort((a, b) => {
        const ia = (coreMap[a] || []).length;
        const ib = (coreMap[b] || []).length;
        const ca = resolveChamp(a)?.cost || 1;
        const cb = resolveChamp(b)?.cost || 1;
        if ((ca <= 4 ? 0 : 1) !== (cb <= 4 ? 0 : 1)) return (ca <= 4 ? 0 : 1) - (cb <= 4 ? 0 : 1);
        if (ib !== ia) return ib - ia;
        return ca - cb;
      });
      for (const cid of [...earlySource.slice(0, 3), ...coreSorted]) {
        if (!midCandidates.includes(cid)) midCandidates.push(cid);
        if (midCandidates.length >= 7) break;
      }
      comp.mid_board = buildStageHexMapClient(midCandidates.slice(0, 7), comp.positioning || {});
    }

    // 6. Item holders transfer map (Early Holder -> Final Carry)
    if (!Array.isArray(comp.item_holders) || !comp.item_holders.length) {
      const holders = [];
      const carries = Object.entries(coreMap)
        .filter(([, items]) => Array.isArray(items) && items.length >= 2)
        .sort((a, b) => b[1].length - a[1].length)
        .slice(0, 2);

      const earlyPool = Object.keys(comp.early_board || {}).filter((cid) => (resolveChamp(cid)?.cost || 1) <= 3);
      for (const [carryRaw, items] of carries) {
        const carry = resolveChamp(carryRaw);
        const carryId = carry?.id || carryRaw;
        const carryCost = carry?.cost || 4;
        if (carryCost <= 2) {
          holders.push({
            early_champ: carryId,
            target_carry: carryId,
            items: items.slice(0, 3),
            note: `Cầm thẳng đồ trên ${champDisplayName(carry)} từ đầu trận và slow-roll lên 3★.`,
          });
          continue;
        }
        const carryDmg = inferChampDamageType(carry);
        const carryRole = classifyRole(carry);
        let bestEarly = earlyPool.find((eid) => {
          if (eid === carryId) return false;
          const ec = resolveChamp(eid);
          return ec && classifyRole(ec) === carryRole && inferChampDamageType(ec) === carryDmg;
        });
        if (!bestEarly) {
          bestEarly = earlyPool.find((eid) => eid !== carryId && classifyRole(resolveChamp(eid)) === carryRole);
        }
        if (!bestEarly) {
          bestEarly = earlyPool.find((eid) => eid !== carryId) || carryId;
        }
        holders.push({
          early_champ: bestEarly,
          target_carry: carryId,
          items: items.slice(0, 3),
          note:
            bestEarly === carryId
              ? `Ghép thẳng đồ chuẩn cho ${champDisplayName(carry)} ngay khi có mảnh.`
              : `Cho ${champDisplayName(bestEarly)} cầm tạm đồ giữ máu vòng 2–3, sau đó chuyển sang ${champDisplayName(carry)} ở vòng 4-2.`,
        });
      }
      comp.item_holders = holders;
    }

    // 7. Carousel component priority
    if (!Array.isArray(comp.carousel_priority) || !comp.carousel_priority.length) {
      const compCounts = new Map();
      for (const iid of allCompItems) {
        const it = resolveItem(iid);
        if (!it) continue;
        if (it.category === "component") {
          compCounts.set(it.id, (compCounts.get(it.id) || 0) + 1);
        } else if (Array.isArray(it.components)) {
          for (const cid of it.components) {
            const cObj = resolveItem(cid);
            const key = cObj?.id || cid;
            compCounts.set(key, (compCounts.get(key) || 0) + 1);
          }
        }
      }
      comp.carousel_priority = Array.from(compCounts.entries())
        .sort((a, b) => b[1] - a[1])
        .slice(0, 5)
        .map(([id]) => id);
    }

    // 8. When to play triggers
    if (!Array.isArray(comp.when_to_play) || !comp.when_to_play.length) {
      const bullets = [];
      const topTrait = (comp.traits || []).find((t) => t.active_breakpoint != null);
      const topCarryId = Object.keys(coreMap)[0] || champIds[0];
      const topCarry = resolveChamp(topCarryId);
      if (topTrait) {
        bullets.push(`Ra khung sớm ${topTrait.name} hoặc nhận được Ấn ${topTrait.name} ở vòng 2-1.`);
      }
      if (comp.carousel_priority.length >= 2) {
        const c1 = itemDisplayName(comp.carousel_priority[0]);
        const c2 = itemDisplayName(comp.carousel_priority[1]);
        bullets.push(`Khởi đầu có mảnh ${c1} + ${c2} để ghép đồ sớm cho ${topCarry ? champDisplayName(topCarry) : "chủ lực"}.`);
      }
      if (psNorm.includes("reroll")) {
        bullets.push(`Ít nhà tranh bài ${topCarry ? champDisplayName(topCarry) : ""} — giữ mốc 50 vàng để slow-roll lên 3★.`);
      } else if (psNorm.includes("fast 9")) {
        bullets.push("Đánh chuỗi thắng hoặc có lõi Kinh Tế mạnh để lên cấp 9 giữ máu cao.");
      } else {
        bullets.push("Giữ máu ổn định đến 4-2 và roll tìm khung chủ lực 4 vàng 2★.");
      }
      comp.when_to_play = bullets.slice(0, 4);
    }

    // 9. Augment priority 3-pillar formula
    if (!Array.isArray(comp.augment_priority) || !comp.augment_priority.length) {
      if (psNorm.includes("fast 9")) {
        comp.augment_priority = ["Kinh Tế", "Trang Bị", "Chiến Đấu"];
      } else if (psNorm.includes("reroll")) {
        comp.augment_priority = ["Roll / Kinh Tế", "Chiến Đấu", "Trang Bị"];
      } else {
        comp.augment_priority = ["Trang Bị", "Chiến Đấu", "Kinh Tế"];
      }
    }

    // 10. Utility coverage
    if (!comp.utility_coverage || typeof comp.utility_coverage.shred !== "boolean") {
      comp.utility_coverage = computeUtilityCoverage(champIds, allCompItems);
    }

    return comp;
  }

  function getChampTopBisItems(champId, limit = 4) {
    const champ = resolveChamp(champId);
    const cid = champ?.id || champId;
    const bisList = [];
    const seen = new Set();
    let avoidItems = [];
    let kbNote = "";

    const kbBis = resolveKbChampionBis(state.knowledgeBase, cid);
    if (kbBis) {
      for (const entry of kbBis.items || []) {
        const it = resolveItem(entry.item_id || entry.id || entry.name);
        const id = it?.id || entry.item_id || entry.id;
        if (id && !seen.has(id)) {
          seen.add(id);
          bisList.push(it || { id, name: entry.name || id, icon_url: entry.icon_url, online_icon_url: entry.online_icon_url });
        }
      }
      avoidItems = (kbBis.avoid_items || []).map((entry) => {
        const it = resolveItem(entry.item_id || entry.id || entry.name);
        return it || { id: entry.item_id || entry.id, name: entry.name || entry.item_id, icon_url: entry.icon_url, online_icon_url: entry.online_icon_url };
      });
      kbNote = kbBis.note || "";
    }

    if (bisList.length < limit) {
      const counts = new Map();
      for (const comp of state.baseComps || []) {
        const items = comp.core_items?.[cid] || [];
        for (const iid of items) {
          const it = resolveItem(iid);
          const id = it?.id || iid;
          if (!seen.has(id)) counts.set(id, (counts.get(id) || 0) + 1);
        }
      }
      const sortedExtra = Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
      for (const [id] of sortedExtra) {
        if (bisList.length >= limit) break;
        const it = resolveItem(id);
        if (it) {
          seen.add(id);
          bisList.push(it);
        }
      }
    }

    let unlockRule = null;
    if (champ?.is_unlockable && Array.isArray(state.knowledgeBase?.unlock_rules)) {
      unlockRule =
        state.knowledgeBase.unlock_rules.find(
          (u) => u.champion_id === cid || normalizeText(u.title || "").includes(normalizeText(champDisplayName(champ)))
        ) || null;
    }

    return { items: bisList.slice(0, limit), avoidItems, kbNote, unlockRule };
  }

  const EMBLEM_TRAIT_OVERRIDES_CLIENT = {
    da_oceansong19_emblem: "DA_OceanSong19",
    da_illbeats19_emblem: "DA_Illbeats19",
    tft_emblem_changeme: "DA_Prodigy19",
  };

  const EMBLEM_ROLE_PROFILES_CLIENT = {
    DA_Arcanist19: {
      primary: ["Magic Caster", "Magic Fighter", "Magic Specialist"],
      secondary: ["Attack Caster", "Magic Marksman", "Magic Assassin"],
      reason: "Chủ lực phép nhận thêm SMPT & +10 năng lượng mỗi hạ gục",
    },
    DA_Prodigy19: {
      primary: ["Magic Caster", "Magic Tank", "Magic Fighter"],
      secondary: ["Magic Specialist", "Attack Caster", "Hybrid Specialist"],
      reason: "Tung chiêu đều cộng dồn Máu tối đa theo năng lượng tiêu hao",
    },
    DA_Manager19: {
      primary: ["Magic Caster", "Magic Specialist", "Attack Caster"],
      secondary: ["Magic Tank", "Magic Fighter"],
      reason: "Tung kỹ năng liên tục tiếp năng lượng cho đồng minh Ô Hào Quang",
    },
    DA_Virtuosos19: {
      primary: ["Magic Caster", "Attack Caster", "Magic Specialist"],
      secondary: ["Magic Fighter", "Attack Marksman"],
      reason: "Kỹ năng diện rộng gây Mê Hoặc, kích hiệu ứng thưởng Cổ Điển",
    },
    DA_Bodyguard19: {
      primary: ["Attack Tank", "Magic Tank", "Attack Fighter", "Magic Fighter"],
      secondary: ["Attack Specialist", "Magic Specialist", "Attack Assassin"],
      reason: "Tuyến đầu chuyển hóa Giáp/Kháng Phép thành SMCK & SMPT giao tranh",
    },
    DA_Juggernaut19: {
      primary: ["Attack Fighter", "Magic Fighter", "Attack Tank", "Magic Tank"],
      secondary: ["Attack Assassin", "Magic Specialist"],
      reason: "Tuyến đầu Không Thể Cản Phá + khuếch đại sát thương theo Máu tối đa",
    },
    DA_Frontman19: {
      primary: ["Attack Tank", "Magic Tank", "Attack Fighter", "Magic Fighter"],
      secondary: ["Magic Specialist", "Attack Specialist"],
      reason: "Lượng Máu lớn tối ưu đòn đánh phép theo % Máu tối đa mỗi 5 giây",
    },
    DA_Mosher19: {
      primary: ["Attack Fighter", "Attack Assassin", "Magic Fighter", "Attack Marksman"],
      secondary: ["Magic Assassin", "Attack Caster"],
      reason: "Tướng dồn sát thương kết liễu, gây thêm tới 40% sát thương theo Máu mất",
    },
    DA_Renegade19: {
      primary: ["Attack Assassin", "Attack Marksman", "Attack Caster", "Magic Assassin"],
      secondary: ["Attack Fighter", "Magic Caster"],
      reason: "Chủ lực chí mạng tận dụng +40% sát thương chí mạng Ngoại Đạo",
    },
    DA_Swiftstriker19: {
      primary: ["Attack Marksman", "Magic Marksman", "Attack Fighter"],
      secondary: ["Attack Assassin", "Attack Caster"],
      reason: "Đánh tay tốc độ cao liên tục kích sát thương chuẩn theo giai đoạn",
    },
    DA_Hitmaker19: {
      primary: ["Attack Marksman", "Attack Caster", "Magic Marksman"],
      secondary: ["Magic Caster", "Attack Fighter"],
      reason: "Xạ thủ/chủ lực tuyến sau tận dụng tối đa sát thương Hitmaker",
    },
    DA_Choreographer19: {
      primary: ["Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Fighter"],
      secondary: ["Attack Tank", "Magic Tank", "Attack Caster"],
      reason: "Linh hoạt hàng trước (+25% hồi máu/lá chắn) hoặc hàng sau (+20% tốc đánh)",
    },
    DA_Pentakill19: {
      primary: ["Attack Fighter", "Magic Fighter", "Attack Marksman", "Magic Caster"],
      secondary: ["Attack Assassin", "Attack Tank", "Magic Tank"],
      reason: "Chủ lực nhận khuếch đại sát thương & giảm sát thương khi hạ gục",
    },
    DA_KDA19: {
      primary: ["Magic Caster", "Attack Marksman", "Magic Fighter", "Attack Fighter"],
      secondary: ["Attack Caster", "Magic Tank", "Attack Tank"],
      reason: "Đứng Ô Hào Quang K/DA nhận tối đa Máu, SMCK & SMPT",
    },
    DA_IonicSpark19: {
      primary: ["Magic Fighter", "Magic Caster", "Magic Tank", "Attack Marksman"],
      secondary: ["Attack Fighter", "Attack Tank"],
      reason: "Khai thác sát thương & nội tại xuyên tuyến của Ionic Spark",
    },
    DA_Heartsteel19: {
      primary: ["Attack Fighter", "Magic Caster", "Attack Marksman", "Magic Tank"],
      secondary: ["Magic Fighter", "Attack Tank", "Attack Caster"],
      reason: "Kích hoạt hiệu ứng Bias (+125% thưởng Heartsteel) trên chủ lực",
    },
    DA_OceanSong19: {
      primary: ["Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Tank"],
      secondary: ["Magic Fighter", "Attack Tank", "Attack Caster"],
      reason: "Tối ưu sát thương hoặc chống chịu trong đội hình Beach Pop",
    },
    DA_DemonVision19: {
      primary: ["Attack Fighter", "Attack Marksman", "Attack Assassin", "Magic Fighter"],
      secondary: ["Magic Tank", "Attack Tank", "Magic Caster"],
      reason: "Cầm Ấn Rock gia tăng sức mạnh giao tranh trực diện",
    },
    DA_TrueDamage19: {
      primary: ["Attack Marksman", "Magic Caster", "Attack Assassin", "Attack Fighter"],
      secondary: ["Magic Fighter", "Attack Caster"],
      reason: "Chủ lực hưởng sát thương chuẩn & hiệu ứng Bling True Damage",
    },
    DA_GlitterBomb19: {
      primary: ["Magic Caster", "Attack Caster", "Magic Specialist"],
      secondary: ["Magic Marksman", "Magic Fighter"],
      reason: "Tung chiêu nhanh truyền tốc đánh & năng lượng Hyperpop cho đồng minh",
    },
    DA_Illbeats19: {
      primary: ["Attack Fighter", "Attack Marksman", "Magic Fighter", "Magic Tank"],
      secondary: ["Attack Tank", "Magic Caster"],
      reason: "Tận dụng nhịp điệu Illbeats nâng sức mạnh giao tranh",
    },
    DA_Jazz19: {
      primary: ["Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Tank"],
      secondary: ["Magic Fighter", "Attack Caster", "Attack Tank"],
      reason: "Chủ lực tận dụng chỉ số cộng thêm toàn diện từ mốc Jazz",
    },
  };

  const MANA_ONLY_ARTIFACT_IDS = new Set([
    "DA_Artifact_Manazane",
    "DA_Artifact_Dawncore",
  ]);

  const TACTICIAN_UTILITY_ITEM_IDS = new Set([
    "DA_TacticiansCrown",
    "DA_TacticiansCape",
    "DA_TacticiansShield",
    "DA_ThiefsGloves",
  ]);

  function resolveEmblemTraitClient(item) {
    if (!item || !item.id) return null;
    const lowId = String(item.id).toLowerCase();
    const overrideTid = EMBLEM_TRAIT_OVERRIDES_CLIENT[lowId];
    if (overrideTid && state.traitById.has(overrideTid)) {
      return state.traitById.get(overrideTid);
    }
    const strippedId = String(item.id).replace(/_emblem$/i, "");
    const direct = resolveTrait(strippedId);
    if (direct) return direct;

    const enClean = String(item.name_en || "").replace(/\s*emblem$/i, "").trim();
    if (enClean) {
      const hitEn = resolveTrait(enClean);
      if (hitEn) return hitEn;
    }
    const viClean = String(item.name_vi || item.name || "").replace(/^(?:ấn|an)\s+/i, "").trim();
    if (viClean) {
      const hitVi = resolveTrait(viClean);
      if (hitVi) return hitVi;
    }
    return null;
  }

  function cleanItemDescVi(item) {
    const raw = String(item?.desc_vi || item?.desc || item?.desc_en || "");
    if (!raw) return "";
    return raw
      .replace(/\u00a0/g, " ")
      .replace(/\{[^}]+\}/g, "")
      .replace(/\s*\n+\s*/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function summarizeItemDescVi(item, maxLen = 96) {
    const full = cleanItemDescVi(item);
    if (!full) return "";
    if (full.length <= maxLen) return full;
    const firstSentence = full.split(/(?<=[.!?])\s+/)[0] || full;
    if (firstSentence.length >= 24 && firstSentence.length <= maxLen + 14) {
      return firstSentence;
    }
    return `${full.slice(0, maxLen - 1).trim()}…`;
  }

  function getChampRecommendedGear(champId) {
    const champ = resolveChamp(champId);
    const cid = champ?.id || champId;
    const kb = state.knowledgeBase;
    const kbBis = resolveKbChampionBis(kb, cid);
    const kbSyn = resolveKbChampSynergy(kb, cid);

    const avoidItems = (kbBis?.avoid_items || []).map((entry) => {
      const it = resolveItem(entry.item_id || entry.id || entry.name);
      return (
        it || {
          id: entry.item_id || entry.id,
          name: entry.name || entry.item_id,
          icon_url: entry.icon_url,
          online_icon_url: entry.online_icon_url,
        }
      );
    });
    const avoidIds = new Set(avoidItems.map((it) => it.id).filter(Boolean));
    const kbNote = kbBis?.note || "";

    let unlockRule = null;
    if (champ?.is_unlockable && Array.isArray(kb?.unlock_rules)) {
      unlockRule =
        kb.unlock_rules.find(
          (u) => u.champion_id === cid || normalizeText(u.title || "").includes(normalizeText(champDisplayName(champ)))
        ) || null;
    }

    const roleRaw = String(champ?.role || "");
    const roleLow = roleRaw.toLowerCase();
    const dmgType = champ ? inferChampDamageType(champ) : "hybrid";
    const rangeVal = Number(champ?.range ?? champ?.stats?.range ?? 1);
    const manaMax = Number(champ?.skill?.mana_max ?? champ?.stats?.mana ?? 0);
    const isManaless = !Number.isFinite(manaMax) || manaMax <= 0 || /sona|karthus/i.test(cid);
    const skillBlob = normalizeText(
      `${champ?.skill?.desc || ""} ${champ?.skill?.passive || ""} ${champ?.skill?.active || ""}`
    );
    const hasStun = /choang|stun|hat tung|khong che/.test(skillBlob);
    const hasShield = /la chan|shield/.test(skillBlob);
    const isTank = roleLow.includes("tank");
    const isMarksman = roleLow.includes("marksman");
    const isAssassin = roleLow.includes("assassin");
    const isFighter = roleLow.includes("fighter");
    const isCaster = roleLow.includes("caster") || roleLow.includes("specialist");
    const nativeTraitSet = new Set(champ?.traits || []);

    const recRaw = kbBis?.recommended_items && typeof kbBis.recommended_items === "object"
      ? kbBis.recommended_items
      : null;

    // 1. Core Craftable BIS (4-6 items)
    const core = [];
    const seenCore = new Set();
    const pushCore = (ref, reason = "") => {
      if (core.length >= 6) return;
      const it = typeof ref === "object" ? resolveItem(ref.id || ref.item_id || ref.name) : resolveItem(ref);
      if (!it || it.category !== "craftable") return;
      if (seenCore.has(it.id) || avoidIds.has(it.id) || TACTICIAN_UTILITY_ITEM_IDS.has(it.id)) return;
      seenCore.add(it.id);
      core.push({
        item: it,
        reason: reason || summarizeItemDescVi(it, 78) || "Trang bị chuẩn ưu tiên",
        fullDesc: cleanItemDescVi(it),
      });
    };

    for (const entry of recRaw?.core || []) {
      pushCore(entry, typeof entry === "object" ? entry.reason || "" : "");
    }
    for (const entry of kbBis?.items || []) {
      pushCore(entry, "");
    }
    for (const entry of kbBis?.alt_items || []) {
      pushCore(entry, "");
    }

    // Supplement from live meta comp core_items frequency
    if (core.length < 5) {
      const compCounts = new Map();
      for (const comp of state.baseComps || []) {
        const list = comp.core_items?.[cid] || [];
        for (const iid of list) {
          const it = resolveItem(iid);
          if (it && it.category === "craftable" && !seenCore.has(it.id) && !avoidIds.has(it.id)) {
            compCounts.set(it.id, (compCounts.get(it.id) || 0) + 1);
          }
        }
      }
      for (const [iid] of Array.from(compCounts.entries()).sort((a, b) => b[1] - a[1])) {
        pushCore(iid, "");
      }
    }

    if (core.length < 4) {
      const roleCoreFallback = isTank
        ? ["DA_GargoyleStoneplate", "DA_WarmogsArmor", "DA_BrambleVest", "DA_DragonsClaw", "DA_SunfireCape", "DA_SteadfastHeart"]
        : isMarksman
        ? dmgType === "magic"
          ? ["DA_GuinsoosRageblade", "DA_NashorsTooth", "DA_JeweledGauntlet", "DA_VoidStaff", "DA_HextechGunblade"]
          : ["DA_GuinsoosRageblade", "DA_InfinityEdge", "DA_LastWhisper", "DA_GiantSlayer", "DA_KrakensFury", "DA_Deathblade"]
        : isFighter || isAssassin
        ? dmgType === "magic"
          ? ["DA_Bloodthirster", "DA_JeweledGauntlet", "DA_TitansResolve", "DA_Crownguard", "DA_HextechGunblade"]
          : ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage", "DA_InfinityEdge", "DA_EdgeOfNight"]
        : dmgType === "physical"
        ? ["DA_SpearOfShojin", "DA_InfinityEdge", "DA_LastWhisper", "DA_GiantSlayer", "DA_Deathblade"]
        : isManaless
        ? ["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_VoidStaff", "DA_Morellonomicon", "DA_ArchangelsStaff"]
        : ["DA_SpearOfShojin", "DA_JeweledGauntlet", "DA_NashorsTooth", "DA_RabadonsDeathcap", "DA_VoidStaff", "DA_Morellonomicon"];
      for (const iid of roleCoreFallback) {
        if (core.length >= 5) break;
        pushCore(iid, "");
      }
    }

    // 2. Ornn Artifacts (3-4 items)
    const artifacts = [];
    const seenArt = new Set();
    const pushArtifact = (ref, reason = "") => {
      if (artifacts.length >= 4) return;
      const it = typeof ref === "object" ? resolveItem(ref.id || ref.item_id || ref.name) : resolveItem(ref);
      if (!it || it.category !== "artifact") return;
      if (isManaless && MANA_ONLY_ARTIFACT_IDS.has(it.id)) return;
      if (seenArt.has(it.id) || avoidIds.has(it.id)) return;
      seenArt.add(it.id);
      artifacts.push({
        item: it,
        reason: reason || summarizeItemDescVi(it, 108),
        fullDesc: cleanItemDescVi(it),
      });
    };

    for (const entry of recRaw?.artifacts || []) {
      pushArtifact(entry, typeof entry === "object" ? entry.reason || "" : "");
    }
    for (const entry of kbBis?.alt_items || []) {
      pushArtifact(entry, "");
    }
    if (kbSyn) {
      for (const iid of kbSyn.item_ids || []) {
        pushArtifact(iid, "");
      }
    }
    if (Array.isArray(kb?.augment_artifact_synergies)) {
      for (const rule of kb.augment_artifact_synergies) {
        const hitChamp = (rule.champion_ids || []).some((x) => (resolveChamp(x)?.id || x) === cid);
        if (hitChamp) {
          for (const iid of rule.item_ids || []) {
            pushArtifact(iid, "");
          }
        }
      }
    }

    if (artifacts.length < 4) {
      const artPool = [];
      if (hasStun) artPool.push("DA_Artifact_HorizonFocus");
      if (hasShield && isTank) artPool.push("DA_Artifact_ForbiddenIdol");

      if (isTank) {
        artPool.push(
          "DA_Artifact_MogulsMail",
          "DA_Artifact_TheIndomitable",
          "DA_Artifact_LightshieldCrest",
          "DA_Artifact_AegisOfDawn",
          "DA_Artifact_AegisOfDusk",
          "DA_Artifact_Hullcrusher",
          "DA_Artifact_VoidGauntlet",
          "DA_Item_Artifact_TalismanOfAscension"
        );
      } else if (isMarksman) {
        if (dmgType === "magic") {
          artPool.push(
            "DA_Artifact_NavoriFlickerblade",
            "DA_Artifact_WitsEnd",
            "DA_Artifact_StatikkShiv",
            "DA_Artifact_SnipersFocus",
            "DA_Artifact_GamblersBlade",
            "DA_Artifact_RapidFireCannon"
          );
        } else {
          artPool.push(
            "DA_Artifact_SnipersFocus",
            "DA_Artifact_NavoriFlickerblade",
            "DA_Artifact_RapidFireCannon",
            "DA_Artifact_Fishbones",
            "DA_Artifact_GoldCollector",
            "DA_Artifact_GamblersBlade",
            "DA_Artifact_InfinityForce"
          );
        }
      } else if (isFighter || isAssassin) {
        if (dmgType === "magic") {
          artPool.push(
            "DA_Artifact_ZhonyasParadox",
            "DA_Artifact_SeekersArmguard",
            "DA_Artifact_WitsEnd",
            "DA_Artifact_LichBane",
            "DA_Artifact_Mittens",
            "DA_Artifact_InfinityForce",
            "DA_Artifact_DeathsDefiance"
          );
        } else {
          artPool.push(
            "DA_Artifact_DeathsDefiance",
            "DA_Artifact_SilvermereDawn",
            "DA_Artifact_TitanicHydra",
            "DA_Artifact_HellfireHatchet",
            "DA_Artifact_Mittens",
            "DA_Artifact_InfinityForce",
            "DA_Artifact_GoldCollector"
          );
        }
      } else if (isCaster && dmgType === "physical") {
        artPool.push(
          "DA_Artifact_Manazane",
          "DA_Artifact_Dawncore",
          "DA_Artifact_SnipersFocus",
          "DA_Artifact_GoldCollector",
          "DA_Artifact_InfinityForce",
          "DA_Artifact_CappaJuice"
        );
      } else {
        artPool.push(
          "DA_Artifact_Manazane",
          "DA_Artifact_Dawncore",
          "DA_Artifact_BlightingJewel",
          "DA_Artifact_LudensTempest",
          "DA_Artifact_ZhonyasParadox",
          "DA_Artifact_StatikkShiv",
          "DA_Artifact_LichBane",
          "DA_Artifact_SeekersArmguard"
        );
        if (rangeVal >= 3) artPool.push("DA_Artifact_SnipersFocus");
      }

      for (const iid of artPool) {
        if (artifacts.length >= 4) break;
        pushArtifact(iid, "");
      }
      if (artifacts.length < 3) {
        for (const it of state.items || []) {
          if (artifacts.length >= 4) break;
          if (it.category === "artifact") pushArtifact(it, "");
        }
      }
    }

    // 3. Emblems (3 non-native emblems)
    const emblems = [];
    const seenEmb = new Set();
    const pushEmblem = (ref, reason = "") => {
      if (emblems.length >= 3) return;
      const it = typeof ref === "object" ? resolveItem(ref.id || ref.item_id || ref.name) : resolveItem(ref);
      if (!it || it.category !== "emblem") return;
      if (seenEmb.has(it.id) || avoidIds.has(it.id)) return;
      const trait = resolveEmblemTraitClient(it);
      if (trait && nativeTraitSet.has(trait.id)) return;
      seenEmb.add(it.id);
      const profile = trait ? EMBLEM_ROLE_PROFILES_CLIENT[trait.id] : null;
      const isCraftable = Array.isArray(it.components) && it.components.length >= 2;
      emblems.push({
        item: it,
        traitId: trait?.id || "",
        traitName: trait ? traitDisplayName(trait) : "",
        isCraftable,
        reason: reason || profile?.reason || summarizeItemDescVi(it, 90) || "Bổ sung mốc tộc/hệ chủ lực",
        fullDesc: cleanItemDescVi(it),
      });
    };

    for (const entry of recRaw?.emblems || []) {
      pushEmblem(entry, typeof entry === "object" ? entry.reason || "" : "");
    }
    if (kbSyn) {
      for (const iid of kbSyn.item_ids || []) {
        pushEmblem(iid, "");
      }
    }
    for (const entry of kbBis?.alt_items || []) {
      pushEmblem(entry, "");
    }

    // Meta comp emblem holders + co-occurring traits
    const coOccurTraits = new Map();
    const metaEmbCounts = new Map();
    for (const comp of state.baseComps || []) {
      const compChamps = new Set((comp.champions || []).map((x) => resolveChamp(x)?.id || x));
      if (!compChamps.has(cid)) continue;
      for (const tr of comp.traits || []) {
        if (tr.id && !nativeTraitSet.has(tr.id)) {
          coOccurTraits.set(tr.id, (coOccurTraits.get(tr.id) || 0) + 1);
        }
      }
      for (const iid of comp.core_items?.[cid] || []) {
        const it = resolveItem(iid);
        if (it && it.category === "emblem") {
          metaEmbCounts.set(it.id, (metaEmbCounts.get(it.id) || 0) + 1);
        }
      }
    }
    for (const [iid] of Array.from(metaEmbCounts.entries()).sort((a, b) => b[1] - a[1])) {
      pushEmblem(iid, "");
    }

    if (emblems.length < 3) {
      const scored = [];
      for (const it of state.items || []) {
        if (it.category !== "emblem" || seenEmb.has(it.id) || avoidIds.has(it.id)) continue;
        const trait = resolveEmblemTraitClient(it);
        if (!trait || nativeTraitSet.has(trait.id)) continue;
        const prof = EMBLEM_ROLE_PROFILES_CLIENT[trait.id];
        let score = 0;
        if (prof) {
          if (prof.primary.includes(roleRaw)) score += 12;
          else if (prof.secondary.includes(roleRaw)) score += 6;
        }
        if (Array.isArray(it.components) && it.components.length >= 2) score += 2.2;
        score += Math.min(4, (coOccurTraits.get(trait.id) || 0) * 1.1);
        if (dmgType === "magic" && ["DA_Arcanist19", "DA_Prodigy19", "DA_Virtuosos19", "DA_Manager19", "DA_GlitterBomb19"].includes(trait.id)) {
          score += 2.5;
        }
        if (dmgType === "physical" && ["DA_Hitmaker19", "DA_Swiftstriker19", "DA_Renegade19", "DA_Mosher19"].includes(trait.id)) {
          score += 2.5;
        }
        if (isTank && ["DA_Bodyguard19", "DA_Frontman19", "DA_Juggernaut19"].includes(trait.id)) {
          score += 3;
        }
        scored.push({ it, score, reason: prof?.reason || "" });
      }
      scored.sort((a, b) => b.score - a.score || itemDisplayName(a.it).localeCompare(itemDisplayName(b.it), "vi"));
      for (const s of scored) {
        if (emblems.length >= 3) break;
        pushEmblem(s.it, s.reason);
      }
    }

    return { core, artifacts, emblems, avoidItems, kbNote, unlockRule };
  }

  function getCompSuggestedAugmentsClient(comp, limit = 6) {
    const existing = Array.isArray(comp?.augments_suggested) ? comp.augments_suggested.filter(Boolean) : [];
    if (existing.length) return existing.slice(0, limit);
    if (!Array.isArray(state.augments) || !state.augments.length) return [];

    const picked = [];
    const seenIds = new Set();
    const pushAug = (aug) => {
      if (!aug || picked.length >= limit) return;
      const key = aug.id || aug.name;
      if (!key || seenIds.has(key)) return;
      seenIds.add(key);
      picked.push(aug.id || aug.name);
    };

    // 1. Vertical trait emblem/crest/crown augments
    const sortedTraits = normalizeAndSortTraitSummaries(comp?.traits || []).filter(
      (t) => t.active_breakpoint != null || t.style > 0
    );
    for (const tr of sortedTraits.slice(0, 3)) {
      const tMeta = resolveTrait(tr.id);
      const tKeys = [tr.id, tMeta?.name_en, tMeta?.name_vi, tr.name]
        .filter(Boolean)
        .map((x) => normalizeText(String(x).replace(/^DA_|19$/gi, "")));
      const matched = state.augments.filter((a) => {
        const hay = normalizeText(`${a.id} ${a.name_en} ${a.name_vi}`);
        return tKeys.some((k) => k.length >= 3 && hay.includes(k)) && /crown|crest|circlet|vuong mien|huy hieu|vong tron|emblem/i.test(hay);
      });
      for (const m of matched.slice(0, 2)) pushAug(m);
    }

    // 2. Playstyle & damage profile catalog augments
    const psNorm = normalizeText(comp?.playstyle || inferCompPlaystyle(comp)?.label || "");
    const dmgTag = String(comp?.damage_profile?.tag || "hybrid").toLowerCase();
    const preferredIds = [];
    if (psNorm.includes("reroll")) {
      preferredIds.push(
        "DA_TradeSector",
        "DA_TradeSectorPlus",
        "DA_Renegade19_HighRolling",
        "DA_BundleOShrooms",
        "DA_BandOfThieves"
      );
    } else if (psNorm.includes("fast 9")) {
      preferredIds.push(
        "DA_MoneyMonsoon",
        "DA_CaretakersFavor",
        "DA_TradeSector",
        "DA_BandOfThievesII",
        "DA_InfinityProtection"
      );
    } else {
      preferredIds.push(
        "DA_CaretakersFavor",
        "DA_TradeSector",
        "DA_BandOfThieves",
        "DA_SoloPlate"
      );
    }
    if (dmgTag === "physical") {
      preferredIds.push("DA_MarksmanApprentice", "DA_EarlyLearnings", "DA_BattleOfTheBands");
    } else if (dmgTag === "magic") {
      preferredIds.push("DA_Retribution", "DA_EarlyLearnings", "DA_BattleOfTheBands");
    } else {
      preferredIds.push("DA_BattleOfTheBands", "DA_EarlyLearnings", "DA_PartialAscension");
    }

    for (const ref of preferredIds) {
      if (picked.length >= limit) break;
      const aug = resolveAugment(ref);
      if (aug) pushAug(aug);
    }
    return picked.slice(0, limit);
  }

  // Shared UI fragment builders (Damage Pills, Split Bar, Range Hexes, Mana Bar, Hex Traits)
  function renderDamagePillHtml(dmgType, { short = false } = {}) {
    const m = damageTypeMeta(dmgType);
    return `<span class="dmg-pill ${m.pillCls}" title="Loại sát thương: ${escapeHtml(m.label)}">${escapeHtml(short ? m.shortLabel : m.label)}</span>`;
  }

  function renderDamageSplitBarHtml(dmgProfile, { showLegend = true } = {}) {
    const dp = dmgProfile || { physical: 50, magic: 50, true: 0, tag: "hybrid" };
    const ad = Math.max(0, Math.min(100, Math.round(Number(dp.physical) || 0)));
    const tru = Math.max(0, Math.min(100 - ad, Math.round(Number(dp.true) || 0)));
    const ap = Math.max(0, 100 - ad - tru);
    const legendParts = [];
    if (ad > 0) legendParts.push(`<span class="is-ad">${ad}% AD</span>`);
    if (ap > 0) legendParts.push(`<span class="is-ap">${ap}% AP</span>`);
    if (tru > 0) legendParts.push(`<span class="is-true">${tru}% Chuẩn</span>`);

    return `
      <div class="dmg-split-wrap" title="Tỷ lệ sát thương: ${ad}% Vật Lý · ${ap}% Phép${tru ? ` · ${tru}% Chuẩn` : ""}">
        <div class="dmg-split-bar" role="img" aria-label="Phân bổ sát thương ${ad}% Vật Lý, ${ap}% Phép${tru ? `, ${tru}% Chuẩn` : ""}">
          ${ad > 0 ? `<span class="dmg-split-seg--ad" style="width:${ad}%"></span>` : ""}
          ${ap > 0 ? `<span class="dmg-split-seg--ap" style="width:${ap}%"></span>` : ""}
          ${tru > 0 ? `<span class="dmg-split-seg--true" style="width:${tru}%"></span>` : ""}
        </div>
        ${showLegend ? `<div class="dmg-split-legend">${legendParts.join(" ")}</div>` : ""}
      </div>
    `;
  }

  function renderRangeHexPipsHtml(rangeVal) {
    const r = Math.max(1, Math.min(5, Math.round(Number(rangeVal) || 1)));
    const pips = [];
    for (let i = 1; i <= 5; i += 1) {
      pips.push(`<span class="range-pip${i <= r ? " range-pip--filled" : ""}" aria-hidden="true"></span>`);
    }
    return `
      <span class="range-hex-pips" title="Tầm đánh: ${r} ô" aria-label="Tầm đánh ${r} ô">
        ${pips.join("")}
        <span class="range-hex-num">${r}</span>
      </span>
    `;
  }

  function renderManaBarHtml(manaStart, manaMax) {
    if (manaMax == null || Number(manaMax) <= 0) {
      return `
        <span class="mana-bar-wrap mana-bar-wrap--passive">
          <span class="mana-bar-text">Nội tại</span>
        </span>
      `;
    }
    const start = Math.max(0, Number(manaStart) || 0);
    const max = Math.max(1, Number(manaMax));
    const pct = Math.min(100, Math.round((start / max) * 100));
    return `
      <span class="mana-bar-wrap" title="Năng lượng khởi đầu / tối đa: ${start}/${max}">
        <span class="mana-bar-track" aria-hidden="true">
          <span class="mana-bar-fill" style="width:${pct}%"></span>
        </span>
        <span class="mana-bar-text">${start}/${max}</span>
      </span>
    `;
  }

  function renderTraitHexBadgeHtml(tr, size = 24) {
    const styleCode = resolveTraitStyle(tr);
    const sMeta = traitStyleMeta(styleCode);
    const meta = resolveTrait(tr.id);
    const icons = getEntityIcons(
      {
        id: tr.id || meta?.id,
        icon_url: tr.icon_url || meta?.icon_url,
        online_icon_url: tr.online_icon_url || meta?.online_icon_url,
      },
      "traits",
      tr.id
    );
    const sizeCls = size <= 22 ? " trait-hex--sm" : size >= 32 ? " trait-hex--lg" : "";
    return `
      <span class="trait-hex ${sMeta.cls}${sizeCls}" aria-hidden="true">
        <img
          src="${escapeHtml(icons.src)}"
          alt="${escapeHtml(tr.name || "")}"
          width="16"
          height="16"
          loading="lazy"
          draggable="false"
          ${onlineAttrs(icons)}
        >
      </span>
    `;
  }

  function renderTraitBpLadderHtml(tr) {
    const bps = Array.isArray(tr.breakpoints) ? tr.breakpoints : [];
    if (!bps.length) return '<span class="panel-meta">—</span>';
    const isActive = tr.active_breakpoint != null;
    if (!isActive) {
      return `
        <span class="trait-bp-ladder">
          <span class="trait-bp-step">${tr.count}/${bps[0]}</span>
          ${bps
            .slice(1)
            .map((bp) => `<span class="trait-bp-step">${bp}</span>`)
            .join("")}
        </span>
      `;
    }
    return `
      <span class="trait-bp-ladder">
        ${bps
          .map((bp) => {
            const isCurr = bp === tr.active_breakpoint;
            return `<span class="trait-bp-step${isCurr ? " trait-bp-step--active" : ""}">${bp}</span>`;
          })
          .join("")}
      </span>
    `;
  }

  function renderTraitChipHexHtml(tr, { compact = false } = {}) {
    const styleCode = resolveTraitStyle(tr);
    const sMeta = traitStyleMeta(styleCode);
    const isLocked = state.lockedTraitId && state.lockedTraitId === tr.id;
    const hexSize = compact ? 20 : 22;
    return `
      <button
        type="button"
        class="trait-chip-hex${isLocked ? " trait-row--locked" : ""}"
        data-trait-id="${escapeHtml(tr.id)}"
        data-trait-count="${escapeHtml(tr.count)}"
        data-trait-bp="${escapeHtml(tr.active_breakpoint ?? "")}"
        aria-pressed="${isLocked ? "true" : "false"}"
        aria-label="${escapeHtml(tr.name)} (${tr.count} tướng · ${sMeta.label}) — di chuột hoặc nhấn để lọc tướng cùng tộc hệ"
      >
        ${renderTraitHexBadgeHtml(tr, hexSize)}
        <span class="trait-chip-count">${escapeHtml(tr.count)}</span>
        <span class="trait-chip-name">${escapeHtml(tr.name)}</span>
      </button>
    `;
  }

  function renderTraitRowHtml(tr) {
    const styleCode = resolveTraitStyle(tr);
    const sMeta = traitStyleMeta(styleCode);
    const isActive = tr.active_breakpoint != null || styleCode > 0;
    const isLocked = state.lockedTraitId && state.lockedTraitId === tr.id;
    return `
      <button
        type="button"
        class="trait-row${isActive ? " is-active" : ""}${isLocked ? " trait-row--locked" : ""}"
        data-trait-id="${escapeHtml(tr.id)}"
        data-trait-count="${escapeHtml(tr.count)}"
        data-trait-bp="${escapeHtml(tr.active_breakpoint ?? "")}"
        aria-pressed="${isLocked ? "true" : "false"}"
        aria-label="Tộc hệ ${escapeHtml(tr.name)}: ${tr.count} tướng (${sMeta.label}). Nhấn để khóa lọc tướng cùng tộc hệ."
      >
        ${renderTraitHexBadgeHtml(tr, 28)}
        <span class="trait-count-pill">${escapeHtml(tr.count)}</span>
        <div class="trait-info">
          <span class="trait-name">${escapeHtml(tr.name)}</span>
          <div class="trait-bps">${renderTraitBpLadderHtml(tr)}</div>
        </div>
      </button>
    `;
  }

  function indexCatalog(champions, traits, items, augmentsRaw, comps) {
    state.traits = Array.isArray(traits) ? traits.map((t) => enrichTraitClientFallback(t)) : [];
    state.traitById.clear();
    state.traitLookup.clear();

    for (const trait of state.traits) {
      state.traitById.set(trait.id, trait);
      const keys = [trait.id, trait.name, trait.name_en, trait.name_vi];
      for (const k of keys) {
        if (!k) continue;
        state.traitLookup.set(String(k).toLowerCase(), trait);
        state.traitLookup.set(normalizeText(k), trait);
        state.traitLookup.set(compactKey(k), trait);
      }
    }

    state.champions = Array.isArray(champions) ? champions.map((c) => enrichChampionClientFallback(c)) : [];
    state.champById.clear();
    state.champLookup.clear();

    for (const champ of state.champions) {
      state.champById.set(champ.id, champ);
      const keys = [champ.id, champ.name, champ.name_en, champ.name_vi];
      for (const k of keys) {
        if (!k) continue;
        state.champLookup.set(String(k).toLowerCase(), champ);
        state.champLookup.set(normalizeText(k), champ);
        state.champLookup.set(compactKey(k), champ);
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
        state.itemLookup.set(compactKey(k), item);
      }
    }

    state.augmentById.clear();
    state.augmentLookup.clear();
    const augmentMap = new Map();

    const addAugmentObj = (obj) => {
      if (!obj) return;
      const mapKey = obj.id ? `${obj.id}::${obj.tier || ""}` : `name::${normalizeText(obj.name)}`;
      const existing = augmentMap.get(mapKey);
      if (!existing || (!existing.icon_url && obj.icon_url) || (!existing.desc && obj.desc)) {
        augmentMap.set(mapKey, obj);
      }
      if (obj.id && !state.augmentById.has(obj.id)) {
        state.augmentById.set(obj.id, obj);
      }
      registerAugmentLookupKeys(obj);
    };

    const rawAugList = Array.isArray(augmentsRaw)
      ? augmentsRaw
      : augmentsRaw && Array.isArray(augmentsRaw.items)
      ? augmentsRaw.items
      : null;

    if (rawAugList) {
      for (const entry of rawAugList) {
        addAugmentObj(normalizeAugmentEntry(entry));
      }
    } else if (augmentsRaw && typeof augmentsRaw === "object") {
      const sourceObj = augmentsRaw.map && typeof augmentsRaw.map === "object" ? augmentsRaw.map : augmentsRaw;
      for (const [aid, val] of Object.entries(sourceObj)) {
        addAugmentObj(normalizeAugmentEntry(val, aid));
      }
    }

    // Ensure known Bundle O Shrooms aliases always resolve to DA_BundleOShrooms without overwriting tier-specific hits
    const bundleAug = state.augmentById.get("DA_BundleOShrooms") || state.augmentLookup.get("bundleoshrooms");
    if (bundleAug) {
      for (const alias of ["Bundle O Shrooms Gold", "Bundle O Shrooms Silver", "Bundle O' Shrooms Gold", "Bundle O' Shrooms Silver"]) {
        const low = alias.toLowerCase();
        const norm = normalizeText(alias);
        const comp = compactKey(alias);
        if (!state.augmentLookup.has(low)) state.augmentLookup.set(low, bundleAug);
        if (!state.augmentLookup.has(norm)) state.augmentLookup.set(norm, bundleAug);
        if (!state.augmentLookup.has(comp)) state.augmentLookup.set(comp, bundleAug);
      }
    }

    if (Array.isArray(comps)) {
      for (const comp of comps) {
        for (const rawAug of comp.augments_suggested || []) {
          const label = String(rawAug || "").trim();
          if (!label) continue;
          if (!resolveAugment(label)) {
            addAugmentObj(normalizeAugmentEntry(label));
          }
        }
        enrichCompClientFallback(comp);
      }
    }

    const tierRank = { Prismatic: 0, Gold: 1, Silver: 2, "": 3 };
    state.augments = Array.from(augmentMap.values()).sort((a, b) => {
      const ta = tierRank[a.tier] ?? 3;
      const tb = tierRank[b.tier] ?? 3;
      if (ta !== tb) return ta - tb;
      return a.name.localeCompare(b.name, "vi");
    });
  }

  function resolveChamp(ref) {
    if (!ref) return null;
    if (state.champById.has(ref)) return state.champById.get(ref);
    const low = String(ref).toLowerCase();
    return state.champLookup.get(low) || state.champLookup.get(normalizeText(ref)) || state.champLookup.get(compactKey(ref)) || null;
  }

  function resolveTrait(ref) {
    if (!ref) return null;
    if (state.traitById.has(ref)) return state.traitById.get(ref);
    const low = String(ref).toLowerCase();
    return state.traitLookup.get(low) || state.traitLookup.get(normalizeText(ref)) || state.traitLookup.get(compactKey(ref)) || null;
  }

  function resolveItem(ref) {
    if (!ref) return null;
    if (state.itemById.has(ref)) return state.itemById.get(ref);
    const low = String(ref).toLowerCase();
    return state.itemLookup.get(low) || state.itemLookup.get(normalizeText(ref)) || state.itemLookup.get(compactKey(ref)) || null;
  }

  function resolveAugment(ref) {
    if (!ref) return null;
    const raw = String(ref).trim();
    if (!raw) return null;
    if (state.augmentById.has(raw)) return state.augmentById.get(raw);
    const low = raw.toLowerCase();
    const norm = normalizeText(raw);
    const compact = compactKey(raw);
    const direct =
      state.augmentLookup.get(low) ||
      state.augmentLookup.get(norm) ||
      state.augmentLookup.get(compact);
    if (direct) return direct;

    // Strip trailing rarity or variant markers (e.g. "Bundle O Shrooms Gold", "All That Shimmers+")
    const stripped = raw
      .replace(/\s+(gold|silver|prismatic)\s*$/i, "")
      .replace(/\s*\+{1,2}\s*$/, "")
      .trim();
    if (stripped && stripped !== raw) {
      const hit =
        state.augmentLookup.get(stripped.toLowerCase()) ||
        state.augmentLookup.get(normalizeText(stripped)) ||
        state.augmentLookup.get(compactKey(stripped));
      if (hit) return hit;
    }

    // Handle Riot API prefixes like TFT_Augment_* or DA_19_* vs catalog IDs
    const noPrefix = raw.replace(/^(?:TFT\d*_Augment_|TFT_Augment_|DA_19_|DA_)/i, "");
    if (noPrefix && noPrefix !== raw) {
      const hit =
        state.augmentLookup.get(noPrefix.toLowerCase()) ||
        state.augmentLookup.get(compactKey(noPrefix));
      if (hit) return hit;
    }

    return null;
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

  function augmentDisplayName(augOrRef) {
    const aug = typeof augOrRef === "string" ? resolveAugment(augOrRef) : augOrRef;
    if (!aug) return String(augOrRef || "");
    return aug.name_vi || aug.name || aug.name_en || aug.id;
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

  function getEffectiveOwnedItemList() {
    const out = Array.from(state.ownedItems);
    if (!state.boardEmblems.length) return out;
    const baseCounts = new Map();
    for (const id of out) baseCounts.set(id, (baseCounts.get(id) || 0) + 1);
    const embCounts = new Map();
    for (const eid of state.boardEmblems) embCounts.set(eid, (embCounts.get(eid) || 0) + 1);
    for (const [eid, targetQty] of embCounts.entries()) {
      const already = baseCounts.get(eid) || 0;
      for (let i = already; i < targetQty; i += 1) {
        out.push(eid);
      }
    }
    return out;
  }

  function computeLocalTraits(champIds, includeOwnedEmblems = false) {
    const counts = new Map();
    const uniqueChamps = Array.from(new Set(champIds));
    for (const cid of uniqueChamps) {
      const champ = resolveChamp(cid);
      if (!champ) continue;
      for (const tid of new Set(champ.traits || [])) {
        counts.set(tid, (counts.get(tid) || 0) + 1);
      }
    }

    const effectiveOwned = includeOwnedEmblems ? getEffectiveOwnedItemList() : [];
    if (effectiveOwned.length > 0) {
      const embCounts = new Map();
      for (const ref of effectiveOwned) {
        const it = resolveItem(ref);
        if (!it || !isEmblemItemClient(it)) continue;
        const tr = resolveEmblemTraitClient(it);
        if (tr) embCounts.set(tr.id, (embCounts.get(tr.id) || 0) + 1);
      }
      for (const [tid, qty] of embCounts.entries()) {
        if (uniqueChamps.length > 0) {
          const nonNative = uniqueChamps.filter((cid) => {
            const c = resolveChamp(cid);
            return c && !(c.traits || []).includes(tid);
          }).length;
          if (nonNative > 0) {
            counts.set(tid, (counts.get(tid) || 0) + Math.min(qty, nonNative));
          }
        } else {
          counts.set(tid, (counts.get(tid) || 0) + qty);
        }
      }
    }

    const list = [];
    for (const [tid, count] of counts.entries()) {
      const t = resolveTrait(tid);
      const breakpoints = (t?.breakpoints || []).slice().sort((a, b) => a - b);
      const reached = breakpoints.filter((bp) => count >= bp);
      const activeBp = reached.length ? reached[reached.length - 1] : null;
      const bpStyles = t?.breakpoint_styles || inferTraitBreakpointStyles(t);
      const entry = {
        id: t ? t.id : tid,
        name: t ? traitDisplayName(t) : tid,
        count,
        active_breakpoint: activeBp,
        breakpoints,
        breakpoint_styles: bpStyles,
        icon_url: t?.icon_url || "",
        online_icon_url: t?.online_icon_url || "",
      };
      entry.style = resolveTraitStyle(entry);
      list.push(entry);
    }

    return normalizeAndSortTraitSummaries(list);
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

  function showSyncToast(message, durationMs = 4200) {
    if (!dom.syncToast) return;
    clearTimeout(syncToastTimer);
    dom.syncToast.textContent = message;
    dom.syncToast.hidden = false;
    syncToastTimer = setTimeout(() => {
      dom.syncToast.hidden = true;
    }, durationMs);
  }

  function updateSyncMetaFromSources() {
    const h = state.health || {};
    const pc = state.pbeChanges || {};
    const livePatch =
      pc.live_patch ||
      h.patch ||
      pc.patch_notes?.patch ||
      parseReleaseVersion(h.live_release || pc.pbe_diff?.live_release).patch ||
      state.syncMeta.livePatch ||
      "";
    const liveVersion =
      h.live_version ||
      pc.live_version ||
      pc.pbe_diff?.live_version ||
      parseReleaseVersion(h.live_release || pc.pbe_diff?.live_release).version ||
      state.syncMeta.liveVersion ||
      livePatch;
    const pbeVersion =
      h.pbe_version ||
      pc.pbe_version ||
      pc.pbe_diff?.pbe_version ||
      parseReleaseVersion(h.pbe_release || pc.pbe_diff?.pbe_release).version ||
      state.syncMeta.pbeVersion ||
      "";
    const ddVer = h.ddragon_version || pc.ddragon_version || state.syncMeta.ddragonVersion || "";
    const ddPrev = h.ddragon_prev_version || pc.ddragon_prev_version || state.syncMeta.ddragonPrevVersion || "";
    const syncedAt = h.synced_at || state.syncMeta.lastSyncedAt || h.updated_at || pc.updated_at || "";

    state.syncMeta = {
      ...state.syncMeta,
      livePatch,
      liveVersion,
      pbeVersion,
      ddragonVersion: ddVer,
      ddragonPrevVersion: ddPrev,
      liveRelease: h.live_release || pc.pbe_diff?.live_release || state.syncMeta.liveRelease || "",
      pbeRelease: h.pbe_release || pc.pbe_diff?.pbe_release || state.syncMeta.pbeRelease || "",
      lastSyncedAt: syncedAt,
    };
  }

  function updateDocumentTitle() {
    const patch = getCurrentPatchLabel();
    const setNum = state.health?.set || 19;
    const setName = state.health?.set_name || "Prismatic Tour";
    const pbeVer = state.syncMeta.pbeVersion || "PBE";
    if (state.activeRoute === "comp-detail" && state.routeCompId) {
      const comp = findCompById(state.routeCompId);
      if (comp) {
        document.title = `[${comp.tier || "A"}] ${comp.name} — TFT Patch ${patch}`;
        return;
      }
    }
    if (state.activeRoute === "emblems") {
      const cnt = state.selectedEmblems.length;
      const prefix = cnt ? `${cnt} Ấn Tộc/Hệ · ` : "";
      document.title = `${prefix}Đội Hình Tối Ưu Theo Ấn — TFT Set ${setNum} (Patch ${patch})`;
      return;
    }
    if (state.activeRoute === "unlocks") {
      const tgt = state.unlockPlanData?.target_name || "Mở Khóa Smeech & Collab → Sona";
      document.title = `${tgt} — TFT Set ${setNum} (Patch ${patch})`;
      return;
    }
    if (state.activeRoute === "builder") {
      document.title = `Bàn Cờ 4×7 & Gợi Ý — TFT Set ${setNum} (Patch ${patch})`;
      return;
    }
    if (state.activeRoute === "patch-notes") {
      document.title = `Bản Cập Nhật ${patch} — TFT Live Guide`;
      return;
    }
    if (state.activeRoute === "pbe") {
      document.title = `Cập Nhật PBE ${pbeVer} — TFT Live Guide`;
      return;
    }
    if (state.activeRoute === "player") {
      const who = state.lastSearchedRiotId ? `${state.lastSearchedRiotId} · ` : "";
      document.title = `${who}Tra Cứu Acc & AI Coach — TFT Set ${setNum}`;
      return;
    }
    document.title = `Tier List TFT Set ${setNum} ${setName} (Patch ${patch}) — TFT Live Guide`;
  }

  function renderSyncBar() {
    updateSyncMetaFromSources();
    const sm = state.syncMeta;
    const patch = getCurrentPatchLabel();

    updateDocumentTitle();

    if (dom.compsSortNote) {
      const envNote = state.catalogEnv === "pbe" && sm.pbeVersion ? ` · Đang xem PBE ${sm.pbeVersion}` : "";
      dom.compsSortNote.textContent = `Sắp xếp theo đánh giá & Win Rate · Patch ${patch}${envNote}`;
    }

    if (dom.tierListSubtitle) {
      const envNote = state.catalogEnv === "pbe" && sm.pbeVersion ? ` · Chế độ PBE ${sm.pbeVersion}` : "";
      dom.tierListSubtitle.textContent = `Xếp hạng S · A · B · C theo đánh giá hiệu quả · Patch ${patch}${envNote}`;
    }

    if (dom.syncLiveBadge) {
      dom.syncLiveBadge.textContent = `Live ${patch}`;
    }
    if (dom.syncPbeBadge) {
      dom.syncPbeBadge.textContent = sm.pbeVersion ? `PBE ${sm.pbeVersion}` : "PBE: —";
    }
    if (dom.syncLastTime) {
      dom.syncLastTime.textContent = `Cập nhật: ${formatTimeShort(sm.lastSyncedAt)}`;
    }

    if (dom.envLiveBtn) {
      dom.envLiveBtn.setAttribute("aria-pressed", state.catalogEnv === "live" ? "true" : "false");
      dom.envLiveBtn.textContent = sm.livePatch ? `Live ${sm.livePatch}` : "Live";
    }
    if (dom.envPbeBtn) {
      dom.envPbeBtn.setAttribute("aria-pressed", state.catalogEnv === "pbe" ? "true" : "false");
      dom.envPbeBtn.textContent = sm.pbeVersion ? `PBE ${sm.pbeVersion}` : "PBE";
    }

    if (dom.pbeActiveBanner) {
      const isPbe = state.catalogEnv === "pbe";
      dom.pbeActiveBanner.hidden = !isPbe;
      if (isPbe && dom.pbeActiveBannerText) {
        const pbeVerLabel = sm.pbeVersion || state.catalogs.pbe?.version || "PBE";
        dom.pbeActiveBannerText.textContent = `Đang hiển thị dữ liệu máy chủ thử nghiệm PBE ${pbeVerLabel} (${state.champions.length} tướng · ${state.traits.length} tộc/hệ · ${state.items.length} trang bị · ${state.augments.length} lõi công nghệ).`;
      }
    }

    if (dom.autoSyncBtn && dom.autoSyncLabel) {
      dom.autoSyncBtn.classList.toggle("is-on", state.autoSyncEnabled);
      dom.autoSyncBtn.setAttribute("aria-pressed", state.autoSyncEnabled ? "true" : "false");
      dom.autoSyncLabel.textContent = state.autoSyncEnabled ? "Auto-Sync: Bật" : "Auto-Sync: Tắt";
    }

    if (dom.tierListTabBadge) {
      dom.tierListTabBadge.textContent = String(state.baseComps.length || 0);
    }

    const patchNotesPatch = state.pbeChanges?.patch_notes?.patch || patch;
    const patchCount =
      state.pbeChanges?.patch_notes?.summary?.total != null
        ? Number(state.pbeChanges.patch_notes.summary.total)
        : collectChangesEntries(state.pbeChanges?.patch_notes).length;
    const pbeCount =
      state.pbeChanges?.pbe_diff?.summary?.total != null
        ? Number(state.pbeChanges.pbe_diff.summary.total)
        : collectChangesEntries(state.pbeChanges?.pbe_diff).length;

    if (dom.patchTabLabel) {
      dom.patchTabLabel.textContent = `Bản ${patchNotesPatch}`;
    }
    if (dom.patchTabBadge) {
      dom.patchTabBadge.textContent = String(patchCount);
    }
    if (dom.pbeTabLabel) {
      dom.pbeTabLabel.textContent = sm.pbeVersion ? `PBE ${sm.pbeVersion}` : "PBE";
    }
    if (dom.pbeTabBadge) {
      dom.pbeTabBadge.textContent = String(pbeCount);
    }
    window.requestAnimationFrame(syncNavTabIndicator);
  }

  // Rendering functions
  function renderHeaderHealth() {
    updateSyncMetaFromSources();
    const h = state.health;
    const patch = getCurrentPatchLabel();
    const sm = state.syncMeta;

    if (dom.liveStatusPill && dom.liveStatusLabel) {
      dom.liveStatusPill.classList.remove("is-ok", "is-warn", "is-danger");
      if (!h) {
        if (state.lastError) {
          dom.liveStatusPill.classList.add("is-danger");
          dom.liveStatusLabel.textContent = "Mất kết nối";
        } else {
          dom.liveStatusLabel.textContent = "Đang đồng bộ…";
        }
      } else if (!h.ok) {
        dom.liveStatusPill.classList.add("is-danger");
        dom.liveStatusLabel.textContent = "Lỗi dữ liệu";
      } else if (state.catalogEnv === "pbe") {
        dom.liveStatusPill.classList.add("is-warn");
        dom.liveStatusLabel.textContent = `PBE ${sm.pbeVersion || ""}`.trim();
      } else {
        dom.liveStatusPill.classList.add("is-ok");
        dom.liveStatusLabel.textContent = `Patch ${patch}`;
      }
    }

    if (dom.headerSubtitle) {
      const setNum = h?.set || 19;
      const setName = h?.set_name || "Prismatic Tour";
      const pbeTag = state.catalogEnv === "pbe" && sm.pbeVersion ? ` · PBE ${sm.pbeVersion}` : "";
      dom.headerSubtitle.textContent = `Set ${setNum} · ${setName} · Patch ${patch}${pbeTag}`;
    }

    renderSyncBar();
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
        const dmgMeta = damageTypeMeta(inferChampDamageType(champ));
        const haystack = normalizeText(
          `${champ.name} ${champ.name_vi} ${champ.name_en} ${champ.id} ${champ.role || ""} ${getRoleVi(champ)} ${dmgMeta.label} ${dmgMeta.shortLabel} ${traitText}`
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
        const icons = getEntityIcons(champ, "champions", champ.id);
        const traitsLabel = (champ.traits || []).map((tid) => traitDisplayName(tid)).join(", ");
        const dmgType = inferChampDamageType(champ);
        const dmgMeta = damageTypeMeta(dmgType);
        const ariaLabel = `${displayName}, ${champ.cost} vàng, ${getRoleVi(champ)}, ${dmgMeta.label}, ${traitsLabel}${champ.is_unlockable ? ", Tướng mở khóa" : ""}${onBoard ? ", Đã có trên bàn cờ (nhấn để gỡ)" : " (nhấn hoặc kéo để thêm lên bàn cờ; nhấp đúp xem chi tiết)"}`;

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
                src="${escapeHtml(icons.src)}"
                alt="${escapeHtml(displayName)}"
                width="48"
                height="48"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(icons)}
              >
              <span class="champ-cost-badge">${escapeHtml(champ.cost)}</span>
              <span class="champ-dmg-dot champ-dmg-dot--${dmgMeta.key}" title="${escapeHtml(dmgMeta.label)}">${escapeHtml(dmgMeta.shortLabel)}</span>
              ${champ.is_unlockable ? '<span class="champ-unlock-badge unit-unlock-badge" title="Tướng mở khóa">🔓</span>' : ""}
              ${onBoard ? '<span class="champ-board-badge" aria-hidden="true">✓</span>' : ""}
              <span
                class="champ-card-info-btn"
                data-open-champ-modal="${escapeHtml(champ.id)}"
                title="Xem chi tiết 1★/2★/3★ &amp; Trang bị chuẩn"
                aria-hidden="true"
              >i</span>
            </div>
            <span class="champ-name">${escapeHtml(displayName)}</span>
          </button>
        `;
      })
      .join("");

    if (state.lockedTraitId) {
      applyTraitUnitHighlight(dom.panels.panelCatalog, state.lockedTraitId);
    }
  }

  function renderOwnedPickers() {
    const totalSelected = getEffectiveOwnedItemList().length + state.ownedAugments.size;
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
            const icons = getEntityIcons(item, "items", item.id);
            const descText = item.desc_vi || item.desc || item.desc_en || "";
            return `
              <button
                type="button"
                class="item-pick-btn"
                data-item-id="${escapeHtml(item.id)}"
                aria-pressed="${selected ? "true" : "false"}"
                aria-label="Trang bị ${escapeHtml(name)}"
                title="${escapeHtml(name)}${descText ? " — " + escapeHtml(descText) : ""}"
              >
                <img
                  src="${escapeHtml(icons.src)}"
                  alt="${escapeHtml(name)}"
                  width="28"
                  height="28"
                  loading="lazy"
                  draggable="false"
                  ${onlineAttrs(icons)}
                >
              </button>
            `;
          })
          .join("")
      : '<span class="panel-meta">Không tìm thấy trang bị phù hợp.</span>';

    const augQ = normalizeText(state.augmentQuery);
    const filteredAugs = state.augments
      .filter((aug) => !augQ || aug.searchText.includes(augQ))
      .slice()
      .sort((a, b) => {
        const selA = state.ownedAugments.has(a.name) || state.ownedAugments.has(a.id) ? 0 : 1;
        const selB = state.ownedAugments.has(b.name) || state.ownedAugments.has(b.id) ? 0 : 1;
        if (selA !== selB) return selA - selB;
        return 0;
      });

    dom.augmentsPicker.innerHTML = filteredAugs.length
      ? filteredAugs
          .slice(0, 120)
          .map((aug) => {
            const selected = state.ownedAugments.has(aug.name) || (aug.id && state.ownedAugments.has(aug.id));
            const icons = getEntityIcons(aug, "augments", aug.id);
            const tierCls = augmentTierClass(aug.tier) || "aug-tier-gold";
            const tierLabel = augmentTierLabelVi(aug.tier);
            const descText = aug.desc_vi || aug.desc || aug.desc_en || "";
            const roundsText = aug.rounds && aug.rounds.length ? `Vòng ${aug.rounds.join(", ")}` : "";
            const tooltipParts = [
              aug.name + (aug.name_en && aug.name_en !== aug.name ? ` (${aug.name_en})` : ""),
              `Lõi ${tierLabel}`,
              roundsText,
              descText,
            ].filter(Boolean);
            const iconTag = icons.src
              ? `<img
                  class="augment-pick-icon"
                  src="${escapeHtml(icons.src)}"
                  alt="${escapeHtml(aug.name)}"
                  width="28"
                  height="28"
                  loading="lazy"
                  draggable="false"
                  ${onlineAttrs(icons)}
                >`
              : "";
            const subLine = descText || roundsText || (aug.name_en !== aug.name ? aug.name_en : "");
            const augModalRef = aug.id || aug.name;
            return `
              <div class="augment-pick-item ${tierCls}${selected ? " is-owned" : ""}">
                <button
                  type="button"
                  class="augment-pick-btn ${tierCls}"
                  data-augment="${escapeHtml(aug.name)}"
                  aria-pressed="${selected ? "true" : "false"}"
                  aria-label="Lõi nâng cấp ${escapeHtml(aug.name)} — Lõi ${escapeHtml(tierLabel)}${selected ? " (đang chọn)" : ""}"
                  title="${escapeHtml(tooltipParts.join(" — "))}"
                >
                  ${iconTag}
                  <span class="augment-pick-info">
                    <span class="augment-pick-name">${escapeHtml(aug.name)}</span>
                    ${subLine ? `<span class="augment-pick-sub">${escapeHtml(subLine)}</span>` : ""}
                  </span>
                </button>
                <button
                  type="button"
                  class="aug-inspect-btn ${tierCls}"
                  data-open-augment-modal="${escapeHtml(augModalRef)}"
                  aria-label="Xem thẻ Lõi Công Nghệ ${escapeHtml(aug.name)}"
                  title="Xem thẻ Lõi Công Nghệ"
                >
                  i
                </button>
              </div>
            `;
          })
          .join("")
      : '<span class="panel-meta">Không có lõi nâng cấp phù hợp.</span>';

    renderBuilderUtilityRail();
  }

  function renderActiveTraits() {
    const boardIds = getUniqueBoardChampIds();
    const rawTraits =
      state.suggestResponse &&
      state.suggestResponse.board_count === getBoardChampIds().length &&
      Array.isArray(state.suggestResponse.active_traits) &&
      boardIds.length > 0
        ? state.suggestResponse.active_traits
        : computeLocalTraits(boardIds, true);

    const traitsList = normalizeAndSortTraitSummaries(rawTraits);
    const activeCount = traitsList.filter((t) => t.active_breakpoint != null || t.style > 0).length;
    dom.traitsSummaryCount.textContent = `${activeCount}/${traitsList.length} kích hoạt`;

    if (!traitsList.length) {
      dom.activeTraitsList.innerHTML = `
        <div class="empty-state">
          <span>Thêm tướng lên bàn cờ để xem Tộc/Hệ và các mốc kích hoạt.</span>
        </div>
      `;
      return;
    }

    dom.activeTraitsList.innerHTML = traitsList.map((tr) => renderTraitRowHtml(tr)).join("");
  }

  function getBoardChampStar(cid) {
    if (!cid) return 1;
    return clampStarLevel(state.boardStars.get(cid), 1);
  }

  function setBoardChampStar(cid, star) {
    if (!cid) return;
    state.boardStars.set(cid, clampStarLevel(star, 1));
    renderHexBoard();
  }

  function cycleBoardChampStar(cid) {
    if (!cid) return;
    const cur = getBoardChampStar(cid);
    const next = cur >= 3 ? 1 : cur + 1;
    setBoardChampStar(cid, next);
  }

  function setAllBoardStars(star) {
    const s = clampStarLevel(star, 1);
    for (const cid of getUniqueBoardChampIds()) {
      state.boardStars.set(cid, s);
    }
    renderHexBoard();
  }

  function computeBoardStarGold(boardIds) {
    let total = 0;
    for (const cid of boardIds) {
      const ch = resolveChamp(cid);
      const cost = ch ? safeCost(ch.cost) : 1;
      const star = getBoardChampStar(cid);
      const copies = star >= 3 ? 9 : star === 2 ? 3 : 1;
      total += cost * copies;
    }
    return total;
  }

  function renderBuilderStarBar() {
    if (!dom.builderStarBar) return;
    const boardIds = getUniqueBoardChampIds();
    if (!boardIds.length) {
      dom.builderStarBar.hidden = true;
      dom.builderStarBar.innerHTML = "";
      return;
    }

    const totalStars = boardIds.reduce((sum, cid) => sum + getBoardChampStar(cid), 0);
    const selCid = state.selectedHex !== null ? state.board[state.selectedHex] : null;
    const selChamp = selCid ? resolveChamp(selCid) : null;
    const selStar = selCid ? getBoardChampStar(selCid) : 1;

    const topLeftHtml = selChamp
      ? `
        <div class="builder-star-sel-info">
          <span>Đang chọn: <strong>${escapeHtml(champDisplayName(selChamp))}</strong></span>
          <div class="builder-star-btn-group" role="group" aria-label="Chọn cấp sao cho ${escapeHtml(champDisplayName(selChamp))}">
            ${[1, 2, 3]
              .map(
                (st) => `
                  <button
                    type="button"
                    class="builder-star-choice is-star-${st}"
                    data-set-selected-star="${st}"
                    data-target-champ="${escapeHtml(selChamp.id)}"
                    aria-pressed="${selStar === st ? "true" : "false"}"
                    aria-label="Đặt ${escapeHtml(champDisplayName(selChamp))} thành ${st} sao"
                  >
                    ${starGlyphs(st)} ${st}★
                  </button>
                `
              )
              .join("")}
          </div>
        </div>
      `
      : `
        <div class="builder-star-sel-info">
          <span>Tổng sao bàn cờ: <strong>${totalStars}★</strong> (${boardIds.length} tướng) · Nhấn biểu tượng <strong>★</strong> trên từng tướng (hoặc phím 1/2/3) để đổi sao</span>
        </div>
      `;

    const bulkBtnsHtml = `
      <div class="builder-star-btn-group" role="group" aria-label="Đặt nhanh cấp sao toàn bàn cờ">
        <button type="button" class="builder-star-bulk-btn" data-set-all-stars="1" title="Đặt toàn bộ tướng trên bàn về 1 sao">Tất cả 1★</button>
        <button type="button" class="builder-star-bulk-btn" data-set-all-stars="2" title="Đặt toàn bộ tướng trên bàn lên 2 sao">Tất cả 2★</button>
      </div>
    `;

    // Live Set 19 star-dependent unlock progress chips
    const unlockChips = [];
    const boardSet = new Set(boardIds);
    const sumTraitStars = (traitIds, excludeCid = "") => {
      let units = 0;
      let stars = 0;
      for (const cid of boardIds) {
        if (cid === excludeCid) continue;
        const ch = resolveChamp(cid);
        if (!ch) continue;
        if ((ch.traits || []).some((t) => traitIds.includes(t))) {
          units += 1;
          stars += getBoardChampStar(cid);
        }
      }
      return { units, stars };
    };

    const pk = sumTraitStars(["DA_Pentakill19"], "DA_Mordekaiser19");
    if (pk.units >= 2) {
      const met = pk.stars >= 9;
      unlockChips.push(
        `<span class="builder-star-chip ${met ? "is-met" : "is-progress"}">${
          met
            ? `✓ Pentakill ${pk.stars}★/9★ — Đủ mở Mordekaiser!`
            : `★ Pentakill ${pk.stars}★/9★ (thiếu ${9 - pk.stars}★ mở Mordekaiser)`
        }</span>`
      );
    }

    const kda = sumTraitStars(["DA_KDA19"], "DA_AkaliKDA19");
    if (kda.units >= 2) {
      const met = kda.stars >= 12;
      unlockChips.push(
        `<span class="builder-star-chip ${met ? "is-met" : "is-progress"}">${
          met
            ? `✓ K/DA ${kda.stars}★/12★ — Đủ mở Akali K/DA!`
            : `★ K/DA ${kda.stars}★/12★ (thiếu ${12 - kda.stars}★ mở Akali K/DA)`
        }</span>`
      );
    }

    if (boardSet.has("DA_Yone19") || boardSet.has("DA_Alune19")) {
      const yStar = boardSet.has("DA_Yone19") ? getBoardChampStar("DA_Yone19") : 0;
      const aStar = boardSet.has("DA_Alune19") ? getBoardChampStar("DA_Alune19") : 0;
      const met = yStar >= 2 || aStar >= 2;
      unlockChips.push(
        `<span class="builder-star-chip ${met ? "is-met" : "is-progress"}">${
          met
            ? `✓ ${yStar >= 2 ? "Yone 2★" : "Alune 2★"} — Đủ mở Aphelios!`
            : `★ Cần Yone 2★ hoặc Alune 2★ để mở Aphelios`
        }</span>`
      );
    }

    if (boardSet.has("DA_Annie19")) {
      const annieStar = getBoardChampStar("DA_Annie19");
      const met = annieStar >= 2;
      unlockChips.push(
        `<span class="builder-star-chip ${met ? "is-met" : "is-progress"}">${
          met
            ? `✓ Annie ${annieStar}★ (+1 đồ) — Mở khóa Tibbers!`
            : `★ Annie 1★ → lên 2★ (+1 đồ) mở Tibbers`
        }</span>`
      );
    }

    if (boardSet.has("DA_Ziggs19")) {
      const ziggsStar = getBoardChampStar("DA_Ziggs19");
      const met = ziggsStar >= 2;
      unlockChips.push(
        `<span class="builder-star-chip ${met ? "is-met" : "is-progress"}">${
          met
            ? `✓ Ziggs ${ziggsStar}★ (+1 đồ) — Mở khóa Kobuko!`
            : `★ Ziggs 1★ → lên 2★ (+1 đồ) mở Kobuko`
        }</span>`
      );
    }

    const rockTrick = sumTraitStars(["DA_DemonVision19", "DA_Trickshot19"], "DA_Vayne19");
    if (rockTrick.units >= 2 && !boardSet.has("DA_Vayne19")) {
      const met = rockTrick.stars >= 5;
      unlockChips.push(
        `<span class="builder-star-chip ${met ? "is-met" : "is-progress"}">${
          met
            ? `✓ Rock/Xạ Thuật Sư ${rockTrick.stars}★/5★ — Đủ mở Vayne!`
            : `★ Rock/Xạ Thuật Sư ${rockTrick.stars}★/5★ (mở Vayne)`
        }</span>`
      );
    }

    const tdSlayer = sumTraitStars(["DA_TrueDamage19", "DA_Mosher19"], "DA_Yasuo19");
    if (tdSlayer.units >= 2 && !boardSet.has("DA_Yasuo19")) {
      const met = tdSlayer.stars >= 6;
      unlockChips.push(
        `<span class="builder-star-chip ${met ? "is-met" : "is-progress"}">${
          met
            ? `✓ True Damage/Đồ Tể ${tdSlayer.stars}★/6★ — Đủ mở Yasuo!`
            : `★ True Damage/Đồ Tể ${tdSlayer.stars}★/6★ (mở Yasuo)`
        }</span>`
      );
    }

    if (boardSet.has("DA_Seraphine19_Indie")) {
      const threeStarCount = boardIds.filter((cid) => getBoardChampStar(cid) >= 3).length;
      const met = threeStarCount >= 4;
      unlockChips.push(
        `<span class="builder-star-chip ${met ? "is-met" : "is-progress"}">${
          met
            ? `✓ Seraphine: ${threeStarCount}/4 tướng 3★ — Kỹ năng toàn bản đồ!`
            : `★ Seraphine: ${threeStarCount}/4 tướng 3★ (mốc nâng cấp toàn bản đồ)`
        }</span>`
      );
    }

    dom.builderStarBar.hidden = false;
    dom.builderStarBar.innerHTML = `
      <div class="builder-star-bar-top">
        ${topLeftHtml}
        ${bulkBtnsHtml}
      </div>
      ${unlockChips.length ? `<div class="builder-star-unlock-chips">${unlockChips.join("")}</div>` : ""}
    `;
  }

  function renderBuilderUtilityRail() {
    if (!dom.builderUtilityRail) return;
    const boardIds = getUniqueBoardChampIds();
    const boardItems = [];
    for (const cid of boardIds) {
      const assigned = state.builderBoardItems.get(cid);
      if (Array.isArray(assigned)) boardItems.push(...assigned);
    }
    const effectiveItems = [...new Set([...getEffectiveOwnedItemList(), ...boardItems])];
    const cov = computeUtilityCoverage(boardIds, effectiveItems);
    const starGold = computeBoardStarGold(boardIds);
    dom.builderUtilityRail.innerHTML = renderUtilityCoverageRailHtml(cov, {
      unitCount: getBoardChampIds().length,
      totalGold: starGold,
    });
  }

  function mirrorBuilderBoard() {
    const hasAny = state.board.some(Boolean);
    if (!hasAny) {
      showSyncToast("Đặt ít nhất 1 tướng lên bàn cờ để đảo cánh!");
      return;
    }
    state.board = mirrorSlotsArray(state.board);
    if (state.selectedHex !== null) {
      state.selectedHex = mirrorHexIndex(state.selectedHex);
    }
    onBoardChanged();
    showSyncToast("Đã đảo cánh bàn cờ 4×7 (trái ↔ phải)!");
  }

  function openCompInBuilder(comp, { stage = "final", mirrored = false } = {}) {
    if (!comp) return;
    enrichCompClientFallback(comp);
    state.board.fill(null);
    state.boardStars.clear();
    state.builderBoardItems.clear();
    state.selectedHex = null;
    state.previewCompId = null;

    let stageMap = {};
    if (stage === "early" && comp.early_board && Object.keys(comp.early_board).length) {
      stageMap = comp.early_board;
    } else if (stage === "mid" && comp.mid_board && Object.keys(comp.mid_board).length) {
      stageMap = comp.mid_board;
    } else {
      const slots = buildCompPreviewPositions(comp);
      slots.forEach((cid, idx) => {
        if (cid) stageMap[cid] = idx;
      });
    }

    const starMap = computeCompStarLevelsClient(comp, stage);
    const placed = new Set();
    for (const [cidRaw, idxRaw] of Object.entries(stageMap)) {
      const ch = resolveChamp(cidRaw);
      const cid = ch ? ch.id : cidRaw;
      const rawIdx = Number(idxRaw);
      if (!state.champById.has(cid) || !Number.isInteger(rawIdx) || rawIdx < 0 || rawIdx >= BOARD_SIZE) continue;
      const idx = mirrored ? mirrorHexIndex(rawIdx) : rawIdx;
      if (!state.board[idx]) {
        state.board[idx] = cid;
        state.boardStars.set(cid, resolveUnitStarFromMap(starMap, cidRaw, ch, stage === "early" ? 1 : 2));
        placed.add(cid);
      }
    }

    const coreMap = comp.core_items || {};
    for (const cid of placed) {
      let cItems = coreMap[cid] || [];
      if (!cItems.length && stage !== "final" && Array.isArray(comp.item_holders)) {
        const holder = comp.item_holders.find((h) => h.early_champ === cid);
        if (holder && Array.isArray(holder.items)) cItems = holder.items;
      }
      if (cItems.length) {
        state.builderBoardItems.set(cid, cItems.slice(0, 3));
        for (const iid of cItems.slice(0, 3)) {
          const it = resolveItem(iid);
          if (it) state.ownedItems.add(it.id);
        }
      }
    }

    const targetLevel = Math.min(10, Math.max(4, placed.size));
    state.level = targetLevel;
    if (dom.levelSelect) dom.levelSelect.value = String(targetLevel);

    renderOwnedPickers();
    onBoardChanged();
    navigateTo("/builder");
    const stageLabel = stage === "early" ? "Đầu game" : stage === "mid" ? "Giữa game" : "Cuối game";
    showSyncToast(`Đã mở "${comp.name}" (${stageLabel}) kèm cấp sao từng tướng trong Bàn Cờ 4×7!`);
    if (window.innerWidth < 768) {
      switchMobileTab("panelBoard");
    }
  }

  function syncBoardPreferenceButtons() {
    if (dom.tierToggleNames) {
      const showingNames = !state.hideUnitNames;
      dom.tierToggleNames.setAttribute("aria-pressed", showingNames ? "true" : "false");
      dom.tierToggleNames.classList.toggle("is-active", showingNames);
    }
    if (dom.tierListContainer) {
      dom.tierListContainer.classList.toggle("hide-unit-names", state.hideUnitNames);
    }
    if (dom.builderNamesBtn) {
      const showingNames = !state.hideUnitNames;
      dom.builderNamesBtn.setAttribute("aria-pressed", showingNames ? "true" : "false");
      dom.builderNamesBtn.classList.toggle("is-active", showingNames);
    }
    if (dom.builderCoordsBtn) {
      dom.builderCoordsBtn.setAttribute("aria-pressed", state.showHexCoords ? "true" : "false");
      dom.builderCoordsBtn.classList.toggle("is-active", state.showHexCoords);
    }
    if (dom.hexBoard) {
      dom.hexBoard.classList.toggle("board-show-coords", state.showHexCoords);
      dom.hexBoard.classList.toggle("hide-unit-names", state.hideUnitNames);
    }
  }

  function renderHexBoard() {
    const activeEl = document.activeElement;
    const wasStarBtnFocused = Boolean(activeEl?.classList?.contains("hex-unit-stars--interactive"));
    const activeHexBtn = activeEl?.closest?.("[data-hex-index]");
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
    const previewStarMap = previewComp ? computeCompStarLevelsClient(previewComp, "final") : null;
    const boardSet = new Set(getBoardChampIds());

    if (dom.copyBoardTeamCodeBtn) {
      const canCopy = boardCount > 0 || Boolean(previewComp);
      dom.copyBoardTeamCodeBtn.disabled = !canCopy;
      dom.copyBoardTeamCodeBtn.title =
        boardCount > 0
          ? `Sao chép mã Team Planner (${boardCount} tướng trên bàn cờ) để dán thẳng vào game TFT`
          : previewComp
            ? `Sao chép mã Team Planner đội hình "${previewComp.name}" để dán thẳng vào game TFT`
            : "Đặt ít nhất 1 tướng lên bàn cờ để tạo mã Team Planner";
    }

    if (previewComp) {
      const resolvedIds = (previewComp.champions || []).map((cid) => resolveChamp(cid)?.id || cid);
      const missingCount = resolvedIds.filter((cid) => !boardSet.has(cid)).length;
      dom.previewBanner.hidden = false;
      dom.previewBannerText.textContent = `Lắp thử "${previewComp.name}": ảnh mờ là vị trí đề xuất, còn thiếu ${missingCount}/${resolvedIds.length} tướng (không làm thay đổi bàn cờ của bạn).`;
    } else {
      dom.previewBanner.hidden = true;
    }

    syncBoardPreferenceButtons();
    const rowsHtml = [];

    for (let r = 0; r < BOARD_ROWS; r++) {
      const rowRoleClass = r <= 1 ? "hex-cell--front" : "hex-cell--back";
      const rowCls = r % 2 === 1 ? "hex-row hex-row--offset" : "hex-row";
      const cellsHtml = [];

      for (let c = 0; c < BOARD_COLS; c++) {
        const idx = r * BOARD_COLS + c;
        const coord = hexIndexToCoord(idx);
        const champId = state.board[idx];
        const champ = champId ? resolveChamp(champId) : null;
        const ghostId = ghostSlots ? ghostSlots[idx] : null;
        const ghostChamp = ghostId ? resolveChamp(ghostId) : null;
        const isSelected = state.selectedHex === idx;
        const isHighlighted = state.builderHighlightedHexes.has(idx);

        const cellClasses = ["hex-cell", rowRoleClass];
        if (champ) {
          cellClasses.push("is-occupied", costClass(champ.cost));
        }
        if (isSelected) {
          cellClasses.push("is-selected");
        }
        if (isHighlighted) {
          cellClasses.push("hex-cell--highlight");
        }

        let innerContent = "";
        let overlayHtml = "";
        if (champ) {
          const name = champDisplayName(champ);
          const icons = getEntityIcons(champ, "champions", champ.id);
          const unitStar = getBoardChampStar(champ.id);
          const assignedItems =
            state.builderBoardItems.get(champ.id) ||
            (previewComp?.core_items?.[champ.id] || []);
          const roleTier = classifyRole(champ);
          const isTank = roleTier === 0;
          const isCarry = assignedItems.length >= 2 || roleTier === 2;

          innerContent = `
            <button
              type="button"
              class="hex-unit-btn"
              data-hex-index="${idx}"
              data-champ-id="${escapeHtml(champ.id)}"
              aria-label="Ô ${coord}: ${escapeHtml(name)} (${unitStar} sao, ${champ.cost} vàng). Nhấn để chọn đổi vị trí, bấm biểu tượng sao hoặc phím 1/2/3 để đổi cấp sao, Delete để gỡ."
              aria-pressed="${isSelected ? "true" : "false"}"
            >
              <img
                src="${escapeHtml(icons.src)}"
                alt="${escapeHtml(name)}"
                width="64"
                height="64"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(icons)}
              >
              <span class="hex-unit-name">${escapeHtml(name)}</span>
            </button>
          `;

          overlayHtml += renderHexStarBadgeHtml(unitStar, {
            interactive: true,
            hexIndex: idx,
            champId: champ.id,
            title: `${name} đang ${unitStar}★ — Nhấn để đổi cấp sao (1★ → 2★ → 3★)`,
            ariaLabel: `Đổi cấp sao của ${name}, hiện tại ${unitStar} sao`,
          });

          if (champ.is_unlockable) {
            overlayHtml += '<span class="hex-unit-role unit-unlock-badge" title="Tướng mở khóa">🔓</span>';
          } else if (assignedItems.length >= 2) {
            overlayHtml += isTank
              ? '<span class="hex-unit-role unit-role-badge--tank" title="Tank chính">🛡</span>'
              : '<span class="hex-unit-role unit-role-badge--carry" title="Chủ lực">⚔</span>';
          } else if (isCarry && champ.cost >= 4) {
            overlayHtml += '<span class="hex-unit-role unit-role-badge--carry" title="Chủ lực">⚔</span>';
          }

          if (assignedItems.length) {
            const itemsDock = assignedItems
              .slice(0, 3)
              .map((iid) => {
                const it = resolveItem(iid);
                const iName = it ? itemDisplayName(it) : iid;
                const iIcons = getEntityIcons(it, "items", iid);
                if (!iIcons.src) return "";
                return `<img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" title="${escapeHtml(iName)}" width="16" height="16" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>`;
              })
              .join("");
            if (itemsDock) overlayHtml += `<div class="hex-unit-items">${itemsDock}</div>`;
          }
        } else {
          const roleHint = r <= 1 ? "Hàng trước" : "Hàng sau";
          innerContent = `
            <button
              type="button"
              class="hex-slot-btn"
              data-hex-index="${idx}"
              aria-label="Ô trống ${coord} (${roleHint})${state.selectedHex !== null ? " — nhấn để đặt tướng đang chọn vào đây" : ""}"
            >
              <span aria-hidden="true">${state.selectedHex !== null ? "+" : ""}</span>
            </button>
          `;
        }

        let ghostHtml = "";
        if (ghostChamp) {
          const gName = champDisplayName(ghostChamp);
          const gIcons = getEntityIcons(ghostChamp, "champions", ghostChamp.id);
          const owned = boardSet.has(ghostChamp.id);
          const gStar = previewStarMap ? resolveUnitStarFromMap(previewStarMap, ghostChamp.id, ghostChamp, 2) : 2;
          ghostHtml = `
            <div class="hex-ghost" title="Gợi ý vị trí: ${escapeHtml(gName)} (${gStar}★)">
              <img
                src="${escapeHtml(gIcons.src)}"
                alt="Gợi ý ${escapeHtml(gName)}"
                width="48"
                height="48"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(gIcons)}
              >
              <span class="hex-ghost-badge ${owned ? "owned" : "missing"}">${owned ? "✓" : "+"}</span>
            </div>
          `;
          if (!champ) {
            overlayHtml += renderHexStarBadgeHtml(gStar, {
              title: `Gợi ý ${gName} ${gStar}★`,
              ariaLabel: `Gợi ý ${gName} ${gStar} sao`,
            });
          }
        }

        const removeBtnHtml = champ
          ? `<button type="button" class="hex-remove-btn" data-remove-hex="${idx}" aria-label="Gỡ ${escapeHtml(champDisplayName(champ))} khỏi bàn cờ">×</button>`
          : "";

        cellsHtml.push(`
          <div class="${cellClasses.join(" ")}" data-hex-index="${idx}" data-coord="${coord}"${champ ? ` data-champ-id="${escapeHtml(champ.id)}"` : ""} role="gridcell">
            <div class="hex-outer">
              <div class="hex-inner">
                ${innerContent}
                ${ghostHtml}
              </div>
            </div>
            <span class="hex-coord-label" aria-hidden="true">${coord}</span>
            ${overlayHtml}
            ${removeBtnHtml}
          </div>
        `);
      }
      rowsHtml.push(`<div class="${rowCls}" role="row">${cellsHtml.join("")}</div>`);
    }

    dom.hexBoard.innerHTML = rowsHtml.join("");
    if (focusedHexIdx !== null && Number.isInteger(focusedHexIdx)) {
      const sel = wasStarBtnFocused
        ? `.hex-cell[data-hex-index="${focusedHexIdx}"] .hex-unit-stars--interactive`
        : `.hex-cell[data-hex-index="${focusedHexIdx}"] button`;
      const btn = dom.hexBoard.querySelector(sel) || dom.hexBoard.querySelector(`.hex-cell[data-hex-index="${focusedHexIdx}"] button`);
      if (btn) btn.focus();
    }
    renderBuilderStarBar();
    renderBuilderUtilityRail();
    renderPositioningTips();
    if (state.lockedTraitId) {
      applyTraitUnitHighlight(dom.panels.panelBoard, state.lockedTraitId);
    }
  }

  // ============================================================================
  // Set 19 Knowledge Base Engine & Analyzers (Live API + Static GitHub Pages 1:1)
  // ============================================================================
  const KB_ANTI_HEAL_IDS = new Set(["DA_Morellonomicon", "DA_RedBuff", "DA_SunfireCape"]);
  const KB_SONA_AVOID_IDS = new Set(["DA_SpearOfShojin", "DA_NashorsTooth"]);
  const KB_MOSHER_EARLY_AS_IDS = new Set(["DA_GuinsoosRageblade", "DA_RedBuff"]);

  let _kbTierCacheRef = null;
  let _kbTierCacheMap = null;

  function getKbItemTierMap(kb) {
    if (!kb || !kb.item_tier_list) return new Map();
    if (_kbTierCacheRef === kb && _kbTierCacheMap) return _kbTierCacheMap;
    const map = new Map();
    for (const tier of ["S", "A", "B", "C"]) {
      const list = Array.isArray(kb.item_tier_list[tier]) ? kb.item_tier_list[tier] : [];
      for (const entry of list) {
        const ref = normalizeKbItemRef(entry);
        if (!ref.id) continue;
        map.set(ref.id, { tier, note: entry?.note || "", entry: ref });
      }
    }
    _kbTierCacheRef = kb;
    _kbTierCacheMap = map;
    return map;
  }

  function normalizeKbItemRef(ref) {
    if (!ref) return { id: "", name: "", icon_url: "", online_icon_url: "", note: "" };
    if (typeof ref === "string") {
      const it = resolveItem(ref);
      const id = it ? it.id : ref;
      return {
        id,
        name: it ? itemDisplayName(it) : ref,
        icon_url: it ? it.icon_url : "",
        online_icon_url: it ? it.online_icon_url || "" : buildMetaTftCdnUrl("items", id),
        note: "",
      };
    }
    const rawId = ref.item_id || ref.id || ref.name || "";
    const it = resolveItem(rawId);
    const id = it ? it.id : rawId;
    return {
      id,
      name: ref.item_name || ref.name || (it ? itemDisplayName(it) : id),
      icon_url: ref.icon_url || (it ? it.icon_url : ""),
      online_icon_url: ref.online_icon_url || (it ? it.online_icon_url || "" : buildMetaTftCdnUrl("items", id)),
      note: ref.note || "",
    };
  }

  function normalizeKbChampRef(ref) {
    if (!ref) return { id: "", name: "", cost: 1, icon_url: "", online_icon_url: "", note: "" };
    if (typeof ref === "string") {
      const ch = resolveChamp(ref);
      const id = ch ? ch.id : ref;
      return {
        id,
        name: ch ? champDisplayName(ch) : ref,
        cost: ch ? Number(ch.cost || 1) : 1,
        icon_url: ch ? ch.icon_url : "",
        online_icon_url: ch ? ch.online_icon_url || "" : buildMetaTftCdnUrl("champions", id),
        note: "",
      };
    }
    const rawId = ref.champion_id || ref.id || ref.name || "";
    const ch = resolveChamp(rawId);
    const id = ch ? ch.id : rawId;
    return {
      id,
      name: ref.champion_name || ref.name || (ch ? champDisplayName(ch) : id),
      cost: Number(ref.cost || ch?.cost || 1),
      icon_url: ref.icon_url || (ch ? ch.icon_url : ""),
      online_icon_url: ref.online_icon_url || (ch ? ch.online_icon_url || "" : buildMetaTftCdnUrl("champions", id)),
      note: ref.note || "",
    };
  }

  function resolveKbChampionBis(kb, cid) {
    if (!kb || !kb.champion_bis || !cid) return null;
    const ch = resolveChamp(cid);
    const canonId = ch ? ch.id : cid;
    if (kb.champion_bis[canonId]) return kb.champion_bis[canonId];
    if (kb.champion_bis[cid]) return kb.champion_bis[cid];
    const targetLow = String(canonId).toLowerCase();
    for (const [k, v] of Object.entries(kb.champion_bis)) {
      if (String(k).toLowerCase() === targetLow) return v;
    }
    return null;
  }

  function resolveKbChampSynergy(kb, cid) {
    if (!kb || !Array.isArray(kb.champion_item_synergies) || !cid) return null;
    const ch = resolveChamp(cid);
    const canonId = ch ? ch.id : cid;
    return (
      kb.champion_item_synergies.find((s) => {
        const sCanon = resolveChamp(s.champion_id)?.id || s.champion_id;
        return sCanon === canonId || s.champion_id === cid;
      }) || null
    );
  }

  function renderKbIconImg(entry, kind, size = 24, extraCls = "") {
    if (!entry) return "";
    let resolved = null;
    const rawId = entry.id || entry.champion_id || entry.item_id || entry.trait_id || entry.augment_id || "";
    if (kind === "champions") resolved = resolveChamp(rawId);
    else if (kind === "items") resolved = resolveItem(rawId);
    else if (kind === "traits") resolved = resolveTrait(rawId);
    else if (kind === "augments") resolved = resolveAugment(rawId);

    const icons = getEntityIcons(
      {
        id: resolved?.id || rawId,
        icon_url: entry.icon_url || resolved?.icon_url,
        online_icon_url: entry.online_icon_url || resolved?.online_icon_url,
      },
      kind,
      rawId
    );
    if (!icons.src) return "";

    const label =
      entry.name ||
      entry.champion_name ||
      entry.item_name ||
      (kind === "champions" && resolved ? champDisplayName(resolved) : "") ||
      (kind === "items" && resolved ? itemDisplayName(resolved) : "") ||
      (kind === "traits" && resolved ? traitDisplayName(resolved) : "") ||
      (kind === "augments" && resolved ? augmentDisplayName(resolved) : "") ||
      rawId;
    const costCls = kind === "champions" ? ` ${costClass(entry.cost || resolved?.cost || 1)}` : "";
    const tierCls = kind === "augments" && resolved?.tier ? ` ${augmentTierClass(resolved.tier)}` : "";
    const cls = `kb-entity-icon kb-icon-${kind}${costCls}${tierCls}${extraCls ? ` ${extraCls}` : ""}`;
    const safeSrc = escapeHtml(icons.src);
    const safeAlt = escapeHtml(label);
    const oAttrs = onlineAttrs(icons);

    let imgHtml = "";
    if (size <= 20) {
      imgHtml = `<img class="${cls}" src="${safeSrc}" alt="${safeAlt}" title="${safeAlt}" width="20" height="20" loading="lazy" draggable="false" ${oAttrs}>`;
    } else if (size <= 24) {
      imgHtml = `<img class="${cls}" src="${safeSrc}" alt="${safeAlt}" title="${safeAlt}" width="24" height="24" loading="lazy" draggable="false" ${oAttrs}>`;
    } else if (size <= 28) {
      imgHtml = `<img class="${cls}" src="${safeSrc}" alt="${safeAlt}" title="${safeAlt}" width="28" height="28" loading="lazy" draggable="false" ${oAttrs}>`;
    } else {
      imgHtml = `<img class="${cls}" src="${safeSrc}" alt="${safeAlt}" title="${safeAlt}" width="32" height="32" loading="lazy" draggable="false" ${oAttrs}>`;
    }

    if (kind === "augments") {
      const augRef = resolved?.id || rawId || label;
      if (augRef) {
        return `<button type="button" class="kb-entity-icon-btn${tierCls}" data-open-augment-modal="${escapeHtml(augRef)}" aria-label="Xem thẻ Lõi Công Nghệ ${safeAlt}" title="${safeAlt} — nhấn xem thẻ lõi">${imgHtml}</button>`;
      }
    }
    return imgHtml;
  }

  function buildKbIconsFromRefs(champIds = [], itemIds = [], traitIds = [], augmentIds = [], maxIcons = 5) {
    const out = [];
    const seen = new Set();
    const pushIcon = (kind, rawId) => {
      if (!rawId || out.length >= maxIcons) return;
      const key = `${kind}:${rawId}`;
      if (seen.has(key)) return;
      seen.add(key);
      if (kind === "champions") {
        const ch = resolveChamp(rawId);
        if (ch) out.push({ kind: "champions", id: ch.id, name: champDisplayName(ch), cost: ch.cost, icon_url: ch.icon_url, online_icon_url: ch.online_icon_url });
      } else if (kind === "items") {
        const it = resolveItem(rawId);
        if (it) out.push({ kind: "items", id: it.id, name: itemDisplayName(it), icon_url: it.icon_url, online_icon_url: it.online_icon_url });
      } else if (kind === "traits") {
        const tr = resolveTrait(rawId);
        if (tr) out.push({ kind: "traits", id: tr.id, name: traitDisplayName(tr), icon_url: tr.icon_url, online_icon_url: tr.online_icon_url });
      } else if (kind === "augments") {
        const ag = resolveAugment(rawId);
        if (ag) out.push({ kind: "augments", id: ag.id, name: augmentDisplayName(ag), icon_url: ag.icon_url, online_icon_url: ag.online_icon_url });
      }
    };
    for (const id of champIds || []) pushIcon("champions", id);
    for (const id of itemIds || []) pushIcon("items", id);
    for (const id of traitIds || []) pushIcon("traits", id);
    for (const id of augmentIds || []) pushIcon("augments", id);
    return out;
  }

  function normalizeKbIconKind(rawKind) {
    const k = String(rawKind || "").toLowerCase();
    if (k === "champion" || k === "champions" || k === "unit") return "champions";
    if (k === "item" || k === "items" || k === "artifact" || k === "emblem") return "items";
    if (k === "trait" || k === "traits") return "traits";
    if (k === "augment" || k === "augments") return "augments";
    return "items";
  }

  function renderKbIconsStrip(icons, size = 20, maxIcons = 5, fallbackRefs = null) {
    let list = Array.isArray(icons) && icons.length ? icons : [];
    if (!list.length && fallbackRefs) {
      list = buildKbIconsFromRefs(
        fallbackRefs.champion_ids,
        fallbackRefs.item_ids,
        fallbackRefs.trait_ids,
        fallbackRefs.augment_ids,
        maxIcons
      );
    }
    if (!list.length) return "";
    const html = list
      .slice(0, maxIcons)
      .map((ic) => {
        const kind = normalizeKbIconKind(ic.kind || ic.type || (ic.champion_id ? "champions" : ic.item_id ? "items" : ic.trait_id ? "traits" : "champions"));
        return renderKbIconImg(ic, kind, size);
      })
      .filter(Boolean)
      .join("");
    return html ? `<span class="kb-icon-strip">${html}</span>` : "";
  }

  function shortenHexBadge(hexHint) {
    const raw = String(hexHint || "").trim();
    if (!raw) return "";
    const compactMap = {
      "A2 / A6": "A2/A6",
      "A3 / A5": "A3/A5",
      "C2 / C6": "C2/C6",
      "Hàng 2 / Hàng 3": "H2–3",
      "Hàng 1 góc ngoài": "H1 góc",
      "Chéo góc Carry địch": "Chéo góc",
    };
    return compactMap[raw] || "";
  }

  const EARLY_ONLY_KB_CHAMPS = new Set([
    "DA_Elise19",
    "DA_Kennen19",
    "DA_Gnar19",
    "DA_Ashe19",
    "DA_Samira19",
    "DA_Qiyana19",
    "DA_Lucian19",
  ]);

  function getChampionKbProfile(cid, opts = {}) {
    const kb = state.knowledgeBase;
    if (!kb || !cid) return null;
    const ch = resolveChamp(cid);
    const canonId = ch ? ch.id : cid;
    const cName = ch ? champDisplayName(ch) : canonId;
    const bis = resolveKbChampionBis(kb, canonId);
    const syn = resolveKbChampSynergy(kb, canonId);
    const compTraitSet = opts.compTraitSet || null;

    const topFlex = (kb.flex_tanks?.top_flex || []).find(
      (t) => (resolveChamp(t.champion_id)?.id || t.champion_id) === canonId
    );
    const trapTank = (kb.flex_tanks?.traps || []).find(
      (t) => (resolveChamp(t.champion_id)?.id || t.champion_id) === canonId
    );

    const posRules = (kb.positioning_rules || []).filter((r) => {
      if (r.scope === "trait") return false;
      return (r.champion_ids || []).some((id) => (resolveChamp(id)?.id || id) === canonId);
    });
    const primaryPos = posRules[0] || null;

    // Avoid items (deduplicated)
    const avoidMap = new Map();
    for (const rawAv of [...(bis?.avoid_items || []), ...(syn?.avoid_items || [])]) {
      const ref = normalizeKbItemRef(rawAv);
      if (ref.id && !avoidMap.has(ref.id)) avoidMap.set(ref.id, ref);
    }
    const avoidItems = Array.from(avoidMap.values());

    // Special synergy/artifact items (excluding standard items already in Core Items)
    const specialItems = (syn?.recommended_items || [])
      .map(normalizeKbItemRef)
      .filter((it) => it.id && (it.id.includes("Artifact") || it.id.includes("Emblem")));

    const bisItems = (bis?.items || []).map(normalizeKbItemRef).filter((x) => x.id);

    // Unlock rules specifically targeting this champion
    const directUnlock = (kb.unlock_rules || []).find(
      (u) => u.champion_id && (resolveChamp(u.champion_id)?.id || u.champion_id) === canonId
    );
    const bridgeUnlock = !directUnlock
      ? (kb.unlock_rules || []).find(
          (u) =>
            u.id === "unlock_samira_bridge" &&
            (u.related_champion_ids || []).some((id) => (resolveChamp(id)?.id || id) === canonId)
        )
      : null;
    const unlockRule = directUnlock || bridgeUnlock || null;

    // Tempo hacks specifically targeting this champion (exclude multi-trait Bonus Gift)
    const tempoHack = (kb.tempo_hacks || []).find(
      (th) =>
        th.id !== "tempo_bonus_gift_synergy" &&
        (th.champion_ids || []).some((id) => (resolveChamp(id)?.id || id) === canonId)
    );

    // Augment / Artifact synergies specifically targeting this champion
    const augSynergies = (kb.augment_artifact_synergies || []).filter((aug) =>
      (aug.champion_ids || []).some((id) => (resolveChamp(id)?.id || id) === canonId)
    );

    const badges = [];
    const bullets = [];
    const seenBulletNorm = new Set();
    const pushBullet = (kind, label, text) => {
      const clean = String(text || "").trim();
      if (!clean) return;
      const norm = normalizeText(clean).slice(0, 44);
      if (seenBulletNorm.has(norm)) return;
      seenBulletNorm.add(norm);
      bullets.push({ kind, label, text: clean });
    };

    const hexHint = primaryPos?.hex_hint || "";
    if (hexHint) {
      badges.push({ kind: "hex", text: hexHint });
    }

    if (trapTank) {
      const isMundo = canonId === "DA_DrMundo19";
      badges.push({ kind: "warning", text: isMundo ? "Bẫy 1–2 vòng đầu" : "Bẫy Solo Tank" });
      const rawTrap = String(trapTank.note || "").replace(/^Bẫy[^:]*:\s*/i, "").trim();
      const cleanTrap = rawTrap ? rawTrap.charAt(0).toUpperCase() + rawTrap.slice(1) : "";
      pushBullet("warning", "Lưu ý Tank", cleanTrap);
    } else if (topFlex) {
      badges.push({ kind: "synergy", text: "Tank Flex" });
    }

    if (syn) {
      badges.push({ kind: "synergy", text: "Cơ chế ẩn" });
    }
    if (directUnlock) {
      badges.push({ kind: "unlock", text: "Mở khóa" });
    }
    if (tempoHack && tempoHack.id !== "tempo_qiyana_losestreak") {
      badges.push({ kind: "info", text: tempoHack.stage ? `Nhịp ${tempoHack.stage}` : "Mẹo nhịp" });
    }

    // 1. Positioning bullet
    if (primaryPos) {
      let posText = primaryPos.tip || "";
      if (canonId === "DA_Amumu19") {
        posText = "Xếp hàng 1 góc ngoài làm off-tank choáng tuyến sau (mạnh với Vương Miện / Giáp Tâm Linh).";
      } else if (canonId === "DA_Elise19") {
        posText = "Đầu/giữa trận xếp hàng 1 góc ngoài (hợp Lời Thề Hộ Vệ) để choáng thẳng tuyến sau.";
      } else if (canonId === "DA_Garen19") {
        posText = "Tank Flex 4g dễ kẹp mọi bài; xếp cùng cánh Đấu Sĩ địch để giảm tốc đánh.";
      }
      pushBullet("hex", "Vị trí", posText);
    }

    // 2. Hidden Mechanic bullet
    if (syn) {
      pushBullet("synergy", "Cơ chế", syn.mechanic);
    }

    // 3. Unlock bullet
    if (directUnlock) {
      pushBullet("unlock", "Mở khóa", directUnlock.tip);
    } else if (bridgeUnlock && (!opts.compChampSet || !opts.compChampSet.has("DA_Samira19"))) {
      pushBullet("unlock", "Mở khóa", `Kẹp sớm Samira (3 tộc hệ) để mở khóa ${cName} nhanh hơn.`);
    }

    // 4. Top Flex Tank unique bullet (only when not already covered by positioning)
    if (topFlex && !primaryPos && !directUnlock) {
      pushBullet("synergy", "Tank Flex", topFlex.note);
    }

    // 5. Tempo Hack bullet (skip Qiyana if already covered by syn.mechanic)
    if (tempoHack && !(tempoHack.id === "tempo_qiyana_losestreak" && syn)) {
      pushBullet("info", tempoHack.stage ? `Nhịp ${tempoHack.stage}` : "Mẹo", tempoHack.tip);
    }

    // 6. Key Augment / Artifact synergy bullets (skip ones already covered by syn.mechanic)
    const skipAugIdsWhenSyn = new Set(["art_jax_universal_holder", "aug_jeweled_lotus_baron"]);
    for (const aug of augSynergies) {
      if (syn && skipAugIdsWhenSyn.has(aug.id)) continue;
      if (syn && canonId === "DA_Gnar19" && aug.id === "art_gamblers_blade_gold") continue;
      if (bullets.length >= 3) break;
      const prefix =
        aug.id === "aug_glass_cannon_yone"
          ? "Lấy Công Bù Thủ: "
          : aug.id === "aug_frontline_dash_vayne_lucian"
            ? "Có Giữ Vững Hàng Ngũ / Tập Chịu Đòn: "
            : aug.id === "aug_solo_leveling_early"
              ? "Tôi Thăng Cấp Một Mình: "
              : aug.id === "aug_cry_woven_jax_kaisa"
                ? "Giọt Lệ / Ma Thuật Đan Kết → Cuồng Đao + Shojin: "
                : aug.id === "aug_reforger_pandora_smeech"
                  ? "Búa Rèn / Pandora cuối trận: "
                  : aug.id === "art_gamblers_blade_gold"
                    ? "Kiếm Của Tay Bạc: "
                    : aug.id === "aug_bard_odd_xp_fix"
                      ? "Sửa XP lẻ: "
                      : "";
      pushBullet(
        "synergy",
        aug.kind === "artifact" ? "Tạo Tác" : "Lõi",
        `${prefix}${aug.tip || aug.title}`
      );
    }

    // Check trait-specific avoid notes (e.g., Zeri / Beach Pop avoid BlueBuff, Slayer avoid early AS)
    const hasUniqueTips = Boolean(
      badges.length || bullets.length || avoidItems.length || specialItems.length
    );

    if (!hasUniqueTips) return null;

    // Build concise 1-liner for tooltips & player quick strip
    const oneLiner =
      bullets[0]?.text ||
      (avoidItems.length ? `Tránh ghép: ${avoidItems.map((x) => x.name).join(", ")}.` : bis?.note || "");

    const priority =
      (trapTank ? 100 : 0) +
      (avoidItems.length ? 45 : 0) +
      (syn ? 40 : 0) +
      (primaryPos ? 35 : 0) +
      (topFlex ? 25 : 0) +
      (directUnlock ? 22 : 0) +
      (tempoHack ? 20 : 0) +
      (augSynergies.length ? 12 : 0);

    return {
      champion_id: canonId,
      champion_name: cName,
      cost: Number(ch?.cost || bis?.cost || 1),
      icon_url: ch?.icon_url || bis?.icon_url || "",
      online_icon_url: ch?.online_icon_url || bis?.online_icon_url || "",
      hexHint,
      shortHexBadge: shortenHexBadge(hexHint),
      tankStatus: trapTank ? "trap" : topFlex ? "top_flex" : "",
      badges: badges.slice(0, 3),
      bullets: bullets.slice(0, 3),
      avoidItems,
      specialItems,
      bisItems,
      oneLiner,
      priority,
      hasCoreAvoid: avoidItems.length > 0,
      hasCompTraitMatch: Boolean(
        compTraitSet && primaryPos?.trait_ids?.some((tid) => compTraitSet.has(tid))
      ),
    };
  }

  function analyzeCompWithKb(comp) {
    const kb = state.knowledgeBase;
    if (!kb || !comp) return null;

    const compChampIds = [];
    const compChampSet = new Set();
    const coreSet = new Set();
    const mainChampSet = new Set();
    const addChamp = (raw, isMain = true) => {
      const ch = resolveChamp(raw);
      const cid = ch ? ch.id : raw;
      if (cid && !compChampSet.has(cid)) {
        compChampSet.add(cid);
        compChampIds.push(cid);
      }
      if (cid && isMain) mainChampSet.add(cid);
    };
    for (const rawCid of Object.keys(comp.core_items || {})) {
      const cid = resolveChamp(rawCid)?.id || rawCid;
      if (cid) coreSet.add(cid);
      addChamp(cid, true);
    }
    for (const rawCid of comp.champions || []) addChamp(rawCid, true);
    for (const rawCid of comp.early_champions || []) addChamp(rawCid, false);

    const compTraitSet = new Set();
    for (const tr of comp.traits || []) {
      const canon = resolveTrait(tr.id || tr.name)?.id || tr.id;
      if (canon) compTraitSet.add(canon);
    }

    // 1. Match Comp Archetype (compact 1-line win condition)
    const compNameNorm = normalizeText(comp.name || "");
    let bestArchetype = null;
    let bestArchScore = 0;
    for (const arch of kb.comp_archetypes || []) {
      let score = 0;
      const archNameNorm = normalizeText(arch.name || "");
      if (archNameNorm && (compNameNorm.includes(archNameNorm) || archNameNorm.includes(compNameNorm))) {
        score += 4.5;
      }
      for (const kw of arch.keywords || []) {
        const kwNorm = normalizeText(kw);
        if (kwNorm && kwNorm.length >= 2 && compNameNorm.includes(kwNorm)) {
          score += 3.0;
        }
      }
      for (const cid of arch.key_champion_ids || []) {
        const canon = resolveChamp(cid)?.id || cid;
        if (mainChampSet.has(canon)) score += 2.2;
      }
      for (const tid of arch.key_trait_ids || []) {
        const canon = resolveTrait(tid)?.id || tid;
        if (compTraitSet.has(canon)) score += 1.8;
      }
      if (score > bestArchScore) {
        bestArchScore = score;
        bestArchetype = arch;
      }
    }
    const archetype = bestArchScore >= 3.2 ? bestArchetype : null;

    // 2. Per-Champion Unified Cards (ONLY champions in this comp that have meaningful KB tips)
    const championCards = [];
    const hexBadgeByChamp = new Map();
    const profileByChamp = new Map();
    let hasTopFlexTank = false;
    let hasTrapTank = false;

    for (const cid of compChampIds) {
      const prof = getChampionKbProfile(cid, { compChampSet, compTraitSet });
      if (!prof) continue;
      profileByChamp.set(cid, prof);
      if (prof.shortHexBadge) hexBadgeByChamp.set(cid, { short: prof.shortHexBadge, full: prof.hexHint });
      if (mainChampSet.has(cid)) {
        if (prof.tankStatus === "top_flex") hasTopFlexTank = true;
        if (prof.tankStatus === "trap") hasTrapTank = true;
      }
      const isCore = coreSet.has(cid);
      const isEarlyOnly = !mainChampSet.has(cid);
      // For early-only units, only include true early-stage tip holders (avoid injecting unrelated late-game carry guides)
      if (isEarlyOnly && !EARLY_ONLY_KB_CHAMPS.has(cid)) continue;
      championCards.push({
        ...prof,
        bullets: isEarlyOnly ? prof.bullets.slice(0, 1) : prof.bullets,
        specialItems: isEarlyOnly ? [] : prof.specialItems,
        isCore,
        isEarlyOnly,
        sortScore: (isEarlyOnly ? -30 : 0) + (isCore ? 35 : 0) + prof.priority + prof.cost * 2,
      });
    }
    championCards.sort((a, b) => b.sortScore - a.sortScore);

    // 3. Compact Trait-Level / Comp-Level Notes (ONLY non-champ-specific rules, max 3)
    const traitNotes = [];
    const seenTraitNotes = new Set();
    const pushTraitNote = (id, severity, badge, text, icons = []) => {
      if (seenTraitNotes.has(id) || traitNotes.length >= 3) return;
      seenTraitNotes.add(id);
      traitNotes.push({ id, severity, badge, text, icons });
    };

    if (compTraitSet.has("DA_Mosher19")) {
      pushTraitNote(
        "trait_slayer_as",
        "warning",
        "Đồ Tể",
        "Tránh ghép sớm Cuồng Đao / Bùa Đỏ (tộc đã tự cộng Tốc Đánh) — ưu tiên Huyết Kiếm, Quyền Năng Khổng Lồ, Sterak.",
        buildKbIconsFromRefs([], ["DA_GuinsoosRageblade", "DA_RedBuff"], ["DA_Mosher19"], [], 3)
      );
    }
    if (compTraitSet.has("DA_OceanSong19")) {
      pushTraitNote(
        "trait_beachpop_bb",
        "warning",
        "Beach Pop",
        "Ưu tiên Ngọn Giáo Shojin hơn Bùa Xanh (Beach Pop tự cộng năng lượng).",
        buildKbIconsFromRefs([], ["DA_SpearOfShojin"], ["DA_OceanSong19"], [], 2)
      );
    }
    if (compTraitSet.has("DA_Trickshot19")) {
      pushTraitNote(
        "trait_trickshot_pos",
        "hex",
        "Xạ Thuật Sư",
        "Xếp chủ lực Xạ Thuật Sư cùng cánh Carry địch để đạn nảy lan vào góc tuyến sau.",
        buildKbIconsFromRefs([], [], ["DA_Trickshot19"], [], 2)
      );
    }
    const bonusGiftTraits = ["DA_GlitterBomb19", "DA_IonicSpark19", "DA_MissFortune19_UniqueTrait", "DA_Collab19"];
    if (bonusGiftTraits.some((tid) => compTraitSet.has(tid)) || mainChampSet.has("DA_Seraphine19_Indie")) {
      pushTraitNote(
        "trait_bonus_gift",
        "synergy",
        "Lõi Quà Tặng Thêm",
        "Cộng hưởng cực lớn với bài này — ưu tiên chọn nếu xuất hiện ở 2-1 / 3-2 / 4-2.",
        buildKbIconsFromRefs([], [], [], ["DA_BonusGift"], 2)
      );
    }

    // 4. Flex Tank suggestion strip (only when comp has a Trap Tank OR no Top Flex Tank)
    const suggestedFlexTanks =
      hasTrapTank || !hasTopFlexTank
        ? (kb.flex_tanks?.top_flex || [])
            .filter((t) => !mainChampSet.has(resolveChamp(t.champion_id)?.id || t.champion_id))
            .map((t) => ({ ...normalizeKbChampRef(t), note: t.note || "" }))
        : [];

    // 5. Late-game 4 Counters (rendered inside collapsible compact accordion; contextual highlight for Manager/SoloTank comps)
    const counterRules = (kb.counter_positioning || []).slice(0, 4);
    let counterHintTag = "";
    if (compTraitSet.has("DA_Manager19")) {
      counterHintTag = "Chú ý né góc Ô Quản Lý";
    } else if (compTraitSet.has("DA_Prodigy19") || mainChampSet.has("DA_Ekko19")) {
      counterHintTag = "Gặp Viego/Smeech: tránh Solo Tank";
    }

    const hasAnything = Boolean(archetype || championCards.length || traitNotes.length || counterRules.length);
    if (!hasAnything) return null;

    return {
      archetype,
      championCards,
      traitNotes,
      suggestedFlexTanks,
      hasTrapTank,
      counterRules,
      counterHintTag,
      hexBadgeByChamp,
      profileByChamp,
    };
  }

  function analyzeBoardWithKb(boardChampIds = [], itemIds = [], augmentIds = [], activeTraits = []) {
    const kb = state.knowledgeBase;
    if (!kb) return [];

    const champSet = new Set(boardChampIds.map((id) => resolveChamp(id)?.id || id).filter(Boolean));
    const itemList = itemIds.map((id) => resolveItem(id)?.id || id).filter(Boolean);
    const itemSet = new Set(itemList);
    const augSet = new Set(augmentIds.map((id) => resolveAugment(id)?.id || id).filter(Boolean));
    const traitSet = new Set(
      (activeTraits || [])
        .filter((t) => (t?.count || 0) > 0)
        .map((t) => resolveTrait(t.id || t.name)?.id || t.id)
        .filter(Boolean)
    );
    const activeTraitSet = new Set(
      (activeTraits || [])
        .filter((t) => t?.active_breakpoint != null)
        .map((t) => resolveTrait(t.id || t.name)?.id || t.id)
        .filter(Boolean)
    );

    if (!champSet.size && !itemSet.size && !augSet.size) return [];

    const tierMap = getKbItemTierMap(kb);
    const cards = [];
    const seenIds = new Set();
    const pushCard = (card) => {
      const key = card.id || `${card.severity}:${card.title}`;
      if (seenIds.has(key)) return;
      seenIds.add(key);
      cards.push(card);
    };

    // 1. Critical Item Warnings (Red / Amber)
    if (champSet.has("DA_Sona19")) {
      const badSonaItems = Array.from(itemSet).filter((iid) => KB_SONA_AVOID_IDS.has(iid));
      if (badSonaItems.length) {
        pushCard({
          id: "warn-sona-bad-item",
          category: "item_warning",
          severity: "danger",
          badge: "Cảnh Báo Đồ",
          title: "Sona KHÔNG dùng Ngọn Giáo Shojin / Nanh Nashor",
          tip: "Sona (7 vàng) không đánh thường và tự chuyển SMCK/Tốc đánh thành SMPT — ghép Shojin hoặc Nanh Nashor sẽ bị lãng phí nội tại. Hãy dùng Bùa Xanh, Găng Bảo Thạch, Mũ Phù Thủy hoặc thậm chí Vô Cực Kiếm / Kiếm Tử Thần.",
          hex_hint: "",
          icons: buildKbIconsFromRefs(["DA_Sona19"], badSonaItems),
        });
      }
    }

    if (traitSet.has("DA_Mosher19")) {
      const badMosherItems = Array.from(itemSet).filter((iid) => KB_MOSHER_EARLY_AS_IDS.has(iid));
      if (badMosherItems.length) {
        pushCard({
          id: "warn-mosher-as-trap",
          category: "item_warning",
          severity: "warning",
          badge: "Bẫy Đầu Trận",
          title: "Đồ Tể đã có sẵn Tốc Đánh — tránh ghép Cuồng Đao / Bùa Đỏ sớm",
          tip: "Hệ Đồ Tể cộng nhiều Tốc Đánh sẵn, ghép Cuồng Đao hoặc Bùa Đỏ sớm sẽ kém hiệu quả. Ưu tiên Huyết Kiếm, Quyền Năng Khổng Lồ, Vô Cực Kiếm hoặc đồ đa dụng trừ giáp/giảm hồi máu.",
          hex_hint: "",
          icons: buildKbIconsFromRefs([], badMosherItems, ["DA_Mosher19"]),
        });
      }
    }

    const cTierOwned = [];
    const craftableOwned = [];
    for (const iid of itemSet) {
      const meta = tierMap.get(iid);
      if (meta) {
        craftableOwned.push(iid);
        if (meta.tier === "C") cTierOwned.push({ id: iid, note: meta.note, name: meta.entry.name });
      }
    }
    if (cTierOwned.length) {
      const topC = cTierOwned[0];
      const more = cTierOwned.length > 1 ? ` (+${cTierOwned.length - 1} món bậc C khác)` : "";
      pushCard({
        id: `warn-ctier-${topC.id}`,
        category: "item_warning",
        severity: "warning",
        badge: "Trang Bị Bậc C",
        title: `${topC.name}${more} đang yếu ở Meta Mùa 19`,
        tip: topC.note || "Trang bị bậc C kém hiệu quả trong meta Mùa 19 — ưu tiên xoay mảnh sang các món bậc S/A (Quỷ Thư Morello, Bùa Xanh, Thú Tượng, Vương Miện, Huyết Kiếm, Quyền Năng).",
        hex_hint: "",
        icons: buildKbIconsFromRefs([], cTierOwned.map((x) => x.id)),
      });
    }

    const hasAntiHeal = Array.from(itemSet).some((iid) => KB_ANTI_HEAL_IDS.has(iid));
    if (craftableOwned.length >= 3 && !hasAntiHeal) {
      pushCard({
        id: "warn-missing-antiheal",
        category: "item_warning",
        severity: "warning",
        badge: "Thiếu Giảm Hồi Máu",
        title: "Chưa có trang bị Giảm Hồi Máu (Quỷ Thư / Bùa Đỏ / Áo Choàng Lửa)",
        tip: "Meta Mùa 19 rất mạnh Tank hồi máu/lá chắn (Vương Miện Hoàng Gia +25% hồi máu/lá chắn, Giáp Tâm Linh) và đấu sĩ Huyết Kiếm (35% hút máu). Hãy ghép sớm 1 món đốt máu để thắng giao tranh.",
        hex_hint: "",
        icons: buildKbIconsFromRefs([], ["DA_Morellonomicon", "DA_RedBuff", "DA_SunfireCape"]),
      });
    }

    // Flex tank traps on board (Shyvana / Dr. Mundo)
    for (const trap of kb.flex_tanks?.traps || []) {
      const cid = resolveChamp(trap.champion_id)?.id || trap.champion_id;
      if (cid && champSet.has(cid)) {
        pushCard({
          id: `trap-${cid}`,
          category: "flex_tank_trap",
          severity: "warning",
          badge: "Cảnh Báo Tank",
          title: `${trap.champion_name || champDisplayName(cid)} không nên làm Tank đơn`,
          tip: trap.note,
          hex_hint: "",
          icons: [{ kind: "champions", ...normalizeKbChampRef(trap) }],
        });
      }
    }

    // 2. Exact Hex Positioning Rules for units / traits on the 4x7 board
    for (const rule of kb.positioning_rules || []) {
      const cHit = (rule.champion_ids || []).some((id) => champSet.has(resolveChamp(id)?.id || id));
      const tHit = (rule.trait_ids || []).some((id) => activeTraitSet.has(resolveTrait(id)?.id || id) || traitSet.has(resolveTrait(id)?.id || id));
      if (!cHit && !tHit) continue;
      pushCard({
        id: `pos-${rule.id}`,
        category: "positioning",
        severity: "hex",
        badge: rule.hex_hint ? "" : "Xếp Bài Chuẩn",
        title: rule.title,
        tip: rule.tip,
        hex_hint: rule.hex_hint || "",
        icons:
          Array.isArray(rule.icons) && rule.icons.length
            ? rule.icons
            : buildKbIconsFromRefs(rule.champion_ids, [], rule.trait_ids),
      });
    }

    // 3. Hidden Champion Item Synergies (Lulu, Graves, Gnar, Sona, Senna, Baron)
    for (const syn of kb.champion_item_synergies || []) {
      const cid = resolveChamp(syn.champion_id)?.id || syn.champion_id;
      if (!cid || !champSet.has(cid)) continue;
      const recItems = (syn.recommended_items || []).map(normalizeKbItemRef).filter((x) => x.id);
      const recNames = recItems.slice(0, 3).map((x) => x.name).join(", ");
      pushCard({
        id: `syn-${cid}`,
        category: "synergy",
        severity: "synergy",
        badge: "Cơ Chế Ẩn",
        title: `${syn.champion_name || champDisplayName(cid)}${recNames ? ` · Gợi ý: ${recNames}` : ""}`,
        tip: syn.mechanic,
        hex_hint: "",
        icons: [
          { kind: "champions", ...normalizeKbChampRef(syn) },
          ...recItems.slice(0, 3).map((it) => ({ kind: "items", ...it })),
        ],
      });
    }

    // 4. Unlock Shortcuts & Augment/Artifact Synergies
    for (const u of kb.unlock_rules || []) {
      const mainCid = resolveChamp(u.champion_id)?.id || u.champion_id;
      const cHit = (mainCid && champSet.has(mainCid)) || (u.related_champion_ids || []).some((id) => champSet.has(resolveChamp(id)?.id || id));
      const tHit = (u.related_trait_ids || []).some((id) => activeTraitSet.has(resolveTrait(id)?.id || id));
      if (!cHit && !tHit) continue;
      pushCard({
        id: `unlock-${u.id}`,
        category: "unlock",
        severity: "unlock",
        badge: "Mẹo Mở Khóa",
        title: u.title || `Mở khóa ${u.champion_name || ""}`,
        tip: u.tip,
        hex_hint: "",
        icons: mainCid
          ? [{ kind: "champions", ...normalizeKbChampRef(u) }]
          : buildKbIconsFromRefs(u.related_champion_ids, [], u.related_trait_ids),
      });
    }

    for (const aug of kb.augment_artifact_synergies || []) {
      const aHit = (aug.augment_ids || []).some((id) => augSet.has(resolveAugment(id)?.id || id));
      const iHit = (aug.item_ids || []).some((id) => itemSet.has(resolveItem(id)?.id || id));
      const cHit = (aug.champion_ids || []).some((id) => champSet.has(resolveChamp(id)?.id || id));
      if (aHit || iHit || (cHit && (aug.augment_ids || []).length === 0 && (aug.item_ids || []).length === 0)) {
        pushCard({
          id: `aug-${aug.id}`,
          category: "augment_synergy",
          severity: "synergy",
          badge: aug.kind === "artifact" ? "Combo Tạo Tác" : "Combo Lõi",
          title: aug.title,
          tip: aug.tip,
          hex_hint: "",
          icons:
            Array.isArray(aug.icons) && aug.icons.length
              ? aug.icons
              : buildKbIconsFromRefs(aug.champion_ids, aug.item_ids, aug.trait_ids, aug.augment_ids),
        });
      }
    }

    // 5. Top 5 Flex Tanks verdict
    for (const ft of kb.flex_tanks?.top_flex || []) {
      const cid = resolveChamp(ft.champion_id)?.id || ft.champion_id;
      if (!cid || !champSet.has(cid)) continue;
      pushCard({
        id: `flextank-${cid}`,
        category: "flex_tank",
        severity: "synergy",
        badge: "Top 5 Tank Flex",
        title: `${ft.champion_name || champDisplayName(cid)} — Tank Flex cực khỏe`,
        tip: ft.note,
        hex_hint: "",
        icons: [{ kind: "champions", ...normalizeKbChampRef(ft) }],
      });
    }

    // 6. Matched Archetype Win Condition (when >= 2 key units/traits are on board)
    let topArch = null;
    let topArchHits = 0;
    for (const arch of kb.comp_archetypes || []) {
      let hits = 0;
      for (const cid of arch.key_champion_ids || []) {
        if (champSet.has(resolveChamp(cid)?.id || cid)) hits += 1;
      }
      for (const tid of arch.key_trait_ids || []) {
        if (activeTraitSet.has(resolveTrait(tid)?.id || tid)) hits += 1;
      }
      if (hits > topArchHits) {
        topArchHits = hits;
        topArch = arch;
      }
    }
    if (topArch && topArchHits >= 2) {
      pushCard({
        id: `arch-${topArch.id}`,
        category: "archetype",
        severity: "info",
        badge: "Điều Kiện Thắng",
        title: topArch.name,
        tip: [topArch.strategy, topArch.win_condition ? `Win Condition: ${topArch.win_condition}` : ""].filter(Boolean).join(" · "),
        hex_hint: "",
        icons:
          Array.isArray(topArch.icons) && topArch.icons.length
            ? topArch.icons
            : buildKbIconsFromRefs(topArch.key_champion_ids, [], topArch.key_trait_ids),
      });
    }

    const sevOrder = { danger: 0, warning: 1, hex: 2, synergy: 3, unlock: 4, info: 5 };
    cards.sort((a, b) => (sevOrder[a.severity] ?? 9) - (sevOrder[b.severity] ?? 9));
    return cards.slice(0, 8);
  }

  function analyzePlayerWithKbClient(matches = [], mostPlayed = {}, topCarry = null, matchedComps = [], carryItemCountsMap = null) {
    const kb = state.knowledgeBase;
    if (!kb) return null;

    const tierMap = getKbItemTierMap(kb);
    const totalGames = matches.length;
    let sTier = 0;
    let aTier = 0;
    let bTier = 0;
    let cTier = 0;
    let antiHealGames = 0;
    let sonaBadItemGames = 0;
    let mosherAsTrapGames = 0;
    const cTierCounter = new Map();
    const playedChampSet = new Set();
    const playedTraitSet = new Set();
    const champGamesMap = new Map();

    for (const ch of mostPlayed.champions || []) {
      const cid = resolveChamp(ch.id)?.id || ch.id;
      if (cid) {
        playedChampSet.add(cid);
        champGamesMap.set(cid, ch);
      }
    }
    for (const tr of mostPlayed.traits || []) {
      const tid = resolveTrait(tr.id)?.id || tr.id;
      if (tid) playedTraitSet.add(tid);
    }

    for (const m of matches) {
      let matchHasAntiHeal = false;
      let matchHasMosher = (m.traits || []).some((t) => (resolveTrait(t.id)?.id || t.id) === "DA_Mosher19");
      let matchHasMosherAsTrap = false;
      let matchHasSonaTrap = false;

      for (const u of m.units || []) {
        const cid = resolveChamp(u.id)?.id || u.id;
        if (cid) playedChampSet.add(cid);
        const uItems = (u.items || []).map((iid) => resolveItem(iid)?.id || iid);
        for (const iid of uItems) {
          if (KB_ANTI_HEAL_IDS.has(iid)) matchHasAntiHeal = true;
          const tInfo = tierMap.get(iid);
          if (tInfo) {
            if (tInfo.tier === "S") sTier += 1;
            else if (tInfo.tier === "A") aTier += 1;
            else if (tInfo.tier === "B") bTier += 1;
            else if (tInfo.tier === "C") {
              cTier += 1;
              cTierCounter.set(iid, (cTierCounter.get(iid) || 0) + 1);
            }
          }
          if (cid === "DA_Sona19" && KB_SONA_AVOID_IDS.has(iid)) {
            matchHasSonaTrap = true;
          }
          if (matchHasMosher && KB_MOSHER_EARLY_AS_IDS.has(iid)) {
            matchHasMosherAsTrap = true;
          }
        }
      }
      if (matchHasAntiHeal) antiHealGames += 1;
      if (matchHasSonaTrap) sonaBadItemGames += 1;
      if (matchHasMosherAsTrap) mosherAsTrapGames += 1;
    }

    const totalTiered = sTier + aTier + bTier + cTier;
    const warnings = [];
    const highlights = [];

    if (totalGames === 0) {
      highlights.push({
        severity: "synergy",
        title: "Ưu tiên ghép đồ đa dụng bậc S đầu trận",
        detail:
          "Ghép sớm Quỷ Thư Morello, Bùa Xanh, Thú Tượng Thạch Giáp hoặc Vương Miện Hoàng Gia để giữ máu và xoay bài linh hoạt Mùa 19.",
        icons: buildKbIconsFromRefs([], ["DA_Morellonomicon", "DA_BlueBuff", "DA_GargoyleStoneplate", "DA_Crownguard"]),
      });
      warnings.push({
        severity: "warning",
        title: "Tránh các bẫy đồ cốt lõi Mùa 19",
        detail:
          "Không ghép Ngọn Giáo Shojin / Nanh Nashor cho Sona; hạn chế ghép Cuồng Đao / Bùa Đỏ sớm khi mở Đồ Tể; tránh lạm dụng đồ bậc C (Nanh Nashor, Diệt Khổng Lồ, Vuốt Rồng).",
        icons: buildKbIconsFromRefs(["DA_Sona19"], ["DA_SpearOfShojin", "DA_NashorsTooth"]),
      });
    } else {
      if (sonaBadItemGames > 0) {
        warnings.push({
          severity: "critical",
          title: `Sona ghép Shojin / Nanh Nashor (${sonaBadItemGames} trận)`,
          detail:
            "Sona (7 vàng) không đánh thường và tự chuyển SMCK/Tốc đánh thành SMPT — hãy thay bằng Bùa Xanh, Găng Bảo Thạch, Mũ Phù Thủy hoặc Vô Cực/Kiếm Tử Thần.",
          icons: buildKbIconsFromRefs(["DA_Sona19"], ["DA_SpearOfShojin", "DA_NashorsTooth"]),
        });
      }
      if (mosherAsTrapGames > 0) {
        warnings.push({
          severity: "warning",
          title: `Đồ Tể ghép Cuồng Đao / Bùa Đỏ (${mosherAsTrapGames} trận)`,
          detail:
            "Tộc Đồ Tể đã có sẵn rất nhiều Tốc Đánh — ghép Cuồng Đao/Bùa Đỏ sớm kém hiệu quả, nên ưu tiên Huyết Kiếm, Quyền Năng Khổng Lồ và Vô Cực Kiếm.",
          icons: buildKbIconsFromRefs([], ["DA_GuinsoosRageblade", "DA_RedBuff"], ["DA_Mosher19"]),
        });
      }
      const antiHealPct = Math.round((antiHealGames / totalGames) * 100);
      if (totalGames >= 3 && antiHealPct < 40) {
        warnings.push({
          severity: "warning",
          title: `Thiếu Giảm Hồi Máu (${antiHealGames}/${totalGames} trận · ${antiHealPct}%)`,
          detail:
            "Meta Mùa 19 có nhiều Tank Vương Miện/Giáp Tâm Linh và đấu sĩ Huyết Kiếm (35% hút máu) — cần ghép Quỷ Thư Morello, Bùa Đỏ hoặc Áo Choàng Lửa thường xuyên hơn.",
          icons: buildKbIconsFromRefs([], ["DA_Morellonomicon", "DA_RedBuff", "DA_SunfireCape"]),
        });
      } else if (totalGames >= 3 && antiHealPct >= 55) {
        highlights.push({
          severity: "synergy",
          title: `Giữ nhịp Giảm Hồi Máu chuẩn (${antiHealGames}/${totalGames} trận · ${antiHealPct}%)`,
          detail: "Bạn ghép Quỷ Thư / Bùa Đỏ / Áo Choàng Lửa rất đều đặn, khắc chế tốt meta Tank hồi máu/lá chắn Mùa 19.",
          icons: buildKbIconsFromRefs([], ["DA_Morellonomicon", "DA_RedBuff", "DA_SunfireCape"]),
        });
      }
      if (totalTiered >= 6) {
        const cPct = Math.round((cTier / totalTiered) * 100);
        const saPct = Math.round(((sTier + aTier) / totalTiered) * 100);
        if (cPct >= 18) {
          const topCEntries = Array.from(cTierCounter.entries())
            .sort((a, b) => b[1] - a[1])
            .slice(0, 3);
          const topCText = topCEntries.map(([iid, cnt]) => `${itemDisplayName(iid)} (×${cnt})`).join(", ");
          warnings.push({
            severity: "warning",
            title: `Lạm dụng trang bị bậc C (${cTier}/${totalTiered} · ${cPct}%)`,
            detail: `${topCText ? `Ghép nhiều: ${topCText}. ` : ""}Hãy ưu tiên xoay mảnh sang các món bậc S/A Mùa 19 để tối đa sát thương & chống chịu.`,
            icons: buildKbIconsFromRefs([], topCEntries.map(([iid]) => iid)),
          });
        }
        if (saPct >= 70) {
          highlights.push({
            severity: "synergy",
            title: `Tư duy chọn đồ chuẩn Meta Mùa 19 (${saPct}% bậc S & A)`,
            detail: `Có ${sTier} món bậc S và ${aTier} món bậc A trên tổng ${totalTiered} trang bị hoàn chỉnh.`,
            icons: buildKbIconsFromRefs([], ["DA_Morellonomicon", "DA_BlueBuff", "DA_Crownguard"]),
          });
        }
      }
    }

    // Champion BiS Guides for top played champs (or starter meta carries if 0 games)
    const guideCandidates = [];
    const seenGuide = new Set();
    const pushGuideCand = (cid) => {
      const canon = resolveChamp(cid)?.id || cid;
      if (!canon || seenGuide.has(canon)) return;
      seenGuide.add(canon);
      guideCandidates.push(canon);
    };
    if (topCarry?.id) pushGuideCand(topCarry.id);
    for (const ch of mostPlayed.champions || []) pushGuideCand(ch.id);
    if (guideCandidates.length < 4) {
      for (const fallbackCid of Object.keys(kb.champion_bis || {}).slice(0, 6)) {
        pushGuideCand(fallbackCid);
      }
    }

    const championBisGuides = [];
    for (const cid of guideCandidates) {
      if (championBisGuides.length >= 6) break;
      const bis = resolveKbChampionBis(kb, cid);
      const syn = resolveKbChampSynergy(kb, cid);
      if (!bis && !syn) continue;
      const ch = resolveChamp(cid);
      const mp = champGamesMap.get(cid);
      const pCounts = carryItemCountsMap && carryItemCountsMap.get(cid);
      const playerBuilt = pCounts
        ? Array.from(pCounts.entries())
            .sort((a, b) => b[1] - a[1])
            .slice(0, 3)
            .map(([iid]) => normalizeKbItemRef(iid))
        : [];
      const avoidMap = new Map();
      for (const rawAv of [...(bis?.avoid_items || []), ...(syn?.avoid_items || [])]) {
        const ref = normalizeKbItemRef(rawAv);
        if (ref.id && !avoidMap.has(ref.id)) avoidMap.set(ref.id, ref);
      }
      championBisGuides.push({
        champion_id: cid,
        champion_name: bis?.champion_name || syn?.champion_name || (ch ? champDisplayName(ch) : cid),
        cost: Number(bis?.cost || syn?.cost || ch?.cost || 1),
        role: bis?.role || "",
        icon_url: bis?.icon_url || syn?.icon_url || ch?.icon_url || "",
        online_icon_url: bis?.online_icon_url || syn?.online_icon_url || ch?.online_icon_url || "",
        games: mp ? mp.games : 0,
        avg_placement: mp ? mp.avg_placement : null,
        items: (bis?.items || syn?.recommended_items || []).map(normalizeKbItemRef).filter((x) => x.id),
        alt_items: (bis?.alt_items || []).map(normalizeKbItemRef).filter((x) => x.id),
        avoid_items: Array.from(avoidMap.values()),
        note: bis?.note || "",
        mechanic: syn?.mechanic || "",
        player_items: playerBuilt,
      });
    }

    // Positioning checklist tailored to player's champions/traits (fallback to key Set 19 hex rules)
    const positioningChecklist = [];
    for (const rule of kb.positioning_rules || []) {
      const cHit = (rule.champion_ids || []).some((id) => playedChampSet.has(resolveChamp(id)?.id || id));
      const tHit = (rule.trait_ids || []).some((id) => playedTraitSet.has(resolveTrait(id)?.id || id));
      if (cHit || tHit) positioningChecklist.push(rule);
    }
    if (positioningChecklist.length < 4) {
      const existingIds = new Set(positioningChecklist.map((r) => r.id));
      for (const rule of kb.positioning_rules || []) {
        if (positioningChecklist.length >= 6) break;
        if (!existingIds.has(rule.id)) {
          positioningChecklist.push(rule);
          existingIds.add(rule.id);
        }
      }
    }

    // Counter positioning (all 4 key late-game counters)
    const counterPositioning = (kb.counter_positioning || []).slice(0, 4);

    // Tempo, Unlock & Augment/Artifact tips tailored to player's champions/traits
    const tempoAndUnlockTips = [];
    const seenTipIds = new Set();
    const pushTailoredTip = (id, kind, badge, title, tip, icons, fallbackRefs = null) => {
      if (seenTipIds.has(id) || tempoAndUnlockTips.length >= 8) return;
      seenTipIds.add(id);
      tempoAndUnlockTips.push({ id, kind, badge, title, tip, icons, fallbackRefs });
    };

    for (const u of kb.unlock_rules || []) {
      const mainCid = resolveChamp(u.champion_id)?.id || u.champion_id;
      const hit =
        (mainCid && playedChampSet.has(mainCid)) ||
        (u.related_champion_ids || []).some((id) => playedChampSet.has(resolveChamp(id)?.id || id)) ||
        (u.related_trait_ids || []).some((id) => playedTraitSet.has(resolveTrait(id)?.id || id));
      if (hit || totalGames === 0) {
        pushTailoredTip(
          `ul-${u.id}`,
          "unlock",
          "Mở Khóa",
          u.title || `Mở khóa ${u.champion_name || ""}`,
          u.tip,
          mainCid ? [{ kind: "champions", ...normalizeKbChampRef(u) }] : [],
          { champion_ids: u.related_champion_ids, trait_ids: u.related_trait_ids }
        );
      }
    }

    for (const th of kb.tempo_hacks || []) {
      const hit =
        (th.champion_ids || []).some((id) => playedChampSet.has(resolveChamp(id)?.id || id)) ||
        (th.trait_ids || []).some((id) => playedTraitSet.has(resolveTrait(id)?.id || id));
      if (hit || totalGames === 0) {
        pushTailoredTip(
          `th-${th.id}`,
          "tempo",
          th.stage ? `Nhịp ${th.stage}` : "Nhịp Độ",
          th.title,
          th.tip,
          th.icons,
          th
        );
      }
    }

    for (const aug of kb.augment_artifact_synergies || []) {
      const hit =
        (aug.champion_ids || []).some((id) => playedChampSet.has(resolveChamp(id)?.id || id)) ||
        (aug.trait_ids || []).some((id) => playedTraitSet.has(resolveTrait(id)?.id || id));
      if (hit) {
        pushTailoredTip(
          `aug-${aug.id}`,
          "augment",
          aug.kind === "artifact" ? "Tạo Tác" : "Lõi Nâng Cấp",
          aug.title,
          aug.tip,
          aug.icons,
          aug
        );
      }
    }

    if (tempoAndUnlockTips.length < 4) {
      for (const th of kb.tempo_hacks || []) {
        pushTailoredTip(`th-${th.id}`, "tempo", th.stage ? `Nhịp ${th.stage}` : "Nhịp Độ", th.title, th.tip, th.icons, th);
      }
    }

    // Flex tank notes
    const topFlexList = (kb.flex_tanks?.top_flex || []).map((t) => ({
      ...normalizeKbChampRef(t),
      note: t.note || "",
      played: playedChampSet.has(resolveChamp(t.champion_id)?.id || t.champion_id),
    }));
    const trapList = (kb.flex_tanks?.traps || []).map((t) => ({
      ...normalizeKbChampRef(t),
      note: t.note || "",
      played: playedChampSet.has(resolveChamp(t.champion_id)?.id || t.champion_id),
    }));
    const trapsUsed = trapList.filter((t) => t.played);
    if (trapsUsed.length && totalGames > 0) {
      warnings.push({
        severity: "warning",
        title: `Cảnh báo Tank bẫy: ${trapsUsed.map((t) => t.name).join(", ")}`,
        detail:
          "Tránh dùng làm Tank đơn — ưu tiên Top 5 Tank Flex (Amumu, K'Sante, Garen, Alistar, Rell) hoặc để Dr. Mundo tích máu ở giữa bàn trước khi chuyển đồ.",
        icons: trapsUsed.map((t) => ({ kind: "champion", id: t.id, name: t.name, icon_url: t.icon_url, online_icon_url: t.online_icon_url })),
      });
    }

    const summary =
      totalGames === 0
        ? "Cẩm nang khởi đầu Mùa 19: ưu tiên trang bị đa dụng bậc S (Quỷ Thư Morello, Bùa Xanh, Thú Tượng, Vương Miện), tận dụng Top 5 Tank Flex và xếp bài chuẩn ô."
        : `Phân tích ${totalGames} trận Mùa 19 theo Cẩm Nang Meta: ${totalTiered ? `${Math.round(((sTier + aTier) / totalTiered) * 100)}% đồ bậc S/A` : "chưa đủ dữ liệu trang bị"} · Giảm hồi máu ${antiHealGames}/${totalGames} trận · ${championBisGuides.length} hướng dẫn BiS tướng tủ.`;

    return {
      summary,
      item_audit: {
        s_tier_count: sTier,
        a_tier_count: aTier,
        b_tier_count: bTier,
        c_tier_count: cTier,
        anti_heal_games: antiHealGames,
        total_games: totalGames,
        warnings,
        highlights,
      },
      champion_bis_guides: championBisGuides,
      positioning_checklist: positioningChecklist.slice(0, 6),
      counter_positioning: counterPositioning,
      tempo_and_unlock_tips: tempoAndUnlockTips.slice(0, 6),
      flex_tank_notes: {
        top_flex: topFlexList,
        traps: trapList,
        detected_traps: trapsUsed.map((t) => ({
          champion_id: t.id,
          champion_name: t.name,
          note: t.note,
          icon_url: t.icon_url,
          online_icon_url: t.online_icon_url,
        })),
      },
    };
  }

  function renderPositioningTips() {
    if (!dom.positioningTips) return;
    const boardIds = getUniqueBoardChampIds();
    const effectiveItems = getEffectiveOwnedItemList();
    const ownedAugs = Array.from(state.ownedAugments || []);
    const activeTraits = state.suggestResponse?.active_traits || computeLocalTraits(boardIds, true);

    const generalTips = [];
    if (!boardIds.length && !effectiveItems.length && !ownedAugs.length) {
      generalTips.push("Kéo thả hoặc nhấn vào tướng ở bảng bên trái để đặt lên bàn cờ 4×7 và nhận phân tích đội hình + mẹo xếp ô Mùa 19 trực tiếp.");
    } else if (boardIds.length) {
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
        generalTips.push(`Hàng 1 (Chống chịu): đặt ${tanks.join(", ")} phía trước để hút sát thương.`);
      } else if (boardIds.length >= 3) {
        generalTips.push("Đội hình đang thiếu tướng Chống chịu hàng trước — cân nhắc kẹp Top 5 Tank Flex (Amumu, K'Sante, Garen, Alistar, Rell).");
      }

      if (fighters.length) {
        generalTips.push(`Hàng 2 (Cận chiến): đặt ${fighters.join(", ")} ở rìa hoặc sau tanker để tiếp cận mục tiêu an toàn.`);
      }
      if (carries.length) {
        generalTips.push(`Hàng 3–4 (Chủ lực tầm xa): xếp ${carries.join(", ")} ở góc sau và che chắn bằng tướng phụ.`);
      }
    }

    // Merge server kb_board_insights (preferred when present) with client-side analyzeBoardWithKb
    const mergedKb = [];
    const seenKbKey = new Set();
    const normalizeBoardInsight = (raw, idx) => {
      if (!raw || typeof raw !== "object") return null;
      const cat = String(raw.kind || raw.category || "info").toLowerCase();
      let sev = String(raw.severity || "").toLowerCase();
      if (sev === "critical" || sev === "high" || sev === "error") sev = "danger";
      if (!sev) {
        if (cat.includes("danger") || cat.includes("error")) sev = "danger";
        else if (cat.includes("warn") || cat.includes("trap")) sev = "warning";
        else if (raw.hex_hint || cat.includes("pos")) sev = "hex";
        else if (cat.includes("unlock")) sev = "unlock";
        else if (cat.includes("syn") || cat.includes("flex") || cat.includes("tank") || cat.includes("aug")) sev = "synergy";
        else sev = "info";
      } else {
        if (cat === "positioning" || (raw.hex_hint && sev === "info")) sev = "hex";
        else if (cat === "unlock" && sev === "info") sev = "unlock";
      }
      const badgeDefault =
        sev === "danger"
          ? "Cảnh Báo Đồ"
          : sev === "warning"
            ? cat.includes("tank") ? "Cảnh Báo Tank" : "Lưu Ý Meta"
            : sev === "hex"
              ? raw.hex_hint ? "" : "Xếp Bài Chuẩn"
              : sev === "unlock"
                ? "Mở Khóa"
                : sev === "synergy"
                  ? cat.includes("tank") ? "Top 5 Tank Flex" : "Cơ Chế Ẩn"
                  : cat.includes("arch") ? "Điều Kiện Thắng" : "Cẩm Nang Mùa 19";
      return {
        id: raw.id || `kb-b-${idx}`,
        severity: sev,
        badge: raw.badge !== undefined ? raw.badge : badgeDefault,
        hex_hint: raw.hex_hint || "",
        title: raw.title || "",
        tip: raw.tip || raw.detail || raw.message || "",
        icons: Array.isArray(raw.icons) ? raw.icons : [],
        champion_ids: raw.champion_ids,
        item_ids: raw.item_ids,
        trait_ids: raw.trait_ids,
        augment_ids: raw.augment_ids,
      };
    };

    const serverInsights = Array.isArray(state.suggestResponse?.kb_board_insights)
      ? state.suggestResponse.kb_board_insights
      : [];
    const clientInsights = analyzeBoardWithKb(boardIds, effectiveItems, ownedAugs, activeTraits);

    for (const raw of [...serverInsights, ...clientInsights]) {
      const norm = normalizeBoardInsight(raw, mergedKb.length);
      if (!norm || (!norm.title && !norm.tip)) continue;
      const dedupeKey = norm.id || normalizeText(`${norm.hex_hint} ${norm.title}`);
      const titleKey = normalizeText(norm.title || norm.tip).slice(0, 48);
      if (seenKbKey.has(dedupeKey) || (titleKey && seenKbKey.has(titleKey))) continue;
      seenKbKey.add(dedupeKey);
      if (titleKey) seenKbKey.add(titleKey);
      mergedKb.push(norm);
    }

    const kbHtml = mergedKb
      .slice(0, 7)
      .map((item) => {
        const hexes = parseHexCoordsFromText(`${item.hex_hint || ""} ${item.tip || ""}`);
        const hasHexes = hexes.length > 0;
        const isLocked = hasHexes && state.builderLockedTipKey === item.id;
        const cls = `kb-tip-item kb-tip-${escapeHtml(item.severity)}${hasHexes ? " kb-pos-tip-card" : ""}${isLocked ? " is-active" : ""}`;
        const iconsHtml = renderKbIconsStrip(item.icons, 20, 4, item);
        const hexPill = item.hex_hint
          ? `<span class="kb-hex-badge" title="Di chuột hoặc nhấn để làm sáng ô ${escapeHtml(item.hex_hint)} trên bàn cờ">${escapeHtml(item.hex_hint)}</span>`
          : "";
        const badgePill = item.badge
          ? `<span class="kb-tip-badge kb-badge-${escapeHtml(item.severity)}">${escapeHtml(item.badge)}</span>`
          : "";
        return `
          <li class="${cls}"${hasHexes ? ` data-hexes="${hexes.join(",")}" data-tip-key="${escapeHtml(item.id)}" tabindex="0"` : ""}>
            <div class="kb-tip-head">
              ${hexPill}
              ${badgePill}
              ${iconsHtml}
              ${item.title ? `<strong class="kb-tip-title">${escapeHtml(item.title)}</strong>` : ""}
            </div>
            ${item.tip ? `<p class="kb-tip-body">${escapeHtml(item.tip)}</p>` : ""}
          </li>
        `;
      })
      .join("");

    const generalHtml = generalTips
      .map((t) => `<li class="kb-tip-item kb-tip-general"><p class="kb-tip-body">${escapeHtml(t)}</p></li>`)
      .join("");

    dom.positioningTips.innerHTML = kbHtml + generalHtml;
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
    const fallbackPatch = getCurrentPatchLabel();

    dom.compsList.innerHTML = comps
      .map((rawComp) => {
        const comp = enrichCompClientFallback(rawComp);
        const isPreview = state.previewCompId === comp.id;
        const isPinned = state.pinnedCompId === comp.id;
        const matchScore = comp.match_score ?? 0;
        const matchLevel = comp.match_level || "none";
        const ownedSet = new Set(comp.owned_champions || []);
        const playstyle = inferCompPlaystyle(comp);
        const compRoute = `/comp/${encodeURIComponent(comp.id)}`;
        const sortedTraits = normalizeAndSortTraitSummaries(comp.traits || []);
        const starSet = new Set(comp.star_targets || []);
        const starMap = computeCompStarLevelsClient(comp, "final");

        const traitsHtml = sortedTraits
          .filter((tr) => tr.active_breakpoint != null || tr.style > 0)
          .slice(0, 5)
          .map((tr) => renderTraitChipHexHtml(tr, { compact: true }))
          .join("");

        const rosterHtml = (comp.champions || [])
          .map((cid) => {
            const champ = resolveChamp(cid);
            const resolvedId = champ?.id || cid;
            const name = champ ? champDisplayName(champ) : cid;
            const cost = champ?.cost || 1;
            const cIcons = getEntityIcons(champ, "champions", cid);
            const isOwned = ownedSet.has(cid) || ownedSet.has(resolvedId) || boardSet.has(resolvedId);
            const coreItems = (comp.core_items && (comp.core_items[cid] || (champ && comp.core_items[champ.id]))) || [];
            const isThreeStar = starSet.has(cid) || starSet.has(resolvedId);
            const unitStar = resolveUnitStarFromMap(starMap, cid, champ, isThreeStar ? 3 : 2);

            const itemsHtml = coreItems
              .slice(0, 3)
              .map((iid) => {
                const it = resolveItem(iid);
                const iName = it ? itemDisplayName(it) : iid;
                const iIcons = getEntityIcons(it, "items", iid);
                return `
                  <img
                    class="roster-item-icon"
                    src="${escapeHtml(iIcons.src)}"
                    alt="${escapeHtml(iName)}"
                    title="${escapeHtml(iName)}"
                    width="18"
                    height="18"
                    loading="lazy"
                    draggable="false"
                    ${onlineAttrs(iIcons)}
                  >
                `;
              })
              .join("");

            return `
              <div class="roster-unit${isOwned ? "" : " is-missing"}" data-champ-id="${escapeHtml(resolvedId)}" tabindex="0" role="button" aria-label="${escapeHtml(name)} (${unitStar} sao, ${cost} vàng)${isOwned ? " · Đã có" : " · Còn thiếu"} — nhấn để xem chi tiết">
                <div class="roster-avatar ${costClass(cost)}" title="${escapeHtml(name)} (${unitStar}★ · ${cost} vàng)${isOwned ? " · Đã có" : " · Còn thiếu"}">
                  <img
                    src="${escapeHtml(cIcons.src)}"
                    alt="${escapeHtml(name)}"
                    width="42"
                    height="42"
                    loading="lazy"
                    draggable="false"
                    ${onlineAttrs(cIcons)}
                  >
                  ${renderPortraitStarBadgeHtml(unitStar)}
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
                <h3 class="comp-name">
                  <a href="${escapeHtml(routeHref(compRoute))}" data-route="${escapeHtml(compRoute)}" class="ta-comp-link">${escapeHtml(comp.name)}</a>
                </h3>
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
              <div class="ta-tags-row">
                <span class="ta-playstyle-pill ${escapeHtml(playstyle.badgeCls)}">${escapeHtml(comp.playstyle || playstyle.label)}</span>
                ${renderDamagePillHtml(comp.damage_profile?.tag || "hybrid", { short: true })}
                <span class="patch-pill">Patch ${escapeHtml(comp.patch || fallbackPatch)}</span>
              </div>
              <div class="comp-actions">
                <button
                  type="button"
                  class="btn btn-sm${isPinned ? " is-active" : ""}"
                  data-pin-comp="${escapeHtml(comp.id)}"
                  aria-pressed="${isPinned ? "true" : "false"}"
                  aria-label="${isPinned ? "Bỏ ghim đội hình" : "Ghim đội hình để theo dõi"} ${escapeHtml(comp.name)}"
                >
                  ${isPinned ? "Đã ghim" : "Ghim"}
                </button>
                <button
                  type="button"
                  class="btn btn-sm btn-team-code"
                  data-copy-team-code-comp="${escapeHtml(comp.id)}"
                  aria-label="Sao chép mã Team Planner đội hình ${escapeHtml(comp.name)} để dán thẳng vào game TFT"
                  title="Sao chép mã Team Planner (dán thẳng vào game TFT)"
                >
                  Chép mã
                </button>
                <button
                  type="button"
                  class="btn btn-sm${isPreview ? " is-active" : ""}"
                  data-preview-comp="${escapeHtml(comp.id)}"
                  aria-pressed="${isPreview ? "true" : "false"}"
                  aria-label="${isPreview ? "Tắt lắp thử đội hình" : "Lắp thử đội hình"} ${escapeHtml(comp.name)}"
                >
                  ${isPreview ? "Đang lắp thử" : "Lắp thử"}
                </button>
                <a
                  href="${escapeHtml(routeHref(compRoute))}"
                  data-route="${escapeHtml(compRoute)}"
                  class="btn btn-sm btn-primary"
                  aria-label="Mở trang hướng dẫn chi tiết đội hình ${escapeHtml(comp.name)}"
                >
                  Chi tiết →
                </a>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  function positionFloatingCard(el, anchorEl, margin = 10) {
    if (!el || !anchorEl) return;
    const rect = anchorEl.getBoundingClientRect();
    const ttRect = el.getBoundingClientRect();
    let left = rect.right + margin;
    if (left + ttRect.width > window.innerWidth - margin) {
      left = Math.max(margin, rect.left - ttRect.width - margin);
    }
    let top = rect.top;
    if (top + ttRect.height > window.innerHeight - margin) {
      top = Math.max(margin, window.innerHeight - ttRect.height - margin);
    }
    if (top < margin) top = margin;
    el.style.left = `${left}px`;
    el.style.top = `${top}px`;
  }

  // Upgraded MetaTFT x Tactics.tools Hybrid Floating Champion Tooltip (+ Set 19 KB footer)
  function showChampionTooltip(champId, anchorEl) {
    const rawChamp = resolveChamp(champId);
    if (!rawChamp || !anchorEl || dragSession?.active || state.champModal.open || state.augmentModal.open) return;
    hideTraitTooltip();

    const champ = enrichChampionClientFallback(rawChamp);
    const name = champDisplayName(champ);
    const enLabel = champ.name_en && champ.name_en !== name ? ` (${champ.name_en})` : "";
    const roleVi = getRoleVi(champ);
    const dmgType = inferChampDamageType(champ);
    const traitsText = (champ.traits || []).map((tid) => traitDisplayName(tid)).join(" · ");
    const skill = champ.skill || {};
    const icons = getEntityIcons(champ, "champions", champ.id);
    const st = champ.stats || {};
    const bisInfo = getChampTopBisItems(champ.id, 4);

    const hp1 = st.hp_by_star?.[0] ?? (st.hp != null ? Math.round(st.hp) : "—");
    const ad1 = st.ad_by_star?.[0] ?? (st.damage != null ? Math.round(st.damage) : "—");
    const apVal = st.ap ?? 100;
    const dps1 = st.dps_by_star?.[0] ?? st.dps ?? "—";
    const asVal = st.attackSpeed != null ? Number(st.attackSpeed).toFixed(2) : "—";
    const arVal = st.armor != null ? Math.round(st.armor) : "—";
    const mrVal = st.magicResist != null ? Math.round(st.magicResist) : "—";

    const bisHtml = bisInfo.items.length
      ? `
        <div class="tooltip-bis-row" aria-label="Trang bị chuẩn đề xuất">
          <span class="tooltip-bis-label">Đồ chuẩn:</span>
          ${bisInfo.items
            .map((it) => {
              const iName = itemDisplayName(it);
              const iIcons = getEntityIcons(it, "items", it.id);
              return `<img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" title="${escapeHtml(iName)}" width="22" height="22" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>`;
            })
            .join("")}
        </div>
      `
      : "";

    const kbProf = getChampionKbProfile(champ.id);
    const kbFooterHtml = kbProf
      ? (() => {
          const badgeHtml = (kbProf.badges || [])
            .slice(0, 2)
            .map(
              (b) =>
                `<span class="${b.kind === "hex" ? "kb-hex-badge" : `kb-tip-badge kb-badge-${escapeHtml(b.kind)}`}">${escapeHtml(b.text)}</span>`
            )
            .join("");
          const avoidTxt = (kbProf.avoidItems || []).length
            ? ` · Tránh: ${kbProf.avoidItems.map((it) => it.name).join(", ")}`
            : "";
          return `
            <div class="tt-kb-footer">
              <div class="tt-kb-badges">${badgeHtml}</div>
              <p class="tt-kb-line">${escapeHtml(kbProf.oneLiner)}${escapeHtml(avoidTxt)}</p>
            </div>
          `;
        })()
      : "";

    const spellSource = skill.desc_rich || skill.desc || "Chưa có mô tả kỹ năng.";
    const spellHtml = renderRichSpellHtml(spellSource, 2);

    dom.champTooltip.innerHTML = `
      <div class="tt-head">
        <div class="tt-head-left">
          <img
            class="tt-champ-icon ${costClass(champ.cost)}"
            src="${escapeHtml(icons.src)}"
            alt="${escapeHtml(name)}"
            width="36"
            height="36"
            loading="lazy"
            draggable="false"
            ${onlineAttrs(icons)}
          >
          <div class="tt-title-stack">
            <span class="tt-name">${escapeHtml(name)}${escapeHtml(enLabel)}</span>
            <div class="tt-role-row">
              <span class="champ-role-pill">${escapeHtml(roleVi)}</span>
              ${renderDamagePillHtml(dmgType, { short: true })}
            </div>
          </div>
        </div>
        <span class="tt-cost ${costClass(champ.cost)}">${escapeHtml(champ.cost)} vàng</span>
      </div>

      <div class="tt-sub tt-meta-strip">
        <span>${escapeHtml(traitsText || "—")}${champ.is_unlockable ? " · 🔓 Mở khóa" : ""}</span>
        ${renderRangeHexPipsHtml(champ.range ?? st.range ?? 1)}
      </div>

      <div class="tt-skill">
        <div class="spell-header">
          <span class="tt-skill-name">${escapeHtml(skill.name || "Kỹ năng")}</span>
          ${renderManaBarHtml(skill.mana_start, skill.mana_max)}
        </div>
        <p class="tt-skill-desc">${spellHtml}</p>
      </div>

      <div class="tooltip-stats-mini">
        <span>Máu: <strong>${escapeHtml(hp1)}</strong></span>
        <span>STVL: <strong>${escapeHtml(ad1)}</strong></span>
        <span>SMPT: <strong>${escapeHtml(apVal)}</strong></span>
        <span>DPS: <strong>${escapeHtml(dps1)}</strong></span>
        <span>TĐĐ: <strong>${escapeHtml(asVal)}</strong></span>
        <span>Giáp/KP: <strong>${escapeHtml(arVal)}/${escapeHtml(mrVal)}</strong></span>
      </div>

      ${bisHtml}
      ${kbFooterHtml}
      <div class="tooltip-hint">Nhấp để xem chi tiết 1★/2★/3★</div>
    `;
    dom.champTooltip.hidden = false;
    positionFloatingCard(dom.champTooltip, anchorEl, 10);
  }

  function hideChampionTooltip() {
    if (dom.champTooltip) dom.champTooltip.hidden = true;
  }

  // Rich Trait Tooltip & Interactive Trait Unit Highlighting (Pillar 4)
  let traitTooltipHideTimer = null;

  function showTraitTooltip(traitId, count, activeBp, anchorEl) {
    const targetEl = dom.traitTooltip || dom.champTooltip;
    const trait = resolveTrait(traitId);
    if (!trait || !targetEl || !anchorEl || dragSession?.active || state.champModal.open || state.augmentModal.open) return;
    clearTimeout(traitTooltipHideTimer);
    hideChampionTooltip();

    const bps = (trait.breakpoints || []).slice().sort((a, b) => a - b);
    const cnt = Number(count) || 0;
    const bpNum = activeBp !== "" && activeBp != null ? Number(activeBp) : activeBpClient(bps, cnt);
    const summary = {
      id: trait.id,
      name: traitDisplayName(trait),
      count: cnt,
      active_breakpoint: bpNum,
      breakpoints: bps,
      breakpoint_styles: trait.breakpoint_styles || inferTraitBreakpointStyles(trait),
      icon_url: trait.icon_url,
      online_icon_url: trait.online_icon_url,
    };
    summary.style = resolveTraitStyle(summary);
    const sMeta = traitStyleMeta(summary.style);

    const rawDesc = trait.description_vi || trait.description || trait.description_en || "";
    const cleanDesc = String(rawDesc).replace(/\{[^}]+\}/g, "").replace(/\n{3,}/g, "\n\n").trim();

    const traitUnits = state.champions
      .filter((c) => (c.traits || []).includes(trait.id))
      .slice()
      .sort((a, b) => (a.cost - b.cost) || champDisplayName(a).localeCompare(champDisplayName(b), "vi"));

    const unitsHtml = traitUnits
      .map((ch) => {
        const cName = champDisplayName(ch);
        const cIcons = getEntityIcons(ch, "champions", ch.id);
        return `
          <button
            type="button"
            class="trait-tooltip-unit ${costClass(ch.cost)}"
            data-open-champ-modal="${escapeHtml(ch.id)}"
            title="${escapeHtml(cName)} (${ch.cost} vàng)"
            aria-label="Mở chi tiết ${escapeHtml(cName)} (${ch.cost} vàng)"
          >
            <img
              src="${escapeHtml(cIcons.src)}"
              alt="${escapeHtml(cName)}"
              width="32"
              height="32"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(cIcons)}
            >
            <span class="trait-tt-unit-name">${escapeHtml(cName)}</span>
          </button>
        `;
      })
      .join("");

    targetEl.innerHTML = `
      <div class="trait-tooltip-head">
        ${renderTraitHexBadgeHtml(summary, 28)}
        <div class="trait-tt-titles">
          <strong class="trait-tooltip-title">${escapeHtml(summary.name)}</strong>
          <div class="trait-tt-sub">
            <span class="trait-tt-tier">${escapeHtml(sMeta.label)}</span>
            ${cnt > 0 ? `<span>· ${cnt} tướng</span>` : ""}
          </div>
        </div>
      </div>
      <div class="trait-tt-bps">${renderTraitBpLadderHtml(summary)}</div>
      ${cleanDesc ? `<p class="trait-tooltip-desc">${escapeHtml(cleanDesc)}</p>` : ""}
      ${
        unitsHtml
          ? `<div class="trait-tooltip-units" aria-label="Danh sách tướng thuộc tộc hệ ${escapeHtml(summary.name)}">${unitsHtml}</div>`
          : ""
      }
      <div class="tooltip-hint">Nhấn tộc/hệ để khóa làm sáng tướng tương ứng</div>
    `;
    targetEl.hidden = false;
    positionFloatingCard(targetEl, anchorEl, 10);
  }

  function hideTraitTooltip(immediate = true) {
    const targetEl = dom.traitTooltip;
    if (!targetEl) return;
    if (immediate) {
      clearTimeout(traitTooltipHideTimer);
      targetEl.hidden = true;
      return;
    }
    clearTimeout(traitTooltipHideTimer);
    traitTooltipHideTimer = setTimeout(() => {
      targetEl.hidden = true;
    }, 120);
  }

  function applyTraitUnitHighlight(scopeRoot, traitId) {
    const root = scopeRoot || document;
    const unitEls = root.querySelectorAll(
      ".hex-cell.is-occupied[data-champ-id], .champ-card[data-champ-id], .ta-unit-tile[data-champ-id], .roster-unit[data-champ-id], .emblem-unit-tile[data-champ-id]"
    );
    if (!traitId) {
      for (const el of unitEls) {
        el.classList.remove("unit-trait-match", "unit-trait-dim");
      }
      return;
    }
    for (const el of unitEls) {
      const cid = el.dataset.champId;
      const ch = resolveChamp(cid);
      const hasTrait = Boolean(ch && (ch.traits || []).includes(traitId));
      el.classList.toggle("unit-trait-match", hasTrait);
      el.classList.toggle("unit-trait-dim", !hasTrait);
    }
  }

  function getTraitHighlightScope(triggerEl) {
    if (!triggerEl) return document;
    return (
      triggerEl.closest(".ta-comp-row") ||
      triggerEl.closest(".comp-card") ||
      triggerEl.closest(".emblem-rec-card") ||
      triggerEl.closest("#panelCompDetail") ||
      dom.mainWorkspace ||
      document
    );
  }

  function toggleTraitLock(traitId, triggerEl) {
    const scope = getTraitHighlightScope(triggerEl);
    if (state.lockedTraitId === traitId) {
      state.lockedTraitId = null;
      applyTraitUnitHighlight(scope, null);
      if (state.activeRoute === "builder") {
        applyTraitUnitHighlight(dom.panels.panelCatalog, null);
        applyTraitUnitHighlight(dom.panels.panelBoard, null);
      }
    } else {
      state.lockedTraitId = traitId;
      applyTraitUnitHighlight(scope, traitId);
      if (state.activeRoute === "builder") {
        applyTraitUnitHighlight(dom.panels.panelCatalog, traitId);
        applyTraitUnitHighlight(dom.panels.panelBoard, traitId);
      }
    }
    const allTraitBtns = document.querySelectorAll("[data-trait-id]");
    for (const btn of allTraitBtns) {
      const locked = Boolean(state.lockedTraitId && btn.dataset.traitId === state.lockedTraitId);
      btn.classList.toggle("trait-row--locked", locked);
      if (btn.hasAttribute("aria-pressed")) {
        btn.setAttribute("aria-pressed", locked ? "true" : "false");
      }
    }
  }

  // Champion Detail Inspector Modal (#champ-detail-modal — 1★/2★/3★ + Kỹ năng / Chỉ số)
  function openChampionModal(champId, triggerEl = null) {
    if (!dom.champDetailModal || !dom.champModalBody) return;
    const rawChamp = resolveChamp(champId);
    if (!rawChamp) return;

    hideChampionTooltip();
    hideTraitTooltip(true);

    state.champModal.open = true;
    state.champModal.champId = rawChamp.id;
    state.champModal.star = 2;
    state.champModal.tab = "ability";
    state.champModal.lastTrigger = triggerEl || document.activeElement;

    renderChampionModal();
    dom.champDetailModal.hidden = false;
    document.body.classList.add("is-modal-open");
    if (dom.champModalClose) {
      dom.champModalClose.focus();
    }
  }

  function closeChampionModal() {
    if (!dom.champDetailModal || !state.champModal.open) return;
    state.champModal.open = false;
    dom.champDetailModal.hidden = true;
    if (!state.augmentModal.open) {
      document.body.classList.remove("is-modal-open");
    }
    const backEl = state.champModal.lastTrigger;
    state.champModal.lastTrigger = null;
    if (backEl && typeof backEl.focus === "function" && document.contains(backEl)) {
      backEl.focus();
    }
  }

  function renderChampionModal() {
    if (!dom.champModalBody || !state.champModal.champId) return;
    const rawChamp = resolveChamp(state.champModal.champId);
    if (!rawChamp) return;

    const champ = enrichChampionClientFallback(rawChamp);
    const name = champDisplayName(champ);
    const enLabel = champ.name_en && champ.name_en !== name ? champ.name_en : "";
    const roleVi = getRoleVi(champ);
    const manaHint = getRoleManaHint(champ);
    const dmgType = inferChampDamageType(champ);
    const icons = getEntityIcons(champ, "champions", champ.id);
    const st = champ.stats || {};
    const sk = champ.skill || {};
    const star = state.champModal.star || 2;
    const starIdx = Math.min(2, Math.max(0, star - 1));
    const activeTab = state.champModal.tab || "ability";

    if (dom.champModalTitle) {
      dom.champModalTitle.textContent = `${name} — ${champ.cost} vàng · ${roleVi}`;
    }

    const traitBadgesHtml = (champ.traits || [])
      .map((tid) => {
        const tr = resolveTrait(tid);
        if (!tr) return "";
        const sum = {
          id: tr.id,
          name: traitDisplayName(tr),
          count: tr.breakpoints?.[0] || 1,
          active_breakpoint: tr.breakpoints?.[0] || 1,
          breakpoints: tr.breakpoints || [],
          breakpoint_styles: tr.breakpoint_styles || inferTraitBreakpointStyles(tr),
          icon_url: tr.icon_url,
          online_icon_url: tr.online_icon_url,
        };
        sum.style = resolveTraitStyle(sum);
        return `
          <span class="champ-modal-trait-pill">
            ${renderTraitHexBadgeHtml(sum, 20)}
            <span>${escapeHtml(sum.name)}</span>
          </span>
        `;
      })
      .join("");

    const starBtnsHtml = [1, 2, 3]
      .map((s) => {
        const stars = "★".repeat(s);
        const active = star === s;
        return `
          <button
            type="button"
            class="star-btn${active ? " is-active" : ""}"
            data-modal-star="${s}"
            aria-pressed="${active ? "true" : "false"}"
            aria-label="Xem chỉ số và kỹ năng ở mức ${s} sao"
          >
            ${stars}
          </button>
        `;
      })
      .join("");

    let tabBodyHtml = "";
    if (activeTab === "ability") {
      const monogram = escapeHtml((sk.name || name || "Q").trim().slice(0, 2).toUpperCase());
      const passiveHtml = sk.passive
        ? `<p class="champ-spell-para"><strong class="spell-section-label">Nội tại:</strong> ${renderRichSpellHtml(sk.passive, star)}</p>`
        : "";
      const activeHtml = sk.active
        ? `<p class="champ-spell-para"><strong class="spell-section-label">Kích hoạt:</strong> ${renderRichSpellHtml(sk.active, star)}</p>`
        : "";
      const combinedSpellHtml =
        passiveHtml || activeHtml
          ? `${passiveHtml}${activeHtml}`
          : `<p class="champ-spell-para">${renderRichSpellHtml(sk.desc_rich || sk.desc || "Chưa có mô tả kỹ năng.", star)}</p>`;

      const scalings = Array.isArray(sk.scalings) ? sk.scalings : [];
      const scalingsHtml = scalings.length
        ? `
          <div class="spell-scaling-list" aria-label="Bảng hệ số kỹ năng theo 1 sao, 2 sao và 3 sao">
            ${scalings
              .map((sc) => {
                const vals = Array.isArray(sc.values) ? sc.values : [];
                const unit = sc.unit || "";
                const curVal = vals[starIdx] !== undefined ? vals[starIdx] : vals[0];
                const tokCls = ["ad", "ap", "true", "hp", "shield", "armor", "mr", "as"].includes(sc.type)
                  ? `spell-tok--${sc.type}`
                  : "spell-tok--kw";
                const bracketHtml = vals
                  .slice(0, 3)
                  .map((v, i) =>
                    i === starIdx
                      ? `<strong class="spell-star-active">${escapeHtml(v)}${escapeHtml(unit)}</strong>`
                      : `<span class="spell-star-dim">${escapeHtml(v)}${escapeHtml(unit)}</span>`
                  )
                  .join(" / ");
                return `
                  <div class="spell-scaling-row">
                    <span class="spell-scaling-label">
                      ${escapeHtml(sc.label || "Hiệu ứng")}:
                      <strong class="${tokCls}">${escapeHtml(curVal ?? "—")}${escapeHtml(unit)}</strong>
                    </span>
                    <span class="spell-scaling-bracket">[${bracketHtml}]</span>
                  </div>
                `;
              })
              .join("")}
          </div>
        `
        : "";

      const spellRawBlob = `${sk.desc || ""} ${sk.desc_rich || ""} ${sk.passive || ""} ${sk.active || ""}`;
      const matchedDebuffs = DEBUFF_GLOSSARY_VI.filter((d) => d.pattern.test(spellRawBlob));
      const glossaryHtml = matchedDebuffs.length
        ? `
          <div class="champ-debuff-glossary" aria-label="Giải thích hiệu ứng kỹ năng">
            ${matchedDebuffs
              .map(
                (d) => `
                  <span class="champ-debuff-chip" title="${escapeHtml(d.desc)}">
                    <strong>${escapeHtml(d.key)}:</strong> ${escapeHtml(d.desc)}
                  </span>
                `
              )
              .join("")}
          </div>
        `
        : "";

      const gearInfo = getChampRecommendedGear(champ.id);
      const renderRecipeHtml = (itemObj) =>
        (itemObj.components || [])
          .slice(0, 2)
          .map((cid) => {
            const compIt = resolveItem(cid);
            const compName = compIt ? itemDisplayName(compIt) : cid;
            const compIcons = getEntityIcons(compIt, "items", cid);
            return `<img src="${escapeHtml(compIcons.src)}" alt="${escapeHtml(compName)}" title="Mảnh: ${escapeHtml(compName)}" width="18" height="18" loading="lazy" draggable="false" ${onlineAttrs(compIcons)}>`;
          })
          .join('<span class="bis-plus" aria-hidden="true">+</span>');

      const coreShelfHtml = gearInfo.core.length
        ? `
          <div class="champ-gear-group champ-gear-group--core">
            <div class="champ-gear-head">
              <span class="champ-gear-badge">Trang Bị Lớn</span>
              <span class="champ-gear-sub">Trang bị ghép chuẩn ưu tiên (${gearInfo.core.length})</span>
            </div>
            <div class="champ-gear-grid">
              ${gearInfo.core
                .map(({ item: it, reason, fullDesc }) => {
                  const iName = itemDisplayName(it);
                  const iIcons = getEntityIcons(it, "items", it.id);
                  const compsHtml = renderRecipeHtml(it);
                  const summary = reason || summarizeItemDescVi(it, 78);
                  const tipText = fullDesc ? `${iName} — ${fullDesc}` : iName;
                  return `
                    <div class="champ-gear-card" title="${escapeHtml(tipText)}">
                      <img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" width="34" height="34" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>
                      <div class="champ-gear-meta">
                        <span class="champ-gear-name">${escapeHtml(iName)}</span>
                        ${compsHtml ? `<div class="champ-gear-recipe">${compsHtml}</div>` : ""}
                        ${summary ? `<span class="champ-gear-desc">${escapeHtml(summary)}</span>` : ""}
                      </div>
                    </div>
                  `;
                })
                .join("")}
            </div>
          </div>
        `
        : "";

      const artifactShelfHtml = gearInfo.artifacts.length
        ? `
          <div class="champ-gear-group champ-gear-group--artifact">
            <div class="champ-gear-head">
              <span class="champ-gear-badge">Tạo Tác</span>
              <span class="champ-gear-sub">Tạo Tác Ornn hợp tướng (${gearInfo.artifacts.length})</span>
            </div>
            <div class="champ-gear-grid">
              ${gearInfo.artifacts
                .map(({ item: it, reason, fullDesc }) => {
                  const iName = itemDisplayName(it);
                  const iIcons = getEntityIcons(it, "items", it.id);
                  const descText = fullDesc || reason || "";
                  const tipText = descText ? `${iName} — ${descText}` : iName;
                  return `
                    <div class="champ-gear-card" title="${escapeHtml(tipText)}">
                      <img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" width="34" height="34" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>
                      <div class="champ-gear-meta">
                        <span class="champ-gear-name">${escapeHtml(iName)}</span>
                        <span class="champ-gear-tag">Tạo tác</span>
                        ${descText ? `<span class="champ-gear-desc">${escapeHtml(descText)}</span>` : ""}
                      </div>
                    </div>
                  `;
                })
                .join("")}
            </div>
          </div>
        `
        : "";

      const emblemShelfHtml = gearInfo.emblems.length
        ? `
          <div class="champ-gear-group champ-gear-group--emblem">
            <div class="champ-gear-head">
              <span class="champ-gear-badge">Ấn Gợi Ý</span>
              <span class="champ-gear-sub">Ấn tộc/hệ tối ưu ngoài tộc gốc (${gearInfo.emblems.length})</span>
            </div>
            <div class="champ-gear-grid">
              ${gearInfo.emblems
                .map(({ item: it, isCraftable, reason, fullDesc }) => {
                  const iName = itemDisplayName(it);
                  const iIcons = getEntityIcons(it, "items", it.id);
                  const compsHtml = isCraftable ? renderRecipeHtml(it) : "";
                  const descText = reason || fullDesc || "";
                  const tipText = fullDesc ? `${iName} — ${fullDesc}` : iName;
                  return `
                    <div class="champ-gear-card" title="${escapeHtml(tipText)}">
                      <img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" width="34" height="34" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>
                      <div class="champ-gear-meta">
                        <span class="champ-gear-name">${escapeHtml(iName)}</span>
                        ${compsHtml ? `<div class="champ-gear-recipe">${compsHtml}</div>` : '<span class="champ-gear-tag">Ấn Độc Nhất</span>'}
                        ${descText ? `<span class="champ-gear-desc">${escapeHtml(descText)}</span>` : ""}
                      </div>
                    </div>
                  `;
                })
                .join("")}
            </div>
          </div>
        `
        : "";

      const hasAnyGear = Boolean(coreShelfHtml || artifactShelfHtml || emblemShelfHtml);
      const bisCardsHtml = hasAnyGear
        ? `
          <section class="champ-modal-section" aria-label="Trang bị lớn, Tạo Tác và Ấn gợi ý cho ${escapeHtml(name)}">
            <h4 class="champ-modal-sec-title">Trang Bị Đề Xuất (Trang Bị Lớn · Tạo Tác · Ấn)</h4>
            <div class="champ-gear-groups">
              ${coreShelfHtml}
              ${artifactShelfHtml}
              ${emblemShelfHtml}
            </div>
            ${
              gearInfo.avoidItems.length
                ? `<div class="champ-modal-avoid"><strong>Tránh ghép:</strong> ${gearInfo.avoidItems
                    .map((it) => escapeHtml(itemDisplayName(it)))
                    .join(", ")}</div>`
                : ""
            }
            ${gearInfo.kbNote ? `<p class="champ-modal-kb-note">${escapeHtml(gearInfo.kbNote)}</p>` : ""}
          </section>
        `
        : "";

      const unlockHtml = champ.is_unlockable
        ? `
          <div class="champ-unlock-box">
            <strong>🔓 Điều Kiện Mở Khóa:</strong> ${escapeHtml(
              gearInfo.unlockRule?.tip || gearInfo.unlockRule?.title || "Tướng mở khóa đặc biệt Set 19 — hoàn thành nhiệm vụ trong trận để xuất hiện trong cửa hàng."
            )}
          </div>
        `
        : "";

      tabBodyHtml = `
        <section class="champ-modal-section" aria-label="Chi tiết kỹ năng ${escapeHtml(sk.name || name)}">
          <div class="spell-header">
            <div class="spell-header-left">
              <span class="spell-monogram" aria-hidden="true">${monogram}</span>
              <h4 class="spell-title">${escapeHtml(sk.name || "Kỹ năng")}</h4>
            </div>
            ${renderManaBarHtml(sk.mana_start, sk.mana_max)}
          </div>
          <div class="spell-body">${combinedSpellHtml}</div>
          ${scalingsHtml}
          ${glossaryHtml}
        </section>
        ${bisCardsHtml}
        ${unlockHtml}
      `;
    } else {
      const hpArr = Array.isArray(st.hp_by_star) ? st.hp_by_star : [st.hp ?? "—", "—", "—"];
      const adArr = Array.isArray(st.ad_by_star) ? st.ad_by_star : [st.damage ?? "—", "—", "—"];
      const dpsArr = Array.isArray(st.dps_by_star) ? st.dps_by_star : [st.dps ?? "—", "—", "—"];
      const critPct = Math.round((Number(st.critChance) || 0.25) * 100);
      const critMult = Math.round((Number(st.critMultiplier) || 1.4) * 100);
      const manaStr = sk.mana_max != null ? `${sk.mana_start ?? 0} / ${sk.mana_max}` : "Nội tại";

      const tripleSub = (arr) =>
        arr
          .slice(0, 3)
          .map((v, i) => (i === starIdx ? `<strong>${escapeHtml(v)}</strong>` : escapeHtml(v)))
          .join("/");

      tabBodyHtml = `
        <section class="champ-modal-section" aria-label="Bảng chỉ số chiến đấu ${star} sao của ${escapeHtml(name)}">
          <div class="spell-upgrade-block">
            ${renderDamagePillHtml(dmgType)}
            <span>${escapeHtml(manaHint)}</span>
          </div>
          <div class="stat-grid-2col">
            <div class="stat-cell" title="1★/2★/3★: ${escapeHtml(hpArr.join(" / "))}">
              <span class="stat-label">Máu (HP)</span>
              <span class="stat-value"><strong class="spell-tok--hp">${escapeHtml(hpArr[starIdx] ?? "—")}</strong> <small class="panel-meta">(${tripleSub(hpArr)})</small></span>
            </div>
            <div class="stat-cell">
              <span class="stat-label">SMPT (AP)</span>
              <span class="stat-value spell-tok--ap">${escapeHtml(st.ap ?? 100)}</span>
            </div>
            <div class="stat-cell" title="1★/2★/3★: ${escapeHtml(adArr.join(" / "))}">
              <span class="stat-label">STVL (AD)</span>
              <span class="stat-value"><strong class="spell-tok--ad">${escapeHtml(adArr[starIdx] ?? "—")}</strong> <small class="panel-meta">(${tripleSub(adArr)})</small></span>
            </div>
            <div class="stat-cell">
              <span class="stat-label">Tốc đánh (AS)</span>
              <span class="stat-value spell-tok--as">${st.attackSpeed != null ? Number(st.attackSpeed).toFixed(2) : "—"}</span>
            </div>
            <div class="stat-cell" title="1★/2★/3★ DPS: ${escapeHtml(dpsArr.join(" / "))}">
              <span class="stat-label">DPS cơ bản</span>
              <span class="stat-value"><strong class="spell-tok--ad">${escapeHtml(dpsArr[starIdx] ?? "—")}</strong> <small class="panel-meta">(${tripleSub(dpsArr)})</small></span>
            </div>
            <div class="stat-cell">
              <span class="stat-label">Kháng phép (MR)</span>
              <span class="stat-value spell-tok--mr">${st.magicResist != null ? Math.round(st.magicResist) : "—"}</span>
            </div>
            <div class="stat-cell">
              <span class="stat-label">Giáp (Armor)</span>
              <span class="stat-value spell-tok--armor">${st.armor != null ? Math.round(st.armor) : "—"}</span>
            </div>
            <div class="stat-cell">
              <span class="stat-label">Năng lượng</span>
              <span class="stat-value spell-tok--ap">${escapeHtml(manaStr)}</span>
            </div>
            <div class="stat-cell">
              <span class="stat-label">Chí mạng</span>
              <span class="stat-value">${critPct}% / ${critMult}%</span>
            </div>
            <div class="stat-cell">
              <span class="stat-label">Tầm đánh</span>
              <span class="stat-value">${renderRangeHexPipsHtml(champ.range ?? st.range ?? 1)}</span>
            </div>
          </div>
        </section>
      `;
    }

    dom.champModalBody.innerHTML = `
      <div class="champ-modal-banner ${costClass(champ.cost)}">
        <div class="champ-modal-banner-left">
          <img
            class="champ-modal-portrait ${costClass(champ.cost)}"
            src="${escapeHtml(icons.src)}"
            alt="${escapeHtml(name)}"
            width="64"
            height="64"
            loading="lazy"
            draggable="false"
            ${onlineAttrs(icons)}
          >
          <div class="champ-modal-identity">
            <h3 class="champ-modal-name">${escapeHtml(name)}${enLabel ? ` <span class="panel-meta">(${escapeHtml(enLabel)})</span>` : ""}</h3>
            <div class="champ-modal-meta-row">
              <span class="tt-cost ${costClass(champ.cost)}">${escapeHtml(champ.cost)} vàng</span>
              <span class="champ-role-pill" title="${escapeHtml(manaHint)}">${escapeHtml(roleVi)}</span>
              ${renderDamagePillHtml(dmgType)}
              ${champ.is_unlockable ? '<span class="champ-role-pill">🔓 Tướng mở khóa</span>' : ""}
            </div>
            <div class="champ-modal-meta-row">${traitBadgesHtml}</div>
          </div>
        </div>
      </div>

      <div class="champ-modal-content">
        <div class="champ-tabs">
          <div class="champ-tabs-group" role="tablist" aria-label="Chuyển tab Kỹ năng và Chỉ số">
            <button
              type="button"
              class="champ-tab-btn${activeTab === "ability" ? " is-active" : ""}"
              role="tab"
              data-modal-tab="ability"
              aria-selected="${activeTab === "ability" ? "true" : "false"}"
            >
              Kỹ năng
            </button>
            <button
              type="button"
              class="champ-tab-btn${activeTab === "stats" ? " is-active" : ""}"
              role="tab"
              data-modal-tab="stats"
              aria-selected="${activeTab === "stats" ? "true" : "false"}"
            >
              Chỉ số
            </button>
          </div>

          <div class="star-switcher" role="group" aria-label="Chọn cấp sao tướng">
            ${starBtnsHtml}
          </div>
        </div>

        ${tabBodyHtml}
      </div>
    `;
  }

  // In-Game TFT Hextech Augment Card Modal (#augment-detail-modal)
  function openAugmentModal(augRef, triggerEl = null) {
    if (!dom.augmentDetailModal || !dom.augmentModalBody || !augRef) return;
    let aug = typeof augRef === "object" ? augRef : resolveAugment(augRef);
    if (!aug) {
      const fallbackText = String(augRef || "").trim();
      if (!fallbackText) return;
      aug = normalizeAugmentEntry(fallbackText);
      if (!aug) return;
    }

    hideChampionTooltip();
    hideTraitTooltip(true);

    const nameVi = augmentDisplayName(aug);
    const nameEn = aug.name_en && aug.name_en !== nameVi ? aug.name_en : "";
    const tierCls = augmentTierClass(aug.tier) || "aug-tier-gold";
    const kicker = augmentTierKickerVi(aug.tier);
    const icons = getEntityIcons(aug, "augments", aug.id || nameVi);
    const descPlain = normalizeAugmentPlainText(aug.desc_vi || aug.desc || aug.desc_en || "");
    const hasMultiPara = descPlain.includes("\n\n");
    const isLeftAligned = hasMultiPara || descPlain.length > 140;
    const rounds = Array.isArray(aug.rounds) && aug.rounds.length ? aug.rounds : ["2-1", "3-2", "4-2"];
    const owned = Boolean(
      state.ownedAugments.has(aug.name) ||
        state.ownedAugments.has(nameVi) ||
        (aug.id && state.ownedAugments.has(aug.id))
    );

    const heroImgHtml = icons.src
      ? `<img
          src="${escapeHtml(icons.src)}"
          alt="${escapeHtml(nameVi)}"
          width="96"
          height="96"
          loading="lazy"
          draggable="false"
          ${onlineAttrs(icons)}
        >`
      : "";

    const roundsHtml = rounds
      .map((r) => `<span class="aug-round-chip" title="Xuất hiện ở vòng ${escapeHtml(r)}">${escapeHtml(r)}</span>`)
      .join("");

    const ownedHtml = owned
      ? '<span class="aug-owned-pill" aria-label="Đã chọn trong Builder">✓ Đã chọn trong Builder</span>'
      : "";

    state.augmentModal.open = true;
    state.augmentModal.augRef = aug.id || aug.name;
    state.augmentModal.lastTrigger = triggerEl || document.activeElement;

    dom.augmentModalBody.innerHTML = `
      <div class="aug-modal-shell ${tierCls}">
        <div class="aug-modal-bevel">
          <div class="aug-modal-card">
            <button
              type="button"
              id="augment-modal-close"
              class="aug-modal-close"
              aria-label="Đóng thẻ Lõi Công Nghệ"
            >
              ✕
            </button>

            <div class="aug-modal-hero">
              <div class="aug-modal-medallion">
                ${heroImgHtml}
              </div>
            </div>

            <div class="aug-modal-kicker">${escapeHtml(kicker)}</div>
            <h2 id="augment-modal-title" class="aug-modal-title">${escapeHtml(nameVi)}</h2>
            ${nameEn ? `<p class="aug-modal-subtitle">${escapeHtml(nameEn)}</p>` : ""}

            <div class="aug-modal-divider" aria-hidden="true"></div>

            <div class="aug-modal-desc${isLeftAligned ? " is-left" : ""}">
              ${renderRichAugmentHtml(aug)}
            </div>

            <div class="aug-modal-footer">
              ${roundsHtml}
              ${ownedHtml}
            </div>
          </div>
        </div>
      </div>
    `;

    dom.augmentDetailModal.hidden = false;
    document.body.classList.add("is-modal-open");
    const closeBtn = document.getElementById("augment-modal-close");
    if (closeBtn) closeBtn.focus();
  }

  function closeAugmentModal() {
    if (!dom.augmentDetailModal || !state.augmentModal.open) return;
    state.augmentModal.open = false;
    state.augmentModal.augRef = null;
    dom.augmentDetailModal.hidden = true;
    if (!state.champModal.open) {
      document.body.classList.remove("is-modal-open");
    }
    const backEl = state.augmentModal.lastTrigger;
    state.augmentModal.lastTrigger = null;
    if (backEl && typeof backEl.focus === "function" && document.contains(backEl)) {
      backEl.focus();
    }
  }

  // Pin-to-Play Sticky HUD (#pinned-comp-hud)
  function pinComp(compId) {
    if (!compId) return;
    if (state.pinnedCompId === compId) {
      unpinComp();
      return;
    }
    const comp = findCompById(compId);
    if (!comp) return;
    state.pinnedCompId = comp.id;
    state.pinnedHudCollapsed = false;
    saveStrPref(PINNED_COMP_STORAGE_KEY, comp.id);
    renderPinnedCompHud();
    if (state.activeRoute === "tier-list") renderTierList();
    if (state.activeRoute === "builder") renderCompsList();
    if (state.activeRoute === "comp-detail" && state.routeCompId) renderCompDetailPage(state.routeCompId);
    showSyncToast(`Đã ghim đội hình "${comp.name}" để theo dõi khi đánh!`);
  }

  function unpinComp() {
    state.pinnedCompId = "";
    saveStrPref(PINNED_COMP_STORAGE_KEY, "");
    renderPinnedCompHud();
    if (state.activeRoute === "tier-list") renderTierList();
    if (state.activeRoute === "builder") renderCompsList();
    if (state.activeRoute === "comp-detail" && state.routeCompId) renderCompDetailPage(state.routeCompId);
  }

  function renderPinnedCompHud() {
    if (!dom.pinnedCompHud) return;
    if (!state.pinnedCompId) {
      dom.pinnedCompHud.hidden = true;
      dom.pinnedCompHud.innerHTML = "";
      return;
    }
    const rawComp = findCompById(state.pinnedCompId);
    if (!rawComp) {
      dom.pinnedCompHud.hidden = true;
      return;
    }
    const comp = enrichCompClientFallback(rawComp);
    const compRoute = `/comp/${encodeURIComponent(comp.id)}`;
    const tpCode = buildTeamPlannerCode(comp.champions || [], comp.team_planner_code);
    const carries = Object.entries(comp.core_items || {})
      .sort((a, b) => (b[1]?.length || 0) - (a[1]?.length || 0))
      .slice(0, 3);

    const carriesHtml = carries
      .map(([cid, items]) => {
        const ch = resolveChamp(cid);
        const cName = ch ? champDisplayName(ch) : cid;
        const cIcons = getEntityIcons(ch, "champions", cid);
        const itemImgs = (items || [])
          .slice(0, 3)
          .map((iid) => {
            const it = resolveItem(iid);
            const iName = it ? itemDisplayName(it) : iid;
            const iIcons = getEntityIcons(it, "items", iid);
            return `<img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" title="${escapeHtml(iName)}" width="16" height="16" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>`;
          })
          .join("");
        return `
          <div class="pinned-hud-carry" data-open-champ-modal="${escapeHtml(ch?.id || cid)}" title="Xem chi tiết ${escapeHtml(cName)}">
            <img class="pinned-hud-avatar ${costClass(ch?.cost || 1)}" src="${escapeHtml(cIcons.src)}" alt="${escapeHtml(cName)}" width="28" height="28" loading="lazy" draggable="false" ${onlineAttrs(cIcons)}>
            <div class="pinned-hud-items">${itemImgs}</div>
          </div>
        `;
      })
      .join("");

    dom.pinnedCompHud.classList.toggle("pinned-hud--collapsed", state.pinnedHudCollapsed);
    dom.pinnedCompHud.hidden = false;
    dom.pinnedCompHud.innerHTML = `
      <div class="pinned-hud-head">
        <span class="tier-badge ${tierClass(comp.tier)}">${escapeHtml(normalizeCompTier(comp.tier))}</span>
        <a href="${escapeHtml(routeHref(compRoute))}" data-route="${escapeHtml(compRoute)}" class="pinned-hud-title">${escapeHtml(comp.name)}</a>
        <span class="pinned-hud-ps">${escapeHtml(comp.playstyle || "")}</span>
        ${renderDamagePillHtml(comp.damage_profile?.tag || "hybrid", { short: true })}
      </div>
      <div class="pinned-hud-carries">${carriesHtml}</div>
      <div class="pinned-hud-actions">
        ${
          tpCode
            ? `<button type="button" class="btn btn-sm btn-team-code" data-copy-team-code-raw="${escapeHtml(tpCode)}" data-copy-team-label="${escapeHtml(comp.name)}" aria-label="Sao chép mã Team Planner ${escapeHtml(comp.name)}">Chép mã</button>`
            : ""
        }
        <a href="${escapeHtml(routeHref(compRoute))}" data-route="${escapeHtml(compRoute)}" class="btn btn-sm btn-primary" aria-label="Mở hướng dẫn chi tiết ${escapeHtml(comp.name)}">Mở bài</a>
        <button type="button" class="btn btn-sm" data-pinned-toggle-collapse aria-label="${state.pinnedHudCollapsed ? "Mở rộng thanh ghim" : "Thu gọn thanh ghim"}">
          ${state.pinnedHudCollapsed ? "▲" : "▼"}
        </button>
        <button type="button" class="btn btn-sm btn-danger-outline" data-unpin-comp aria-label="Bỏ ghim đội hình ${escapeHtml(comp.name)}">✕</button>
      </div>
    `;
  }

  // ==========================================================================
  // TFT Academy-Style Tier List & Dedicated Comp Detail Guide (/tier-list & /comp/<id>)
  // ==========================================================================
  const TIER_GROUP_ORDER = ["S+", "S", "A", "B", "C"];
  const TIER_GROUP_META = {
    "S+": {
      cls: "tier-group--sp",
      emblemCls: "tier-sp",
      title: "S+ TIER — Quá mạnh",
      desc: "Đội hình đỉnh meta, tỷ lệ Top 1 & Top 4 vượt trội",
    },
    S: {
      cls: "tier-group--s",
      emblemCls: "tier-s",
      title: "S TIER — Thống trị Meta",
      desc: "Lựa chọn leo rank ổn định và mạnh nhất hiện tại",
    },
    A: {
      cls: "tier-group--a",
      emblemCls: "tier-a",
      title: "A TIER — Mạnh & Ổn định",
      desc: "Khả năng vào Top 4 cao khi có khung tướng hoặc đồ phù hợp",
    },
    B: {
      cls: "tier-group--b",
      emblemCls: "tier-b",
      title: "B TIER — Tình huống",
      desc: "Hiệu quả khi có lõi công nghệ đặc thù hoặc ít bị tranh bài",
    },
    C: {
      cls: "tier-group--c",
      emblemCls: "tier-c",
      title: "C TIER — Đội hình phụ",
      desc: "Nên chơi khi ra bài sớm hoặc cần xoay bài giữ máu",
    },
  };

  function normalizeCompTier(rawTier) {
    const t = String(rawTier || "C").trim().toUpperCase();
    if (t === "S+" || t === "S" || t === "A" || t === "B" || t === "C") return t;
    return "C";
  }

  function inferCompPlaystyle(comp) {
    const planText = (comp?.level_up_plan || [])
      .map((s) => `${s.level || ""} ${s.gold_plan || ""} ${s.notes || ""}`)
      .join(" ");
    const blob = normalizeText(`${comp?.early_game || ""} ${planText}`);
    const coreKeys = Object.keys(comp?.core_items || {});
    const coreSet = new Set(coreKeys.map((cid) => resolveChamp(cid)?.id || cid));
    const champIds = (comp?.champions || []).map((cid) => resolveChamp(cid)?.id || cid);
    const tempo = computeStaticCompTempoProfile(champIds, coreSet);

    if (blob.includes("fast 9") || blob.includes("cap 9") || tempo.idealLevel >= 9) {
      return { key: "fast9", label: "Fast 9", badgeCls: "ps-fast9" };
    }
    if (blob.includes("reroll") || blob.includes("slow roll") || blob.includes("hyper roll") || tempo.idealLevel <= 6) {
      if (blob.includes("1 vang") || tempo.idealLevel <= 5) {
        return { key: "reroll", label: "Reroll Lv 5", badgeCls: "ps-reroll" };
      }
      if (blob.includes("cap 7") || blob.includes("3 vang") || tempo.idealLevel === 7) {
        return { key: "reroll", label: "Reroll Lv 7", badgeCls: "ps-reroll" };
      }
      return { key: "reroll", label: "Reroll Lv 6", badgeCls: "ps-reroll" };
    }
    if (blob.includes("fast 8") || tempo.idealLevel === 8) {
      return { key: "fast8", label: "Fast 8", badgeCls: "ps-fast8" };
    }
    if (tempo.idealLevel === 7) {
      return { key: "reroll", label: "Reroll Lv 7", badgeCls: "ps-reroll" };
    }
    return { key: "flex", label: "Linh hoạt", badgeCls: "ps-flex" };
  }

  function sortCompsInTier(list, sortMode) {
    const copy = list.slice();
    if (sortMode === "win_rate") {
      copy.sort(
        (a, b) =>
          (b.win_rate || 0) - (a.win_rate || 0) ||
          (a.avg_placement || 9) - (b.avg_placement || 9) ||
          (b.top4_rate || 0) - (a.top4_rate || 0)
      );
    } else if (sortMode === "top4_rate") {
      copy.sort(
        (a, b) =>
          (b.top4_rate || 0) - (a.top4_rate || 0) ||
          (a.avg_placement || 9) - (b.avg_placement || 9) ||
          (b.win_rate || 0) - (a.win_rate || 0)
      );
    } else if (sortMode === "pick_rate") {
      copy.sort(
        (a, b) =>
          (b.pick_rate || 0) - (a.pick_rate || 0) ||
          (a.avg_placement || 9) - (b.avg_placement || 9)
      );
    } else {
      // TFT Academy default rating order: avg_placement ascending -> top4 desc -> win_rate desc
      copy.sort(
        (a, b) =>
          (a.avg_placement || 9) - (b.avg_placement || 9) ||
          (b.top4_rate || 0) - (a.top4_rate || 0) ||
          (b.win_rate || 0) - (a.win_rate || 0)
      );
    }
    return copy;
  }

  function renderAugmentCrestTileHtml(rawAug, { mini = false, owned = false } = {}) {
    const augObj = typeof rawAug === "object" && rawAug ? rawAug : resolveAugment(rawAug);
    const displayName = augObj ? augmentDisplayName(augObj) : String(rawAug || "").trim();
    if (!displayName) return "";
    const augRef = augObj?.id || (typeof rawAug === "string" ? rawAug.trim() : augObj?.name || displayName);
    const tierCls = augmentTierClass(augObj?.tier) || "aug-tier-gold";
    const tierLabel = augmentTierLabelVi(augObj?.tier);
    const icons = augObj
      ? getEntityIcons(augObj, "augments", augObj.id || augRef)
      : getEntityIcons({ id: augRef }, "augments", augRef);
    const descText = normalizeAugmentPlainText(augObj?.desc_vi || augObj?.desc || augObj?.desc_en || "");
    const roundsText = augObj?.rounds && augObj.rounds.length ? `Vòng ${augObj.rounds.join(", ")}` : "";
    const tooltip = [
      displayName + (augObj?.name_en && augObj.name_en !== displayName ? ` (${augObj.name_en})` : ""),
      `Lõi ${tierLabel}`,
      roundsText,
      descText,
    ]
      .filter(Boolean)
      .join(" — ");

    if (mini) {
      const miniImg = icons.src
        ? `<img
            src="${escapeHtml(icons.src)}"
            alt="${escapeHtml(displayName)}"
            width="26"
            height="26"
            loading="lazy"
            draggable="false"
            ${onlineAttrs(icons)}
          >`
        : "";
      return `
        <button
          type="button"
          class="aug-crest-tile aug-crest-tile--mini ${tierCls}${owned ? " is-owned" : ""}"
          data-open-augment-modal="${escapeHtml(augRef)}"
          title="${escapeHtml(tooltip)}"
          aria-label="${escapeHtml(displayName)} — Lõi ${escapeHtml(tierLabel)}, nhấn xem thẻ lõi"
        >
          <span class="aug-crest-medallion">${miniImg}</span>
          <span class="aug-crest-name">${escapeHtml(displayName)}</span>
        </button>
      `;
    }

    const imgTag = icons.src
      ? `<img
          src="${escapeHtml(icons.src)}"
          alt="${escapeHtml(displayName)}"
          width="44"
          height="44"
          loading="lazy"
          draggable="false"
          ${onlineAttrs(icons)}
        >`
      : "";

    return `
      <button
        type="button"
        class="aug-crest-tile ${tierCls}${owned ? " is-owned" : ""}"
        data-open-augment-modal="${escapeHtml(augRef)}"
        title="${escapeHtml(tooltip)}"
        aria-label="${escapeHtml(displayName)} — Lõi ${escapeHtml(tierLabel)}${owned ? " (Đã sở hữu)" : ""}, nhấn xem thẻ lõi"
      >
        <span class="aug-crest-medallion">${imgTag}</span>
        <span class="aug-crest-divider" aria-hidden="true"></span>
        <span class="aug-crest-name">${escapeHtml(displayName)}</span>
        ${owned ? '<span class="aug-crest-owned-pip" aria-hidden="true">✓</span>' : ""}
      </button>
    `;
  }

  function buildCompAugmentChipsHtml(comp, limit = 12) {
    const augs = getCompSuggestedAugmentsClient(comp, limit);
    if (!augs.length) {
      return '<span class="panel-meta">Chọn lõi chiến đấu hoặc kinh tế phù hợp.</span>';
    }
    const tilesHtml = augs
      .map((rawAug) => {
        const augObj = resolveAugment(rawAug);
        const displayName = augObj ? augmentDisplayName(augObj) : String(rawAug || "");
        const owned = Boolean(
          state.ownedAugments.has(rawAug) ||
            state.ownedAugments.has(displayName) ||
            (augObj && state.ownedAugments.has(augObj.id))
        );
        return renderAugmentCrestTileHtml(augObj || rawAug, { mini: false, owned });
      })
      .filter(Boolean)
      .join("");
    return tilesHtml ? `<div class="aug-crest-grid">${tilesHtml}</div>` : '<span class="panel-meta">Chọn lõi chiến đấu hoặc kinh tế phù hợp.</span>';
  }

  function getTierExpandBoardState(compId) {
    if (!state.tierExpandBoardState.has(compId)) {
      state.tierExpandBoardState.set(compId, {
        stage: "final",
        mirrored: false,
        showCoords: Boolean(state.showHexCoords),
        hideNames: Boolean(state.hideUnitNames),
        lockedTipKey: null,
        highlightedHexes: [],
        lockedTraitId: null,
      });
    }
    return state.tierExpandBoardState.get(compId);
  }

  function renderTierExpandBodyHtml(comp) {
    if (!comp) return "";
    const cid = comp.id;
    const rowState = getTierExpandBoardState(cid);
    const stage = rowState.stage || "final";
    const mirrored = Boolean(rowState.mirrored);
    const showCoords = Boolean(rowState.showCoords);
    const hideNames = Boolean(rowState.hideNames);
    const showingNames = !hideNames;
    const compRoute = `/comp/${encodeURIComponent(cid)}`;

    const stageData = getCompStageBoardData(comp, stage, mirrored);
    const kbQuick = analyzeCompWithKb(comp);

    const rawHexList = Array.isArray(rowState.highlightedHexes) ? rowState.highlightedHexes : [];
    const mappedHexSet = new Set(
      rawHexList
        .map(Number)
        .filter((n) => Number.isInteger(n) && n >= 0 && n < BOARD_SIZE)
        .map((n) => (mirrored ? mirrorHexIndex(n) : n))
    );

    const canonicalStageTraits = normalizeAndSortTraitSummaries(stageData.traits || []);
    const visibleTraits = canonicalStageTraits.filter((tr) => tr.active_breakpoint != null || tr.style > 0);
    const displayTraits = (visibleTraits.length ? visibleTraits : canonicalStageTraits).slice(0, 8);
    const stageTraitsHtml = displayTraits
      .map((tr) => {
        const styleCode = resolveTraitStyle(tr);
        const sMeta = traitStyleMeta(styleCode);
        const isLocked = Boolean(rowState.lockedTraitId && rowState.lockedTraitId === tr.id);
        return `
          <button
            type="button"
            class="trait-chip-hex${isLocked ? " trait-row--locked" : ""}"
            data-trait-id="${escapeHtml(tr.id)}"
            data-trait-count="${escapeHtml(tr.count)}"
            data-trait-bp="${escapeHtml(tr.active_breakpoint ?? "")}"
            data-expand-trait-comp="${escapeHtml(cid)}"
            aria-pressed="${isLocked ? "true" : "false"}"
            aria-label="${escapeHtml(tr.name)} (${tr.count} tướng · ${sMeta.label}) — di chuột hoặc nhấn để làm sáng tướng cùng tộc hệ"
          >
            ${renderTraitHexBadgeHtml(tr, 20)}
            <span class="trait-chip-count">${escapeHtml(tr.count)}</span>
            <span class="trait-chip-name">${escapeHtml(tr.name)}</span>
          </button>
        `;
      })
      .join("");

    const boardHtml = renderStaticHexBoardHtml(comp, {
      stage,
      mirrored,
      showCoords: showCoords || mappedHexSet.size > 0,
      hideNames,
      highlightedHexes: mappedHexSet,
      stageData,
      kbData: kbQuick,
      wrapClass: "ta-expand-hex-wrap",
    });

    // Concise Vietnamese when_to_play bullets (fallback to early_game ONLY if empty)
    const whenList = Array.isArray(comp.when_to_play) ? comp.when_to_play.filter(Boolean) : [];
    const planLeadHtml = whenList.length
      ? `<ul class="ta-expand-bullets">${whenList
          .slice(0, 3)
          .map((b) => `<li>${escapeHtml(b)}</li>`)
          .join("")}</ul>`
      : `<p class="ta-expand-text">${escapeHtml(
          comp.early_game || "Giữ máu bằng khung tướng 2 sao rẻ tiền cầm tạm trang bị cho chủ lực."
        )}</p>`;

    // Clickable positioning tip cards that highlight exact hexes on the adjacent 4x7 board
    const posTips = [];
    const seenTipKeys = new Set();
    for (const c of kbQuick?.championCards || []) {
      if (posTips.length >= 3) break;
      const bulletText = (c.bullets || []).map((bl) => `${bl.label || ""} ${bl.text || ""}`).join(" ");
      const hexes = parseHexCoordsFromText(`${c.hexHint || ""} ${bulletText}`);
      if (!hexes.length) continue;
      const tipKey = `expand-champ-${c.champion_id}`;
      if (seenTipKeys.has(tipKey)) continue;
      seenTipKeys.add(tipKey);
      const badgeTxt = c.hexHint || hexes.map(hexIndexToCoord).slice(0, 3).join("/");
      const summaryTxt = c.oneLiner || (c.bullets && c.bullets[0]?.text) || `Xếp ${c.champion_name} tại ô ${badgeTxt}`;
      posTips.push({
        tipKey,
        hexes,
        badge: badgeTxt,
        label: c.champion_name,
        text: summaryTxt,
      });
    }
    for (const tn of kbQuick?.traitNotes || []) {
      if (posTips.length >= 4) break;
      const hexes = parseHexCoordsFromText(`${tn.badge || ""} ${tn.text || ""}`);
      if (!hexes.length) continue;
      const tipKey = `expand-trait-${tn.id || tn.badge}`;
      if (seenTipKeys.has(tipKey)) continue;
      seenTipKeys.add(tipKey);
      posTips.push({
        tipKey,
        hexes,
        badge: tn.badge || hexes.map(hexIndexToCoord).slice(0, 3).join("/"),
        label: "",
        text: tn.text || "",
      });
    }

    const posTipsHtml = posTips.length
      ? `
        <div class="ta-expand-pos-tips" aria-label="Mẹo xếp vị trí trên bàn cờ 4x7">
          ${posTips
            .map((tip) => {
              const isLocked = Boolean(rowState.lockedTipKey && rowState.lockedTipKey === tip.tipKey);
              return `
                <div
                  class="kb-pos-tip-card${isLocked ? " is-active" : ""}"
                  data-hexes="${tip.hexes.join(",")}"
                  data-tip-key="${escapeHtml(tip.tipKey)}"
                  data-expand-comp-id="${escapeHtml(cid)}"
                  tabindex="0"
                  role="button"
                  aria-pressed="${isLocked ? "true" : "false"}"
                  aria-label="Mẹo xếp bài ${escapeHtml(tip.label || tip.badge)} — nhấn làm sáng ô trên bàn cờ"
                >
                  <span class="kb-hex-badge">${escapeHtml(tip.badge)}</span>
                  <span class="ta-expand-tip-text">${tip.label ? `<strong>${escapeHtml(tip.label)}:</strong> ` : ""}${escapeHtml(tip.text)}</span>
                </div>
              `;
            })
            .join("")}
        </div>
      `
      : "";

    const champPills = (kbQuick?.championCards || [])
      .filter((c) => !c.isEarlyOnly)
      .slice(0, 4)
      .map((c) => {
        const b = c.badges[0];
        const tagTxt = b ? b.text : c.avoidItems.length ? `Tránh ${c.avoidItems[0].name}` : "";
        const tagCls = b
          ? b.kind === "hex"
            ? "kb-hex-badge"
            : `kb-tip-badge kb-badge-${escapeHtml(b.kind)}`
          : "kb-tip-badge kb-badge-danger";
        return `
          <span
            class="ta-kb-pill"
            data-champ-id="${escapeHtml(c.champion_id)}"
            data-open-champ-modal="${escapeHtml(c.champion_id)}"
            tabindex="0"
            role="button"
            title="${escapeHtml(c.champion_name)}: ${escapeHtml(c.oneLiner)}"
            aria-label="Xem chi tiết tướng ${escapeHtml(c.champion_name)}"
          >
            ${renderKbIconImg({ id: c.champion_id, name: c.champion_name, cost: c.cost, icon_url: c.icon_url, online_icon_url: c.online_icon_url }, "champions", 20)}
            <strong>${escapeHtml(c.champion_name)}</strong>
            ${tagTxt ? `<span class="${tagCls}">${escapeHtml(tagTxt)}</span>` : ""}
          </span>
        `;
      })
      .join("");

    return `
      <div class="ta-expand-body" data-expand-body-comp="${escapeHtml(cid)}">
        <div class="ta-expand-board-col">
          <div class="ta-expand-board-toolbar">
            <div class="ta-expand-board-stages" role="tablist" aria-label="Chọn giai đoạn bàn cờ Đầu, Giữa hoặc Cuối trận">
              <button
                type="button"
                class="stage-tab-btn${stage === "early" ? " is-active" : ""}"
                role="tab"
                data-stage="early"
                data-expand-stage="early"
                data-expand-comp-id="${escapeHtml(cid)}"
                aria-selected="${stage === "early" ? "true" : "false"}"
              >
                Đầu
              </button>
              <button
                type="button"
                class="stage-tab-btn${stage === "mid" ? " is-active" : ""}"
                role="tab"
                data-stage="mid"
                data-expand-stage="mid"
                data-expand-comp-id="${escapeHtml(cid)}"
                aria-selected="${stage === "mid" ? "true" : "false"}"
              >
                Giữa
              </button>
              <button
                type="button"
                class="stage-tab-btn${stage === "final" ? " is-active" : ""}"
                role="tab"
                data-stage="final"
                data-expand-stage="final"
                data-expand-comp-id="${escapeHtml(cid)}"
                aria-selected="${stage === "final" ? "true" : "false"}"
              >
                Cuối
              </button>
            </div>
            <div class="ta-expand-board-actions">
              <button
                type="button"
                class="board-util-btn btn-mirror-board${mirrored ? " is-active" : ""}"
                data-expand-mirror="${escapeHtml(cid)}"
                aria-pressed="${mirrored ? "true" : "false"}"
                aria-label="Đảo cánh ngang trái phải bàn cờ ${escapeHtml(comp.name)}"
              >
                ⇄ Đảo cánh
              </button>
              <button
                type="button"
                class="board-util-btn btn-toggle-coords${showCoords ? " is-active" : ""}"
                data-expand-coords="${escapeHtml(cid)}"
                aria-pressed="${showCoords ? "true" : "false"}"
                aria-label="Hiện hoặc ẩn tọa độ A1 đến D7 trên bàn cờ"
              >
                Tọa độ
              </button>
              <button
                type="button"
                class="board-util-btn btn-toggle-names${showingNames ? " is-active" : ""}"
                data-expand-names="${escapeHtml(cid)}"
                aria-pressed="${showingNames ? "true" : "false"}"
                aria-label="Hiện hoặc ẩn tên tướng trên ô lục giác"
              >
                Hiện tên
              </button>
              <button
                type="button"
                class="board-util-btn btn-open-builder"
                data-expand-open-builder="${escapeHtml(cid)}"
                aria-label="Mở chính xác bàn cờ giai đoạn này trong Builder"
              >
                Mở Builder
              </button>
              <a
                href="${escapeHtml(routeHref(compRoute))}"
                data-route="${escapeHtml(compRoute)}"
                class="board-util-btn btn-expand-detail-link"
                aria-label="Mở trang hướng dẫn chi tiết ${escapeHtml(comp.name)}"
              >
                Chi tiết →
              </a>
            </div>
          </div>

          <div class="ta-expand-traits-bar" aria-label="Tộc hệ kích hoạt của bàn cờ giai đoạn đang xem">
            ${stageTraitsHtml || '<span class="panel-meta">Chưa có tộc/hệ kích hoạt.</span>'}
          </div>

          ${boardHtml}

          <div class="utility-coverage-rail" role="region" aria-label="Độ phủ hiệu ứng Giảm KP, Giảm Giáp, Giảm Hồi Máu và giá vàng">
            ${renderUtilityCoverageRailHtml(stageData.utility)}
          </div>
        </div>

        <div class="ta-expand-info-col">
          <div class="ta-expand-box ta-expand-aug-box">
            <h4 class="ta-expand-title">Lõi nâng cấp gợi ý</h4>
            ${buildCompAugmentChipsHtml(comp, 6)}
          </div>
          <div class="ta-expand-box ta-expand-plan-box">
            <h4 class="ta-expand-title">Điều kiện vào bài &amp; Xếp bài</h4>
            ${planLeadHtml}
            ${posTipsHtml}
            ${champPills ? `<div class="ta-kb-pills-row">${champPills}</div>` : ""}
          </div>
        </div>
      </div>
    `;
  }

  function renderTierList() {
    if (!dom.tierListContainer) return;
    syncBoardPreferenceButtons();

    if (state.isLoadingInitial) {
      dom.tierListContainer.innerHTML = Array.from({ length: 4 })
        .map(() => '<div class="skeleton-card" aria-hidden="true"></div>')
        .join("");
      if (dom.tierListCount) dom.tierListCount.textContent = "Đang tải…";
      return;
    }

    const allComps = (state.baseComps || []).map((c) => enrichCompClientFallback(c));
    const tierCounts = { all: allComps.length, S: 0, A: 0, B: 0, C: 0 };
    for (const c of allComps) {
      const t = normalizeCompTier(c.tier);
      if (t === "S+" || t === "S") tierCounts.S += 1;
      else if (tierCounts[t] !== undefined) tierCounts[t] += 1;
    }

    for (const btn of dom.tierFilterBtns) {
      const tf = btn.dataset.tierFilter || "all";
      const baseText = tf === "all" ? "Tất cả" : `${tf} Tier`;
      btn.textContent = `${baseText} (${tierCounts[tf] ?? 0})`;
      btn.setAttribute("aria-pressed", state.tierFilter === tf ? "true" : "false");
    }

    for (const btn of dom.playstyleFilterBtns) {
      const ps = btn.dataset.playstyle || "all";
      btn.setAttribute("aria-pressed", state.playstyleFilter === ps ? "true" : "false");
    }

    for (const btn of dom.tierDamageFilterBtns) {
      const dmg = btn.dataset.dmg || "all";
      btn.setAttribute("aria-pressed", state.tierDamageFilter === dmg ? "true" : "false");
    }

    const qNorm = normalizeText(state.tierSearch);
    const filtered = allComps.filter((comp) => {
      const t = normalizeCompTier(comp.tier);
      if (state.tierFilter !== "all") {
        if (state.tierFilter === "S") {
          if (t !== "S" && t !== "S+") return false;
        } else if (t !== state.tierFilter) {
          return false;
        }
      }

      const ps = inferCompPlaystyle(comp);
      if (state.playstyleFilter !== "all" && ps.key !== state.playstyleFilter) {
        return false;
      }

      if (state.tierDamageFilter !== "all") {
        const dpTag = String(comp.damage_profile?.tag || "hybrid").toLowerCase();
        if (dpTag !== state.tierDamageFilter) return false;
      }

      if (qNorm) {
        const champText = (comp.champions || [])
          .map((cid) => {
            const c = resolveChamp(cid);
            return c ? `${c.name_vi} ${c.name_en} ${c.name} ${c.id}` : cid;
          })
          .join(" ");
        const traitText = (comp.traits || []).map((tr) => `${tr.name} ${tr.id}`).join(" ");
        const dmgLabel = damageTypeMeta(comp.damage_profile?.tag || "hybrid").label;
        const hay = normalizeText(
          `${comp.name} ${comp.id} ${comp.playstyle || ps.label} ${comp.difficulty || ""} ${dmgLabel} ${champText} ${traitText}`
        );
        if (!hay.includes(qNorm)) return false;
      }
      return true;
    });

    if (dom.tierListCount) {
      dom.tierListCount.textContent = `Hiển thị ${filtered.length} / ${allComps.length} bài đấu`;
    }

    if (!filtered.length) {
      dom.tierListContainer.innerHTML = `
        <div class="empty-state">
          <span>Không tìm thấy bài đấu nào khớp bộ lọc Tier List hiện tại.</span>
          <button type="button" class="btn btn-sm" id="resetTierFiltersBtn" aria-label="Đặt lại toàn bộ bộ lọc Tier List">
            Đặt lại bộ lọc
          </button>
        </div>
      `;
      const resetBtn = document.getElementById("resetTierFiltersBtn");
      if (resetBtn) {
        resetBtn.addEventListener("click", () => {
          state.tierFilter = "all";
          state.playstyleFilter = "all";
          state.tierDamageFilter = "all";
          state.tierSearch = "";
          if (dom.tierSearch) dom.tierSearch.value = "";
          if (dom.clearTierSearchBtn) dom.clearTierSearchBtn.hidden = true;
          renderTierList();
        });
      }
      return;
    }

    const grouped = new Map();
    for (const tierKey of TIER_GROUP_ORDER) grouped.set(tierKey, []);
    for (const comp of filtered) {
      const t = normalizeCompTier(comp.tier);
      grouped.get(t).push(comp);
    }

    const fallbackPatch = getCurrentPatchLabel();
    const groupsHtml = [];

    const renderTierUnitTile = (cid, comp, starSet, starMap, coreMap) => {
      const champ = resolveChamp(cid);
      const resolvedId = champ?.id || cid;
      const cName = champ ? champDisplayName(champ) : cid;
      const cost = champ?.cost || 1;
      const cIcons = getEntityIcons(champ, "champions", cid);
      const cItems = coreMap[cid] || (champ && coreMap[champ.id]) || [];
      const roleTier = classifyRole(champ);
      const isTank = roleTier === 0;
      const isCarry = cItems.length >= 2 && !isTank;
      const isMainTank = cItems.length >= 2 && isTank;
      const showThreeStar = starSet.has(cid) || starSet.has(resolvedId);
      const unitStar = resolveUnitStarFromMap(starMap, cid, champ, showThreeStar ? 3 : 2);

      const itemImgs = cItems
        .slice(0, 3)
        .map((iid) => {
          const it = resolveItem(iid);
          const iName = it ? itemDisplayName(it) : iid;
          const iIcons = getEntityIcons(it, "items", iid);
          return `
            <img
              src="${escapeHtml(iIcons.src)}"
              alt="${escapeHtml(iName)}"
              title="${escapeHtml(iName)}"
              width="17"
              height="17"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(iIcons)}
            >
          `;
        })
        .join("");

      let roleBadgeHtml = "";
      if (champ?.is_unlockable) {
        roleBadgeHtml = '<span class="unit-unlock-badge" title="Tướng mở khóa">🔓</span>';
      } else if (isCarry) {
        roleBadgeHtml = '<span class="unit-role-badge--carry" title="Chủ lực chính">⚔</span>';
      } else if (isMainTank) {
        roleBadgeHtml = '<span class="unit-role-badge--tank" title="Chống chịu chính">🛡</span>';
      }

      return `
        <div
          class="ta-unit-tile${isCarry || isMainTank ? " is-carry" : ""}"
          data-champ-id="${escapeHtml(resolvedId)}"
          tabindex="0"
          role="button"
          aria-label="${escapeHtml(cName)} (${unitStar} sao, ${cost} vàng)${unitStar >= 3 ? ", Ưu tiên 3 sao" : ""} — nhấn xem chi tiết"
        >
          <div class="ta-unit-avatar-wrap ${costClass(cost)}" title="${escapeHtml(cName)} (${unitStar}★ · ${cost} vàng)">
            <img
              src="${escapeHtml(cIcons.src)}"
              alt="${escapeHtml(cName)}"
              width="48"
              height="48"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(cIcons)}
            >
            ${renderPortraitStarBadgeHtml(unitStar, { extraClass: "ta-carry-stars" })}
            ${roleBadgeHtml}
          </div>
          ${itemImgs ? `<div class="ta-unit-items">${itemImgs}</div>` : ""}
          <span class="ta-unit-name">${escapeHtml(cName)}</span>
        </div>
      `;
    };

    for (const tierKey of TIER_GROUP_ORDER) {
      const tierComps = sortCompsInTier(grouped.get(tierKey) || [], state.tierSort);
      if (!tierComps.length) continue;

      const meta = TIER_GROUP_META[tierKey] || TIER_GROUP_META.C;
      const rowsHtml = tierComps
        .map((comp) => {
          const ps = inferCompPlaystyle(comp);
          const compRoute = `/comp/${encodeURIComponent(comp.id)}`;
          const isExpanded = state.expandedTierCompIds.has(comp.id);
          const isPinned = state.pinnedCompId === comp.id;
          const coreMap = comp.core_items || {};
          const starSet = new Set(comp.star_targets || []);
          const starMap = computeCompStarLevelsClient(comp, "final");
          const sortedTraits = normalizeAndSortTraitSummaries(comp.traits || []);

          // Order units: carries/main tanks with most core items first, then star targets, then cost DESC
          const orderedChamps = (comp.champions || []).slice().sort((a, b) => {
            const ca = resolveChamp(a);
            const cb = resolveChamp(b);
            const itemsA = (coreMap[a] || (ca && coreMap[ca.id]) || []).length;
            const itemsB = (coreMap[b] || (cb && coreMap[cb.id]) || []).length;
            if (itemsB !== itemsA) return itemsB - itemsA;
            const starA = starSet.has(a) || (ca && starSet.has(ca.id)) ? 1 : 0;
            const starB = starSet.has(b) || (cb && starSet.has(cb.id)) ? 1 : 0;
            if (starB !== starA) return starB - starA;
            return (cb?.cost || 1) - (ca?.cost || 1);
          });

          // Split into Core vs Flex units cleanly (Core = carries + star targets + main synergy core; Flex = cap/flex slots)
          let coreUnits = orderedChamps;
          let flexUnits = [];
          if (orderedChamps.length >= 6) {
            const coreCount = Math.min(orderedChamps.length - 2, Math.max(5, Object.keys(coreMap).length + 2));
            if (coreCount < orderedChamps.length) {
              coreUnits = orderedChamps.slice(0, coreCount);
              flexUnits = orderedChamps.slice(coreCount);
            }
          }

          const coreUnitsHtml = coreUnits.map((cid) => renderTierUnitTile(cid, comp, starSet, starMap, coreMap)).join("");
          const flexUnitsHtml = flexUnits.map((cid) => renderTierUnitTile(cid, comp, starSet, starMap, coreMap)).join("");

          const rosterContentHtml = flexUnits.length
            ? `
              <div class="ta-roster-group">${coreUnitsHtml}</div>
              <div class="ta-roster-divider" aria-hidden="true"><span>Flex</span></div>
              <div class="ta-roster-group">${flexUnitsHtml}</div>
            `
            : `<div class="ta-roster-group">${coreUnitsHtml}</div>`;

          const traitsMiniHtml = sortedTraits
            .filter((tr) => tr.active_breakpoint != null || tr.style > 0)
            .slice(0, 4)
            .map((tr) => renderTraitChipHexHtml(tr, { compact: true }))
            .join("");

          const avgVal = Number(comp.avg_placement);
          const avgCls = Number.isFinite(avgVal) && avgVal <= 4.25 ? "ta-stat-v is-good" : "ta-stat-v";
          const diffLabel = comp.difficulty || "Trung bình";
          const diffCls =
            diffLabel === "Dễ" ? "diff-easy" : diffLabel === "Khó" ? "diff-hard" : "diff-med";

          const expandHtml = isExpanded ? renderTierExpandBodyHtml(comp) : "";

          return `
            <article class="ta-comp-row${isExpanded ? " is-expanded" : ""}" data-tier-comp-id="${escapeHtml(comp.id)}">
              <div class="ta-comp-row-main ta-comp-header--clickable">
                <div class="ta-row-identity">
                  <div class="ta-comp-title-line">
                    <span class="tier-badge ${tierClass(comp.tier)}">${escapeHtml(tierKey)}</span>
                    <a
                      href="${escapeHtml(routeHref(compRoute))}"
                      data-route="${escapeHtml(compRoute)}"
                      class="ta-comp-link"
                    >
                      ${escapeHtml(comp.name)}
                    </a>
                  </div>
                  <div class="ta-tags-row">
                    <span class="ta-playstyle-pill ${escapeHtml(ps.badgeCls)}">${escapeHtml(comp.playstyle || ps.label)}</span>
                    <span class="ta-difficulty-pill ${diffCls}">${escapeHtml(diffLabel)}</span>
                    ${renderDamagePillHtml(comp.damage_profile?.tag || "hybrid", { short: true })}
                    <span class="patch-pill">Patch ${escapeHtml(comp.patch || fallbackPatch)}</span>
                  </div>
                  ${renderDamageSplitBarHtml(comp.damage_profile, { showLegend: true })}
                  ${traitsMiniHtml ? `<div class="ta-traits-mini">${traitsMiniHtml}</div>` : ""}
                </div>

                <div class="ta-roster-strip" aria-label="Đội hình tướng và trang bị chuẩn của ${escapeHtml(comp.name)}">
                  ${rosterContentHtml}
                </div>

                <div class="ta-row-right">
                  <div class="ta-stats-grid" aria-label="Chỉ số đánh giá bài đấu">
                    <div class="ta-stat-item">
                      <span class="ta-stat-k">Hạng TB</span>
                      <span class="${avgCls}">${formatNumber(comp.avg_placement, 2)}</span>
                    </div>
                    <div class="ta-stat-item">
                      <span class="ta-stat-k">Top 4</span>
                      <span class="ta-stat-v">${formatPercent(comp.top4_rate, 1)}</span>
                    </div>
                    <div class="ta-stat-item">
                      <span class="ta-stat-k">Win</span>
                      <span class="ta-stat-v is-win">${formatPercent(comp.win_rate, 1)}</span>
                    </div>
                    <div class="ta-stat-item">
                      <span class="ta-stat-k">Chọn</span>
                      <span class="ta-stat-v">${formatPercent(comp.pick_rate, 1)}</span>
                    </div>
                  </div>
                  <div class="ta-row-actions">
                    <button
                      type="button"
                      class="btn btn-sm btn-team-code"
                      data-copy-team-code-comp="${escapeHtml(comp.id)}"
                      aria-label="Sao chép mã Team Planner đội hình ${escapeHtml(comp.name)} để dán thẳng vào game TFT"
                      title="Sao chép mã Team Planner (dán thẳng vào game ĐTCL)"
                    >
                      Chép mã
                    </button>
                    <button
                      type="button"
                      class="btn btn-sm btn-pin-comp${isPinned ? " is-active" : ""}"
                      data-pin-comp="${escapeHtml(comp.id)}"
                      aria-pressed="${isPinned ? "true" : "false"}"
                      aria-label="${isPinned ? "Bỏ ghim đội hình" : "Ghim đội hình để theo dõi"} ${escapeHtml(comp.name)}"
                      title="Ghim đội hình lên thanh theo dõi nhanh khi đang chơi"
                    >
                      ${isPinned ? "Đã ghim" : "Ghim"}
                    </button>
                    <button
                      type="button"
                      class="btn btn-sm"
                      data-expand-tier-comp="${escapeHtml(comp.id)}"
                      aria-expanded="${isExpanded ? "true" : "false"}"
                      aria-label="${isExpanded ? "Thu gọn tóm tắt nhanh" : "Xem nhanh cách đánh và lõi gợi ý"} ${escapeHtml(comp.name)}"
                    >
                      ${isExpanded ? "Thu gọn ▲" : "Xem nhanh ▼"}
                    </button>
                    <button
                      type="button"
                      class="btn btn-sm"
                      data-tier-preview-comp="${escapeHtml(comp.id)}"
                      aria-label="Mở bàn cờ 4x7 và lắp thử đội hình ${escapeHtml(comp.name)}"
                    >
                      Lắp thử
                    </button>
                    <a
                      href="${escapeHtml(routeHref(compRoute))}"
                      data-route="${escapeHtml(compRoute)}"
                      class="btn btn-sm btn-primary"
                      aria-label="Mở trang hướng dẫn chi tiết ${escapeHtml(comp.name)}"
                    >
                      Chi tiết →
                    </a>
                  </div>
                </div>
              </div>
              ${expandHtml}
            </article>
          `;
        })
        .join("");

      groupsHtml.push(`
        <section class="tier-group ${meta.cls}" aria-label="${escapeHtml(meta.title)}">
          <div class="tier-group-head">
            <div class="tier-group-head-left">
              <span class="tier-emblem ${meta.emblemCls}" aria-hidden="true">${escapeHtml(tierKey)}</span>
              <div class="tier-group-titles">
                <h3 class="tier-group-name">${escapeHtml(meta.title)}</h3>
                <p class="tier-group-desc">${escapeHtml(meta.desc)}</p>
              </div>
            </div>
            <span class="tier-group-count">${tierComps.length} bài đấu</span>
          </div>
          <div class="tier-group-rows">${rowsHtml}</div>
        </section>
      `);
    }

    dom.tierListContainer.innerHTML = groupsHtml.join("");
    for (const cid of state.expandedTierCompIds) {
      const rState = state.tierExpandBoardState.get(cid);
      if (rState?.lockedTraitId) {
        const bodyEl = dom.tierListContainer.querySelector(`.ta-expand-body[data-expand-body-comp="${CSS.escape ? CSS.escape(cid) : cid}"]`);
        if (bodyEl) applyTraitUnitHighlight(bodyEl, rState.lockedTraitId);
      }
    }
  }

  function getCompStageBoardData(comp, stage = "final", mirrored = false) {
    enrichCompClientFallback(comp);
    let slots = Array(BOARD_SIZE).fill(null);

    if (stage === "early" && comp.early_board && Object.keys(comp.early_board).length) {
      for (const [cidRaw, idxRaw] of Object.entries(comp.early_board)) {
        const ch = resolveChamp(cidRaw);
        const cid = ch ? ch.id : cidRaw;
        const idx = Number(idxRaw);
        if (Number.isInteger(idx) && idx >= 0 && idx < BOARD_SIZE && !slots[idx]) {
          slots[idx] = cid;
        }
      }
    } else if (stage === "mid" && comp.mid_board && Object.keys(comp.mid_board).length) {
      for (const [cidRaw, idxRaw] of Object.entries(comp.mid_board)) {
        const ch = resolveChamp(cidRaw);
        const cid = ch ? ch.id : cidRaw;
        const idx = Number(idxRaw);
        if (Number.isInteger(idx) && idx >= 0 && idx < BOARD_SIZE && !slots[idx]) {
          slots[idx] = cid;
        }
      }
    } else {
      slots = buildCompPreviewPositions(comp);
    }

    if (mirrored) {
      slots = mirrorSlotsArray(slots);
    }

    const champIds = Array.from(new Set(slots.filter(Boolean)));
    const coreMap = comp.core_items || {};
    const itemMap = new Map();
    const stageItems = [];

    for (const cid of champIds) {
      let cItems = coreMap[cid] || [];
      if (!cItems.length && stage !== "final" && Array.isArray(comp.item_holders)) {
        const holder = comp.item_holders.find((h) => (resolveChamp(h.early_champ)?.id || h.early_champ) === cid);
        if (holder && Array.isArray(holder.items)) {
          cItems = holder.items;
        }
      }
      if (cItems.length) {
        const sliced = cItems.slice(0, 3);
        itemMap.set(cid, sliced);
        stageItems.push(...sliced);
      }
    }

    const traits =
      stage === "final" && Array.isArray(comp.traits) && comp.traits.length
        ? normalizeAndSortTraitSummaries(comp.traits)
        : computeLocalTraits(champIds, false);

    const utility = computeUtilityCoverage(champIds, stageItems);
    const tpCode =
      stage === "final"
        ? buildTeamPlannerCode(comp.champions || champIds, comp.team_planner_code)
        : buildTeamPlannerCode(champIds);

    return { slots, champIds, itemMap, traits, utility, tpCode };
  }

  function renderStaticHexBoardHtml(comp, opts = {}) {
    const normalizedOpts = opts && opts.hexBadgeByChamp ? { kbData: opts } : (opts || {});
    const kbData = normalizedOpts.kbData || null;
    const stage = normalizedOpts.stage || "final";
    const mirrored = Boolean(normalizedOpts.mirrored);
    const showCoords = normalizedOpts.showCoords !== undefined ? Boolean(normalizedOpts.showCoords) : state.showHexCoords;
    const hideNames = normalizedOpts.hideNames !== undefined ? Boolean(normalizedOpts.hideNames) : state.hideUnitNames;
    const highlightedHexes = normalizedOpts.highlightedHexes instanceof Set ? normalizedOpts.highlightedHexes : null;
    const wrapClass = normalizedOpts.wrapClass || "comp-detail-hex-wrap";
    const stageData = normalizedOpts.stageData || getCompStageBoardData(comp, stage, mirrored);
    const { slots, itemMap } = stageData;
    const starSet = new Set(comp.star_targets || []);
    const starMap =
      normalizedOpts.starLevels && typeof normalizedOpts.starLevels === "object"
        ? normalizedOpts.starLevels
        : computeCompStarLevelsClient(comp, stage);
    const starReqSet = new Set(
      Array.isArray(normalizedOpts.starReqUnits)
        ? normalizedOpts.starReqUnits
        : Array.isArray(comp.star_requirement_units)
          ? comp.star_requirement_units
          : []
    );

    const rowsHtml = [];
    for (let r = 0; r < BOARD_ROWS; r += 1) {
      const rowRoleClass = r <= 1 ? "hex-cell--front" : "hex-cell--back";
      const rowCls = r % 2 === 1 ? "hex-row hex-row--offset" : "hex-row";
      const cellsHtml = [];
      for (let c = 0; c < BOARD_COLS; c += 1) {
        const idx = r * BOARD_COLS + c;
        const coord = hexIndexToCoord(idx);
        const cid = slots[idx];
        const champ = cid ? resolveChamp(cid) : null;
        const cellClasses = ["hex-cell", rowRoleClass];
        if (highlightedHexes && highlightedHexes.has(idx)) {
          cellClasses.push("hex-cell--highlight");
        }
        let inner = "";
        let overlayHtml = "";
        if (champ) {
          cellClasses.push("is-occupied", costClass(champ.cost));
          const name = champDisplayName(champ);
          const icons = getEntityIcons(champ, "champions", champ.id);
          const hexInfo = kbData?.hexBadgeByChamp?.get(champ.id) || null;
          const cItems = itemMap.get(champ.id) || [];
          const showThreeStar = stage !== "early" && (starSet.has(champ.id) || starSet.has(cid));
          const unitStar = resolveUnitStarFromMap(
            starMap,
            cid,
            champ,
            showThreeStar ? 3 : stage === "early" ? 1 : 2
          );
          const isStarReq = starReqSet.has(champ.id) || starReqSet.has(cid);
          const titleText = hexInfo
            ? `${name} (${unitStar}★ · ${champ.cost} vàng) · Ô ${coord} · Xếp ô: ${hexInfo.full}`
            : `${name} (${unitStar}★ · ${champ.cost} vàng) · Ô ${coord}`;
          const roleTier = classifyRole(champ);
          const isTank = roleTier === 0;
          const isCarry = cItems.length >= 2 && !isTank;
          const isMainTank = cItems.length >= 2 && isTank;

          inner = `
            <div
              class="static-hex-unit"
              data-champ-id="${escapeHtml(champ.id)}"
              data-open-champ-modal="${escapeHtml(champ.id)}"
              tabindex="0"
              role="button"
              title="${escapeHtml(titleText)}"
              aria-label="${escapeHtml(name)} (${unitStar} sao, ${champ.cost} vàng) tại ô ${coord} — nhấn xem chi tiết"
            >
              <img
                src="${escapeHtml(icons.src)}"
                alt="${escapeHtml(name)}"
                width="64"
                height="64"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(icons)}
              >
              <span class="hex-unit-name">${escapeHtml(name)}</span>
            </div>
          `;

          overlayHtml += renderHexStarBadgeHtml(unitStar, {
            isReq: isStarReq,
            title: isStarReq
              ? `${name} ${unitStar}★ — Đóng góp vào điều kiện cấp sao mở khóa`
              : `${name} — Mục tiêu ${unitStar} sao`,
            ariaLabel: `${name}: ${unitStar} sao`,
          });
          if (champ.is_unlockable) {
            overlayHtml += '<span class="hex-unit-role unit-unlock-badge" title="Tướng mở khóa">🔓</span>';
          } else if (isCarry) {
            overlayHtml += '<span class="hex-unit-role unit-role-badge--carry" title="Chủ lực">⚔</span>';
          } else if (isMainTank) {
            overlayHtml += '<span class="hex-unit-role unit-role-badge--tank" title="Chống chịu chính">🛡</span>';
          }
          if (cItems.length) {
            const itemsImgs = cItems
              .slice(0, 3)
              .map((iid) => {
                const it = resolveItem(iid);
                const iName = it ? itemDisplayName(it) : iid;
                const iIcons = getEntityIcons(it, "items", iid);
                return `<img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" title="${escapeHtml(iName)}" width="16" height="16" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>`;
              })
              .join("");
            overlayHtml += `<div class="hex-unit-items">${itemsImgs}</div>`;
          }
        }
        cellsHtml.push(`
          <div class="${cellClasses.join(" ")}" data-hex-index="${idx}" data-coord="${coord}"${champ ? ` data-champ-id="${escapeHtml(champ.id)}"` : ""}>
            <div class="hex-outer">
              <div class="hex-inner">${inner}</div>
            </div>
            <span class="hex-coord-label" aria-hidden="true">${coord}</span>
            ${overlayHtml}
          </div>
        `);
      }
      rowsHtml.push(`<div class="${rowCls}">${cellsHtml.join("")}</div>`);
    }

    const boardCls = [
      "hex-board",
      "comp-hex-board",
      showCoords ? "board-show-coords" : "",
      hideNames ? "hide-unit-names" : "",
    ]
      .filter(Boolean)
      .join(" ");

    return `<div class="${escapeHtml(wrapClass)}"><div class="${boardCls}" aria-label="Sơ đồ xếp vị trí 4x7 đề xuất cho ${escapeHtml(comp.name)}">${rowsHtml.join("")}</div></div>`;
  }

  function buildCompTempoSteps(comp, streakMode = "win") {
    const psNorm = normalizeText(comp.playstyle || "");
    const isReroll = streakMode === "reroll" || psNorm.includes("reroll");
    const isFast9 = psNorm.includes("fast 9");

    if (streakMode === "reroll") {
      const targetLvl = psNorm.includes("lv5") ? 5 : psNorm.includes("lv7") ? 7 : 6;
      return [
        { level: "Lv4", stage: "2-1", gold: "Không mua XP", note: "Giữ chuỗi thua/tích lợi tức sớm, nhặt tướng khung reroll.", isRoll: false },
        { level: "Lv5", stage: "3-1", gold: "50g+", note: targetLvl === 5 ? "Slow-roll >50g tìm chủ lực 1 vàng lên 3★." : "Tích đủ 50 vàng lợi tức, không xả sớm.", isRoll: targetLvl === 5 },
        { level: "Lv6", stage: "3-2", gold: "50g+", note: targetLvl === 6 ? "Slow-roll giữ >50g tìm chủ lực 2 vàng lên 3★!" : "Ổn định khung 2★ và tiếp tục giữ kinh tế.", isRoll: targetLvl === 6 },
        { level: "Lv7", stage: "4-1", gold: "30g–50g", note: targetLvl === 7 ? "Slow-roll chủ lực 3 vàng 3★, xả dứt điểm khi còn 2-3 con." : "Lên cấp kẹp thêm mốc tộc/hệ sau khi hoàn thành 3★.", isRoll: targetLvl === 7 },
        { level: "Lv8", stage: "5-1", gold: "20g+", note: "Hoàn thiện khung cuối trận & kẹp tướng 5 vàng tăng trần sức mạnh.", isRoll: false },
      ];
    }

    if (streakMode === "lose") {
      return [
        { level: "Lv4", stage: "2-3", gold: "10g–20g", note: "Đánh chuỗi thua 5 trận đầu, ưu tiên chọn mảnh đồ chuẩn ở vòng đi chợ 2-4.", isRoll: false },
        { level: "Lv5", stage: "2-7", gold: "30g+", note: "Giữ chuỗi thua sạch đến Người Đá, tích lợi tức tối đa.", isRoll: false },
        { level: "Lv6", stage: "3-2", gold: "50g", note: "Lên cấp 6 nhẹ nhàng, có thể roll 1-2 lượt giữ máu nếu lobby đánh mạnh.", isRoll: false },
        { level: "Lv7", stage: "3-5 / 4-1", gold: "40g+", note: "Lên cấp 7 bằng lượng vàng chuỗi thua vượt trội lobby.", isRoll: false },
        { level: "Lv8", stage: "4-1 / 4-2", gold: "Roll 30g+", note: "Roll sớm ở 4-1/4-2 tìm khung chủ lực 4 vàng 2★ để lật kèo!", isRoll: true },
        { level: "Lv9", stage: "5-5", gold: "20g+", note: "Tích lại kinh tế sau khi ổn định để lên 9 hoàn thiện bài.", isRoll: false },
      ];
    }

    if (Array.isArray(comp.level_up_plan) && comp.level_up_plan.length >= 3) {
      return comp.level_up_plan.map((step) => {
        const blob = normalizeText(`${step.level || ""} ${step.gold_plan || ""} ${step.notes || ""}`);
        const isRoll =
          blob.includes("roll") ||
          blob.includes("on dinh") ||
          (isFast9 && String(step.level || "").includes("9")) ||
          (!isFast9 && !isReroll && String(step.level || "").includes("8"));
        return {
          level: String(step.level || "").startsWith("Lv") ? step.level : `Lv${step.level}`,
          stage: step.stage || "—",
          gold: step.gold_plan || "50g+",
          note: step.notes || "Giữ nhịp độ lobby.",
          isRoll,
        };
      });
    }

    return [
      { level: "Lv4", stage: "2-1", gold: "4g–10g", note: "Lên cấp sớm ghép đồ giữ chuỗi thắng & máu cao.", isRoll: false },
      { level: "Lv5", stage: "2-5", gold: "10g+", note: "Kẹp thêm kích hệ phụ duy trì chuỗi thắng vòng 2.", isRoll: false },
      { level: "Lv6", stage: "3-2", gold: "30g+", note: "Lên 6 bổ sung chống chịu tuyến đầu, giữ lợi tức 30–50g.", isRoll: false },
      { level: "Lv7", stage: "3-5 / 4-1", gold: "50g+", note: "Tích tiền chuẩn bị xả ở vòng 4-2.", isRoll: false },
      { level: "Lv8", stage: "4-2", gold: "Roll 30g+", note: "Roll ổn định khung bài & chủ lực 4 vàng 2★!", isRoll: !isFast9 },
      { level: "Lv9", stage: "5-2", gold: "20g+", note: "Lên cấp 9 kẹp tướng 5 vàng chạm trần sức mạnh.", isRoll: isFast9 },
    ];
  }

  function renderCompDetailPage(compId) {
    if (!dom.compDetailContent) return;

    if (state.isLoadingInitial) {
      dom.compDetailContent.innerHTML = '<div class="skeleton-card" aria-hidden="true"></div>';
      return;
    }

    const rawComp = findCompById(compId);
    if (!rawComp) {
      if (dom.compBreadcrumbName) dom.compBreadcrumbName.textContent = "Không tìm thấy bài đấu";
      dom.compDetailContent.innerHTML = `
        <div class="empty-state">
          <span>Không tìm thấy bài đấu với đường dẫn "${escapeHtml(compId || "")}". Bài đấu có thể đã đổi tên ở phiên bản mới.</span>
          <a href="${escapeHtml(routeHref("/tier-list"))}" data-route="/tier-list" class="btn btn-sm btn-primary">
            ← Quay lại Tier List
          </a>
        </div>
      `;
      return;
    }

    const comp = enrichCompClientFallback(rawComp);
    const isNewComp = state.routeCompId !== comp.id;
    state.routeCompId = comp.id;
    if (isNewComp) {
      state.compDetailStage = "final";
      state.compDetailMirrored = false;
      state.compDetailLockedTipKey = null;
      state.compDetailHighlightedHexes.clear();
      const psLow = normalizeText(comp.playstyle || "");
      state.compDetailStreakMode = psLow.includes("reroll") ? "reroll" : "win";
    }

    updateDocumentTitle();
    if (dom.compBreadcrumbName) {
      dom.compBreadcrumbName.textContent = comp.name;
    }

    const playstyle = inferCompPlaystyle(comp);
    const compPatch = comp.patch || getCurrentPatchLabel();
    const tierKey = normalizeCompTier(comp.tier);
    const kbData = analyzeCompWithKb(comp);
    const isPinned = state.pinnedCompId === comp.id;
    const diffLabel = comp.difficulty || "Trung bình";
    const diffCls = diffLabel === "Dễ" ? "diff-easy" : diffLabel === "Khó" ? "diff-hard" : "diff-med";

    // Active stage board + dynamically recomputed sorted hex traits + live utility coverage!
    const activeStage = state.compDetailStage || "final";
    const isMirrored = Boolean(state.compDetailMirrored);
    const stageData = getCompStageBoardData(comp, activeStage, isMirrored);
    const stageTraitsHtml = stageData.traits.map((tr) => renderTraitChipHexHtml(tr, { compact: false })).join("");

    // Prep Module 1: When to Play
    const whenToPlayHtml = (comp.when_to_play || [])
      .map((line) => `<li class="prep-when-item">${escapeHtml(line)}</li>`)
      .join("");

    // Prep Module 2: Item Holders Transfer (Early -> Late Carry)
    const itemHoldersHtml = (comp.item_holders || []).length
      ? (comp.item_holders || [])
          .map((h) => {
            const earlyCh = resolveChamp(h.early_champ);
            const carryCh = resolveChamp(h.target_carry);
            const earlyId = earlyCh?.id || h.early_champ;
            const carryId = carryCh?.id || h.target_carry;
            const earlyName = earlyCh ? champDisplayName(earlyCh) : earlyId;
            const carryName = carryCh ? champDisplayName(carryCh) : carryId;
            const earlyIcons = getEntityIcons(earlyCh, "champions", earlyId);
            const carryIcons = getEntityIcons(carryCh, "champions", carryId);

            const itemsHtml = (h.items || [])
              .slice(0, 3)
              .map((iid) => {
                const it = resolveItem(iid);
                const iName = it ? itemDisplayName(it) : iid;
                const iIcons = getEntityIcons(it, "items", iid);
                return `<img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" title="${escapeHtml(iName)}" width="22" height="22" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>`;
              })
              .join("");

            return `
              <div class="transfer-row">
                <button type="button" class="transfer-unit ${costClass(earlyCh?.cost || 1)}" data-champ-id="${escapeHtml(earlyId)}" data-open-champ-modal="${escapeHtml(earlyId)}" aria-label="Tướng cầm đồ đầu trận: ${escapeHtml(earlyName)}">
                  <img src="${escapeHtml(earlyIcons.src)}" alt="${escapeHtml(earlyName)}" width="34" height="34" loading="lazy" draggable="false" ${onlineAttrs(earlyIcons)}>
                  <span>${escapeHtml(earlyName)}</span>
                </button>
                <span class="transfer-arrow" aria-hidden="true">→</span>
                <button type="button" class="transfer-unit ${costClass(carryCh?.cost || 4)}" data-champ-id="${escapeHtml(carryId)}" data-open-champ-modal="${escapeHtml(carryId)}" aria-label="Chủ lực cuối trận: ${escapeHtml(carryName)}">
                  <img src="${escapeHtml(carryIcons.src)}" alt="${escapeHtml(carryName)}" width="34" height="34" loading="lazy" draggable="false" ${onlineAttrs(carryIcons)}>
                  <span>${escapeHtml(carryName)}</span>
                </button>
                <div class="transfer-items">${itemsHtml}</div>
                ${h.note ? `<p class="transfer-note">${escapeHtml(h.note)}</p>` : ""}
              </div>
            `;
          })
          .join("")
      : '<span class="panel-meta">Linh hoạt ghép đồ giữ máu theo tướng 2★ ra sớm.</span>';

    // Prep Module 3: Carousel Component Priority Chain
    const carouselCounts = new Map();
    for (const items of Object.values(comp.core_items || {})) {
      for (const iid of items || []) {
        const it = resolveItem(iid);
        if (!it) continue;
        if (it.category === "component") {
          carouselCounts.set(it.id, (carouselCounts.get(it.id) || 0) + 1);
        } else if (Array.isArray(it.components)) {
          for (const cid of it.components) {
            const cObj = resolveItem(cid);
            const k = cObj?.id || cid;
            carouselCounts.set(k, (carouselCounts.get(k) || 0) + 1);
          }
        }
      }
    }
    const carouselHtml = (comp.carousel_priority || []).length
      ? (comp.carousel_priority || [])
          .slice(0, 5)
          .map((cid, idx) => {
            const it = resolveItem(cid);
            const iName = it ? itemDisplayName(it) : cid;
            const iIcons = getEntityIcons(it, "items", cid);
            const qty = carouselCounts.get(it?.id || cid) || 0;
            const arrow = idx > 0 ? '<span class="carousel-arrow" aria-hidden="true">›</span>' : "";
            return `
              ${arrow}
              <span class="carousel-item-chip" title="Ưu tiên #${idx + 1}: ${escapeHtml(iName)}">
                <img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" width="22" height="22" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>
                <span>${escapeHtml(iName)}</span>
                ${qty > 1 ? `<span class="carousel-qty">×${qty}</span>` : ""}
              </span>
            `;
          })
          .join("")
      : '<span class="panel-meta">Ưu tiên mảnh trang bị cho chủ lực chính.</span>';

    // Prep Module 4: Leveling & Roll Tempo Timeline + Streak Tabs
    const streakMode = state.compDetailStreakMode || "win";
    const tempoSteps = buildCompTempoSteps(comp, streakMode);
    const tempoStepsHtml = tempoSteps
      .map(
        (step) => `
          <div class="tempo-step${step.isRoll ? " tempo-step--roll" : ""}">
            <div class="tempo-step-head">
              <strong>${escapeHtml(step.level)}</strong>
              <span>${escapeHtml(step.stage)}</span>
            </div>
            <div class="tempo-step-gold">${escapeHtml(step.gold)}</div>
            <p class="tempo-step-note">${escapeHtml(step.note)}</p>
          </div>
        `
      )
      .join("");

    // Prep Module 5: Augment Priority 3-Pillar Formula
    const augFormulaHtml = (comp.augment_priority || ["Trang Bị", "Chiến Đấu", "Kinh Tế"])
      .map(
        (pillar, idx) =>
          `${idx > 0 ? '<span class="aug-pillar-arrow" aria-hidden="true">›</span>' : ""}<span class="aug-pillar">${escapeHtml(pillar)}</span>`
      )
      .join("");

    const compStarMap = computeCompStarLevelsClient(comp, "final");
    const coreEntries = Object.entries(comp.core_items || {});
    const coreItemsHtml = coreEntries.length
      ? coreEntries
          .map(([cid, itemIds]) => {
            const champ = resolveChamp(cid);
            const canonId = champ ? champ.id : cid;
            const cName = champ ? champDisplayName(champ) : cid;
            const cIcons = getEntityIcons(champ, "champions", cid);
            const cStar = resolveUnitStarFromMap(compStarMap, cid, champ, 2);
            const cProf = kbData?.profileByChamp?.get(canonId) || null;
            const itemsListHtml = (itemIds || [])
              .map((iid) => {
                const it = resolveItem(iid);
                const iName = it ? itemDisplayName(it) : iid;
                const iIcons = getEntityIcons(it, "items", iid);
                const recipesHtml = (it?.components || [])
                  .slice(0, 2)
                  .map((compRef) => {
                    const compIt = resolveItem(compRef);
                    const compName = compIt ? itemDisplayName(compIt) : compRef;
                    const compIcons = getEntityIcons(compIt, "items", compRef);
                    return `
                      <img
                        class="core-item-recipe-icon"
                        src="${escapeHtml(compIcons.src)}"
                        alt="${escapeHtml(compName)}"
                        title="Mảnh ghép: ${escapeHtml(compName)}"
                        width="16"
                        height="16"
                        loading="lazy"
                        draggable="false"
                        ${onlineAttrs(compIcons)}
                      >
                    `;
                  })
                  .join("");
                const itemDesc = it?.desc_vi || it?.desc || it?.desc_en || "";
                return `
                  <div class="core-item-row" title="${escapeHtml(iName)}${itemDesc ? " — " + escapeHtml(itemDesc) : ""}">
                    <img
                      src="${escapeHtml(iIcons.src)}"
                      alt="${escapeHtml(iName)}"
                      width="22"
                      height="22"
                      loading="lazy"
                      draggable="false"
                      ${onlineAttrs(iIcons)}
                    >
                    <span>${escapeHtml(iName)}</span>
                    ${recipesHtml ? `<span class="core-item-recipes">${recipesHtml}</span>` : ""}
                  </div>
                `;
              })
              .join("");

            const headTagHtml = cProf?.hexHint
              ? `<span class="kb-hex-badge" title="Xếp ô: ${escapeHtml(cProf.hexHint)}">${escapeHtml(cProf.shortHexBadge || cProf.hexHint)}</span>`
              : cProf?.tankStatus === "trap"
                ? `<span class="kb-tip-badge kb-badge-warning">${escapeHtml(cProf.badges[0]?.text || "Bẫy Tank")}</span>`
                : "";

            const inlineAvoidHtml = cProf?.avoidItems?.length
              ? `
                <div class="core-avoid-strip">
                  <span class="kb-avoid-label">Tránh:</span>
                  ${cProf.avoidItems
                    .slice(0, 3)
                    .map(
                      (it) =>
                        `<span class="kb-avoid-chip" title="Tránh ghép ${escapeHtml(it.name)}">${renderKbIconImg(it, "items", 16)}<span>${escapeHtml(it.name)}</span></span>`
                    )
                    .join("")}
                </div>
              `
              : "";

            return `
              <div class="core-item-champ" data-champ-id="${escapeHtml(canonId)}">
                <button type="button" class="core-item-champ-head" data-champ-id="${escapeHtml(canonId)}" data-open-champ-modal="${escapeHtml(canonId)}" aria-label="Xem chi tiết tướng ${escapeHtml(cName)} (${cStar} sao)">
                  <img
                    class="${costClass(champ?.cost || 1)}"
                    src="${escapeHtml(cIcons.src)}"
                    alt="${escapeHtml(cName)}"
                    width="32"
                    height="32"
                    loading="lazy"
                    draggable="false"
                    ${onlineAttrs(cIcons)}
                  >
                  <strong>${escapeHtml(cName)}</strong>
                  ${renderInlineStarPillHtml(cStar)}
                  ${headTagHtml}
                </button>
                <div class="core-item-list">${itemsListHtml || '<span class="panel-meta">Linh hoạt</span>'}</div>
                ${inlineAvoidHtml}
              </div>
            `;
          })
          .join("")
      : '<span class="panel-meta">Không có ràng buộc trang bị cố định.</span>';
    const relatedComps = sortCompsInTier(
      (state.baseComps || []).filter((other) => other.id !== comp.id && normalizeCompTier(other.tier) === tierKey),
      "rating"
    ).slice(0, 6);

    const relatedHtml = relatedComps.length
      ? `
        <section class="comp-detail-card" aria-label="Các đội hình cùng bậc Tier">
          <h3 class="modal-section-title">Bài đấu khác cùng bậc ${escapeHtml(tierKey)} Tier</h3>
          <div class="related-comps-grid">
            ${relatedComps
              .map((other) => {
                const rPath = `/comp/${encodeURIComponent(other.id)}`;
                return `
                  <a href="${escapeHtml(routeHref(rPath))}" data-route="${escapeHtml(rPath)}" class="related-comp-link">
                    <span>${escapeHtml(other.name)}</span>
                    <span class="panel-meta">TB ${formatNumber(other.avg_placement, 2)}</span>
                  </a>
                `;
              })
              .join("")}
          </div>
        </section>
      `
      : "";

    const finalTpCode = buildTeamPlannerCode(comp.champions || [], comp.team_planner_code);
    if (dom.compCopyTeamCodeBtn) {
      dom.compCopyTeamCodeBtn.disabled = !finalTpCode;
      dom.compCopyTeamCodeBtn.dataset.copyTeamCodeRaw = finalTpCode;
      dom.compCopyTeamCodeBtn.dataset.copyTeamLabel = comp.name;
    }

    const showingNames = !state.hideUnitNames;

    dom.compDetailContent.innerHTML = `
      <div class="comp-detail-hero">
        <div class="comp-detail-hero-left">
          <span class="tier-emblem ${tierClass(comp.tier)}">${escapeHtml(tierKey)}</span>
          <div>
            <h2 class="comp-detail-title">${escapeHtml(comp.name)}</h2>
            <div class="comp-detail-meta">
              <span class="ta-playstyle-pill ${escapeHtml(playstyle.badgeCls)}">${escapeHtml(comp.playstyle || playstyle.label)}</span>
              <span class="ta-difficulty-pill ${diffCls}">${escapeHtml(diffLabel)}</span>
              ${renderDamagePillHtml(comp.damage_profile?.tag || "hybrid")}
              <span class="patch-pill">Patch ${escapeHtml(compPatch)}</span>
              <button
                type="button"
                class="btn btn-sm btn-pin-comp${isPinned ? " is-active" : ""}"
                data-pin-comp="${escapeHtml(comp.id)}"
                aria-pressed="${isPinned ? "true" : "false"}"
                aria-label="${isPinned ? "Bỏ ghim bài đấu" : "Ghim bài đấu này lên thanh theo dõi nhanh"}"
              >
                ${isPinned ? "Đã ghim" : "Ghim bài"}
              </button>
            </div>
            ${renderDamageSplitBarHtml(comp.damage_profile, { showLegend: true })}
          </div>
        </div>
        <div class="comp-detail-stats-bar">
          <div class="comp-stats">
            <div class="stat-cell"><span class="stat-label">Hạng TB</span><span class="stat-value">${formatNumber(comp.avg_placement, 2)}</span></div>
            <div class="stat-cell"><span class="stat-label">Top 4</span><span class="stat-value">${formatPercent(comp.top4_rate, 1)}</span></div>
            <div class="stat-cell"><span class="stat-label">Win Rate</span><span class="stat-value is-winrate">${formatPercent(comp.win_rate, 1)}</span></div>
            <div class="stat-cell"><span class="stat-label">Tỷ lệ chọn</span><span class="stat-value">${formatPercent(comp.pick_rate, 2)}</span></div>
          </div>
          ${
            finalTpCode
              ? `
                <div class="team-code-banner" role="region" aria-label="Mã đội hình dán trực tiếp vào Team Planner trong game TFT">
                  <div class="team-code-banner-left">
                    <span class="team-code-label">Mã Team Planner (dán thẳng vào game TFT):</span>
                    <code class="team-code-value">${escapeHtml(finalTpCode)}</code>
                  </div>
                  <button
                    type="button"
                    class="btn btn-sm btn-team-code"
                    data-copy-team-code-raw="${escapeHtml(finalTpCode)}"
                    data-copy-team-label="${escapeHtml(comp.name)}"
                    aria-label="Sao chép mã Team Planner ${escapeHtml(comp.name)}"
                  >
                    Chép mã
                  </button>
                </div>
              `
              : ""
          }
        </div>
      </div>

      <div class="comp-detail-grid">
        <div class="comp-detail-col">
          <section class="comp-detail-card" id="compDetailBoardCard" aria-label="Sơ đồ xếp vị trí đội hình 4x7 theo giai đoạn">
            <div class="board-prep-toolbar">
              <div class="board-prep-stages" role="tablist" aria-label="Chọn giai đoạn bàn cờ Đầu, Giữa hoặc Cuối game">
                <button
                  type="button"
                  class="stage-tab-btn${activeStage === "early" ? " is-active" : ""}"
                  role="tab"
                  data-stage="early"
                  aria-selected="${activeStage === "early" ? "true" : "false"}"
                >
                  Đầu game (Lv4-5)
                </button>
                <button
                  type="button"
                  class="stage-tab-btn${activeStage === "mid" ? " is-active" : ""}"
                  role="tab"
                  data-stage="mid"
                  aria-selected="${activeStage === "mid" ? "true" : "false"}"
                >
                  Giữa game (Lv6-7)
                </button>
                <button
                  type="button"
                  class="stage-tab-btn${activeStage === "final" ? " is-active" : ""}"
                  role="tab"
                  data-stage="final"
                  aria-selected="${activeStage === "final" ? "true" : "false"}"
                >
                  Cuối game (Lv8-9)
                </button>
              </div>
              <div class="board-prep-actions">
                <button
                  type="button"
                  class="board-util-btn btn-mirror-board${isMirrored ? " is-active" : ""}"
                  data-comp-mirror-board
                  aria-pressed="${isMirrored ? "true" : "false"}"
                  aria-label="Đảo cánh ngang trái phải sơ đồ xếp bài"
                >
                  ⇄ Đảo cánh
                </button>
                <button
                  type="button"
                  class="board-util-btn btn-toggle-coords${state.showHexCoords ? " is-active" : ""}"
                  data-comp-toggle-coords
                  aria-pressed="${state.showHexCoords ? "true" : "false"}"
                  aria-label="Hiện hoặc ẩn nhãn tọa độ A1 đến D7 trên bàn cờ"
                >
                  Tọa độ A1-D7
                </button>
                <button
                  type="button"
                  class="board-util-btn btn-toggle-names${showingNames ? " is-active" : ""}"
                  data-comp-toggle-names
                  aria-pressed="${showingNames ? "true" : "false"}"
                  aria-label="Hiện hoặc ẩn tên tướng trên ô lục giác"
                >
                  Hiện tên
                </button>
                <button
                  type="button"
                  class="board-util-btn btn-open-builder"
                  data-comp-open-builder
                  aria-label="Mở chính xác bàn cờ giai đoạn này trong Builder"
                >
                  Mở Builder
                </button>
                <button
                  type="button"
                  class="board-util-btn btn-copy-code"
                  data-copy-team-code-raw="${escapeHtml(stageData.tpCode)}"
                  data-copy-team-label="${escapeHtml(comp.name)}"
                  aria-label="Chép mã Team Planner của giai đoạn đang xem"
                >
                  Chép mã
                </button>
              </div>
            </div>

            <div class="comp-stage-traits-bar" aria-label="Tộc hệ kích hoạt của bàn cờ giai đoạn đang xem">
              ${stageTraitsHtml || '<span class="panel-meta">Chưa có tộc/hệ kích hoạt.</span>'}
            </div>

            ${renderStaticHexBoardHtml(comp, {
              stage: activeStage,
              mirrored: isMirrored,
              showCoords: state.showHexCoords,
              hideNames: state.hideUnitNames,
              highlightedHexes: state.compDetailHighlightedHexes,
              stageData,
              kbData,
            })}

            <div class="utility-coverage-rail" role="region" aria-label="Độ phủ hiệu ứng Giảm KP, Giảm Giáp, Giảm Hồi Máu và tổng giá vàng">
              ${renderUtilityCoverageRailHtml(stageData.utility)}
            </div>
          </section>

          <section class="comp-detail-card" aria-label="Lộ trình lên cấp và Roll theo nhịp độ">
            <div class="prep-section-head">
              <h3 class="modal-section-title">Lộ trình Lên cấp &amp; Roll</h3>
              <div class="tempo-streak-tabs" role="tablist" aria-label="Chọn kịch bản chuỗi thắng, chuỗi thua hoặc Reroll">
                <button type="button" class="chip-btn" data-streak-mode="win" role="tab" aria-selected="${streakMode === "win" ? "true" : "false"}" aria-pressed="${streakMode === "win" ? "true" : "false"}">Chuỗi Thắng</button>
                <button type="button" class="chip-btn" data-streak-mode="lose" role="tab" aria-selected="${streakMode === "lose" ? "true" : "false"}" aria-pressed="${streakMode === "lose" ? "true" : "false"}">Chuỗi Thua</button>
                <button type="button" class="chip-btn" data-streak-mode="reroll" role="tab" aria-selected="${streakMode === "reroll" ? "true" : "false"}" aria-pressed="${streakMode === "reroll" ? "true" : "false"}">Reroll</button>
              </div>
            </div>
            <div class="prep-tempo-timeline">${tempoStepsHtml}</div>
          </section>
        </div>

        <div class="comp-detail-col">
          <section class="comp-detail-card" aria-label="Điều kiện vào bài và cách giữ máu đầu trận">
            <h3 class="modal-section-title">Điều kiện vào bài (When to Play)</h3>
            <ul class="prep-when-to-play">${whenToPlayHtml}</ul>
            ${comp.early_game ? `<p class="prep-early-summary">${escapeHtml(comp.early_game)}</p>` : ""}
          </section>

          <section class="comp-detail-card" aria-label="Chuyển đồ từ tướng đầu trận sang chủ lực cuối trận">
            <h3 class="modal-section-title">Chuyển đồ Đầu → Cuối game</h3>
            <div class="prep-item-transfer">${itemHoldersHtml}</div>
          </section>

          <section class="comp-detail-card" aria-label="Ưu tiên nhặt mảnh trang bị vòng đi chợ">
            <h3 class="modal-section-title">Ưu tiên Vòng Đi Chợ (Carousel)</h3>
            <div class="prep-carousel-prio">${carouselHtml}</div>
          </section>

          <section class="comp-detail-card" aria-label="Trang bị chuẩn và công thức ghép theo tướng">
            <h3 class="modal-section-title">Trang bị cốt lõi (Core Items)</h3>
            <div class="core-items-grid">${coreItemsHtml}</div>
          </section>

          <section class="comp-detail-card" aria-label="Công thức ưu tiên và lõi nâng cấp đề xuất">
            <h3 class="modal-section-title">Công thức Lõi Nâng Cấp</h3>
            <div class="prep-aug-formula" aria-label="Thứ tự ưu tiên nhóm lõi nâng cấp">${augFormulaHtml}</div>
            ${buildCompAugmentChipsHtml(comp, 16)}
          </section>
        </div>
      </div>

      ${renderCompKbSectionHtml(comp, kbData)}

      ${relatedHtml}
    `;

    if (state.lockedTraitId) {
      applyTraitUnitHighlight(dom.panels.panelCompDetail, state.lockedTraitId);
    }
  }

  function renderCompKbSectionHtml(comp, precomputedKbData = null) {
    const kbData = precomputedKbData || analyzeCompWithKb(comp);
    if (!kbData) return "";

    const arch = kbData.archetype;
    const archSummaryHtml = arch?.win_condition
      ? `
        <div class="kb-arch-compact">
          <span class="kb-tip-badge kb-badge-info">${escapeHtml(arch.name)}</span>
          <span class="kb-arch-win-inline"><strong>Điều kiện thắng:</strong> ${escapeHtml(arch.win_condition)}</span>
        </div>
      `
      : "";

    const champCardsHtml = kbData.championCards.length
      ? `
        <div class="kb-champ-notes-grid">
          ${kbData.championCards
            .map((c, idx) => {
              const cardCls =
                c.tankStatus === "trap"
                  ? "is-trap"
                  : c.tankStatus === "top_flex"
                    ? "is-flex"
                    : c.badges.some((b) => b.kind === "hex")
                      ? "is-hex"
                      : "is-synergy";
              const champImg = renderKbIconImg(
                { id: c.champion_id, name: c.champion_name, cost: c.cost, icon_url: c.icon_url, online_icon_url: c.online_icon_url },
                "champions",
                28
              );
              const badgesHtml = (c.badges || [])
                .map(
                  (b) =>
                    `<span class="${b.kind === "hex" ? "kb-hex-badge" : `kb-tip-badge kb-badge-${escapeHtml(b.kind)}`}">${escapeHtml(b.text)}</span>`
                )
                .join("");

              const avoidRowHtml =
                !c.isCore && c.avoidItems.length
                  ? `
                    <div class="kb-avoid-row is-tight">
                      <span class="kb-avoid-label">Tránh:</span>
                      ${c.avoidItems
                        .slice(0, 3)
                        .map(
                          (it) =>
                            `<span class="kb-avoid-chip" title="Tránh ghép ${escapeHtml(it.name)}">${renderKbIconImg(it, "items", 16)}<span>${escapeHtml(it.name)}</span></span>`
                        )
                        .join("")}
                    </div>
                  `
                  : "";

              const specialRowHtml = c.specialItems.length
                ? `
                  <div class="kb-special-items-row">
                    <span class="kb-alt-label">Hợp Tạo Tác / Ấn:</span>
                    ${c.specialItems
                      .slice(0, 5)
                      .map((it) => renderKbIconImg(it, "items", 20))
                      .join("")}
                  </div>
                `
                : "";

              const bulletText = (c.bullets || []).map((bl) => `${bl.label || ""} ${bl.text || ""}`).join(" ");
              const hexes = parseHexCoordsFromText(`${c.hexHint || ""} ${bulletText}`);
              const tipKey = `champ-note-${c.champion_id || idx}`;
              const hasHexes = hexes.length > 0;
              const isLocked = hasHexes && state.compDetailLockedTipKey === tipKey;

              const bulletsInnerHtml = c.bullets.length
                ? `
                  <ul class="kb-champ-bullets">
                    ${c.bullets
                      .map(
                        (bl) =>
                          `<li>${c.bullets.length > 1 ? `<strong>${escapeHtml(bl.label)}:</strong> ` : ""}${escapeHtml(bl.text)}</li>`
                      )
                      .join("")}
                  </ul>
                `
                : "";

              const bulletsHtml = bulletsInnerHtml
                ? hasHexes
                  ? `
                    <div
                      class="kb-pos-tip-card${isLocked ? " is-active" : ""}"
                      data-hexes="${hexes.join(",")}"
                      data-tip-key="${escapeHtml(tipKey)}"
                      tabindex="0"
                      role="button"
                      aria-pressed="${isLocked ? "true" : "false"}"
                      aria-label="Mẹo xếp bài ${escapeHtml(c.champion_name)} — nhấn để làm sáng ô trên bàn cờ"
                    >
                      ${bulletsInnerHtml}
                    </div>
                  `
                  : bulletsInnerHtml
                : "";

              return `
                <article class="kb-champ-note-card ${cardCls}" data-champ-id="${escapeHtml(c.champion_id)}">
                  <div
                    class="kb-champ-note-head"
                    data-champ-id="${escapeHtml(c.champion_id)}"
                    data-open-champ-modal="${escapeHtml(c.champion_id)}"
                    tabindex="0"
                    role="button"
                    aria-label="Xem chi tiết tướng ${escapeHtml(c.champion_name)}"
                    style="cursor:pointer;"
                  >
                    ${champImg}
                    <div class="kb-champ-note-title">
                      <div class="kb-champ-name-row">
                        <strong>${escapeHtml(c.champion_name)}</strong>
                        ${c.isEarlyOnly ? '<span class="kb-early-tag">Đầu trận</span>' : ""}
                      </div>
                      ${badgesHtml ? `<div class="kb-champ-badges">${badgesHtml}</div>` : ""}
                    </div>
                  </div>
                  ${avoidRowHtml}
                  ${specialRowHtml}
                  ${bulletsHtml}
                </article>
              `;
            })
            .join("")}
        </div>
      `
      : "";

    const traitNotesHtml = kbData.traitNotes.length
      ? `
        <div class="kb-trait-notes-list">
          ${kbData.traitNotes
            .map((tn, idx) => {
              const hexes = parseHexCoordsFromText(`${tn.badge || ""} ${tn.text || ""}`);
              const tipKey = tn.id || `trait-note-${idx}`;
              const hasHexes = hexes.length > 0;
              const isLocked = hasHexes && state.compDetailLockedTipKey === tipKey;
              return `
                <div
                  class="kb-trait-note-row is-${escapeHtml(tn.severity)}${hasHexes ? " kb-pos-tip-card" : ""}${isLocked ? " is-active" : ""}"
                  ${hasHexes ? `data-hexes="${hexes.join(",")}" data-tip-key="${escapeHtml(tipKey)}" tabindex="0" role="button" aria-pressed="${isLocked ? "true" : "false"}" aria-label="Mẹo vị trí ${escapeHtml(tn.badge)} — nhấn để làm sáng ô trên bàn cờ"` : ""}
                >
                  <span class="${tn.severity === "hex" ? "kb-hex-badge" : `kb-tip-badge kb-badge-${escapeHtml(tn.severity)}`}">${escapeHtml(tn.badge)}</span>
                  ${renderKbIconsStrip(tn.icons, 18, 3)}
                  <span>${escapeHtml(tn.text)}</span>
                </div>
              `;
            })
            .join("")}
        </div>
      `
      : "";

    const flexStripHtml = kbData.suggestedFlexTanks.length
      ? `
        <div class="kb-flex-strip${kbData.hasTrapTank ? " is-warn" : ""}">
          <span class="kb-flex-strip-label">${kbData.hasTrapTank ? "Nên kẹp cùng Tank Flex:" : "Tank Flex có thể kẹp thêm:"}</span>
          <div class="kb-flex-strip-pills">
            ${kbData.suggestedFlexTanks
              .map(
                (t) => `
                  <span class="kb-flex-champ-pill" data-champ-id="${escapeHtml(t.id)}" tabindex="0" role="button" title="${escapeHtml(t.name)} — ${escapeHtml(t.note)}" aria-label="Xem chi tiết ${escapeHtml(t.name)}">
                    ${renderKbIconImg(t, "champions", 20)}
                    <span>${escapeHtml(t.name)}</span>
                  </span>
                `
              )
              .join("")}
          </div>
        </div>
      `
      : "";

    const counterAccordionHtml = kbData.counterRules.length
      ? `
        <details class="kb-counter-accordion">
          <summary class="kb-counter-summary">
            <span class="kb-counter-summary-left">
              <span class="kb-counter-caret" aria-hidden="true">▸</span>
              <strong>Khắc chế cuối trận (${kbData.counterRules.length} tình huống)</strong>
              ${
                kbData.counterHintTag
                  ? `<span class="kb-tip-badge kb-badge-warning">${escapeHtml(kbData.counterHintTag)}</span>`
                  : ""
              }
            </span>
            <span class="kb-counter-summary-icons">
              ${buildKbIconsFromRefs(["DA_Viego19", "DA_Locke19", "DA_Draven19", "DA_Syndra19"], [], [], [], 4)
                .map((ic) => renderKbIconImg(ic, "champions", 18))
                .join("")}
            </span>
          </summary>
          <div class="kb-counter-grid">
            ${kbData.counterRules
              .map((c, idx) => {
                const hexes = parseHexCoordsFromText(`${c.against || ""} ${c.tip || ""}`);
                const tipKey = c.id || `counter-rule-${idx}`;
                const hasHexes = hexes.length > 0;
                const isLocked = hasHexes && state.compDetailLockedTipKey === tipKey;
                return `
                  <div
                    class="kb-counter-card${hasHexes ? " kb-pos-tip-card" : ""}${isLocked ? " is-active" : ""}"
                    ${hasHexes ? `data-hexes="${hexes.join(",")}" data-tip-key="${escapeHtml(tipKey)}" tabindex="0" role="button" aria-pressed="${isLocked ? "true" : "false"}" aria-label="Mẹo khắc chế ${escapeHtml(c.against)} — nhấn để làm sáng ô trên bàn cờ"` : ""}
                  >
                    <div class="kb-rule-head">
                      ${renderKbIconsStrip(c.icons, 18, 3, c)}
                      <strong>vs ${escapeHtml(c.against)}</strong>
                    </div>
                    <p class="kb-rule-tip">${escapeHtml(c.tip)}</p>
                  </div>
                `;
              })
              .join("")}
          </div>
        </details>
      `
      : "";

    return `
      <section class="comp-detail-card comp-kb-section is-compact" aria-label="Mẹo xếp bài và cơ chế theo từng tướng">
        <div class="kb-section-header">
          <h3 class="modal-section-title">Mẹo Theo Từng Tướng &amp; Vận Hành</h3>
          <span class="patch-pill">${escapeHtml(state.knowledgeBase?.set_name_vi || "Mùa 19")}</span>
        </div>
        ${archSummaryHtml}
        ${champCardsHtml}
        ${traitNotesHtml}
        ${flexStripHtml}
        ${counterAccordionHtml}
      </section>
    `;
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
      const compAugById = new Map();
      const compAugMap = new Map();
      for (const rawAug of comp.augments_suggested) {
        const resolved = resolveAugment(rawAug);
        const displayLabel = resolved ? augmentDisplayName(resolved) : rawAug;
        if (resolved && resolved.id) {
          compAugById.set(resolved.id, displayLabel);
        }
        compAugMap.set(normalizeText(rawAug), displayLabel);
        compAugMap.set(normalizeText(displayLabel), displayLabel);
      }
      for (const [normAug, displayAug] of ownedAugMap.entries()) {
        const ownedObj = resolveAugment(displayAug);
        if (ownedObj && ownedObj.id && compAugById.has(ownedObj.id)) {
          const hit = compAugById.get(ownedObj.id);
          if (!matchedAugments.includes(hit)) matchedAugments.push(hit);
        } else if (compAugMap.has(normAug)) {
          const hit = compAugMap.get(normAug);
          if (!matchedAugments.includes(hit)) matchedAugments.push(hit);
        } else if (normAug.length >= 4) {
          for (const [cand, label] of compAugMap.entries()) {
            if (cand.length >= 4 && (normAug.includes(cand) || cand.includes(normAug))) {
              if (!matchedAugments.includes(label)) matchedAugments.push(label);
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
    const effectiveItems = getEffectiveOwnedItemList();
    const activeTraits = uniqueBoardIds.length || effectiveItems.length > 0 ? computeLocalTraits(uniqueBoardIds, true) : [];

    const ownedItemCounts = new Map();
    const ownedItemNames = new Map();
    for (const ref of effectiveItems) {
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
      patch: getCurrentPatchLabel(),
      level: state.level,
      board_count: slotIds.length,
      over_level_limit: slotIds.length > state.level,
      active_traits: activeTraits,
      total_candidates: scored.length,
      results: filtered,
      kb_board_insights: analyzeBoardWithKb(uniqueBoardIds, effectiveItems, Array.from(state.ownedAugments || []), activeTraits),
    };
  }

  async function loadStaticDataBundle(cacheBust = false) {
    const suffix = cacheBust ? `?v=${Date.now()}` : "";
    const [champions, traits, items, compsRaw, augments, healthRaw, pbeChangesRaw, knowledgeBaseRaw, unlockCatalogRaw] = await Promise.all([
      fetchJson(dataUrl(`data/champions.json${suffix}`)),
      fetchJson(dataUrl(`data/traits.json${suffix}`)),
      fetchJson(dataUrl(`data/items.json${suffix}`)),
      fetchJson(dataUrl(`data/comps.json${suffix}`)),
      fetchJson(dataUrl(`data/augments.json${suffix}`)).catch(() => []),
      fetchJson(dataUrl(`data/health.json${suffix}`)).catch(() => null),
      fetchJson(dataUrl(`data/pbe_changes.json${suffix}`)).catch(() => null),
      fetchJson(dataUrl(`data/knowledge_base.json${suffix}`)).catch(() => null),
      fetchJson(dataUrl(`data/unlocks.json${suffix}`)).catch(() => null),
    ]);

    const compsList = Array.isArray(compsRaw) ? compsRaw : Array.isArray(compsRaw?.comps) ? compsRaw.comps : [];
    const patch =
      healthRaw?.patch ||
      pbeChangesRaw?.live_patch ||
      (!Array.isArray(compsRaw) && compsRaw?.patch) ||
      "Set 19";
    const updatedAt =
      healthRaw?.synced_at ||
      healthRaw?.updated_at ||
      (!Array.isArray(compsRaw) && compsRaw?.updated_at) ||
      pbeChangesRaw?.updated_at ||
      "";
    const sources =
      (healthRaw && healthRaw.sources) ||
      (!Array.isArray(compsRaw) && compsRaw?.sources) ||
      {};

    const health =
      healthRaw && typeof healthRaw === "object"
        ? { ...healthRaw, patch: healthRaw.patch || patch, sources: healthRaw.sources || sources }
        : {
            ok: Boolean(Array.isArray(champions) && champions.length && compsList.length),
            set: (!Array.isArray(compsRaw) && compsRaw?.set) || 19,
            set_name: (!Array.isArray(compsRaw) && compsRaw?.set_name) || "Prismatic Tour",
            patch,
            live_version: pbeChangesRaw?.live_version || "",
            pbe_version: pbeChangesRaw?.pbe_version || "",
            ddragon_version: pbeChangesRaw?.ddragon_version || "",
            ddragon_prev_version: pbeChangesRaw?.ddragon_prev_version || "",
            synced_at: updatedAt,
            updated_at: updatedAt,
            cache_ttl_seconds: 10800,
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

    return {
      health,
      champions,
      traits,
      items,
      comps: compsList,
      augments,
      pbeChanges: pbeChangesRaw,
      knowledgeBase: knowledgeBaseRaw,
      unlockCatalog: unlockCatalogRaw,
    };
  }

  // Browser Direct Online 1:1 Sync & Diff Engine (GitHub Pages / Static Mode)
  const BROWSER_ROLE_LABELS = {
    DA_Role_MagicTank: "Magic Tank",
    DA_Role_AttackTank: "Attack Tank",
    DA_Role_MagicTank_Manaless: "Magic Tank",
    DA_Role_AttackTank_Manaless: "Attack Tank",
    DA_Role_MagicCaster: "Magic Caster",
    DA_Role_AttackCaster: "Attack Caster",
    DA_Role_AttackFighter: "Attack Fighter",
    DA_Role_MagicFighter: "Magic Fighter",
    DA_Role_AttackMarksman: "Attack Marksman",
    DA_Role_MagicMarksman: "Magic Marksman",
    DA_Role_AttackAssassin: "Attack Assassin",
    DA_Role_MagicAssassin: "Magic Assassin",
    DA_Role_MagicSpecialist: "Magic Specialist",
    DA_Role_HybridSpecialist_Ammo: "Hybrid Specialist",
    DA_Role_AttackSpecialist_Ammo: "Attack Specialist",
    DA_Role_AttackSpecialist_Time: "Attack Specialist",
  };

  function buildBrowserRichSpellText(raw, curveValues, attrValues) {
    if (!raw) return "";
    const lookup = new Map();
    const ingest = (obj) => {
      if (!obj || typeof obj !== "object") return;
      for (const [k, v] of Object.entries(obj)) {
        if (typeof v === "number" && Number.isFinite(v)) {
          lookup.set(k.toLowerCase(), v);
        } else if (Array.isArray(v) && v.length && typeof v[0] === "number") {
          lookup.set(k.toLowerCase(), v);
        }
      }
    };
    ingest(curveValues);
    ingest(attrValues);

    const fmtNum = (val, mult = 1) => {
      const scaled = val * mult;
      const rounded = Math.round(scaled * 100) / 100;
      return Number.isInteger(rounded) ? String(rounded) : String(rounded);
    };
    const fmtVal = (val, mult = 1) => {
      if (Array.isArray(val)) {
        const sliced = val.slice(0, 3).map((x) => fmtNum(Number(x) || 0, mult));
        return sliced.every((s) => s === sliced[0]) ? sliced[0] : sliced.join("/");
      }
      return fmtNum(Number(val) || 0, mult);
    };

    const tagMap = [
      [/<(?:physicalDamage|scaleAD|attackDamage)\b[^>]*>([\s\S]*?)<\/(?:physicalDamage|scaleAD|attackDamage)>/gi, "[ad]$1[/ad]"],
      [/<(?:magicDamage|scaleAP|abilityPower)\b[^>]*>([\s\S]*?)<\/(?:magicDamage|scaleAP|abilityPower)>/gi, "[ap]$1[/ap]"],
      [/<(?:trueDamage)\b[^>]*>([\s\S]*?)<\/(?:trueDamage)>/gi, "[true]$1[/true]"],
      [/<(?:scaleHealth|healing|heal)\b[^>]*>([\s\S]*?)<\/(?:scaleHealth|healing|heal)>/gi, "[hp]$1[/hp]"],
      [/<(?:shield)\b[^>]*>([\s\S]*?)<\/(?:shield)>/gi, "[shield]$1[/shield]"],
      [/<(?:scaleArmor)\b[^>]*>([\s\S]*?)<\/(?:scaleArmor)>/gi, "[armor]$1[/armor]"],
      [/<(?:scaleMR)\b[^>]*>([\s\S]*?)<\/(?:scaleMR)>/gi, "[mr]$1[/mr]"],
      [/<(?:scaleAS|attackSpeed)\b[^>]*>([\s\S]*?)<\/(?:scaleAS|attackSpeed)>/gi, "[as]$1[/as]"],
      [/<(?:tftkeyword|keyword|status)\b[^>]*>([\s\S]*?)<\/(?:tftkeyword|keyword|status)>/gi, "[kw]$1[/kw]"],
    ];

    let text = String(raw).replace(/<br\s*\/?>/gi, " · ");
    for (let pass = 0; pass < 2; pass += 1) {
      for (const [re, rep] of tagMap) {
        text = text.replace(re, rep);
      }
    }
    text = text.replace(/<[^>]+>/g, " ");
    text = text.replace(/%i:[^%]+%/g, "");
    text = text.replace(/@([A-Za-z0-9_.-]+)(?:\*([0-9.]+))?@/g, (m, key, multStr) => {
      const hit = lookup.get(String(key).toLowerCase());
      if (hit === undefined) return "";
      const mult = multStr ? Number(multStr) || 1 : 1;
      return fmtVal(hit, mult);
    });
    text = text.replace(/\{[^}]+\}/g, "");
    return text
      .replace(/\s*·\s*·\s*/g, " · ")
      .replace(/\s+/g, " ")
      .replace(/^·\s*|\s*·$/g, "")
      .trim();
  }

  function cleanBrowserTftText(raw, curveValues, attrValues, opts = {}) {
    if (!raw) return "";
    const preserveNewlines = Boolean(opts && opts.preserveNewlines);
    const lookup = new Map();
    const ingest = (obj) => {
      if (!obj || typeof obj !== "object") return;
      for (const [k, v] of Object.entries(obj)) {
        if (typeof v === "number" && Number.isFinite(v)) {
          lookup.set(k.toLowerCase(), v);
        } else if (Array.isArray(v) && v.length && typeof v[0] === "number") {
          lookup.set(k.toLowerCase(), v);
        }
      }
    };
    ingest(curveValues);
    ingest(attrValues);

    const fmtNum = (val, mult = 1) => {
      const scaled = val * mult;
      const rounded = Math.round(scaled * 100) / 100;
      return Number.isInteger(rounded) ? String(rounded) : String(rounded);
    };

    const fmtVal = (val, mult = 1) => {
      if (Array.isArray(val)) {
        const sliced = val.slice(0, 3).map((x) => fmtNum(Number(x) || 0, mult));
        return sliced.every((s) => s === sliced[0]) ? sliced[0] : sliced.join("/");
      }
      return fmtNum(Number(val) || 0, mult);
    };

    let text = String(raw).replace(/\u00a0/g, " ");
    if (preserveNewlines) {
      text = text
        .replace(/<br\s*\/?>\s*<br\s*\/?>/gi, "\n\n")
        .replace(/<br\s*\/?>/gi, "\n")
        .replace(/<[^>]+>/g, "")
        .replace(/%i:[^%]+%/g, "");
    } else {
      text = text
        .replace(/<br\s*\/?>/gi, " · ")
        .replace(/<[^>]+>/g, " ")
        .replace(/%i:[^%]+%/g, "");
    }

    text = text.replace(/@([A-Za-z0-9_.-]+)(?:\*([0-9.]+))?@/g, (m, key, multStr) => {
      const hit = lookup.get(String(key).toLowerCase());
      if (hit === undefined) return "";
      const mult = multStr ? Number(multStr) || 1 : 1;
      return fmtVal(hit, mult);
    });

    text = text.replace(/\{[^}]+\}/g, "");
    if (preserveNewlines) {
      return normalizeAugmentPlainText(text);
    }
    return text
      .replace(/\s*·\s*·\s*/g, " · ")
      .replace(/\s+/g, " ")
      .replace(/^·\s*|\s*·$/g, "")
      .trim();
  }

  function classifyBrowserItem(id, nameEn, tags, components) {
    const lowId = String(id || "").toLowerCase();
    const lowName = String(nameEn || "").toLowerCase();
    const tagSet = new Set((tags || []).map((t) => String(t).toLowerCase()));
    if (lowId.includes("emblem") || lowName.includes("emblem")) return "emblem";
    if (lowId.includes("artifact") || lowId.includes("ornn") || tagSet.has("artifact")) return "artifact";
    if (
      (!components || components.length === 0) &&
      (tagSet.has("component") ||
        /bfsword|recurvebow|needlesslylargerod|tearofthegoddess|chainvest|negatroncloak|giantsbelt|sparringgloves|spatula|fryingpan/.test(
          lowId
        ))
    ) {
      return "component";
    }
    return "craftable";
  }

  function buildBrowserCatalogFromRemote(ddBundle, mtEn, mtVi, ddVer, env = "live") {
    const ddBase = `https://ddragon.leagueoflegends.com/cdn/${encodeURIComponent(ddVer)}`;
    const release = String(mtEn?._metadata?.release || mtVi?._metadata?.release || "");
    const { version, patch } = parseReleaseVersion(release);

    const ddChampEn = ddBundle.champEn?.data || {};
    const ddChampVi = ddBundle.champVi?.data || {};
    const ddTraitEn = ddBundle.traitEn?.data || {};
    const ddTraitVi = ddBundle.traitVi?.data || {};
    const ddItemEn = ddBundle.itemEn?.data || {};
    const ddItemVi = ddBundle.itemVi?.data || {};
    const ddAugEn = ddBundle.augEn?.data || {};
    const ddAugVi = ddBundle.augVi?.data || {};

    const mtUnitsEn = new Map((mtEn?.units || []).filter((u) => u?.apiName).map((u) => [u.apiName, u]));
    const mtUnitsVi = new Map((mtVi?.units || []).filter((u) => u?.apiName).map((u) => [u.apiName, u]));
    const mtTraitsEn = new Map((mtEn?.traits || []).filter((t) => t?.apiName).map((t) => [t.apiName, t]));
    const mtTraitsVi = new Map((mtVi?.traits || []).filter((t) => t?.apiName).map((t) => [t.apiName, t]));
    const mtItemsEn = new Map((mtEn?.items || []).filter((i) => i?.apiName).map((i) => [i.apiName, i]));
    const mtItemsVi = new Map((mtVi?.items || []).filter((i) => i?.apiName).map((i) => [i.apiName, i]));

    // 1. Traits (capture CDragon effects[].style -> canonical 1..5, keeping baseline lower style on duplicate minUnits)
    const traitIds = Array.from(new Set([...Object.keys(ddTraitEn), ...mtTraitsEn.keys()])).sort();
    const traitsById = new Map();
    const traits = [];
    for (const tid of traitIds) {
      const dEn = ddTraitEn[tid] || {};
      const dVi = ddTraitVi[tid] || {};
      const mEn = mtTraitsEn.get(tid) || {};
      const mVi = mtTraitsVi.get(tid) || {};
      const nameEn = String(dEn.name || mEn.name || tid).trim();
      const nameVi = String(dVi.name || mVi.name || nameEn).trim();
      const bpSet = new Set();
      const bpStyles = {};
      for (const eff of mEn.effects || []) {
        const minU = Number(eff?.minUnits || 0);
        if (!Number.isFinite(minU) || minU <= 0) continue;
        bpSet.add(minU);
        const mapped = mapCDragonTraitStyle(eff?.style);
        if (mapped > 0) {
          const key = String(minU);
          if (bpStyles[key] === undefined) bpStyles[key] = mapped;
          else bpStyles[key] = Math.min(bpStyles[key], mapped);
        }
      }
      let bps = Array.from(bpSet).sort((a, b) => a - b);
      if (!bps.length && tid === "DA_OceanSong19") bps = [3, 5, 7];
      const descVi = cleanBrowserTftText(mVi.desc || "", mVi.curveValues, null);
      const descEn = cleanBrowserTftText(mEn.desc || "", mEn.curveValues, null);
      const sid = safeAssetId(tid);
      const imgFull = dEn.image?.full || "";
      const onlineUrl =
        buildMetaTftCdnUrl("traits", tid) ||
        (imgFull ? `${ddBase}/img/tft-trait/${encodeURIComponent(imgFull)}` : "");
      const obj = enrichTraitClientFallback({
        id: tid,
        name: nameVi,
        name_en: nameEn,
        name_vi: nameVi,
        breakpoints: bps,
        breakpoint_styles: bpStyles,
        is_unique: bps.length === 1 && bps[0] === 1 && (bpStyles["1"] === 5 || !bpStyles["1"]),
        icon_url: `./static/assets/traits/${sid}.webp`,
        online_icon_url: onlineUrl,
        description: descVi || descEn,
        description_vi: descVi,
        description_en: descEn,
      });
      traitsById.set(tid, obj);
      traits.push(obj);
    }

    // 2. Champions (shop units + DDragon Set 19 champions)
    const champIdSet = new Set(Object.keys(ddChampEn));
    for (const [cid, u] of mtUnitsEn.entries()) {
      if (u.shopUnit === true) champIdSet.add(cid);
    }
    const champIds = Array.from(champIdSet);

    const enNameCounts = new Map();
    const viNameCounts = new Map();
    for (const cid of champIds) {
      const enN = String(ddChampEn[cid]?.name || mtUnitsEn.get(cid)?.name || cid).trim();
      const viN = String(ddChampVi[cid]?.name || mtUnitsVi.get(cid)?.name || enN).trim();
      enNameCounts.set(enN, (enNameCounts.get(enN) || 0) + 1);
      viNameCounts.set(viN, (viNameCounts.get(viN) || 0) + 1);
    }

    const champions = [];
    for (const cid of champIds) {
      const dEn = ddChampEn[cid] || {};
      const dVi = ddChampVi[cid] || {};
      const mEn = mtUnitsEn.get(cid) || {};
      const mVi = mtUnitsVi.get(cid) || {};
      let nameEn = String(dEn.name || mEn.name || cid).trim();
      let nameVi = String(dVi.name || mVi.name || nameEn).trim();
      const unitTraitIds = (mEn.traitApiNames || []).filter((tid) => traitsById.has(tid));
      const primaryTrait = unitTraitIds.length ? traitsById.get(unitTraitIds[0]) : null;
      if ((enNameCounts.get(nameEn) || 0) > 1 && primaryTrait) {
        nameEn = `${nameEn} (${primaryTrait.name_en})`;
      }
      if ((viNameCounts.get(nameVi) || 0) > 1 && primaryTrait) {
        nameVi = `${nameVi} (${primaryTrait.name_vi})`;
      }

      const st = mEn.stats || {};
      const manaMax = typeof st.mana === "number" && st.mana > 0 ? Math.round(st.mana) : null;
      const manaStart = manaMax !== null && typeof st.initialMana === "number" ? Math.round(st.initialMana) : null;
      const abVi = mVi.ability || {};
      const abEn = mEn.ability || {};
      const skillName = String(abVi.name || abEn.name || nameVi).trim();
      const rawAbilityDesc = abVi.desc || abEn.desc || "";
      const curveVals = mVi.curveValues || mEn.curveValues;
      const attrVals = abVi.attributeValues || abEn.attributeValues;
      const skillDesc = cleanBrowserTftText(rawAbilityDesc, curveVals, attrVals);
      const skillDescRich = buildBrowserRichSpellText(rawAbilityDesc, curveVals, attrVals);
      const existingTp = state.champById.get(cid)?.team_planner_code || "";
      const tpCode = normalizeTeamPlannerHexClient(
        mEn.teamPlannerCode || mVi.teamPlannerCode || dEn.teamPlannerCode || existingTp
      );

      const sid = safeAssetId(cid);
      const imgFile = dEn.image?.icon || dEn.image?.full || "";
      const onlineUrl = imgFile
        ? `${ddBase}/img/tft-champion/${encodeURIComponent(imgFile)}`
        : buildMetaTftCdnUrl("champions", cid);

      champions.push(
        enrichChampionClientFallback({
          id: cid,
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          cost: Number(mEn.cost || dEn.cost || 1),
          traits: unitTraitIds,
          trait_names: unitTraitIds.map((tid) => traitsById.get(tid).name),
          icon_url: `./static/assets/champions/${sid}.webp`,
          online_icon_url: onlineUrl,
          role: BROWSER_ROLE_LABELS[mEn.role] || String(mEn.role || "carry"),
          range: typeof st.range === "number" && st.range > 0 ? Math.round(st.range) : 1,
          team_planner_code: tpCode,
          stats: {
            hp: st.hp ?? null,
            armor: st.armor ?? null,
            magicResist: st.magicResist ?? null,
            damage: st.damage ?? null,
            attackSpeed: st.attackSpeed ?? null,
            mana: st.mana ?? null,
            initialMana: st.initialMana ?? null,
            range: st.range ?? null,
            critChance: st.critChance ?? 0.25,
            critMultiplier: st.critMultiplier ?? 1.4,
            ap: 100,
          },
          skill: {
            name: skillName,
            desc: skillDesc,
            desc_rich: skillDescRich,
            mana_start: manaStart,
            mana_max: manaMax,
          },
          is_unlockable: Boolean(mEn.unlock),
        })
      );
    }
    champions.sort((a, b) => a.cost - b.cost || a.name.localeCompare(b.name, "vi"));

    // 3. Items
    const itemIds = Array.from(new Set([...Object.keys(ddItemEn), ...mtItemsEn.keys()])).sort();
    const items = [];
    for (const iid of itemIds) {
      const dEn = ddItemEn[iid] || {};
      const dVi = ddItemVi[iid] || {};
      const mEn = mtItemsEn.get(iid) || {};
      const mVi = mtItemsVi.get(iid) || {};
      const nameEn = String(dEn.name || mEn.name || iid).trim();
      const nameVi = String(dVi.name || mVi.name || nameEn).trim();
      const components = Array.isArray(mEn.composition) ? mEn.composition.map(String) : [];
      const tags = Array.isArray(mEn.tags) ? mEn.tags.map(String) : [];
      const descVi = cleanBrowserTftText(mVi.desc || "", mVi.curveValues, mVi.attributeValues);
      const descEn = cleanBrowserTftText(mEn.desc || "", mEn.curveValues, mEn.attributeValues);
      const sid = safeAssetId(iid);
      const imgFull = dEn.image?.full || "";
      const onlineUrl = imgFull
        ? `${ddBase}/img/tft-item/${encodeURIComponent(imgFull)}`
        : buildMetaTftCdnUrl("items", iid);
      items.push({
        id: iid,
        name: nameVi,
        name_en: nameEn,
        name_vi: nameVi,
        icon_url: `./static/assets/items/${sid}.webp`,
        online_icon_url: onlineUrl,
        components,
        desc: descVi || descEn,
        desc_vi: descVi,
        desc_en: descEn,
        category: classifyBrowserItem(iid, nameEn, tags, components),
      });
    }

    // 4. Augments (DDragon + MetaTFT union, preserving rarity & rounds)
    const mtAugViByKey = new Map();
    for (const a of mtVi?.augments || []) {
      if (!a?.apiName) continue;
      const tier = normalizeAugmentTier(a.rarity);
      mtAugViByKey.set(`${a.apiName}::${tier}`, a);
      if (!mtAugViByKey.has(a.apiName)) mtAugViByKey.set(a.apiName, a);
    }

    const augOut = [];
    const seenAugKeys = new Set();
    for (const mEn of mtEn?.augments || []) {
      const aid = mEn?.apiName;
      if (!aid) continue;
      const tier = normalizeAugmentTier(mEn.rarity);
      const key = `${aid}::${tier}`;
      if (seenAugKeys.has(key)) continue;
      seenAugKeys.add(key);

      const mVi = mtAugViByKey.get(key) || mtAugViByKey.get(aid) || {};
      const dEn = ddAugEn[aid] || {};
      const dVi = ddAugVi[aid] || {};
      const nameEn = String(mEn.name || dEn.name || aid).trim();
      const nameVi = String(mVi.name || dVi.name || nameEn).trim();
      const rawDescVi = env === "live" ? dVi.description || mVi.desc || "" : mVi.desc || dVi.description || "";
      const rawDescEn = env === "live" ? dEn.description || mEn.desc || "" : mEn.desc || dEn.description || "";
      const descVi = cleanBrowserTftText(rawDescVi, mVi.curveValues, null, { preserveNewlines: true });
      const descEn = cleanBrowserTftText(rawDescEn, mEn.curveValues, null, { preserveNewlines: true });
      const descPlain = descVi || descEn;
      const descRich = formatAugmentDescRichJs(descPlain);
      const sid = safeAssetId(aid);
      const imgFull = dEn.image?.full || "";
      const onlineUrl = imgFull
        ? `${ddBase}/img/tft-augment/${encodeURIComponent(imgFull)}`
        : buildMetaTftCdnUrl("augments", aid);
      const aliases = [];
      if (aid === "DA_BundleOShrooms") {
        aliases.push("Bundle O Shrooms Gold", "Bundle O Shrooms Silver");
      }
      if (tier && nameEn) aliases.push(`${nameEn} ${tier}`);
      augOut.push({
        id: aid,
        name: nameVi,
        name_en: nameEn,
        name_vi: nameVi,
        tier,
        desc: descPlain,
        desc_vi: descVi,
        desc_en: descEn,
        desc_rich: descRich,
        rounds: Array.isArray(mEn.rounds) ? mEn.rounds.map(String) : [],
        icon_url: `./static/assets/augments/${sid}.webp`,
        online_icon_url: onlineUrl,
        aliases,
      });
    }

    // Include any DDragon-only augments
    for (const [aid, dEn] of Object.entries(ddAugEn)) {
      const hasAny = augOut.some((x) => x.id === aid);
      if (hasAny) continue;
      const dVi = ddAugVi[aid] || {};
      const nameEn = String(dEn.name || aid).trim();
      const nameVi = String(dVi.name || nameEn).trim();
      const descVi = cleanBrowserTftText(dVi.description || "", null, null, { preserveNewlines: true });
      const descEn = cleanBrowserTftText(dEn.description || "", null, null, { preserveNewlines: true });
      const descPlain = descVi || descEn;
      const descRich = formatAugmentDescRichJs(descPlain);
      const sid = safeAssetId(aid);
      const imgFull = dEn.image?.full || "";
      const onlineUrl = imgFull
        ? `${ddBase}/img/tft-augment/${encodeURIComponent(imgFull)}`
        : buildMetaTftCdnUrl("augments", aid);
      augOut.push({
        id: aid,
        name: nameVi,
        name_en: nameEn,
        name_vi: nameVi,
        tier: "",
        desc: descPlain,
        desc_vi: descVi,
        desc_en: descEn,
        desc_rich: descRich,
        rounds: [],
        icon_url: `./static/assets/augments/${sid}.webp`,
        online_icon_url: onlineUrl,
        aliases: [],
      });
    }

    return {
      env,
      set: 19,
      set_name: "Prismatic Tour",
      patch: patch || getCurrentPatchLabel(),
      version: version || patch || "",
      release,
      ddragon_version: ddVer,
      updated_at: new Date().toISOString(),
      counts: {
        champions: champions.length,
        traits: traits.length,
        items: items.length,
        augments: augOut.length,
      },
      champions,
      traits,
      items,
      augments: augOut,
    };
  }

  function inferChangeTypeFromDiffs(diffs, defaultType = "adjusted") {
    let buffs = 0;
    let nerfs = 0;
    for (const d of diffs) {
      if (d.direction === "buff") buffs += 1;
      else if (d.direction === "nerf") nerfs += 1;
    }
    if (buffs > 0 && nerfs === 0) return "buffed";
    if (nerfs > 0 && buffs === 0) return "nerfed";
    return defaultType;
  }

  function formatDiffVal(v) {
    if (v === null || v === undefined) return "—";
    if (Array.isArray(v)) {
      return v.map((x) => (typeof x === "number" ? String(Math.round(x * 100) / 100) : String(x))).join(" / ");
    }
    if (typeof v === "number") return String(Math.round(v * 100) / 100);
    return String(v);
  }

  function computeBrowserPbeDiff(liveEn, liveVi, pbeEn, pbeVi, liveCatalog, pbeCatalog) {
    const liveRel = String(liveEn?._metadata?.release || "");
    const pbeRel = String(pbeEn?._metadata?.release || "");
    const liveVer = parseReleaseVersion(liveRel).version || liveCatalog?.version || "";
    const pbeVer = parseReleaseVersion(pbeRel).version || pbeCatalog?.version || "";

    const liveChampMap = new Map((liveCatalog?.champions || []).map((c) => [c.id, c]));
    const pbeChampMap = new Map((pbeCatalog?.champions || []).map((c) => [c.id, c]));
    const liveTraitMap = new Map((liveCatalog?.traits || []).map((t) => [t.id, t]));
    const pbeTraitMap = new Map((pbeCatalog?.traits || []).map((t) => [t.id, t]));
    const liveItemMap = new Map((liveCatalog?.items || []).map((i) => [i.id, i]));
    const pbeItemMap = new Map((pbeCatalog?.items || []).map((i) => [i.id, i]));
    const liveAugMap = new Map((liveCatalog?.augments || []).map((a) => [a.id, a]));
    const pbeAugMap = new Map((pbeCatalog?.augments || []).map((a) => [a.id, a]));

    const result = {
      live_version: liveVer,
      pbe_version: pbeVer,
      live_release: liveRel,
      pbe_release: pbeRel,
      champions: [],
      traits: [],
      items: [],
      artifacts: [],
      augments: [],
      summary: { champions: 0, traits: 0, items: 0, artifacts: 0, augments: 0, total: 0 },
    };

    const STAT_FIELDS = [
      ["hp", "Máu cơ bản", false],
      ["damage", "Sát thương vật lý", false],
      ["attackSpeed", "Tốc độ đánh", false],
      ["armor", "Giáp", false],
      ["magicResist", "Kháng phép", false],
      ["mana", "Mana tối đa", true],
      ["initialMana", "Mana khởi đầu", false],
      ["range", "Tầm đánh", false],
    ];

    // 1. Units (shop units & catalog units)
    const mtLiveU = new Map((liveEn?.units || []).filter((u) => u?.apiName).map((u) => [u.apiName, u]));
    const mtPbeU = new Map((pbeEn?.units || []).filter((u) => u?.apiName).map((u) => [u.apiName, u]));
    const mtLiveUVi = new Map((liveVi?.units || []).filter((u) => u?.apiName).map((u) => [u.apiName, u]));
    const mtPbeUVi = new Map((pbeVi?.units || []).filter((u) => u?.apiName).map((u) => [u.apiName, u]));
    const allUnitIds = Array.from(new Set([...mtLiveU.keys(), ...mtPbeU.keys()])).filter((id) => {
      const a = mtLiveU.get(id);
      const b = mtPbeU.get(id);
      return a?.shopUnit === true || b?.shopUnit === true || liveChampMap.has(id) || pbeChampMap.has(id);
    });

    for (const cid of allUnitIds) {
      const a = mtLiveU.get(cid);
      const b = mtPbeU.get(cid);
      const meta = pbeChampMap.get(cid) || liveChampMap.get(cid);
      const nameVi = meta?.name_vi || mtPbeUVi.get(cid)?.name || mtLiveUVi.get(cid)?.name || cid;
      const nameEn = meta?.name_en || b?.name || a?.name || cid;
      const iconUrl = meta?.icon_url || `./static/assets/champions/${safeAssetId(cid)}.webp`;
      const onlineUrl = meta?.online_icon_url || buildMetaTftCdnUrl("champions", cid);
      if (!a && b) {
        result.champions.push({
          id: cid,
          category: "champions",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: "added",
          cost: Number(b.cost || 1),
          tier: null,
          notes_vi: ["Tướng mới xuất hiện trên PBE."],
          notes_en: ["New unit added on PBE."],
          diffs: [{ field: "unit", label: "Trạng thái", before: "—", after: "Mới trên PBE", direction: "added" }],
        });
        continue;
      }
      if (a && !b) {
        result.champions.push({
          id: cid,
          category: "champions",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: "removed",
          cost: Number(a.cost || 1),
          tier: null,
          notes_vi: ["Tướng bị gỡ khỏi PBE."],
          notes_en: ["Unit removed on PBE."],
          diffs: [{ field: "unit", label: "Trạng thái", before: "Live", after: "Đã gỡ", direction: "removed" }],
        });
        continue;
      }

      const diffs = [];
      if (Number(a.cost || 0) !== Number(b.cost || 0)) {
        diffs.push({
          field: "cost",
          label: "Giá vàng",
          before: String(a.cost),
          after: String(b.cost),
          direction: "changed",
        });
      }
      const stA = a.stats || {};
      const stB = b.stats || {};
      for (const [key, label, invert] of STAT_FIELDS) {
        const va = stA[key];
        const vb = stB[key];
        if (typeof va === "number" && typeof vb === "number" && Math.abs(va - vb) > 1e-4) {
          const dir = invert ? (vb < va ? "buff" : "nerf") : vb > va ? "buff" : "nerf";
          diffs.push({ field: key, label, before: formatDiffVal(va), after: formatDiffVal(vb), direction: dir });
        }
      }

      // Ability attributeValues & curveValues
      const attrA = { ...(a.curveValues || {}), ...(a.ability?.attributeValues || {}) };
      const attrB = { ...(b.curveValues || {}), ...(b.ability?.attributeValues || {}) };
      const attrKeys = Array.from(new Set([...Object.keys(attrA), ...Object.keys(attrB)]));
      for (const k of attrKeys) {
        const va = attrA[k];
        const vb = attrB[k];
        if (JSON.stringify(va) !== JSON.stringify(vb)) {
          let dir = "changed";
          if (va === undefined) dir = "added";
          else if (vb === undefined) dir = "removed";
          else if (typeof va === "number" && typeof vb === "number") dir = vb > va ? "buff" : "nerf";
          else if (Array.isArray(va) && Array.isArray(vb) && typeof va[0] === "number" && typeof vb[0] === "number") {
            const sumA = va.slice(0, 3).reduce((s, n) => s + Number(n || 0), 0);
            const sumB = vb.slice(0, 3).reduce((s, n) => s + Number(n || 0), 0);
            if (Math.abs(sumA - sumB) > 1e-4) dir = sumB > sumA ? "buff" : "nerf";
          }
          diffs.push({
            field: k,
            label: `Kỹ năng (${k})`,
            before: formatDiffVal(va),
            after: formatDiffVal(vb),
            direction: dir,
          });
        }
      }

      const descA = cleanBrowserTftText(mtLiveUVi.get(cid)?.ability?.desc || a.ability?.desc || "", a.curveValues, a.ability?.attributeValues);
      const descB = cleanBrowserTftText(mtPbeUVi.get(cid)?.ability?.desc || b.ability?.desc || "", b.curveValues, b.ability?.attributeValues);
      if (!diffs.length && descA !== descB) {
        diffs.push({
          field: "ability_desc",
          label: "Mô tả kỹ năng",
          before: descA.slice(0, 120) || "—",
          after: descB.slice(0, 120) || "—",
          direction: "changed",
        });
      }

      if (diffs.length) {
        result.champions.push({
          id: cid,
          category: "champions",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: inferChangeTypeFromDiffs(diffs),
          cost: Number(b.cost || meta?.cost || 1),
          tier: null,
          notes_vi: [],
          notes_en: [],
          diffs: diffs.slice(0, 8),
        });
      }
    }

    // 2. Traits
    const mtLiveT = new Map((liveEn?.traits || []).filter((t) => t?.apiName).map((t) => [t.apiName, t]));
    const mtPbeT = new Map((pbeEn?.traits || []).filter((t) => t?.apiName).map((t) => [t.apiName, t]));
    for (const tid of new Set([...mtLiveT.keys(), ...mtPbeT.keys()])) {
      const a = mtLiveT.get(tid);
      const b = mtPbeT.get(tid);
      const meta = pbeTraitMap.get(tid) || liveTraitMap.get(tid);
      const nameVi = meta?.name_vi || tid;
      const nameEn = meta?.name_en || b?.name || a?.name || tid;
      const iconUrl = meta?.icon_url || `./static/assets/traits/${safeAssetId(tid)}.webp`;
      const onlineUrl = meta?.online_icon_url || buildMetaTftCdnUrl("traits", tid);
      if (!a && b) {
        result.traits.push({
          id: tid,
          category: "traits",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: "added",
          cost: null,
          tier: null,
          notes_vi: ["Tộc/Hệ mới trên PBE."],
          notes_en: [],
          diffs: [{ field: "trait", label: "Trạng thái", before: "—", after: "Mới", direction: "added" }],
        });
        continue;
      }
      if (a && !b) {
        result.traits.push({
          id: tid,
          category: "traits",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: "removed",
          cost: null,
          tier: null,
          notes_vi: ["Tộc/Hệ bị gỡ trên PBE."],
          notes_en: [],
          diffs: [{ field: "trait", label: "Trạng thái", before: "Live", after: "Đã gỡ", direction: "removed" }],
        });
        continue;
      }
      const diffs = [];
      const bpA = (a.effects || []).map((e) => e.minUnits).filter((n) => n > 0).join("/");
      const bpB = (b.effects || []).map((e) => e.minUnits).filter((n) => n > 0).join("/");
      if (bpA !== bpB) {
        diffs.push({ field: "breakpoints", label: "Mốc kích hoạt", before: bpA || "—", after: bpB || "—", direction: "changed" });
      }
      if (JSON.stringify(a.curveValues || {}) !== JSON.stringify(b.curveValues || {})) {
        const cvA = a.curveValues || {};
        const cvB = b.curveValues || {};
        for (const k of new Set([...Object.keys(cvA), ...Object.keys(cvB)])) {
          if (JSON.stringify(cvA[k]) !== JSON.stringify(cvB[k])) {
            diffs.push({ field: k, label: k, before: formatDiffVal(cvA[k]), after: formatDiffVal(cvB[k]), direction: "changed" });
          }
        }
      }
      if (!diffs.length && String(a.desc || "") !== String(b.desc || "")) {
        diffs.push({
          field: "desc",
          label: "Mô tả Tộc/Hệ",
          before: cleanBrowserTftText(a.desc || "", a.curveValues, null).slice(0, 110),
          after: cleanBrowserTftText(b.desc || "", b.curveValues, null).slice(0, 110),
          direction: "changed",
        });
      }
      if (diffs.length) {
        result.traits.push({
          id: tid,
          category: "traits",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: inferChangeTypeFromDiffs(diffs),
          cost: null,
          tier: null,
          notes_vi: [],
          notes_en: [],
          diffs: diffs.slice(0, 8),
        });
      }
    }

    // 3. Items & Artifacts
    const mtLiveI = new Map((liveEn?.items || []).filter((i) => i?.apiName).map((i) => [i.apiName, i]));
    const mtPbeI = new Map((pbeEn?.items || []).filter((i) => i?.apiName).map((i) => [i.apiName, i]));
    for (const iid of new Set([...mtLiveI.keys(), ...mtPbeI.keys()])) {
      const a = mtLiveI.get(iid);
      const b = mtPbeI.get(iid);
      const meta = pbeItemMap.get(iid) || liveItemMap.get(iid);
      const isArtifact = meta?.category === "artifact" || /artifact/i.test(iid);
      const cat = isArtifact ? "artifacts" : "items";
      const nameVi = meta?.name_vi || iid;
      const nameEn = meta?.name_en || b?.name || a?.name || iid;
      const iconUrl = meta?.icon_url || `./static/assets/items/${safeAssetId(iid)}.webp`;
      const onlineUrl = meta?.online_icon_url || buildMetaTftCdnUrl("items", iid);
      if (!a && b) {
        result[cat].push({
          id: iid,
          category: cat,
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: "added",
          cost: null,
          tier: null,
          notes_vi: ["Trang bị mới trên PBE."],
          notes_en: [],
          diffs: [{ field: "item", label: "Trạng thái", before: "—", after: "Mới", direction: "added" }],
        });
        continue;
      }
      if (a && !b) {
        result[cat].push({
          id: iid,
          category: cat,
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: "removed",
          cost: null,
          tier: null,
          notes_vi: ["Trang bị bị gỡ trên PBE."],
          notes_en: [],
          diffs: [{ field: "item", label: "Trạng thái", before: "Live", after: "Đã gỡ", direction: "removed" }],
        });
        continue;
      }
      const diffs = [];
      const effA = { ...(a.effects || {}), ...(a.curveValues || {}) };
      const effB = { ...(b.effects || {}), ...(b.curveValues || {}) };
      for (const k of new Set([...Object.keys(effA), ...Object.keys(effB)])) {
        if (JSON.stringify(effA[k]) !== JSON.stringify(effB[k])) {
          const va = effA[k];
          const vb = effB[k];
          let dir = "changed";
          if (typeof va === "number" && typeof vb === "number") dir = vb > va ? "buff" : "nerf";
          diffs.push({ field: k, label: k, before: formatDiffVal(va), after: formatDiffVal(vb), direction: dir });
        }
      }
      if (!diffs.length && String(a.desc || "") !== String(b.desc || "")) {
        diffs.push({
          field: "desc",
          label: "Mô tả trang bị",
          before: cleanBrowserTftText(a.desc || "", a.curveValues, a.attributeValues).slice(0, 120),
          after: cleanBrowserTftText(b.desc || "", b.curveValues, b.attributeValues).slice(0, 120),
          direction: "changed",
        });
      }
      if (diffs.length) {
        result[cat].push({
          id: iid,
          category: cat,
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: inferChangeTypeFromDiffs(diffs),
          cost: null,
          tier: null,
          notes_vi: [],
          notes_en: [],
          diffs: diffs.slice(0, 8),
        });
      }
    }

    // 4. Augments
    const mtLiveA = new Map((liveEn?.augments || []).filter((a) => a?.apiName).map((a) => [a.apiName, a]));
    const mtPbeA = new Map((pbeEn?.augments || []).filter((a) => a?.apiName).map((a) => [a.apiName, a]));
    for (const aid of new Set([...mtLiveA.keys(), ...mtPbeA.keys()])) {
      const a = mtLiveA.get(aid);
      const b = mtPbeA.get(aid);
      const meta = pbeAugMap.get(aid) || liveAugMap.get(aid);
      const nameVi = meta?.name_vi || aid;
      const nameEn = meta?.name_en || b?.name || a?.name || aid;
      const tier = normalizeAugmentTier(b?.rarity || a?.rarity || meta?.tier);
      const iconUrl = meta?.icon_url || `./static/assets/augments/${safeAssetId(aid)}.webp`;
      const onlineUrl = meta?.online_icon_url || buildMetaTftCdnUrl("augments", aid);
      if (!a && b) {
        result.augments.push({
          id: aid,
          category: "augments",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: "added",
          cost: null,
          tier: tier || null,
          notes_vi: ["Lõi công nghệ mới trên PBE."],
          notes_en: [],
          diffs: [{ field: "augment", label: "Trạng thái", before: "—", after: "Mới", direction: "added" }],
        });
        continue;
      }
      if (a && !b) {
        result.augments.push({
          id: aid,
          category: "augments",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: "removed",
          cost: null,
          tier: tier || null,
          notes_vi: ["Lõi công nghệ bị gỡ trên PBE."],
          notes_en: [],
          diffs: [{ field: "augment", label: "Trạng thái", before: "Live", after: "Đã gỡ", direction: "removed" }],
        });
        continue;
      }
      const diffs = [];
      if (normalizeAugmentTier(a.rarity) !== normalizeAugmentTier(b.rarity)) {
        diffs.push({
          field: "rarity",
          label: "Bậc lõi",
          before: a.rarity || "—",
          after: b.rarity || "—",
          direction: "changed",
        });
      }
      const rA = (a.rounds || []).join(", ");
      const rB = (b.rounds || []).join(", ");
      if (rA !== rB) {
        diffs.push({
          field: "rounds",
          label: "Vòng xuất hiện",
          before: rA || "Tắt",
          after: rB || "Tắt",
          direction: !rA && rB ? "added" : rA && !rB ? "removed" : "changed",
        });
      }
      const cvA = a.curveValues || {};
      const cvB = b.curveValues || {};
      for (const k of new Set([...Object.keys(cvA), ...Object.keys(cvB)])) {
        if (JSON.stringify(cvA[k]) !== JSON.stringify(cvB[k])) {
          const va = cvA[k];
          const vb = cvB[k];
          let dir = "changed";
          if (va === undefined) dir = "added";
          else if (vb === undefined) dir = "removed";
          else if (typeof va === "number" && typeof vb === "number") dir = vb > va ? "buff" : "nerf";
          diffs.push({ field: k, label: k, before: formatDiffVal(va), after: formatDiffVal(vb), direction: dir });
        }
      }
      if (!diffs.length && String(a.desc || "") !== String(b.desc || "")) {
        diffs.push({
          field: "desc",
          label: "Mô tả lõi",
          before: cleanBrowserTftText(a.desc || "", a.curveValues, null).slice(0, 120),
          after: cleanBrowserTftText(b.desc || "", b.curveValues, null).slice(0, 120),
          direction: "changed",
        });
      }
      if (diffs.length) {
        result.augments.push({
          id: aid,
          category: "augments",
          name: nameVi,
          name_en: nameEn,
          name_vi: nameVi,
          icon_url: iconUrl,
          online_icon_url: onlineUrl,
          change_type: inferChangeTypeFromDiffs(diffs),
          cost: null,
          tier: tier || null,
          notes_vi: [],
          notes_en: [],
          diffs: diffs.slice(0, 8),
        });
      }
    }

    result.summary = {
      champions: result.champions.length,
      traits: result.traits.length,
      items: result.items.length,
      artifacts: result.artifacts.length,
      augments: result.augments.length,
      total:
        result.champions.length +
        result.traits.length +
        result.items.length +
        result.artifacts.length +
        result.augments.length,
    };
    return result;
  }

  async function computeBrowserDdragonPatchDiff(prevVer, latestVer, liveCatalog) {
    if (!prevVer || !latestVer || prevVer === latestVer) return null;
    const prevBase = `https://ddragon.leagueoflegends.com/cdn/${encodeURIComponent(prevVer)}`;
    const currBase = `https://ddragon.leagueoflegends.com/cdn/${encodeURIComponent(latestVer)}`;
    const [pItemVi, cItemVi, pAugVi, cAugVi] = await Promise.all([
      fetchJson(`${prevBase}/data/vi_VN/tft-item.json`).catch(() => null),
      fetchJson(`${currBase}/data/vi_VN/tft-item.json`).catch(() => null),
      fetchJson(`${prevBase}/data/vi_VN/tft-augments.json`).catch(() => null),
      fetchJson(`${currBase}/data/vi_VN/tft-augments.json`).catch(() => null),
    ]);
    const items = [];
    const augments = [];
    const liveItemMap = new Map((liveCatalog?.items || []).map((i) => [i.id, i]));
    const liveAugMap = new Map((liveCatalog?.augments || []).map((a) => [a.id, a]));

    if (pItemVi?.data && cItemVi?.data) {
      for (const iid of new Set([...Object.keys(pItemVi.data), ...Object.keys(cItemVi.data)])) {
        const a = pItemVi.data[iid];
        const b = cItemVi.data[iid];
        const meta = liveItemMap.get(iid);
        const name = b?.name || a?.name || meta?.name || iid;
        const iconUrl = meta?.icon_url || `./static/assets/items/${safeAssetId(iid)}.webp`;
        const onlineUrl = meta?.online_icon_url || buildMetaTftCdnUrl("items", iid);
        if (!a && b) {
          items.push({
            id: iid,
            category: "items",
            name,
            name_en: meta?.name_en || name,
            name_vi: name,
            icon_url: iconUrl,
            online_icon_url: onlineUrl,
            change_type: "added",
            cost: null,
            tier: null,
            notes_vi: ["Trang bị mới thêm trong phiên bản cập nhật."],
            notes_en: [],
            diffs: [{ field: "item", label: "Trạng thái", before: "—", after: "Mới", direction: "added" }],
          });
        } else if (a && !b) {
          items.push({
            id: iid,
            category: "items",
            name,
            name_en: meta?.name_en || name,
            name_vi: name,
            icon_url: iconUrl,
            online_icon_url: onlineUrl,
            change_type: "removed",
            cost: null,
            tier: null,
            notes_vi: ["Trang bị bị gỡ bỏ trong bản cập nhật."],
            notes_en: [],
            diffs: [{ field: "item", label: "Trạng thái", before: a.name || iid, after: "Đã gỡ", direction: "removed" }],
          });
        } else if (a && b && a.name !== b.name) {
          items.push({
            id: iid,
            category: "items",
            name: b.name,
            name_en: meta?.name_en || b.name,
            name_vi: b.name,
            icon_url: iconUrl,
            online_icon_url: onlineUrl,
            change_type: "adjusted",
            cost: null,
            tier: null,
            notes_vi: [`Đổi tên: ${a.name} → ${b.name}`],
            notes_en: [],
            diffs: [{ field: "name", label: "Tên trang bị", before: a.name, after: b.name, direction: "changed" }],
          });
        }
      }
    }

    if (pAugVi?.data && cAugVi?.data) {
      for (const aid of new Set([...Object.keys(pAugVi.data), ...Object.keys(cAugVi.data)])) {
        const a = pAugVi.data[aid];
        const b = cAugVi.data[aid];
        const meta = liveAugMap.get(aid);
        const name = b?.name || a?.name || meta?.name || aid;
        const iconUrl = meta?.icon_url || `./static/assets/augments/${safeAssetId(aid)}.webp`;
        const onlineUrl = meta?.online_icon_url || buildMetaTftCdnUrl("augments", aid);
        if (!a && b) {
          augments.push({
            id: aid,
            category: "augments",
            name,
            name_en: meta?.name_en || name,
            name_vi: name,
            icon_url: iconUrl,
            online_icon_url: onlineUrl,
            change_type: "added",
            cost: null,
            tier: meta?.tier || null,
            notes_vi: ["Lõi công nghệ mới được thêm vào."],
            notes_en: [],
            diffs: [{ field: "augment", label: "Trạng thái", before: "—", after: "Mới", direction: "added" }],
          });
        } else if (a && !b) {
          augments.push({
            id: aid,
            category: "augments",
            name,
            name_en: meta?.name_en || name,
            name_vi: name,
            icon_url: iconUrl,
            online_icon_url: onlineUrl,
            change_type: "removed",
            cost: null,
            tier: meta?.tier || null,
            notes_vi: ["Lõi công nghệ bị gỡ bỏ."],
            notes_en: [],
            diffs: [{ field: "augment", label: "Trạng thái", before: a.name || aid, after: "Đã gỡ", direction: "removed" }],
          });
        } else if (a && b && (a.description !== b.description || a.name !== b.name)) {
          augments.push({
            id: aid,
            category: "augments",
            name: b.name,
            name_en: meta?.name_en || b.name,
            name_vi: b.name,
            icon_url: iconUrl,
            online_icon_url: onlineUrl,
            change_type: "adjusted",
            cost: null,
            tier: meta?.tier || null,
            notes_vi: [],
            notes_en: [],
            diffs: [
              {
                field: "description",
                label: "Cập nhật thông số/mô tả",
                before: cleanBrowserTftText(a.description || "", null, null).slice(0, 120),
                after: cleanBrowserTftText(b.description || "", null, null).slice(0, 120),
                direction: "changed",
              },
            ],
          });
        }
      }
    }

    return {
      patch: liveCatalog?.patch || getCurrentPatchLabel(),
      title_vi: `Ghi chú bản cập nhật ${liveCatalog?.patch || getCurrentPatchLabel()}`,
      title_en: `Patch ${liveCatalog?.patch || getCurrentPatchLabel()} Changes`,
      url_vi: "",
      url_en: "",
      published_at: new Date().toISOString(),
      ddragon_from: prevVer,
      ddragon_to: latestVer,
      summary: {
        champions: 0,
        traits: 0,
        items: items.length,
        artifacts: 0,
        augments: augments.length,
        systems: 0,
        total: items.length + augments.length,
      },
      champions: [],
      traits: [],
      items,
      artifacts: [],
      augments,
      systems: [],
    };
  }

  async function syncOnlineDirectStatic({ silent = false } = {}) {
    const versions = await fetchJson(DDRAGON_VERSIONS_URL);
    if (!Array.isArray(versions) || !versions.length) {
      throw new Error("Không lấy được danh sách phiên bản mới nhất.");
    }
    const ddVer = String(versions[0]);
    const ddPrev = String(versions[1] || "");
    const ddBase = `https://ddragon.leagueoflegends.com/cdn/${encodeURIComponent(ddVer)}`;

    const [champEn, champVi, traitEn, traitVi, itemEn, itemVi, augEn, augVi, mtLiveEn, mtLiveVi, mtPbeEn, mtPbeVi] =
      await Promise.all([
        fetchJson(`${ddBase}/data/en_US/tft-champion.json`),
        fetchJson(`${ddBase}/data/vi_VN/tft-champion.json`),
        fetchJson(`${ddBase}/data/en_US/tft-trait.json`),
        fetchJson(`${ddBase}/data/vi_VN/tft-trait.json`),
        fetchJson(`${ddBase}/data/en_US/tft-item.json`),
        fetchJson(`${ddBase}/data/vi_VN/tft-item.json`),
        fetchJson(`${ddBase}/data/en_US/tft-augments.json`),
        fetchJson(`${ddBase}/data/vi_VN/tft-augments.json`),
        fetchJson(MT_LIVE_EN_URL),
        fetchJson(MT_LIVE_VI_URL),
        fetchJson(MT_PBE_EN_URL),
        fetchJson(MT_PBE_VI_URL),
      ]);

    const ddBundle = { champEn, champVi, traitEn, traitVi, itemEn, itemVi, augEn, augVi };
    const liveCatalog = buildBrowserCatalogFromRemote(ddBundle, mtLiveEn, mtLiveVi, ddVer, "live");
    const pbeCatalog = buildBrowserCatalogFromRemote(ddBundle, mtPbeEn, mtPbeVi, ddVer, "pbe");
    const pbeDiff = computeBrowserPbeDiff(mtLiveEn, mtLiveVi, mtPbeEn, mtPbeVi, liveCatalog, pbeCatalog);

    let patchNotes = state.pbeChanges?.patch_notes || null;
    if (!patchNotes || !patchNotes.summary?.total || (patchNotes.ddragon_to && patchNotes.ddragon_to !== ddVer)) {
      const ddPatch = await computeBrowserDdragonPatchDiff(ddPrev, ddVer, liveCatalog).catch(() => null);
      if (ddPatch && (!patchNotes || !patchNotes.summary?.total)) {
        patchNotes = ddPatch;
      }
    }

    const nowIso = new Date().toISOString();
    state.catalogs.live = liveCatalog;
    state.catalogs.pbe = pbeCatalog;
    state.pbeChanges = {
      set: 19,
      set_name: "Prismatic Tour",
      live_patch: liveCatalog.patch,
      live_version: liveCatalog.version,
      pbe_version: pbeCatalog.version,
      ddragon_version: ddVer,
      ddragon_prev_version: ddPrev,
      updated_at: nowIso,
      patch_notes: patchNotes,
      pbe_diff: pbeDiff,
    };

    state.syncMeta = {
      livePatch: liveCatalog.patch,
      liveVersion: liveCatalog.version,
      pbeVersion: pbeCatalog.version,
      ddragonVersion: ddVer,
      ddragonPrevVersion: ddPrev,
      liveRelease: liveCatalog.release,
      pbeRelease: pbeCatalog.release,
      lastSyncedAt: nowIso,
    };

    if (state.health) {
      state.health = {
        ...state.health,
        patch: liveCatalog.patch || state.health.patch,
        live_version: liveCatalog.version,
        pbe_version: pbeCatalog.version,
        ddragon_version: ddVer,
        ddragon_prev_version: ddPrev,
        live_release: liveCatalog.release,
        pbe_release: pbeCatalog.release,
        synced_at: nowIso,
      };
    }

    applyActiveCatalogAndRender();
    if (!silent) {
      showSyncToast(
        `Đã đồng bộ 1:1 trực tiếp · Live ${liveCatalog.patch} · PBE ${pbeCatalog.version || "—"}`
      );
    }
  }

  async function runBackgroundStaticVersionCheck() {
    if (!state.staticMode || state.isSyncing) return;
    try {
      const versions = await fetchJson(DDRAGON_VERSIONS_URL);
      const latestDd = Array.isArray(versions) && versions.length ? String(versions[0]) : "";
      const [liveHead, pbeHead] = await Promise.all([
        fetchJson(MT_LIVE_EN_URL).catch(() => null),
        fetchJson(MT_PBE_EN_URL).catch(() => null),
      ]);
      const upLiveRel = String(liveHead?._metadata?.release || "");
      const upPbeRel = String(pbeHead?._metadata?.release || "");

      const ddChanged = latestDd && state.syncMeta.ddragonVersion && latestDd !== state.syncMeta.ddragonVersion;
      const liveChanged = upLiveRel && state.syncMeta.liveRelease && upLiveRel !== state.syncMeta.liveRelease;
      const pbeChanged = upPbeRel && state.syncMeta.pbeRelease && upPbeRel !== state.syncMeta.pbeRelease;
      const missingChanges = !state.pbeChanges || !state.pbeChanges.pbe_diff;

      if (ddChanged || liveChanged || pbeChanged || missingChanges) {
        state.isSyncing = true;
        try {
          await syncOnlineDirectStatic({ silent: !ddChanged && !liveChanged && !pbeChanged });
        } finally {
          state.isSyncing = false;
        }
      } else {
        const parsedLive = parseReleaseVersion(upLiveRel);
        const parsedPbe = parseReleaseVersion(upPbeRel);
        if (latestDd && !state.syncMeta.ddragonVersion) state.syncMeta.ddragonVersion = latestDd;
        if (parsedLive.version && !state.syncMeta.liveVersion) state.syncMeta.liveVersion = parsedLive.version;
        if (parsedLive.patch && !state.syncMeta.livePatch) state.syncMeta.livePatch = parsedLive.patch;
        if (parsedPbe.version && !state.syncMeta.pbeVersion) state.syncMeta.pbeVersion = parsedPbe.version;
        if (upLiveRel && !state.syncMeta.liveRelease) state.syncMeta.liveRelease = upLiveRel;
        if (upPbeRel && !state.syncMeta.pbeRelease) state.syncMeta.pbeRelease = upPbeRel;
        renderHeaderHealth();
      }
    } catch {
      // Non-fatal background check failure; bundled data remains active
    }
  }

  function applyActiveCatalogAndRender() {
    const activeCat = state.catalogEnv === "pbe" && state.catalogs.pbe ? state.catalogs.pbe : state.catalogs.live;
    if (activeCat) {
      indexCatalog(activeCat.champions, activeCat.traits, activeCat.items, activeCat.augments, state.baseComps);
    }
    populateTraitFilter();
    renderHeaderHealth();
    syncBoardPreferenceButtons();
    renderPinnedCompHud();
    renderTierList();
    if (state.activeRoute === "emblems") {
      if (state.selectedEmblems.length) refreshEmblemAdvice();
      else renderEmblemAdvisor();
    }
    if (state.activeRoute === "comp-detail" && state.routeCompId) {
      renderCompDetailPage(state.routeCompId);
    }
    renderChampionGrid();
    renderOwnedPickers();
    renderActiveTraits();
    renderHexBoard();
    renderChangesPanel();
    scheduleSuggest(true);
  }

  async function ensurePbeCatalogLoaded() {
    if (state.catalogs.pbe) return state.catalogs.pbe;
    if (state.staticMode) {
      try {
        const staticPbe = await fetchJson(dataUrl("data/pbe_catalog.json"));
        if (staticPbe && Array.isArray(staticPbe.champions) && staticPbe.champions.length) {
          state.catalogs.pbe = staticPbe;
          return staticPbe;
        }
      } catch {
        // Fall through to direct online PBE sync
      }
      await syncOnlineDirectStatic({ silent: true });
      return state.catalogs.pbe;
    }

    try {
      const pbeCat = await fetchJson("/api/pbe/catalog");
      if (pbeCat && Array.isArray(pbeCat.champions)) {
        state.catalogs.pbe = pbeCat;
        return pbeCat;
      }
    } catch {
      const [champions, traits, items, augments] = await Promise.all([
        fetchJson("/api/champions?env=pbe"),
        fetchJson("/api/traits?env=pbe"),
        fetchJson("/api/items?env=pbe"),
        fetchJson("/api/augments?env=pbe").catch(() => []),
      ]);
      state.catalogs.pbe = {
        env: "pbe",
        version: state.syncMeta.pbeVersion || "PBE",
        champions,
        traits,
        items,
        augments,
      };
      return state.catalogs.pbe;
    }
    return null;
  }

  async function switchCatalogEnv(nextEnv) {
    const target = nextEnv === "pbe" ? "pbe" : "live";
    if (target === state.catalogEnv) return;

    if (target === "pbe") {
      if (dom.envPbeBtn) {
        dom.envPbeBtn.disabled = true;
        dom.envPbeBtn.textContent = "Đang tải PBE…";
      }
      try {
        const pbeCat = await ensurePbeCatalogLoaded();
        if (!pbeCat || !Array.isArray(pbeCat.champions) || !pbeCat.champions.length) {
          throw new Error("Không tải được dữ liệu danh mục PBE.");
        }
        state.catalogEnv = "pbe";
        applyActiveCatalogAndRender();
        showSyncToast(`Đã chuyển sang chế độ PBE ${pbeCat.version || state.syncMeta.pbeVersion || ""}`);
      } catch (err) {
        state.lastError = `Không thể chuyển sang chế độ PBE: ${err.message}`;
        renderErrorBanner();
      } finally {
        if (dom.envPbeBtn) dom.envPbeBtn.disabled = false;
        renderSyncBar();
      }
    } else {
      state.catalogEnv = "live";
      applyActiveCatalogAndRender();
      showSyncToast(`Đã quay về dữ liệu chính thức Live ${getCurrentPatchLabel()}`);
    }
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
      const err = new Error(detail);
      err.status = res.status;
      throw err;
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
        items: getEffectiveOwnedItemList(),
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
      if (state.baseComps.length > 0) {
        state.suggestResponse = computeStaticSuggest();
        state.lastError = null;
        renderErrorBanner();
        renderActiveTraits();
        renderHexBoard();
        renderCompsList();
      } else {
        state.lastError = `Không thể cập nhật gợi ý đội hình: ${err.message}`;
        renderErrorBanner();
        renderCompsList();
      }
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

  async function fetchAllBackendData(forceRefreshPost = false) {
    const health = forceRefreshPost
      ? await fetchJson("/api/refresh", { method: "POST" })
      : await fetchJson("/api/health");
    const [champions, traits, items, comps, augments, pbeChanges, knowledgeBase, unlockCatalog] = await Promise.all([
      fetchJson("/api/champions"),
      fetchJson("/api/traits"),
      fetchJson("/api/items"),
      fetchJson("/api/comps"),
      fetchJson("/api/augments").catch(() => []),
      fetchJson("/api/pbe-changes").catch(() => null),
      fetchJson("/api/knowledge").catch(() => fetchJson(dataUrl("data/knowledge_base.json")).catch(() => null)),
      fetchJson("/api/unlocks").catch(() => fetchJson(dataUrl("data/unlocks.json")).catch(() => null)),
    ]);
    let pbeCatalog = null;
    if (state.catalogEnv === "pbe" || state.catalogs.pbe) {
      pbeCatalog = await fetchJson("/api/pbe/catalog").catch(() => null);
    }
    return { health, champions, traits, items, comps, augments, pbeChanges, knowledgeBase, unlockCatalog, pbeCatalog };
  }

  async function loadInitialData() {
    state.isLoadingInitial = true;
    state.lastError = null;
    renderErrorBanner();
    renderTierList();
    renderChampionGrid();
    renderCompsList();
    renderSyncBar();

    try {
      let bundle;
      if (isStaticPagesHost()) {
        state.staticMode = true;
        bundle = await loadStaticDataBundle(false);
      } else {
        try {
          bundle = await fetchAllBackendData(false);
          state.staticMode = false;
        } catch {
          state.staticMode = true;
          bundle = await loadStaticDataBundle(false);
        }
      }

      state.health = bundle.health;
      state.baseComps = Array.isArray(bundle.comps) ? bundle.comps : [];
      state.pbeChanges = bundle.pbeChanges || null;
      state.knowledgeBase = bundle.knowledgeBase || null;
      state.unlockCatalog = bundle.unlockCatalog || null;
      state.catalogs.live = {
        env: "live",
        patch: bundle.health?.patch || bundle.pbeChanges?.live_patch || "",
        version: bundle.health?.live_version || bundle.pbeChanges?.live_version || "",
        release: bundle.health?.live_release || "",
        ddragon_version: bundle.health?.ddragon_version || bundle.pbeChanges?.ddragon_version || "",
        champions: bundle.champions,
        traits: bundle.traits,
        items: bundle.items,
        augments: bundle.augments,
      };
      if (bundle.pbeCatalog) {
        state.catalogs.pbe = bundle.pbeCatalog;
      }
      state.syncMeta.lastSyncedAt =
        bundle.health?.synced_at || bundle.health?.updated_at || bundle.pbeChanges?.updated_at || new Date().toISOString();

      indexCatalog(bundle.champions, bundle.traits, bundle.items, bundle.augments, state.baseComps);
      state.isLoadingInitial = false;

      populateTraitFilter();
      renderHeaderHealth();
      syncBoardPreferenceButtons();
      renderPinnedCompHud();
      renderTierList();
      renderChampionGrid();
      renderOwnedPickers();
      renderActiveTraits();
      renderHexBoard();
      renderChangesPanel();

      await requestSuggest();
      syncRouteAfterDataReady();

      // Start Auto-Sync watcher & run non-blocking background 1:1 check in static mode
      startAutoSyncTimer();
      if (state.staticMode) {
        runBackgroundStaticVersionCheck();
      }
    } catch (err) {
      state.isLoadingInitial = false;
      state.lastError = `Không thể tải dữ liệu Set 19: ${err.message}`;
      renderHeaderHealth();
      renderErrorBanner();
      renderTierList();
      renderChampionGrid();
      renderCompsList();
      renderChangesPanel();
    }
  }

  function setSyncButtonsBusy(busy) {
    state.isSyncing = busy;
    if (dom.refreshBtn) {
      dom.refreshBtn.disabled = busy;
      dom.refreshBtn.textContent = busy ? "Đang Sync…" : "Sync 1:1";
    }
    if (dom.syncNowBtn) {
      dom.syncNowBtn.disabled = busy;
      dom.syncNowBtn.textContent = busy ? "Đang đồng bộ…" : "Sync 1:1 ngay";
    }
  }

  async function handleRefreshData() {
    if (state.isSyncing) return;
    setSyncButtonsBusy(true);
    try {
      if (state.staticMode) {
        const staticBundle = await loadStaticDataBundle(true).catch(() => null);
        if (staticBundle) {
          state.health = staticBundle.health;
          state.baseComps = Array.isArray(staticBundle.comps) ? staticBundle.comps : state.baseComps;
          if (staticBundle.pbeChanges) {
            state.pbeChanges = staticBundle.pbeChanges;
          }
          if (staticBundle.knowledgeBase) {
            state.knowledgeBase = staticBundle.knowledgeBase;
          }
        }
        try {
          await syncOnlineDirectStatic({ silent: false });
        } catch (onlineErr) {
          if (staticBundle) {
            state.catalogs.live = {
              env: "live",
              champions: staticBundle.champions,
              traits: staticBundle.traits,
              items: staticBundle.items,
              augments: staticBundle.augments,
            };
            applyActiveCatalogAndRender();
            showSyncToast(`Đã tải lại dữ liệu mới nhất (${onlineErr.message})`);
          } else {
            throw onlineErr;
          }
        }
      } else {
        const bundle = await fetchAllBackendData(true);
        state.health = bundle.health;
        state.baseComps = Array.isArray(bundle.comps) ? bundle.comps : [];
        state.pbeChanges = bundle.pbeChanges || state.pbeChanges;
        state.knowledgeBase = bundle.knowledgeBase || state.knowledgeBase;
        state.catalogs.live = {
          env: "live",
          patch: bundle.health?.patch || "",
          version: bundle.health?.live_version || "",
          release: bundle.health?.live_release || "",
          ddragon_version: bundle.health?.ddragon_version || "",
          champions: bundle.champions,
          traits: bundle.traits,
          items: bundle.items,
          augments: bundle.augments,
        };
        if (bundle.pbeCatalog) {
          state.catalogs.pbe = bundle.pbeCatalog;
        }
        state.syncMeta.lastSyncedAt = bundle.health?.synced_at || new Date().toISOString();
        applyActiveCatalogAndRender();
        showSyncToast(
          `Đã đồng bộ 1:1 toàn bộ dữ liệu · Live ${getCurrentPatchLabel()} · PBE ${state.syncMeta.pbeVersion || "—"}`
        );
      }
      state.lastError = null;
      renderErrorBanner();
    } catch (err) {
      state.lastError = `Đồng bộ dữ liệu thất bại: ${err.message}`;
      renderErrorBanner();
    } finally {
      setSyncButtonsBusy(false);
    }
  }

  async function runAutoSyncCheck() {
    if (!state.autoSyncEnabled || state.isSyncing || document.hidden) return;
    lastAutoCheckAt = Date.now();
    try {
      if (state.staticMode) {
        await runBackgroundStaticVersionCheck();
      } else {
        const nextHealth = await fetchJson("/api/health");
        const prev = state.health || {};
        const versionChanged =
          nextHealth.patch !== prev.patch ||
          nextHealth.live_version !== prev.live_version ||
          nextHealth.pbe_version !== prev.pbe_version ||
          nextHealth.ddragon_version !== prev.ddragon_version ||
          nextHealth.updated_at !== prev.updated_at;
        if (versionChanged) {
          setSyncButtonsBusy(true);
          try {
            const bundle = await fetchAllBackendData(false);
            state.health = bundle.health;
            state.baseComps = Array.isArray(bundle.comps) ? bundle.comps : [];
            state.pbeChanges = bundle.pbeChanges || state.pbeChanges;
            state.catalogs.live = {
              env: "live",
              patch: bundle.health?.patch || "",
              version: bundle.health?.live_version || "",
              release: bundle.health?.live_release || "",
              ddragon_version: bundle.health?.ddragon_version || "",
              champions: bundle.champions,
              traits: bundle.traits,
              items: bundle.items,
              augments: bundle.augments,
            };
            if (bundle.pbeCatalog) state.catalogs.pbe = bundle.pbeCatalog;
            state.syncMeta.lastSyncedAt = bundle.health?.synced_at || new Date().toISOString();
            applyActiveCatalogAndRender();
            showSyncToast(`Tự động đồng bộ phiên bản mới · Live ${getCurrentPatchLabel()}`);
          } finally {
            setSyncButtonsBusy(false);
          }
        }
      }
    } catch {
      // Silently ignore periodic check errors
    }
  }

  function startAutoSyncTimer() {
    clearInterval(autoSyncTimer);
    if (!state.autoSyncEnabled) return;
    lastAutoCheckAt = Date.now();
    autoSyncTimer = setInterval(() => {
      runAutoSyncCheck();
    }, AUTO_SYNC_INTERVAL_MS);
  }

  function toggleAutoSync() {
    state.autoSyncEnabled = !state.autoSyncEnabled;
    saveAutoSyncPreference(state.autoSyncEnabled);
    renderSyncBar();
    if (state.autoSyncEnabled) {
      startAutoSyncTimer();
      showSyncToast("Đã bật Auto-Sync (tự kiểm tra phiên bản mới mỗi 5 phút).");
    } else {
      clearInterval(autoSyncTimer);
      autoSyncTimer = null;
      showSyncToast("Đã tạm tắt Auto-Sync tự động.");
    }
  }

  // Patch 19.2 & PBE Changes Panel Rendering
  const CHANGE_CAT_LABELS = {
    champions: "Tướng",
    traits: "Tộc/Hệ",
    items: "Trang bị",
    artifacts: "Cổ vật",
    augments: "Lõi công nghệ",
    systems: "Hệ thống",
  };

  const CHANGE_TYPE_META = {
    buffed: { cls: "is-buffed", cardCls: "type-buffed", label: "BUFF" },
    nerfed: { cls: "is-nerfed", cardCls: "type-nerfed", label: "NERF" },
    added: { cls: "is-added", cardCls: "type-added", label: "MỚI" },
    removed: { cls: "is-removed", cardCls: "type-removed", label: "XÓA" },
    adjusted: { cls: "is-adjusted", cardCls: "type-adjusted", label: "CHỈNH SỬA" },
  };

  const DIFF_DIR_META = {
    buff: { cls: "is-buff", label: "↑ Buff" },
    nerf: { cls: "is-nerf", label: "↓ Nerf" },
    added: { cls: "is-new", label: "+ Mới" },
    removed: { cls: "is-nerf", label: "− Xóa" },
    changed: { cls: "is-changed", label: "~ Đổi" },
  };

  function normalizeChangeType(raw) {
    const low = String(raw || "adjusted").trim().toLowerCase();
    if (low === "buff" || low === "buffed") return "buffed";
    if (low === "nerf" || low === "nerfed") return "nerfed";
    if (low === "new" || low === "add" || low === "added") return "added";
    if (low === "remove" || low === "removed" || low === "deleted") return "removed";
    return "adjusted";
  }

  function collectChangesEntries(bucket) {
    if (!bucket || typeof bucket !== "object") return [];
    const cats = ["champions", "traits", "items", "artifacts", "augments", "systems"];
    const out = [];
    for (const cat of cats) {
      const list = Array.isArray(bucket[cat]) ? bucket[cat] : [];
      for (const item of list) {
        if (!item || typeof item !== "object") continue;
        out.push({
          ...item,
          category: item.category || cat,
          change_type: normalizeChangeType(item.change_type),
        });
      }
    }
    return out;
  }

  function resolveChangeEntityIcons(entry) {
    const cat = entry.category;
    if (cat === "systems") return { kind: "systems", src: "", onlineSrc: "", altOnlineSrc: "", entity: null };
    let entity = null;
    let kind = cat;
    if (cat === "champions") {
      entity = resolveChamp(entry.id) || resolveChamp(entry.name_en) || resolveChamp(entry.name_vi) || resolveChamp(entry.name);
      kind = "champions";
    } else if (cat === "traits") {
      entity = resolveTrait(entry.id) || resolveTrait(entry.name_en) || resolveTrait(entry.name_vi) || resolveTrait(entry.name);
      kind = "traits";
    } else if (cat === "items" || cat === "artifacts") {
      entity = resolveItem(entry.id) || resolveItem(entry.name_en) || resolveItem(entry.name_vi) || resolveItem(entry.name);
      kind = "items";
    } else if (cat === "augments") {
      entity = resolveAugment(entry.id) || resolveAugment(entry.name_en) || resolveAugment(entry.name_vi) || resolveAugment(entry.name);
      kind = "augments";
    }
    const merged = {
      id: entity?.id || entry.id || "",
      icon_url: entry.icon_url || entity?.icon_url || "",
      online_icon_url: entry.online_icon_url || entity?.online_icon_url || "",
    };
    const icons = getEntityIcons(merged, kind, merged.id);
    return { kind, ...icons, entity };
  }

  function renderChangesPanel() {
    if (!dom.changesGrid) return;

    const pc = state.pbeChanges;
    const patchBucket = pc?.patch_notes || null;
    const pbeBucket = pc?.pbe_diff || null;

    const patchEntries = collectChangesEntries(patchBucket);
    const pbeEntries = collectChangesEntries(pbeBucket);

    const livePatchLabel = patchBucket?.patch || getCurrentPatchLabel();
    const liveVer = pbeBucket?.live_version || state.syncMeta.liveVersion || livePatchLabel;
    const pbeVer = pbeBucket?.pbe_version || state.syncMeta.pbeVersion || "PBE";

    if (dom.subtabPatchLabel) {
      dom.subtabPatchLabel.textContent = `Bản cập nhật ${livePatchLabel}`;
    }
    if (dom.subtabPatchCount) {
      dom.subtabPatchCount.textContent = String(patchEntries.length);
    }
    if (dom.subtabPbeLabel) {
      dom.subtabPbeLabel.textContent = `PBE (${liveVer} → ${pbeVer})`;
    }
    if (dom.subtabPbeCount) {
      dom.subtabPbeCount.textContent = String(pbeEntries.length);
    }
    if (dom.subtabPatchNotes) {
      if (state.changesTab === "patch") dom.subtabPatchNotes.setAttribute("aria-current", "page");
      else dom.subtabPatchNotes.removeAttribute("aria-current");
    }
    if (dom.subtabPbeDiff) {
      if (state.changesTab === "pbe") dom.subtabPbeDiff.setAttribute("aria-current", "page");
      else dom.subtabPbeDiff.removeAttribute("aria-current");
    }

    if (dom.changesMainTitle) {
      dom.changesMainTitle.textContent =
        state.changesTab === "patch"
          ? `Bản cập nhật ${livePatchLabel}`
          : `Thay đổi mới trên PBE (${liveVer} → ${pbeVer})`;
    }
    if (dom.changesSubtitle) {
      const upd = formatDateTime(pc?.updated_at || state.syncMeta.lastSyncedAt);
      dom.changesSubtitle.textContent =
        state.changesTab === "patch"
          ? `${patchBucket?.title_vi || `Ghi chú chính thức bản cập nhật ${livePatchLabel}`} · Cập nhật: ${upd}`
          : `So sánh tự động 1:1 giữa Live ${liveVer} và PBE ${pbeVer} (chỉ số tướng, kỹ năng, tộc/hệ, trang bị, lõi công nghệ) · Cập nhật: ${upd}`;
    }

    const activeEntries = state.changesTab === "patch" ? patchEntries : pbeEntries;

    // Update category filter chip counts
    const catCounts = { all: activeEntries.length, champions: 0, traits: 0, items: 0, artifacts: 0, augments: 0, systems: 0 };
    let buffTotal = 0;
    let nerfTotal = 0;
    let newRemTotal = 0;
    let adjTotal = 0;
    for (const e of activeEntries) {
      if (catCounts[e.category] !== undefined) catCounts[e.category] += 1;
      if (e.change_type === "buffed") buffTotal += 1;
      else if (e.change_type === "nerfed") nerfTotal += 1;
      else if (e.change_type === "added" || e.change_type === "removed") newRemTotal += 1;
      else adjTotal += 1;
    }

    if (dom.changesSummaryStats) {
      dom.changesSummaryStats.innerHTML = `
        <span class="changes-stat-pill">Tổng: ${activeEntries.length}</span>
        <span class="changes-stat-pill is-buff">Buff: ${buffTotal}</span>
        <span class="changes-stat-pill is-nerf">Nerf: ${nerfTotal}</span>
        <span class="changes-stat-pill is-new">Mới/Xóa: ${newRemTotal}</span>
        <span class="changes-stat-pill is-adj">Chỉnh sửa: ${adjTotal}</span>
      `;
    }

    for (const btn of dom.changesCatFilterBtns) {
      const cat = btn.dataset.changeCat || "all";
      const baseLabel = cat === "all" ? "Tất cả" : CHANGE_CAT_LABELS[cat] || cat;
      const cnt = catCounts[cat] ?? 0;
      btn.textContent = `${baseLabel} (${cnt})`;
      btn.setAttribute("aria-pressed", state.changesCatFilter === cat ? "true" : "false");
    }

    for (const btn of dom.changesTypeFilterBtns) {
      const t = btn.dataset.changeType || "all";
      btn.setAttribute("aria-pressed", state.changesTypeFilter === t ? "true" : "false");
    }

    if (state.isLoadingInitial) {
      dom.changesGrid.innerHTML = Array.from({ length: 4 })
        .map(() => '<div class="skeleton-card" aria-hidden="true"></div>')
        .join("");
      return;
    }

    const qNorm = normalizeText(state.changesSearch);
    const filtered = activeEntries.filter((entry) => {
      if (state.changesCatFilter !== "all" && entry.category !== state.changesCatFilter) {
        return false;
      }
      if (state.changesTypeFilter === "buffed" && entry.change_type !== "buffed") return false;
      if (state.changesTypeFilter === "nerfed" && entry.change_type !== "nerfed") return false;
      if (
        state.changesTypeFilter === "new_removed" &&
        entry.change_type !== "added" &&
        entry.change_type !== "removed"
      ) {
        return false;
      }
      if (state.changesTypeFilter === "adjusted" && entry.change_type !== "adjusted") return false;

      if (qNorm) {
        const diffBlob = (entry.diffs || []).map((d) => `${d.label || d.field} ${d.before} ${d.after}`).join(" ");
        const notesBlob = [...(entry.notes_vi || []), ...(entry.notes_en || [])].join(" ");
        const hay = normalizeText(
          `${entry.name} ${entry.name_vi} ${entry.name_en} ${entry.id} ${CHANGE_CAT_LABELS[entry.category] || ""} ${notesBlob} ${diffBlob}`
        );
        if (!hay.includes(qNorm)) return false;
      }
      return true;
    });

    if (!filtered.length) {
      dom.changesGrid.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <span>${
            activeEntries.length
              ? "Không có thay đổi nào khớp với bộ lọc hoặc từ khóa tìm kiếm hiện tại."
              : "Chưa có thay đổi nào được ghi nhận ở mục này. Nhấn 'Sync 1:1 ngay' để kiểm tra dữ liệu mới nhất."
          }</span>
          ${
            activeEntries.length
              ? '<button type="button" class="btn btn-sm" id="resetChangesFiltersBtn" aria-label="Đặt lại bộ lọc thay đổi phiên bản">Đặt lại bộ lọc</button>'
              : ""
          }
        </div>
      `;
      const resetBtn = document.getElementById("resetChangesFiltersBtn");
      if (resetBtn) {
        resetBtn.addEventListener("click", () => {
          state.changesCatFilter = "all";
          state.changesTypeFilter = "all";
          state.changesSearch = "";
          if (dom.changesSearch) dom.changesSearch.value = "";
          renderChangesPanel();
        });
      }
      return;
    }

    dom.changesGrid.innerHTML = filtered
      .map((entry) => {
        const resolved = resolveChangeEntityIcons(entry);
        const typeMeta = CHANGE_TYPE_META[entry.change_type] || CHANGE_TYPE_META.adjusted;
        const catLabel = CHANGE_CAT_LABELS[entry.category] || entry.category;
        const nameVi = entry.name_vi || entry.name || entry.name_en || entry.id;
        const nameEn = entry.name_en && entry.name_en !== nameVi ? entry.name_en : "";
        const costVal = entry.cost != null ? entry.cost : resolved.entity?.cost ?? null;
        const augTier = normalizeAugmentTier(entry.tier || resolved.entity?.tier);
        const augBadge = augmentTierBadgeMeta(augTier);

        let iconBlock = "";
        if (entry.category === "systems" || !resolved.src) {
          iconBlock = `<div class="change-system-badge" aria-hidden="true">${entry.category === "systems" ? "SYS" : "TFT"}</div>`;
        } else if (entry.category === "traits") {
          iconBlock = `
            <div class="change-entity-icon-wrap">
              <img
                class="change-entity-icon is-trait"
                src="${escapeHtml(resolved.src)}"
                alt="${escapeHtml(nameVi)}"
                width="30"
                height="30"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(resolved)}
              >
            </div>
          `;
        } else {
          const wrapCls =
            entry.category === "champions" && costVal
              ? `change-entity-icon-wrap ${costClass(costVal)}`
              : entry.category === "augments" && augTier
              ? `change-entity-icon-wrap ${augmentTierClass(augTier)}`
              : "change-entity-icon-wrap";
          iconBlock = `
            <div class="${wrapCls}">
              <img
                class="change-entity-icon"
                src="${escapeHtml(resolved.src)}"
                alt="${escapeHtml(nameVi)}"
                width="40"
                height="40"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(resolved)}
              >
            </div>
          `;
        }

        const subParts = [];
        if (nameEn) subParts.push(nameEn);
        if (entry.category === "champions" && costVal) subParts.push(`${costVal} vàng`);
        if (entry.category === "augments" && augBadge) subParts.push(`Lõi ${augBadge.label}`);

        const diffs = Array.isArray(entry.diffs) ? entry.diffs : [];
        const rawNotes = Array.isArray(entry.notes_vi) && entry.notes_vi.length
          ? entry.notes_vi
          : Array.isArray(entry.notes_en)
          ? entry.notes_en
          : [];
        const extraNotes = diffs.length
          ? rawNotes.filter((line) => {
              const s = String(line || "");
              if (!s.trim()) return false;
              const normLine = normalizeText(s);
              const coveredByDiff = diffs.some((d) => {
                const afterStr = normalizeText(d.after ?? "");
                const beforeStr = normalizeText(d.before ?? "");
                if (afterStr && normLine.includes(afterStr) && (s.includes("→") || s.includes("->") || (beforeStr && normLine.includes(beforeStr)))) {
                  return true;
                }
                if (state.changesTab === "pbe" && (normLine.includes("cap nhat mo ta") || normLine.includes("them thong so") || normLine.includes("thay doi"))) {
                  return true;
                }
                return false;
              });
              return !coveredByDiff;
            })
          : rawNotes;
        const notesHtml = extraNotes.length
          ? `<ul class="change-notes-list">${extraNotes.map((line) => `<li>${escapeHtml(line)}</li>`).join("")}</ul>`
          : "";

        const diffsHtml = diffs.length
          ? `<div class="change-diffs-list">${diffs
              .map((d) => {
                const dirKey = String(d.direction || "changed").toLowerCase();
                const dMeta = DIFF_DIR_META[dirKey] || DIFF_DIR_META.changed;
                return `
                  <div class="change-diff-row">
                    <span class="change-diff-field">${escapeHtml(d.label || d.field || "Chỉ số")}</span>
                    <span class="change-diff-vals">
                      <span class="diff-before">${escapeHtml(d.before ?? "—")}</span>
                      <span class="diff-arrow" aria-hidden="true">→</span>
                      <span class="diff-after ${dMeta.cls}">${escapeHtml(d.after ?? "—")}</span>
                      <span class="diff-dir-tag ${dMeta.cls}">${escapeHtml(dMeta.label)}</span>
                    </span>
                  </div>
                `;
              })
              .join("")}</div>`
          : "";

        const augModalRef =
          entry.category === "augments" ? resolved.entity?.id || entry.id || nameVi : "";
        const champModalRef =
          entry.category === "champions"
            ? resolved.entity?.id || resolveChamp(entry.id || entry.name_en || entry.name)?.id || ""
            : "";
        const entityLeftAttrs = augModalRef
          ? `class="change-entity-left change-entity-clickable" data-open-augment-modal="${escapeHtml(augModalRef)}" tabindex="0" role="button" aria-label="Xem thẻ Lõi Công Nghệ ${escapeHtml(nameVi)}"`
          : champModalRef
          ? `class="change-entity-left change-entity-clickable" data-open-champ-modal="${escapeHtml(champModalRef)}" tabindex="0" role="button" aria-label="Xem chi tiết tướng ${escapeHtml(nameVi)}"`
          : 'class="change-entity-left"';

        return `
          <article class="change-card ${typeMeta.cardCls}">
            <div class="change-card-head">
              <div ${entityLeftAttrs}>
                ${iconBlock}
                <div class="change-entity-meta">
                  <h3 class="change-entity-name">
                    <span>${escapeHtml(nameVi)}</span>
                  </h3>
                  ${subParts.length ? `<p class="change-entity-sub">${escapeHtml(subParts.join(" · "))}</p>` : ""}
                </div>
              </div>
              <div class="change-badges-col">
                <span class="change-cat-pill">${escapeHtml(catLabel)}</span>
                <span class="change-type-pill ${typeMeta.cls}">${escapeHtml(typeMeta.label)}</span>
              </div>
            </div>
            ${diffsHtml}
            ${notesHtml}
          </article>
        `;
      })
      .join("");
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

  function togglePreviewComp(compId, { jumpToBuilder = false } = {}) {
    if (jumpToBuilder) {
      state.previewCompId = compId;
      navigateTo(`/builder?preview=${encodeURIComponent(compId)}`);
      if (window.innerWidth < 768) {
        switchMobileTab("panelBoard");
      }
      return;
    }

    state.previewCompId = state.previewCompId === compId ? null : compId;
    renderHexBoard();
    renderCompsList();

    if (state.previewCompId) {
      if (state.activeRoute !== "builder") {
        navigateTo(`/builder?preview=${encodeURIComponent(state.previewCompId)}`);
      }
      if (window.innerWidth < 768) {
        switchMobileTab("panelBoard");
      }
    }
  }

  // ==========================================================================
  // Emblem Advisor Engine & UI (/emblems — Unlimited Emblems Optimal Comps)
  // ==========================================================================
  const EMBLEM_TRAIT_OVERRIDES = {
    da_oceansong19_emblem: "DA_OceanSong19",
    da_illbeats19_emblem: "DA_Illbeats19",
    tft_emblem_changeme: "DA_Prodigy19",
  };
  const EMBLEM_ROLE_PROFILES = {
    DA_Arcanist19: {
      primary: ["Magic Caster", "Magic Fighter", "Magic Specialist"],
      secondary: ["Magic Marksman", "Magic Assassin", "Magic Tank"],
      reason: "Chủ lực phép nhận thêm SMPT & +10 năng lượng mỗi hạ gục",
    },
    DA_Prodigy19: {
      primary: ["Magic Caster", "Magic Tank", "Magic Fighter"],
      secondary: ["Magic Specialist", "Attack Caster", "Hybrid Specialist"],
      reason: "Tung chiêu đều cộng dồn Máu tối đa theo năng lượng tiêu hao",
    },
    DA_Manager19: {
      primary: ["Magic Caster", "Magic Specialist", "Attack Caster"],
      secondary: ["Magic Tank", "Magic Fighter"],
      reason: "Tung kỹ năng liên tục tiếp năng lượng cho đồng minh Ô Hào Quang",
    },
    DA_Virtuosos19: {
      primary: ["Magic Caster", "Attack Caster", "Magic Specialist"],
      secondary: ["Magic Fighter", "Attack Marksman"],
      reason: "Kỹ năng diện rộng gây Mê Hoặc, kích hiệu ứng thưởng Cổ Điển",
    },
    DA_Bodyguard19: {
      primary: ["Attack Tank", "Magic Tank", "Attack Fighter", "Magic Fighter"],
      secondary: ["Attack Specialist", "Magic Specialist"],
      reason: "Tuyến đầu chuyển hóa Giáp/Kháng Phép thành SMCK & SMPT giao tranh",
    },
    DA_Juggernaut19: {
      primary: ["Attack Tank", "Magic Tank", "Attack Fighter", "Magic Fighter"],
      secondary: ["Magic Specialist", "Attack Specialist"],
      reason: "Tuyến đầu Không Thể Cản Phá + khuếch đại sát thương theo Máu tối đa",
    },
    DA_Frontman19: {
      primary: ["Attack Tank", "Magic Tank", "Attack Fighter", "Magic Fighter"],
      secondary: ["Magic Specialist", "Attack Specialist"],
      reason: "Lượng Máu lớn tối ưu đòn đánh phép 12% Máu tối đa mỗi 5 giây",
    },
    DA_Mosher19: {
      primary: ["Attack Fighter", "Attack Assassin", "Magic Fighter", "Attack Marksman"],
      secondary: ["Magic Assassin", "Attack Caster"],
      reason: "Tướng dồn sát thương kết liễu, gây thêm tới 40% sát thương theo Máu mất",
    },
    DA_Renegade19: {
      primary: ["Attack Assassin", "Attack Marksman", "Attack Caster", "Magic Assassin"],
      secondary: ["Attack Fighter", "Magic Caster", "Magic Fighter"],
      reason: "Chủ lực chí mạng tận dụng +40% sát thương chí mạng Ngoại Đạo",
    },
    DA_Swiftstriker19: {
      primary: ["Attack Marksman", "Magic Marksman", "Attack Fighter"],
      secondary: ["Attack Assassin", "Attack Caster"],
      reason: "Đánh tay tốc độ cao liên tục kích sát thương chuẩn theo giai đoạn",
    },
    DA_Hitmaker19: {
      primary: ["Attack Marksman", "Attack Caster", "Magic Marksman"],
      secondary: ["Magic Caster", "Hybrid Specialist", "Attack Specialist"],
      reason: "Xạ thủ/chủ lực tuyến sau tận dụng tối đa sát thương Hitmaker",
    },
    DA_Choreographer19: {
      primary: ["Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Fighter"],
      secondary: ["Attack Tank", "Magic Tank", "Attack Caster"],
      reason: "Linh hoạt hàng trước (+25% hồi máu/lá chắn) hoặc hàng sau (+20% tốc đánh)",
    },
    DA_Pentakill19: {
      primary: ["Attack Fighter", "Magic Fighter", "Attack Marksman", "Magic Caster"],
      secondary: ["Attack Assassin", "Attack Tank", "Magic Tank"],
      reason: "Chủ lực nhận khuếch đại sát thương & giảm sát thương khi hạ gục",
    },
    DA_KDA19: {
      primary: ["Magic Caster", "Attack Marksman", "Magic Fighter", "Attack Fighter"],
      secondary: ["Attack Caster", "Magic Tank", "Attack Tank"],
      reason: "Đứng Ô Hào Quang K/DA nhận tối đa Máu, SMCK & SMPT",
    },
    DA_IonicSpark19: {
      primary: ["Magic Fighter", "Magic Caster", "Magic Tank", "Attack Marksman"],
      secondary: ["Attack Fighter", "Attack Tank"],
      reason: "Khai thác sát thương & nội tại xuyên tuyến của Ionic Spark",
    },
    DA_Heartsteel19: {
      primary: ["Attack Fighter", "Magic Caster", "Attack Marksman", "Magic Tank"],
      secondary: ["Magic Fighter", "Attack Tank", "Attack Caster"],
      reason: "Kích hoạt hiệu ứng Bias (+125% thưởng Heartsteel) trên chủ lực",
    },
    DA_OceanSong19: {
      primary: ["Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Tank"],
      secondary: ["Magic Fighter", "Attack Tank", "Attack Caster"],
      reason: "Tối ưu sát thương hoặc chống chịu trong đội hình Beach Pop",
    },
    DA_DemonVision19: {
      primary: ["Attack Fighter", "Attack Marksman", "Attack Assassin", "Magic Fighter"],
      secondary: ["Magic Tank", "Attack Tank", "Magic Caster"],
      reason: "Cầm Ấn Rock gia tăng sức mạnh giao tranh trực diện",
    },
    DA_TrueDamage19: {
      primary: ["Attack Marksman", "Magic Caster", "Attack Assassin", "Attack Fighter"],
      secondary: ["Magic Fighter", "Attack Caster"],
      reason: "Chủ lực hưởng sát thương chuẩn & hiệu ứng Bling True Damage",
    },
    DA_GlitterBomb19: {
      primary: ["Magic Caster", "Attack Caster", "Magic Specialist"],
      secondary: ["Magic Marksman", "Magic Fighter"],
      reason: "Tung chiêu nhanh truyền tốc đánh & năng lượng Hyperpop cho đồng minh",
    },
    DA_Illbeats19: {
      primary: ["Attack Fighter", "Attack Marksman", "Magic Fighter", "Magic Tank"],
      secondary: ["Attack Tank", "Magic Caster"],
      reason: "Tận dụng nhịp điệu Illbeats nâng sức mạnh giao tranh",
    },
    DA_Jazz19: {
      primary: ["Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Tank"],
      secondary: ["Magic Fighter", "Attack Caster", "Attack Tank"],
      reason: "Chủ lực tận dụng chỉ số cộng thêm toàn diện từ mốc Jazz",
    },
  };
  const TOP_FLEX_TANKS_CLIENT = new Set([
    "DA_Rell19",
    "DA_DrMundo19",
    "DA_Garen19",
    "DA_Alistar19",
    "DA_KSante19",
    "DA_Amumu19",
    "DA_Thresh19",
    "DA_Leona19",
    "DA_Yorick19",
    "DA_Zac19",
    "DA_Wukong19",
    "DA_Braum19",
    "DA_Swain19",
    "DA_Ekko19",
  ]);
  const BRUISER_FRONTLINE_IDS_CLIENT = new Set([
    "DA_Vi19",
    "DA_Mordekaiser19",
    "DA_LeeSin19",
    "DA_Nunu19",
    "DA_Yone19",
    "DA_Yasuo19",
    "DA_Jax19",
    "DA_Smeech19",
    "DA_BaronNashor19",
  ]);
  const TANK_TRAIT_IDS_CLIENT = new Set(["DA_Bodyguard19", "DA_Juggernaut19", "DA_Frontman19"]);
  const SET19_TANK_FALLBACK_ITEMS = ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"];
  const SET19_AD_FALLBACK_ITEMS = ["DA_InfinityEdge", "DA_LastWhisper", "DA_SpearOfShojin"];
  const SET19_AP_FALLBACK_ITEMS = ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_SpearOfShojin"];
  const TIER_BASE_RANK = { "S+": 1.0, S: 0.92, A: 0.78, B: 0.62, C: 0.45 };

  // Fallback core Set 19 unlock rules (overridden/enriched by /api/unlocks or data/unlocks.json)
  const FALLBACK_UNLOCK_RULES_CLIENT = {
    DA_Smeech19: { commit_group: "smeech_9traits", is_hard_commit: false, level_required: 9, requires_non_unique_traits: 9, condition_vi: "Cấp 9 + Kích hoạt từ 9 tộc/hệ không duy nhất." },
    DA_Sona19: { commit_group: "sona_collab", is_hard_commit: true, level_required: 10, requires_collab: true, condition_vi: "Cấp 10 + Collab truyền cảm hứng 20 lần." },
    DA_BaronNashor19: { commit_group: "baron_malz", is_hard_commit: true, requires_any_units: ["DA_Malzahar19"], condition_vi: "5 nhạc cụ Baron + Malzahar gây 60k sát thương." },
    DA_Rakan19: { commit_group: "rakan_streak", is_hard_commit: false, level_required: 8, special_quest: true, condition_vi: "Thắng 4 hoặc Thua 3 liên tiếp ở Cấp 8+." },
    DA_Mordekaiser19: { commit_group: "pentakill", is_hard_commit: true, requires_traits_any: [["DA_Pentakill19", 3]], condition_vi: "9 cấp sao tướng Pentakill khác nhau." },
    DA_Teemo19: { commit_group: "hyperpop", is_hard_commit: true, requires_traits_any: [["DA_GlitterBomb19", 2]], condition_vi: "Thu thập 900 Phấn Khích Hyperpop." },
    DA_Kobuko19: { commit_group: "hyperpop", is_hard_commit: true, requires_traits_any: [["DA_GlitterBomb19", 2]], condition_vi: "Ziggs 2 sao mang 1 trang bị." },
    DA_Lulu19: { commit_group: "hyperpop", is_hard_commit: true, requires_traits_any: [["DA_GlitterBomb19", 2]], condition_vi: "Hyperpop tung chiêu 10 lần khi kích hệ." },
    DA_Tristana19: { commit_group: "hyperpop", is_hard_commit: true, requires_traits_any: [["DA_GlitterBomb19", 2]], condition_vi: "5 hạ gục khi kích Hyperpop." },
    DA_AkaliKDA19: { commit_group: "kda_akali", is_hard_commit: true, exclusive_with: ["DA_Akali_TrueDamage19"], requires_traits_any: [["DA_KDA19", 3]], condition_vi: "12 cấp sao K/DA khi chưa mở Akali True Damage." },
    DA_Akali_TrueDamage19: { commit_group: "td_akali", is_hard_commit: true, exclusive_with: ["DA_AkaliKDA19"], requires_traits_any: [["DA_TrueDamage19", 3]], condition_vi: "320 Hào Nhoáng True Damage khi chưa mở Akali K/DA." },
    DA_Gwen19: { commit_group: "ionic_gwen", is_hard_commit: true, requires_traits_any: [["DA_IonicSpark19", 3]], condition_vi: "Ionic Spark cổ vũ 250 lần." },
    DA_Taliyah19: { commit_group: "beachpop_taliyah", is_hard_commit: true, requires_traits_any: [["DA_OceanSong19", 3]], condition_vi: "1 tướng mỗi bậc 1–5 vàng trong ô Beach Pop." },
    DA_Thresh19: { commit_group: "classical_thresh", is_hard_commit: true, requires_traits_any: [["DA_Virtuosos19", 2]], condition_vi: "275s Mê Hoặc bởi tướng Cổ Điển." },
    DA_Seraphine19_Indie: { commit_group: "seraphine_reroll", is_hard_commit: true, condition_vi: "Roll 4 lần trước đi chợ Stage 2." },
    DA_Janna19: { commit_group: "gufeng_xayah", is_hard_commit: false, requires_any_units: ["DA_Xayah19"], condition_vi: "25 lợi tức khi triển khai Xayah." },
    DA_LeeSin19: { commit_group: "gufeng_xayah", is_hard_commit: false, requires_any_units: ["DA_Xayah19"], condition_vi: "40 sát thương Linh Thú khi triển khai Xayah." },
    DA_Wukong19: { commit_group: "gufeng_xayah", is_hard_commit: false, requires_any_units: ["DA_Xayah19"], condition_vi: "25k sát thương khi triển khai Xayah." },
    DA_Aphelios19: { commit_group: "trait_gated", is_hard_commit: false, requires_any_units: ["DA_Alune19", "DA_Yone19"], condition_vi: "Alune 2★ hoặc Yone 2★." },
    DA_Tibbers19: { commit_group: "trait_gated", is_hard_commit: false, requires_any_units: ["DA_Annie19"], condition_vi: "Annie 2★ mang 1 đồ." },
    DA_Alune19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_Heartsteel19", 2], ["DA_Prodigy19", 2]], condition_vi: "4 tướng Heartsteel/Phi Thường." },
    DA_Jinx19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_IonicSpark19", 2], ["DA_Hitmaker19", 2]], condition_vi: "3 đồ trên tướng Ionic/Hitmaker." },
    DA_Kayle19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_Pentakill19", 2], ["DA_Swiftstriker19", 2]], condition_vi: "4 tướng Pentakill/Tốc Kích." },
    DA_Vayne19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_DemonVision19", 2], ["DA_Trickshot19", 2]], condition_vi: "5★ Rock/Xạ Thuật Sư." },
    DA_Yasuo19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_TrueDamage19", 2], ["DA_Mosher19", 2]], condition_vi: "6★ True Damage/Đồ Tể." },
    DA_Zac19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_OceanSong19", 2], ["DA_Juggernaut19", 2]], condition_vi: "5 tướng Beach Pop/Dũng Sĩ." },
    DA_Evelynn19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_KDA19", 2], ["DA_Renegade19", 2]], condition_vi: "3 tướng K/DA/Ngoại Đạo." },
    DA_Ashe19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_OceanSong19", 2]], condition_vi: "1 tướng Beach Pop mang 2 đồ." },
    DA_Samira19: { commit_group: "trait_gated", is_hard_commit: false, requires_traits_any: [["DA_Virtuosos19", 1], ["DA_Renegade19", 1], ["DA_Trickshot19", 1]], condition_vi: "2 đồ trên Cổ Điển/Ngoại Đạo/Xạ Thuật Sư." },
    DA_Pyke19: { commit_group: "flex_universal", is_hard_commit: false, condition_vi: "85 vàng cuối giao tranh." },
    DA_Vladimir19: { commit_group: "flex_universal", is_hard_commit: false, condition_vi: "1 tướng ở 2 hàng đầu." },
    DA_Alistar19: { commit_group: "flex_universal", is_hard_commit: false, condition_vi: "Giáp Lưới trên Thuật Sư/Xạ Thủ." },
  };

  function getUnlockRuleClient(cid) {
    const map = state.unlockCatalog?.unlock_rules || FALLBACK_UNLOCK_RULES_CLIENT;
    return map[cid] || FALLBACK_UNLOCK_RULES_CLIENT[cid] || null;
  }

  function isNonUniqueTraitClient(tr) {
    if (!tr) return false;
    const tidLow = String(tr.id || "").toLowerCase();
    if (["uniquetrait", "indietrait", "risingstar", "superstar", "mysticinstrument"].some((tok) => tidLow.includes(tok))) {
      return false;
    }
    const bps = tr.breakpoints || [];
    if (!bps.length) return false;
    return !(bps.length === 1 && bps[0] === 1);
  }

  const SONA_PRODUCER_BANDS_CLIENT = [
    "DA_KDA19",
    "DA_Heartsteel19",
    "DA_Pentakill19",
    "DA_TrueDamage19",
    "DA_IonicSpark19",
  ];

  const SET19_SHOP_ODDS_VI_CLIENT = {
    5: "Rate Lv.5: 45/33/20/2/0%",
    6: "Rate Lv.6: 30/40/25/5/0%",
    7: "Rate Lv.7: 16/30/43/10/1%",
    8: "Rate Lv.8: 15/20/32/30/3%",
    9: "Rate Lv.9: 10/17/25/33/15%",
    10: "Rate Lv.10: 5/10/20/40/25% + 7v",
  };

  const EXODIA_SONA_FULL_FLEX_CLIENT = [
    "DA_Sona19",
    "DA_Smeech19",
    "DA_DrMundo19",
    "DA_Leona19",
    "DA_Garen19",
    "DA_Mel19",
    "DA_19_Ahri",
    "DA_KSante19",
    "DA_Galio19",
    "DA_Swain19",
  ];

  const EXODIA_SONA_LV9_BRIDGE_CLIENT = [
    "DA_DrMundo19",
    "DA_Leona19",
    "DA_Garen19",
    "DA_Mel19",
    "DA_19_Ahri",
    "DA_KSante19",
    "DA_Galio19",
    "DA_Swain19",
    "DA_Lucian19",
  ];

  const EXODIA_CORE_SET_CLIENT = new Set(EXODIA_SONA_FULL_FLEX_CLIENT);

  const EARLY_SONA_PRIORITY_UNITS_CLIENT = new Set([
    "DA_KSante19",
    "DA_Swain19",
    "DA_Galio19",
    "DA_Braum19",
    "DA_Taric19",
    "DA_Illaoi19",
    "DA_Nasus19",
    "DA_Renekton19",
    "DA_Zoe19",
    "DA_Lucian19",
    "DA_Ezreal19",
    "DA_RenataGlasc19",
    "DA_Lux19",
    "DA_Karthus19",
  ]);

  const EXODIA_WORTHY_COLLAB_UNITS_CLIENT = new Set([
    "DA_DrMundo19",
    "DA_Rell19",
    "DA_Zeri19",
    "DA_MissFortune19",
    "DA_Vi19",
    "DA_Nunu19",
    "DA_Vladimir19",
    "DA_TwistedFate19",
    "DA_Mel19",
    "DA_19_Ahri",
    "DA_Garen19",
    "DA_Leona19",
    "DA_Shyvana19",
    "DA_Yuumi19",
    "DA_Aurora19",
    "DA_Jinx19",
    "DA_Xayah19",
    "DA_Yone19",
    "DA_Jhin19",
    "DA_KSante19",
    "DA_Galio19",
    "DA_Swain19",
    "DA_Braum19",
  ]);

  function pickSonaProducerBandClient(champIds, emblemTraitCounts) {
    const counts = new Map();
    for (const cid of champIds || []) {
      if (cid === "DA_Sona19" || !state.champById.has(cid)) continue;
      for (const tid of state.champById.get(cid)?.traits || []) {
        if (SONA_PRODUCER_BANDS_CLIENT.includes(tid)) {
          counts.set(tid, (counts.get(tid) || 0) + 1);
        }
      }
    }
    if (emblemTraitCounts) {
      for (const tid of SONA_PRODUCER_BANDS_CLIENT) {
        const ec = emblemTraitCounts.get(tid) || 0;
        if (ec > 0) counts.set(tid, (counts.get(tid) || 0) + ec);
      }
    }
    const kdaTr = state.traitById.get("DA_KDA19");
    if (kdaTr) {
      const kdaCnt = counts.get("DA_KDA19") || 0;
      const oldBp = activeBpClient(kdaTr.breakpoints || [], kdaCnt);
      const newBp = activeBpClient(kdaTr.breakpoints || [], kdaCnt + 1);
      if (newBp != null && (oldBp == null || newBp > oldBp)) {
        return { traitId: "DA_KDA19", bp: newBp };
      }
    }
    for (const tid of ["DA_Heartsteel19", "DA_IonicSpark19", "DA_Pentakill19", "DA_TrueDamage19"]) {
      const tr = state.traitById.get(tid);
      if (!tr) continue;
      const cnt = counts.get(tid) || 0;
      const oldBp = activeBpClient(tr.breakpoints || [], cnt);
      const newBp = activeBpClient(tr.breakpoints || [], cnt + 1);
      if (newBp != null && (oldBp == null || newBp > oldBp)) {
        return { traitId: tid, bp: newBp };
      }
    }
    return { traitId: "DA_Heartsteel19", bp: 1 };
  }

  function countActiveNonUniqueTraitsClient(champIds, emblemTraitCounts, extraCollabSet = null) {
    const uniqueIds = Array.from(new Set((champIds || []).filter((cid) => state.champById.has(cid))));
    const counts = new Map();
    for (const cid of uniqueIds) {
      const trs = (state.champById.get(cid)?.traits || []).slice();
      if (extraCollabSet && extraCollabSet.has(cid) && !trs.includes("DA_Collab19")) {
        trs.push("DA_Collab19");
      }
      for (const tid of trs) {
        counts.set(tid, (counts.get(tid) || 0) + 1);
      }
    }
    if (uniqueIds.includes("DA_Sona19")) {
      const { traitId } = pickSonaProducerBandClient(uniqueIds, emblemTraitCounts);
      if (traitId) counts.set(traitId, (counts.get(traitId) || 0) + 1);
    }
    if (emblemTraitCounts) {
      for (const [tid, eCnt] of emblemTraitCounts.entries()) {
        if (eCnt <= 0) continue;
        const nonNative = uniqueIds.filter((cid) => !(state.champById.get(cid)?.traits || []).includes(tid)).length;
        const eff = Math.min(eCnt, nonNative);
        if (eff > 0) counts.set(tid, (counts.get(tid) || 0) + eff);
      }
    }
    const active = [];
    for (const [tid, cnt] of counts.entries()) {
      const tr = state.traitById.get(tid);
      if (!tr || !isNonUniqueTraitClient(tr)) continue;
      const bp = activeBpClient(tr.breakpoints || [], cnt);
      if (bp != null) {
        active.push({
          id: tid,
          name: traitDisplayName(tr),
          count: cnt,
          active_breakpoint: bp,
          breakpoints: (tr.breakpoints || []).slice(),
          icon_url: tr.icon_url || "",
          online_icon_url: tr.online_icon_url || "",
        });
      }
    }
    active.sort((a, b) => (b.active_breakpoint || 0) - (a.active_breakpoint || 0) || b.count - a.count || a.name.localeCompare(b.name, "vi"));
    return active;
  }

  function getHardCommitGroupsClient(champIds) {
    const groups = new Map();
    for (const cid of champIds || []) {
      const rule = getUnlockRuleClient(cid);
      if (rule && rule.is_hard_commit) {
        const g = String(rule.commit_group || "");
        if (!groups.has(g)) groups.set(g, []);
        groups.get(g).push(cid);
      }
    }
    return groups;
  }

  function canAddUnitUnlockSafeClient(
    candId,
    currentBoard,
    emblemTraitCounts,
    targetLevel,
    { allowTargets = null, allowCollabIds = null, strictFinal = false } = {}
  ) {
    const rule = getUnlockRuleClient(candId);
    if (!rule) return true;
    const boardAfter = Array.from(new Set((currentBoard || []).concat(candId)));
    const boardSet = new Set(boardAfter);

    for (const excl of rule.exclusive_with || []) {
      if (boardSet.has(excl)) return false;
    }

    const candGrp = String(rule.commit_group || "");
    if (rule.is_hard_commit) {
      const existing = getHardCommitGroupsClient((currentBoard || []).filter((x) => x !== candId));
      for (const exGrp of existing.keys()) {
        if (exGrp !== candGrp) return false;
      }
    }

    if (["DA_Smeech19", "DA_Sona19", "DA_BaronNashor19", "DA_Rakan19", "DA_Seraphine19_Indie"].includes(candId)) {
      if (!allowTargets || !allowTargets.has(candId)) {
        if (candId === "DA_Smeech19") {
          if (targetLevel < 9 || !strictFinal) return false;
          if (countActiveNonUniqueTraitsClient(boardAfter, emblemTraitCounts, allowCollabIds).length < 9) return false;
        } else if (candId === "DA_Sona19") {
          if (!allowCollabIds || !allowCollabIds.size || targetLevel < 10) return false;
        } else if (candId === "DA_BaronNashor19") {
          if (!boardSet.has("DA_Malzahar19")) return false;
        } else if (candId === "DA_Rakan19") {
          if (targetLevel < 8 || !strictFinal) return false;
        } else if (candId === "DA_Seraphine19_Indie") {
          if (!strictFinal) return false;
        }
      }
    }

    if (candGrp === "flex_universal") return true;

    const traitTotals = new Map();
    for (const cid of boardAfter) {
      for (const tid of state.champById.get(cid)?.traits || []) {
        traitTotals.set(tid, (traitTotals.get(tid) || 0) + 1);
      }
    }
    if (emblemTraitCounts) {
      for (const [tid, eCnt] of emblemTraitCounts.entries()) {
        const nonNative = boardAfter.filter((x) => !(state.champById.get(x)?.traits || []).includes(tid)).length;
        traitTotals.set(tid, (traitTotals.get(tid) || 0) + Math.min(eCnt, nonNative));
      }
    }

    const reqUnits = rule.requires_any_units || [];
    const reqTraits = rule.requires_traits_any || [];
    const orMode = Boolean(rule.requires_or_mode);

    const unitOk = !reqUnits.length || reqUnits.some((u) => boardSet.has(u));
    let traitOk = true;
    if (reqTraits.length) {
      if (strictFinal) {
        traitOk = reqTraits.some(([tid, minCnt]) => (traitTotals.get(tid) || 0) >= minCnt);
      } else {
        traitOk = reqTraits.some(
          ([tid, minCnt]) =>
            (emblemTraitCounts && emblemTraitCounts.has(tid)) ||
            (traitTotals.get(tid) || 0) >= Math.min(minCnt, 2)
        );
      }
    }

    if (reqUnits.length && reqTraits.length && orMode) {
      if (!(unitOk || traitOk)) return false;
    } else {
      if (reqUnits.length && !unitOk) return false;
      if (reqTraits.length && !traitOk) return false;
    }
    return true;
  }

  function checkBoardUnlockCompatibilityClient(
    champIds,
    emblemTraitCounts,
    targetLevel,
    { allowTargets = null, allowCollabIds = null } = {}
  ) {
    const uniqueIds = Array.from(new Set((champIds || []).filter((cid) => state.champById.has(cid))));
    const boardSet = new Set(uniqueIds);
    const violations = [];
    if (boardSet.has("DA_AkaliKDA19") && boardSet.has("DA_Akali_TrueDamage19")) {
      violations.push("Không thể mở khóa đồng thời Akali K/DA và Akali True Damage.");
    }
    const hardGroups = getHardCommitGroupsClient(uniqueIds);
    if (hardGroups.size >= 2) {
      const labels = state.unlockCatalog?.commit_group_labels || {};
      const names = Array.from(hardGroups.keys()).map((g) => labels[g] || g);
      violations.push(`Xung đột lộ trình mở khóa giữa ${names.slice(0, 3).join(" và ")}.`);
    }
    for (const cid of uniqueIds) {
      const rule = getUnlockRuleClient(cid);
      if (!rule) continue;
      const ok = canAddUnitUnlockSafeClient(
        cid,
        uniqueIds.filter((x) => x !== cid),
        emblemTraitCounts,
        targetLevel,
        { allowTargets, allowCollabIds, strictFinal: true }
      );
      if (!ok) {
        const cname = champDisplayName(state.champById.get(cid));
        violations.push(`Không đủ điều kiện mở khóa ${cname}: ${rule.condition_vi || ""}`);
      }
    }
    return { valid: violations.length === 0, violations: Array.from(new Set(violations)) };
  }

  function isEmblemItemClient(item) {
    if (!item) return false;
    return item.category === "emblem" || String(item.id || "").toLowerCase().includes("emblem");
  }

  function emblemCraftTypeClient(item) {
    const comps = (item?.components || []).map((c) => String(c || "").toLowerCase());
    if (comps.some((c) => c.includes("spatula"))) return "spatula";
    if (comps.some((c) => c.includes("fryingpan") || c.includes("pan"))) return "pan";
    return "elusive";
  }

  function resolveEmblemTraitClient(item) {
    if (!item) return null;
    const rawId = String(item.id || "").toLowerCase();
    const overrideTid = EMBLEM_TRAIT_OVERRIDES[rawId];
    if (overrideTid && state.traitById.has(overrideTid)) {
      return state.traitById.get(overrideTid);
    }
    const baseId = rawId.replace(/_emblem$/i, "");
    for (const tr of state.traits) {
      if (String(tr.id || "").toLowerCase() === baseId) return tr;
    }
    const enClean = normalizeText(String(item.name_en || "").replace(/\s*emblem$/i, ""));
    const viClean = normalizeText(String(item.name_vi || item.name || "").replace(/^(an|ấn)\s+/i, ""));
    for (const tr of state.traits) {
      if (enClean && normalizeText(tr.name_en) === enClean) return tr;
      if (viClean && (normalizeText(tr.name_vi) === viClean || normalizeText(tr.name) === viClean)) return tr;
    }
    return null;
  }

  function listEmblemInfosClient() {
    const nativeCounts = new Map();
    for (const ch of state.champions) {
      for (const tid of ch.traits || []) {
        nativeCounts.set(tid, (nativeCounts.get(tid) || 0) + 1);
      }
    }
    const out = [];
    for (const it of state.items) {
      if (!isEmblemItemClient(it)) continue;
      const tr = resolveEmblemTraitClient(it);
      if (!tr) continue;
      out.push({
        id: it.id,
        name: itemDisplayName(it),
        name_en: it.name_en || "",
        name_vi: it.name_vi || it.name || "",
        icon_url: it.icon_url || "",
        online_icon_url: it.online_icon_url || "",
        components: Array.isArray(it.components) ? it.components.slice() : [],
        craft_type: emblemCraftTypeClient(it),
        desc: it.desc_vi || it.desc || it.desc_en || "",
        trait_id: tr.id,
        trait_name: traitDisplayName(tr),
        trait_icon_url: tr.icon_url || "",
        trait_online_icon_url: tr.online_icon_url || "",
        trait_breakpoints: Array.isArray(tr.breakpoints) ? tr.breakpoints.slice() : [],
        native_unit_count: nativeCounts.get(tr.id) || 0,
      });
    }
    out.sort((a, b) => a.name.localeCompare(b.name, "vi"));
    return out;
  }

  function resolveEmblemRefClient(ref, infos) {
    const raw = String(ref || "").trim();
    if (!raw) return null;
    const low = raw.toLowerCase();
    for (const info of infos) {
      if (info.id.toLowerCase() === low || info.trait_id.toLowerCase() === low) return info;
    }
    const norm = normalizeText(raw);
    const noPrefix = norm.replace(/^an\s+/, "");
    const noSuffix = norm.replace(/\s*emblem$/, "");
    for (const info of infos) {
      const cands = [
        normalizeText(info.name),
        normalizeText(info.name_vi),
        normalizeText(info.name_en),
        normalizeText(info.trait_name),
        normalizeText(info.name_vi || info.name).replace(/^an\s+/, ""),
        normalizeText(info.name_en).replace(/\s*emblem$/, ""),
      ];
      if (cands.includes(norm) || cands.includes(noPrefix) || cands.includes(noSuffix)) return info;
    }
    return null;
  }

  function buildEmblemRoutePath() {
    if (!state.selectedEmblems.length) return "/emblems";
    const qs = new URLSearchParams();
    qs.set("e", state.selectedEmblems.join(","));
    if (state.emblemTargetLevel !== 8) qs.set("lvl", String(state.emblemTargetLevel));
    if (state.emblemFocusMode !== "optimal") qs.set("mode", state.emblemFocusMode);
    return `/emblems?${qs.toString()}`;
  }

  function syncEmblemRouteUrl() {
    if (state.activeRoute !== "emblems") return;
    const canonical = buildEmblemRoutePath();
    const targetHref = routeHref(canonical);
    if (IS_FILE_PROTOCOL) {
      if (window.location.hash !== targetHref) {
        window.history.replaceState(null, "", targetHref);
      }
    } else {
      const currentFull = `${window.location.pathname}${window.location.search}`;
      if (currentFull !== targetHref) {
        try {
          window.history.replaceState({ route: canonical }, "", targetHref);
        } catch {
          // Ignore pushState restrictions
        }
      }
    }
  }

  function activeBpClient(breakpoints, count) {
    let active = null;
    for (const bp of (breakpoints || []).slice().sort((a, b) => a - b)) {
      if (count >= bp) active = bp;
    }
    return active;
  }

  function practicalBpsClient(trait, poolSize, emblemCount, maxSlots = 10) {
    const bps = (trait?.breakpoints || []).slice().sort((a, b) => a - b);
    const cap = Math.min(poolSize + Math.max(emblemCount, 5), Math.max(10, maxSlots));
    const valid = bps.filter((bp) => bp <= cap);
    return valid.length ? valid : bps.slice(0, 1);
  }

  function highestReachableBpClient(trait, poolSize, emblemCount, boardSlots) {
    const maxPos = Math.min(poolSize + emblemCount, boardSlots);
    const bps = (trait?.breakpoints || []).slice().sort((a, b) => a - b);
    let best = bps.length ? bps[0] : 1;
    for (const bp of bps) {
      if (bp <= maxPos) best = bp;
    }
    return best;
  }

  function isTrueTankClient(champ) {
    return String(champ?.role || "").toLowerCase().includes("tank");
  }

  function isBruiserFrontlineClient(champ) {
    return !isTrueTankClient(champ) && BRUISER_FRONTLINE_IDS_CLIENT.has(champ?.id);
  }

  function isFrontlineClient(champ) {
    return isTrueTankClient(champ);
  }

  function isTrueCarryClient(champ) {
    if (isTrueTankClient(champ)) return false;
    const role = String(champ?.role || "").toLowerCase();
    return (
      role.includes("marksman") ||
      role.includes("caster") ||
      role.includes("assassin") ||
      role.includes("fighter") ||
      role.includes("specialist")
    );
  }

  function isCarryClient(champ) {
    return isTrueCarryClient(champ);
  }

  function roleQuotasClient(boardLevel) {
    const lvl = Math.max(4, Number(boardLevel) || 8);
    if (lvl <= 6) return { minTanks: 2, idealTanks: 2, maxTanks: 4, minCarries: 2, idealCarries: 3 };
    if (lvl === 7) return { minTanks: 2, idealTanks: 3, maxTanks: 4, minCarries: 2, idealCarries: 3 };
    if (lvl === 8) return { minTanks: 2, idealTanks: 3, maxTanks: 5, minCarries: 2, idealCarries: 4 };
    return { minTanks: 3, idealTanks: 4, maxTanks: 5, minCarries: 2, idealCarries: 4 };
  }

  function champPowerClient(champ, metaFreq) {
    const costMap = { 1: 12, 2: 20, 3: 32, 4: 50, 5: 62, 7: 14 };
    const base = costMap[champ?.cost] ?? 25;
    const freqBonus = Math.min(14, (metaFreq.get(champ?.id) || 0) * 0.9);
    return base + freqBonus;
  }

  function holderAffinityClient(champ, traitId, traitName = "") {
    const prof = EMBLEM_ROLE_PROFILES[traitId];
    const role = champ?.role || "";
    const label = traitName || (state.traitById.has(traitId) ? traitDisplayName(state.traitById.get(traitId)) : traitId);
    if (prof) {
      if (prof.primary.includes(role)) {
        if (TANK_TRAIT_IDS_CLIENT.has(traitId) && !isTrueTankClient(champ) && !isBruiserFrontlineClient(champ)) {
          return { score: 14, reason: `Đấu sĩ cận chiến cầm Ấn ${label} gia tăng chống chịu và giữ mốc hệ` };
        }
        return { score: 30, reason: prof.reason };
      }
      if (prof.secondary.includes(role)) return { score: 18, reason: prof.reason };
      if (isTrueTankClient(champ)) {
        return {
          score: 3,
          reason: `Tướng chống chịu cầm Ấn ${label} giữ mốc tộc/hệ, nhường đủ 3 trang bị sát thương cho chủ lực`,
        };
      }
      return { score: 3, reason: `Tướng chủ chốt cầm Ấn ${label} hoàn thiện mốc tộc/hệ mục tiêu` };
    }
    if (isTrueTankClient(champ)) {
      return { score: 10, reason: `Tướng chống chịu cầm Ấn ${label} kích hoạt mốc tộc/hệ mục tiêu` };
    }
    return { score: 12, reason: `Tướng chủ chốt cầm Ấn ${label} hoàn thiện mốc tộc/hệ mục tiêu` };
  }

  function computeTraitsWithEmblemsClient(champIds, emblemTraitCounts) {
    const uniqueIds = Array.from(new Set(champIds.filter((cid) => state.champById.has(cid))));
    const counts = new Map();
    for (const cid of uniqueIds) {
      for (const tid of state.champById.get(cid).traits || []) {
        counts.set(tid, (counts.get(tid) || 0) + 1);
      }
    }
    for (const [tid, eCnt] of emblemTraitCounts.entries()) {
      if (eCnt <= 0) continue;
      const nonNative = uniqueIds.filter((cid) => !(state.champById.get(cid).traits || []).includes(tid)).length;
      const eff = Math.min(eCnt, nonNative);
      if (eff > 0) counts.set(tid, (counts.get(tid) || 0) + eff);
    }
    const list = [];
    for (const [tid, cnt] of counts.entries()) {
      const tr = state.traitById.get(tid);
      if (!tr) continue;
      const bps = (tr.breakpoints || []).slice().sort((a, b) => a - b);
      const bpStyles = tr.breakpoint_styles || inferTraitBreakpointStyles(tr);
      const entry = {
        id: tid,
        name: traitDisplayName(tr),
        count: cnt,
        active_breakpoint: activeBpClient(bps, cnt),
        breakpoints: bps,
        breakpoint_styles: bpStyles,
        icon_url: tr.icon_url || "",
        online_icon_url: tr.online_icon_url || "",
      };
      entry.style = resolveTraitStyle(entry);
      list.push(entry);
    }
    return normalizeAndSortTraitSummaries(list);
  }

  function assignEmblemsToBoardClient(champIds, selectedInfos, coreSet, metaFreq) {
    const validChamps = champIds.map((cid) => state.champById.get(cid)).filter(Boolean);
    if (!validChamps.length || !selectedInfos.length) return { holders: [], placed: 0 };

    const order = selectedInfos.slice().sort((a, b) => {
      const ca = validChamps.filter((c) => !(c.traits || []).includes(a.trait_id)).length;
      const cb = validChamps.filter((c) => !(c.traits || []).includes(b.trait_id)).length;
      return ca - cb || a.trait_id.localeCompare(b.trait_id);
    });

    const assigned = new Map();
    const reasons = new Map();
    let placed = 0;

    for (const emb of order) {
      let bestChamp = null;
      let bestScore = -1e9;
      let bestReason = "";
      const trObj = state.traitById.get(emb.trait_id);
      const tLabel = trObj ? traitDisplayName(trObj) : emb.trait_name || emb.trait_id;
      for (const ch of validChamps) {
        if ((ch.traits || []).includes(emb.trait_id)) continue;
        const cur = assigned.get(ch.id) || [];
        if (cur.length >= 3) continue;
        if (cur.some((x) => x.trait_id === emb.trait_id)) continue;

        const aff = holderAffinityClient(ch, emb.trait_id, tLabel);
        const pwr = champPowerClient(ch, metaFreq) * 0.40;
        let roleFitBonus = 0;
        if (TANK_TRAIT_IDS_CLIENT.has(emb.trait_id)) {
          if (isTrueTankClient(ch)) roleFitBonus = 14;
          else if (isBruiserFrontlineClient(ch)) roleFitBonus = 6;
          else roleFitBonus = -14;
        }
        let coreBonus = 0;
        if (coreSet && coreSet.has(ch.id)) {
          coreBonus = aff.score >= 25 ? 7 : -12;
        } else if (ch.cost >= 4) {
          coreBonus = 4;
        }
        const score = aff.score * 1.4 + pwr + roleFitBonus + coreBonus - cur.length * 20;
        if (score > bestScore) {
          bestScore = score;
          bestChamp = ch;
          bestReason = aff.reason;
        }
      }
      if (bestChamp) {
        if (!assigned.has(bestChamp.id)) assigned.set(bestChamp.id, []);
        if (!reasons.has(bestChamp.id)) reasons.set(bestChamp.id, []);
        assigned.get(bestChamp.id).push(emb);
        if (bestReason && !reasons.get(bestChamp.id).includes(bestReason)) {
          reasons.get(bestChamp.id).push(bestReason);
        }
        placed += 1;
      }
    }

    const holders = [];
    for (const cid of champIds) {
      const embs = assigned.get(cid);
      if (!embs || !embs.length) continue;
      const ch = state.champById.get(cid);
      holders.push({
        champion_id: cid,
        champion_name: champDisplayName(ch),
        cost: ch.cost || 1,
        emblem_ids: embs.map((e) => e.id),
        emblem_names: embs.map((e) => e.name),
        reason: (reasons.get(cid) || []).slice(0, 2).join("; "),
      });
    }
    holders.sort(
      (a, b) =>
        b.emblem_ids.length - a.emblem_ids.length ||
        b.cost - a.cost ||
        a.champion_name.localeCompare(b.champion_name, "vi")
    );
    return { holders, placed };
  }

  function autoPositionClient(champIds, coreSet) {
    const front = [];
    const mid = [];
    const back = [];
    for (const cid of champIds) {
      const ch = state.champById.get(cid);
      if (!ch) continue;
      const role = String(ch.role || "").toLowerCase();
      if (role.includes("tank") || ((ch.range || 1) <= 1 && !role.includes("assassin"))) front.push(ch);
      else if ((ch.range || 1) <= 2 || role.includes("assassin")) mid.push(ch);
      else back.push(ch);
    }
    front.sort((a, b) => b.cost - a.cost || a.name.localeCompare(b.name));
    mid.sort((a, b) => b.cost - a.cost || a.name.localeCompare(b.name));
    back.sort(
      (a, b) =>
        (coreSet?.has(a.id) ? 0 : 1) - (coreSet?.has(b.id) ? 0 : 1) ||
        b.cost - a.cost ||
        a.name.localeCompare(b.name)
    );
    const pos = {};
    const used = new Set();
    const placeList = (arr, prefs) => {
      for (const ch of arr) {
        let slot = prefs.find((s) => !used.has(s));
        if (slot === undefined) {
          for (let i = 0; i < BOARD_SIZE; i += 1) {
            if (!used.has(i)) {
              slot = i;
              break;
            }
          }
        }
        if (slot !== undefined) {
          pos[ch.id] = slot;
          used.add(slot);
        }
      }
    };
    placeList(front, [3, 2, 4, 1, 5, 0, 6, 10, 9, 11, 8, 12]);
    placeList(mid, [8, 12, 9, 11, 10, 7, 13, 15, 19, 16, 18]);
    placeList(back, [21, 27, 22, 26, 23, 25, 24, 14, 20, 17]);
    return pos;
  }

  function buildChampBisMapClient() {
    const votes = new Map();
    const freq = new Map();
    for (const comp of state.baseComps) {
      const tw = comp.tier === "S+" || comp.tier === "S" ? 3 : comp.tier === "A" ? 2 : 1;
      for (const rawCid of comp.champions || []) {
        const ch = resolveChamp(rawCid);
        const cid = ch ? ch.id : rawCid;
        freq.set(cid, (freq.get(cid) || 0) + tw);
      }
      for (const [rawCid, rawItems] of Object.entries(comp.core_items || {})) {
        const ch = resolveChamp(rawCid);
        const cid = ch ? ch.id : rawCid;
        if (!votes.has(cid)) votes.set(cid, new Map());
        const m = votes.get(cid);
        for (const ri of rawItems || []) {
          const it = resolveItem(ri);
          if (!it || isEmblemItemClient(it)) continue;
          m.set(it.id, (m.get(it.id) || 0) + tw);
        }
      }
    }
    const bisMap = new Map();
    for (const [cid, m] of votes.entries()) {
      const top = Array.from(m.entries())
        .sort((a, b) => b[1] - a[1])
        .slice(0, 3)
        .map((x) => x[0]);
      bisMap.set(cid, top);
    }
    return { bisMap, metaFreq: freq };
  }

  function buildTraitProgressClient(champIds, emblemTraitCounts, targetLevel, poolCounts) {
    const uniqueIds = Array.from(new Set(champIds.filter((cid) => state.champById.has(cid))));
    const nativeCounts = new Map();
    for (const cid of uniqueIds) {
      for (const tid of state.champById.get(cid).traits || []) {
        nativeCounts.set(tid, (nativeCounts.get(tid) || 0) + 1);
      }
    }
    const list = [];
    for (const [tid, eCnt] of emblemTraitCounts.entries()) {
      const tr = state.traitById.get(tid);
      if (!tr) continue;
      const native = nativeCounts.get(tid) || 0;
      const nonNative = uniqueIds.filter((cid) => !(state.champById.get(cid).traits || []).includes(tid)).length;
      const eff = Math.min(eCnt, nonNative);
      const total = native + eff;
      const poolSz = poolCounts.get(tid) || 0;
      const bps = practicalBpsClient(tr, poolSz, eCnt, Math.max(10, targetLevel));
      const baseBp = activeBpClient(bps, native);
      const activeBp = activeBpClient(bps, total);
      const maxBp = bps.length ? Math.max(...bps) : 1;
      const isMax = activeBp != null && activeBp >= maxBp;
      const isPrismatic = activeBp != null && (activeBp >= 10 || (isMax && activeBp > poolSz));
      const upgraded = activeBp != null && (baseBp == null || activeBp > baseBp);
      list.push({
        trait_id: tid,
        trait_name: traitDisplayName(tr),
        icon_url: tr.icon_url || "",
        online_icon_url: tr.online_icon_url || "",
        emblem_count: eCnt,
        native_count: native,
        total_count: total,
        base_breakpoint: baseBp,
        active_breakpoint: activeBp,
        max_breakpoint: maxBp,
        breakpoints: bps,
        is_max: isMax,
        is_prismatic: isPrismatic,
        upgraded,
      });
    }
    list.sort(
      (a, b) =>
        (a.is_prismatic ? 0 : 1) - (b.is_prismatic ? 0 : 1) ||
        (a.is_max ? 0 : 1) - (b.is_max ? 0 : 1) ||
        (a.upgraded ? 0 : 1) - (b.upgraded ? 0 : 1) ||
        (b.active_breakpoint || 0) - (a.active_breakpoint || 0) ||
        b.emblem_count - a.emblem_count ||
        a.trait_name.localeCompare(b.trait_name, "vi")
    );
    return list;
  }

  function scoreEmblemRecClient(
    progress,
    traitsAfter,
    placed,
    totalEmblems,
    holders,
    champIds,
    focusMode,
    metaComp = null,
    swapsCount = 0,
    emblemTraitCounts = null
  ) {
    let bpPts = 0;
    if (progress.length) {
      const scores = progress.map((prog) => {
        let s = 0;
        if (prog.active_breakpoint != null) {
          const ratio = Math.min(1, prog.active_breakpoint / Math.max(1, prog.max_breakpoint));
          s += 20 * ratio;
          if (prog.is_prismatic) s += 18;
          else if (prog.is_max) s += 13;
          else if (prog.upgraded) s += 9;
          else if (prog.active_breakpoint >= 4) s += 6;
        }
        return Math.min(38, s);
      });
      bpPts = scores.reduce((a, b) => a + b, 0) / scores.length;
      if (progress.some((p) => p.is_prismatic)) bpPts = Math.min(38, bpPts + 5);
      else if (progress.some((p) => p.is_max)) bpPts = Math.min(38, bpPts + 3);
    }

    const utilRatio = placed / Math.max(1, totalEmblems);
    let holderQuality = 0;
    if (holders.length) {
      const avgHolderCost = holders.reduce((acc, h) => acc + Math.min(h.cost || 1, 5), 0) / holders.length;
      const affVals = [];
      for (const h of holders) {
        const ch = state.champById.get(h.champion_id);
        if (!ch) continue;
        for (const eid of h.emblem_ids || []) {
          const it = state.itemById.get(eid);
          const tr = it ? resolveEmblemTraitClient(it) : null;
          if (tr) {
            const aff = holderAffinityClient(ch, tr.id, traitDisplayName(tr));
            affVals.push(Math.min(1, aff.score / 30));
          }
        }
      }
      const avgAff = affVals.length ? affVals.reduce((a, b) => a + b, 0) / affVals.length : 0.7;
      holderQuality = Math.min(8, (avgHolderCost / 5) * 4.5 + avgAff * 3.5);
    }
    const utilPts = 16 * utilRatio + holderQuality;

    const activeMulti = traitsAfter.filter((t) => t.active_breakpoint != null && (t.breakpoints || []).length > 1);
    const maxDepth = activeMulti.reduce((m, t) => Math.max(m, t.active_breakpoint || 0), 0);
    let purityPts = maxDepth >= 7 ? 10 : maxDepth >= 5 ? 8.5 : maxDepth >= 4 ? 7 : maxDepth >= 3 ? 5 : 0;
    purityPts += activeMulti.length >= 1 && activeMulti.length <= 4 ? 5 : activeMulti.length === 5 ? 3.5 : 1;
    purityPts = Math.min(15, purityPts);

    const champs = champIds.map((cid) => state.champById.get(cid)).filter(Boolean);
    const trueTanks = champs.filter((c) => isTrueTankClient(c)).length;
    const bruisers = champs.filter((c) => isBruiserFrontlineClient(c)).length;
    const trueCarries = champs.filter((c) => isTrueCarryClient(c)).length;
    const hasActiveTankTrait = traitsAfter.some((t) => TANK_TRAIT_IDS_CLIENT.has(t.id) && t.active_breakpoint != null);

    let balanceDelta = 0;
    if (trueTanks === 0) balanceDelta = bruisers >= 2 ? -18 : -28;
    else if (trueCarries === 0) balanceDelta = -28;
    else if (trueTanks === 1 && champs.length >= 7) balanceDelta = bruisers >= 1 ? -4.5 : -11;
    else if (trueCarries === 1 && champs.length >= 7) balanceDelta = -10;
    else if (trueTanks >= 3 && trueCarries >= 2) balanceDelta = 4.5 + (hasActiveTankTrait ? 1.5 : 0);
    else if (trueTanks >= 2 && trueCarries >= 2) balanceDelta = 2.0 + (hasActiveTankTrait || bruisers >= 1 ? 1.5 : 0);

    // Penalize Set 19 unlock violations & unrelated multi-emblem meta splashes
    const unlockChk = checkBoardUnlockCompatibilityClient(
      champIds,
      emblemTraitCounts || new Map(),
      Math.max(8, champIds.length)
    );
    let unlockDelta = unlockChk.valid ? 0 : -32;
    if (metaComp && progress.length >= 2) {
      const deadSplashes = progress.filter((p) => p.native_count === 0).length;
      if (deadSplashes >= 1) unlockDelta -= 4.5 * deadSplashes;
      if (progress.filter((p) => p.active_breakpoint != null).length < progress.length) unlockDelta -= 3.5;
    }

    let metaPts = 0;
    if (metaComp) {
      const tierNorm = TIER_BASE_RANK[String(metaComp.tier || "C").toUpperCase()] ?? 0.55;
      const avgNorm = Math.max(0, Math.min(1, (5.8 - (Number(metaComp.avg_placement) || 4.8)) / 2.2));
      metaPts = 13 * tierNorm + 10 * avgNorm;
      if (swapsCount === 0 && progress.some((p) => p.upgraded)) metaPts = Math.min(23, metaPts + 2);
    } else {
      const avgCost = champs.length ? champs.reduce((a, c) => a + Math.min(c.cost || 1, 5), 0) / champs.length : 3;
      metaPts = Math.min(20, 8.5 + avgCost * 2.5);
    }

    if (focusMode === "vertical") {
      if (!metaComp) {
        bpPts *= 1.12;
        purityPts *= 1.15;
      } else if (progress.some((p) => p.is_max || p.is_prismatic)) {
        bpPts *= 1.08;
      }
    } else if (focusMode === "meta") {
      metaPts *= metaComp ? 1.25 : 0.88;
    }

    const total = Math.round(
      Math.min(99.5, Math.max(1, bpPts + utilPts + purityPts + metaPts + balanceDelta + unlockDelta)) * 10
    ) / 10;
    let tier = "C";
    if (progress.some((p) => p.is_prismatic) && total >= 82) tier = "S+";
    else if (total >= 82 || (metaComp && ["S+", "S"].includes(String(metaComp.tier || "").toUpperCase()) && total >= 74)) {
      tier = "S";
    } else if (total >= 68) tier = "A";
    else if (total >= 54) tier = "B";

    if (!unlockChk.valid) {
      tier = "C";
    } else if (trueTanks === 0 || trueCarries === 0) {
      if (tier === "S+" || tier === "S" || tier === "A") tier = total >= 54 ? "B" : "C";
    } else if (trueTanks === 1 && bruisers === 0 && champs.length >= 7 && !metaComp) {
      if (tier === "S+" || tier === "S") tier = "A";
    }
    return { fit_score: total, tier };
  }

  function pickBestNativeUnitsClient(
    traitId,
    countNeeded,
    metaFreq,
    excludeSet = new Set(),
    preferTraits = new Set(),
    existingBoard = [],
    emblemTraitCounts = null,
    targetLevel = 8
  ) {
    if (countNeeded <= 0) return [];
    const pool = state.champions.filter((c) => {
      if (!(c.traits || []).includes(traitId) || excludeSet.has(c.id)) return false;
      if (c.cost >= 7) return false;
      return canAddUnitUnlockSafeClient(c.id, existingBoard, emblemTraitCounts, targetLevel);
    });
    pool.sort((a, b) => {
      const sa =
        champPowerClient(a, metaFreq) +
        (a.traits || []).filter((t) => preferTraits.has(t) && t !== traitId).length * 24 +
        (isTrueTankClient(a) && TOP_FLEX_TANKS_CLIENT.has(a.id) ? 8 : 0);
      const sb =
        champPowerClient(b, metaFreq) +
        (b.traits || []).filter((t) => preferTraits.has(t) && t !== traitId).length * 24 +
        (isTrueTankClient(b) && TOP_FLEX_TANKS_CLIENT.has(b.id) ? 8 : 0);
      return sb - sa || b.cost - a.cost || a.name.localeCompare(b.name);
    });
    const chosen = [];
    const curIds = existingBoard.slice();
    for (const c of pool) {
      if (chosen.length >= countNeeded) break;
      if (canAddUnitUnlockSafeClient(c.id, curIds, emblemTraitCounts, targetLevel)) {
        chosen.push(c);
        curIds.push(c.id);
      }
    }
    const chosenIds = new Set(chosen.map((c) => c.id));

    const poolTanks = pool.filter((c) => isTrueTankClient(c));
    const targetNativeTanks = Math.min(poolTanks.length, countNeeded >= 4 ? 2 : 1);
    while (chosen.filter((c) => isTrueTankClient(c)).length < targetNativeTanks) {
      const nextTank = poolTanks.find(
        (t) => !chosenIds.has(t.id) && canAddUnitUnlockSafeClient(t.id, existingBoard.concat(chosen.map((x) => x.id)), emblemTraitCounts, targetLevel)
      );
      if (!nextTank) break;
      let repIdx = -1;
      for (let idx = chosen.length - 1; idx >= 0; idx -= 1) {
        if (!isTrueTankClient(chosen[idx])) {
          repIdx = idx;
          break;
        }
      }
      if (repIdx === -1) break;
      chosenIds.delete(chosen[repIdx].id);
      chosen[repIdx] = nextTank;
      chosenIds.add(nextTank.id);
    }

    const poolCarries = pool.filter((c) => isTrueCarryClient(c));
    if (chosen.length && poolCarries.length && !chosen.some((c) => isTrueCarryClient(c))) {
      const nextCarry = poolCarries.find(
        (c) => !chosenIds.has(c.id) && canAddUnitUnlockSafeClient(c.id, existingBoard.concat(chosen.slice(0, -1).map((x) => x.id)), emblemTraitCounts, targetLevel)
      );
      if (nextCarry) chosen[chosen.length - 1] = nextCarry;
    }
    return chosen.map((c) => c.id);
  }

  function pickFocusedHoldersClient(currentIds, slotsToFill, reqTraitCounts, metaFreq, preferredPartner = null) {
    if (slotsToFill <= 0) return [];
    const chosen = currentIds.slice();
    const chosenSet = new Set(chosen);
    const totalLevel = currentIds.length + slotsToFill;
    const { minTanks, idealTanks, maxTanks, minCarries, idealCarries } = roleQuotasClient(totalLevel);

    for (let step = 0; step < slotsToFill; step += 1) {
      const remainingSlots = slotsToFill - step;
      const boardTraits = new Map();
      for (const cid of chosen) {
        const ch = state.champById.get(cid);
        if (!ch) continue;
        for (const tid of ch.traits || []) boardTraits.set(tid, (boardTraits.get(tid) || 0) + 1);
      }
      const trueTanks = chosen.filter((cid) => isTrueTankClient(state.champById.get(cid))).length;
      const trueCarries = chosen.filter((cid) => isTrueCarryClient(state.champById.get(cid))).length;

      const needMinTanks = Math.max(0, minTanks - trueTanks);
      const needIdealTanks = Math.max(0, idealTanks - trueTanks);
      const needMinCarries = Math.max(0, minCarries - trueCarries);
      const needIdealCarries = Math.max(0, idealCarries - trueCarries);

      const urgent = [];
      for (const [tid, eCnt] of reqTraitCounts.entries()) {
        const nonNative = chosen.filter((cid) => !(state.champById.get(cid)?.traits || []).includes(tid)).length;
        if (nonNative < eCnt) urgent.push(tid);
      }

      let needsOnRoleCarryHolder = false;
      for (const tid of reqTraitCounts.keys()) {
        if (TANK_TRAIT_IDS_CLIENT.has(tid)) continue;
        const hasGoodHolder = chosen.some((cid) => {
          const ch = state.champById.get(cid);
          return ch && !(ch.traits || []).includes(tid) && holderAffinityClient(ch, tid).score >= 18;
        });
        if (!hasGoodHolder) {
          needsOnRoleCarryHolder = true;
          break;
        }
      }

      const mustPickTank = remainingSlots <= needMinTanks;
      const mustPickCarry = !mustPickTank && remainingSlots <= needMinCarries;

      let bestCid = null;
      let bestScore = -1e9;
      for (const ch of state.champions) {
        if (chosenSet.has(ch.id) || ch.cost >= 7 || ch.id === "DA_Seraphine19_Indie") continue;
        if (!canAddUnitUnlockSafeClient(ch.id, chosen, reqTraitCounts, totalLevel, { strictFinal: true })) continue;
        if (urgent.length && urgent.some((tid) => (ch.traits || []).includes(tid))) continue;

        const isTank = isTrueTankClient(ch);
        const isCarry = isTrueCarryClient(ch);
        const isBruiser = isBruiserFrontlineClient(ch);

        let score = champPowerClient(ch, metaFreq);
        let embFit = 0;
        const targetTids = urgent.length ? urgent : Array.from(reqTraitCounts.keys());
        for (const tid of targetTids) {
          if (!(ch.traits || []).includes(tid)) {
            embFit = Math.max(embFit, holderAffinityClient(ch, tid).score);
          }
        }
        score += embFit * (mustPickTank ? 0.45 : 1.05);

        let syn = 0;
        let tankTraitCompleted = false;
        for (const tid of ch.traits || []) {
          if (tid === preferredPartner) syn += 24;
          const tr = state.traitById.get(tid);
          if (!tr || ((tr.breakpoints || []).length <= 1 && (tr.breakpoints || [])[0] === 1)) {
            syn += ch.cost >= 5 ? 3 : 0;
            continue;
          }
          const cur = boardTraits.get(tid) || 0;
          if (cur === 0) continue;
          const oldBp = activeBpClient(tr.breakpoints, cur);
          const newBp = activeBpClient(tr.breakpoints, cur + 1);
          if (newBp != null && (oldBp == null || newBp > oldBp)) {
            syn += 24 + newBp * 2.5;
            if (TANK_TRAIT_IDS_CLIENT.has(tid)) tankTraitCompleted = true;
          } else {
            syn += 6;
          }
        }
        score += syn;

        if (mustPickTank) {
          if (isTank) {
            score += 200;
            if (TOP_FLEX_TANKS_CLIENT.has(ch.id)) score += 18;
            if (ch.id === "DA_Shyvana19" && trueTanks === 0) score -= 14;
            if (tankTraitCompleted) score += 24;
          } else {
            score -= 150;
          }
        } else if (mustPickCarry) {
          if (isCarry) {
            score += 200;
            if (ch.cost >= 4) score += 16;
          } else {
            score -= 150;
          }
        } else if (needMinTanks > 0) {
          if (isTank) {
            score += 110;
            if (TOP_FLEX_TANKS_CLIENT.has(ch.id)) score += 16;
            if (ch.id === "DA_Shyvana19" && trueTanks === 0) score -= 14;
            if (tankTraitCompleted) score += 22;
          } else {
            score -= 35;
          }
        } else if (needMinCarries > 0) {
          if (isCarry) {
            score += 110;
            if (ch.cost >= 4) score += 14;
          } else {
            score -= 35;
          }
        } else if (
          remainingSlots === 1 &&
          needsOnRoleCarryHolder &&
          trueTanks >= minTanks &&
          isCarry &&
          embFit >= 18
        ) {
          score += 62 + (isBruiser ? 12 : 0);
        } else if (needIdealTanks > 0) {
          if (isTank) {
            score += 64;
            if (TOP_FLEX_TANKS_CLIENT.has(ch.id)) score += 14;
            if (tankTraitCompleted) score += 20;
          } else if (isBruiser && embFit >= 18) {
            score += 16;
          }
        } else if (needIdealCarries > 0) {
          if (isCarry && ch.cost >= 3) score += 46;
        } else if (trueTanks >= maxTanks && isTank) {
          if (!Array.from(reqTraitCounts.keys()).some((tid) => TANK_TRAIT_IDS_CLIENT.has(tid))) {
            score -= 38;
          }
        }

        if (score > bestScore) {
          bestScore = score;
          bestCid = ch.id;
        }
      }
      if (!bestCid) break;
      chosen.push(bestCid);
      chosenSet.add(bestCid);
    }
    return chosen.slice(currentIds.length);
  }

  function rebalanceBoardRolesClient(
    champIds,
    emblemTraitCounts,
    targetLevel,
    metaFreq,
    protectedIds = null,
    enforceIdealTanks = false
  ) {
    const board = Array.from(new Set(champIds.filter((cid) => state.champById.has(cid))));
    if (board.length < 4) return board;

    const effLvl = Math.max(targetLevel, board.length);
    const { minTanks, idealTanks, minCarries } = roleQuotasClient(effLvl);
    const desiredTanks = enforceIdealTanks ? idealTanks : minTanks;
    const prot = protectedIds || new Set();
    const emblemTids = new Set(emblemTraitCounts.keys());

    const holdersValid = (candBoard) => {
      for (const [tid, eCnt] of emblemTraitCounts.entries()) {
        const req = Math.min(eCnt, candBoard.length);
        const nonNative = candBoard.filter((x) => !(state.champById.get(x)?.traits || []).includes(tid)).length;
        if (nonNative < req) return false;
      }
      return true;
    };

    const emblemBpValue = (candBoard) => {
      let activeCnt = 0;
      let bpSum = 0;
      for (const [tid, eCnt] of emblemTraitCounts.entries()) {
        const tr = state.traitById.get(tid);
        if (!tr) continue;
        const native = candBoard.filter((x) => (state.champById.get(x)?.traits || []).includes(tid)).length;
        const tot = native + Math.min(eCnt, candBoard.length - native);
        const bp = activeBpClient(tr.breakpoints, tot);
        if (bp != null) {
          activeCnt += 1;
          bpSum += bp;
        }
      }
      return [activeCnt, bpSum];
    };

    const cmpBp = (a, b) => a[0] - b[0] || a[1] - b[1];

    const unitSynergyOnBoard = (cand, restBoard) => {
      const tCounts = new Map();
      for (const cid of restBoard) {
        for (const tid of state.champById.get(cid)?.traits || []) {
          tCounts.set(tid, (tCounts.get(tid) || 0) + 1);
        }
      }
      let score = champPowerClient(cand, metaFreq);
      if (isTrueTankClient(cand)) {
        if (TOP_FLEX_TANKS_CLIENT.has(cand.id)) score += 18;
        if (cand.id === "DA_Shyvana19" && !restBoard.some((x) => isTrueTankClient(state.champById.get(x)))) {
          score -= 14;
        }
      }
      for (const tid of cand.traits || []) {
        const tr = state.traitById.get(tid);
        if (!tr) continue;
        if (emblemTids.has(tid)) score += 22;
        const cur = tCounts.get(tid) || 0;
        if (cur === 0) continue;
        const oldBp = activeBpClient(tr.breakpoints, cur);
        const newBp = activeBpClient(tr.breakpoints, cur + 1);
        if (newBp != null && (oldBp == null || newBp > oldBp)) {
          score += 28 + (TANK_TRAIT_IDS_CLIENT.has(tid) ? 18 : 0);
        } else {
          score += 7;
        }
      }
      return score;
    };

    // 0) First repair any unlock-illegal units
    for (let iter = 0; iter < board.length; iter += 1) {
      const illegalCids = board.filter(
        (cid) => !canAddUnitUnlockSafeClient(cid, board.filter((x) => x !== cid), emblemTraitCounts, effLvl, { strictFinal: true })
      );
      if (!illegalCids.length) break;
      const dropCid = illegalCids.find((c) => !prot.has(c)) || illegalCids[0];
      const dropIsTank = isTrueTankClient(state.champById.get(dropCid));
      const rest = board.filter((x) => x !== dropCid);
      const boardSet = new Set(board);
      let bestRep = null;
      let bestKeyR = null;
      for (const cand of state.champions) {
        if (boardSet.has(cand.id) || cand.cost >= 7 || cand.id === "DA_Seraphine19_Indie") continue;
        if (!canAddUnitUnlockSafeClient(cand.id, rest, emblemTraitCounts, effLvl, { strictFinal: true })) continue;
        const candBoard = rest.concat(cand.id);
        if (!holdersValid(candBoard)) continue;
        const newBp = emblemBpValue(candBoard);
        const roleMatch = isTrueTankClient(cand) === dropIsTank ? 1 : 0;
        const syn = unitSynergyOnBoard(cand, rest);
        const key = [newBp[0], newBp[1], roleMatch, syn];
        if (
          !bestKeyR ||
          key[0] > bestKeyR[0] ||
          (key[0] === bestKeyR[0] &&
            (key[1] > bestKeyR[1] ||
              (key[1] === bestKeyR[1] && (key[2] > bestKeyR[2] || (key[2] === bestKeyR[2] && key[3] > bestKeyR[3])))))
        ) {
          bestKeyR = key;
          bestRep = cand.id;
        }
      }
      if (!bestRep) break;
      board[board.indexOf(dropCid)] = bestRep;
    }

    // 1) Guarantee minimum / ideal true tanks
    while (board.filter((cid) => isTrueTankClient(state.champById.get(cid))).length < desiredTanks) {
      const curTanks = board.filter((cid) => isTrueTankClient(state.champById.get(cid))).length;
      const curBpVal = emblemBpValue(board);
      const strictNoBpLoss = curTanks >= minTanks;

      let droppable = board.filter((cid) => !isTrueTankClient(state.champById.get(cid)));
      if (!droppable.length) break;
      const nonProtDrop = droppable.filter((cid) => !prot.has(cid));
      if (nonProtDrop.length) droppable = nonProtDrop;

      const boardSet = new Set(board);
      const tankPool = state.champions.filter((c) => isTrueTankClient(c) && c.cost < 7 && !boardSet.has(c.id));

      let bestSwap = null;
      let bestKey = null;
      for (const dropCid of droppable) {
        const rest = board.filter((x) => x !== dropCid);
        const dropPower = champPowerClient(state.champById.get(dropCid), metaFreq);
        for (const tank of tankPool) {
          if (!canAddUnitUnlockSafeClient(tank.id, rest, emblemTraitCounts, effLvl, { strictFinal: true })) continue;
          const candBoard = rest.concat(tank.id);
          if (!holdersValid(candBoard)) continue;
          if (!checkBoardUnlockCompatibilityClient(candBoard, emblemTraitCounts, effLvl).valid) continue;
          const newBp = emblemBpValue(candBoard);
          if (strictNoBpLoss && cmpBp(newBp, curBpVal) < 0) continue;
          const syn = unitSynergyOnBoard(tank, rest) - dropPower * 0.45;
          const key = [newBp[0], newBp[1], syn];
          if (
            !bestKey ||
            key[0] > bestKey[0] ||
            (key[0] === bestKey[0] && (key[1] > bestKey[1] || (key[1] === bestKey[1] && key[2] > bestKey[2])))
          ) {
            bestKey = key;
            bestSwap = [dropCid, tank.id];
          }
        }
      }
      if (!bestSwap) break;
      board[board.indexOf(bestSwap[0])] = bestSwap[1];
    }

    // 2) Guarantee minimum true carries
    while (board.filter((cid) => isTrueCarryClient(state.champById.get(cid))).length < minCarries) {
      const curBpVal = emblemBpValue(board);
      let droppable = board.filter((cid) => isTrueTankClient(state.champById.get(cid)));
      if (!droppable.length) break;
      const nonProtDrop = droppable.filter((cid) => !prot.has(cid));
      if (nonProtDrop.length) droppable = nonProtDrop;

      const boardSet = new Set(board);
      const carryPool = state.champions.filter(
        (c) => isTrueCarryClient(c) && c.cost >= 3 && c.cost < 7 && !boardSet.has(c.id)
      );

      let bestSwap = null;
      let bestKey = null;
      for (const dropCid of droppable) {
        const rest = board.filter((x) => x !== dropCid);
        const dropPower = champPowerClient(state.champById.get(dropCid), metaFreq);
        for (const carry of carryPool) {
          if (!canAddUnitUnlockSafeClient(carry.id, rest, emblemTraitCounts, effLvl, { strictFinal: true })) continue;
          const candBoard = rest.concat(carry.id);
          if (!holdersValid(candBoard)) continue;
          if (!checkBoardUnlockCompatibilityClient(candBoard, emblemTraitCounts, effLvl).valid) continue;
          const newBp = emblemBpValue(candBoard);
          if (newBp[0] === 0 && curBpVal[0] > 0) continue;
          let affBest = 0;
          for (const tid of emblemTids) {
            if (!(carry.traits || []).includes(tid)) {
              affBest = Math.max(affBest, holderAffinityClient(carry, tid).score);
            }
          }
          const syn = unitSynergyOnBoard(carry, rest) + affBest * 0.8 - dropPower * 0.45;
          const key = [newBp[0], newBp[1], syn];
          if (
            !bestKey ||
            key[0] > bestKey[0] ||
            (key[0] === bestKey[0] && (key[1] > bestKey[1] || (key[1] === bestKey[1] && key[2] > bestKey[2])))
          ) {
            bestKey = key;
            bestSwap = [dropCid, carry.id];
          }
        }
      }
      if (!bestSwap) break;
      board[board.indexOf(bestSwap[0])] = bestSwap[1];
    }

    return board;
  }

  function computeEmblemAdviceStatic(emblemRefs, targetLevel = 8, focusMode = "optimal", maxResults = 12) {
    const allInfos = listEmblemInfosClient();
    const selectedInfos = [];
    for (const ref of emblemRefs || []) {
      const info = resolveEmblemRefClient(ref, allInfos);
      if (info) selectedInfos.push(info);
    }
    if (!selectedInfos.length) return null;

    const emblemTraitCounts = new Map();
    for (const info of selectedInfos) {
      emblemTraitCounts.set(info.trait_id, (emblemTraitCounts.get(info.trait_id) || 0) + 1);
    }
    const poolCounts = new Map();
    for (const ch of state.champions) {
      for (const tid of ch.traits || []) poolCounts.set(tid, (poolCounts.get(tid) || 0) + 1);
    }
    const { bisMap, metaFreq } = buildChampBisMapClient();
    const orderedTraits = Array.from(emblemTraitCounts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map((x) => x[0]);

    const buildCoreItems = (champIds, holders) => {
      const holderMap = new Map(holders.map((h) => [h.champion_id, h.emblem_ids.slice()]));
      const champs = champIds.map((cid) => state.champById.get(cid)).filter(Boolean);
      const carries = champs.filter((c) => isTrueCarryClient(c)).sort((a, b) => b.cost - a.cost || a.name.localeCompare(b.name));
      const tanks = champs
        .filter((c) => isTrueTankClient(c))
        .sort(
          (a, b) =>
            (TOP_FLEX_TANKS_CLIENT.has(a.id) ? 0 : 1) - (TOP_FLEX_TANKS_CLIENT.has(b.id) ? 0 : 1) ||
            b.cost - a.cost ||
            a.name.localeCompare(b.name)
        );
      const featured = [];
      for (const c of carries.slice(0, 2)) if (!featured.includes(c.id)) featured.push(c.id);
      for (const t of tanks.slice(0, 1)) if (!featured.includes(t.id)) featured.push(t.id);
      for (const h of holders) if (!featured.includes(h.champion_id)) featured.push(h.champion_id);
      const core = {};
      for (const cid of featured) {
        const champ = state.champById.get(cid);
        const items = (holderMap.get(cid) || []).slice();
        for (const iid of bisMap.get(cid) || []) {
          if (items.length >= 3) break;
          if (!items.includes(iid)) items.push(iid);
        }
        if (champ && items.length < 3 && ((tanks.length && cid === tanks[0].id) || (carries.length && cid === carries[0].id))) {
          const roleLow = String(champ.role || "").toLowerCase();
          const fallbacks = isTrueTankClient(champ)
            ? SET19_TANK_FALLBACK_ITEMS
            : roleLow.includes("magic")
            ? SET19_AP_FALLBACK_ITEMS
            : SET19_AD_FALLBACK_ITEMS;
          for (const fid of fallbacks) {
            if (items.length >= 3) break;
            if (state.itemById.has(fid) && !items.includes(fid)) items.push(fid);
          }
        }
        if (items.length) core[cid] = items.slice(0, 3);
      }
      return core;
    };

    const finalizeSynth = (id, name, strategyType, strategyLabel, champIds, boardLevel, extraReasons, playstyle) => {
      const uniqueIds = Array.from(new Set(champIds.filter((cid) => state.champById.has(cid))));
      if (!uniqueIds.length) return null;
      if (!checkBoardUnlockCompatibilityClient(uniqueIds, emblemTraitCounts, boardLevel).valid) return null;
      const traitsAfter = computeTraitsWithEmblemsClient(uniqueIds, emblemTraitCounts);
      const progress = buildTraitProgressClient(uniqueIds, emblemTraitCounts, boardLevel, poolCounts);
      const { holders, placed } = assignEmblemsToBoardClient(uniqueIds, selectedInfos, null, metaFreq);
      const coreItems = buildCoreItems(uniqueIds, holders);
      const positioning = autoPositionClient(uniqueIds, new Set(Object.keys(coreItems)));
      const { fit_score, tier } = scoreEmblemRecClient(
        progress,
        traitsAfter,
        placed,
        selectedInfos.length,
        holders,
        uniqueIds,
        focusMode,
        null,
        0,
        emblemTraitCounts
      );
      const reasons = extraReasons.slice();
      const tankNames = uniqueIds
        .filter((cid) => isTrueTankClient(state.champById.get(cid)))
        .map((cid) => champDisplayName(state.champById.get(cid)));
      const carryNames = uniqueIds
        .filter((cid) => isTrueCarryClient(state.champById.get(cid)))
        .map((cid) => champDisplayName(state.champById.get(cid)));
      if (tankNames.length >= 2 && carryNames.length >= 2) {
        reasons.unshift(
          `Cân bằng công/thủ: ${tankNames.length} Tank tuyến trước (${tankNames.slice(0, 3).join(", ")}) che chắn cho ${carryNames.length} chủ lực sát thương`
        );
      }
      for (const prog of progress) {
        if (prog.is_prismatic) {
          reasons.push(`Chạm mốc tối thượng ${prog.active_breakpoint} ${prog.trait_name} (chỉ mở khóa hoặc tối ưu nhờ Ấn)`);
        } else if (prog.is_max) {
          reasons.push(`Đạt mốc tối đa ${prog.active_breakpoint}/${prog.max_breakpoint} ${prog.trait_name} thuần hệ, không cần flex lan man`);
        } else if (prog.active_breakpoint) {
          reasons.push(`Kích hoạt chắc chắn mốc ${prog.active_breakpoint} ${prog.trait_name} (${prog.native_count} tướng + ${prog.emblem_count} Ấn)`);
        }
      }
      if (placed === selectedInfos.length) {
        reasons.push(`Tận dụng trọn vẹn ${placed}/${selectedInfos.length} Ấn trên tướng cầm ấn tối ưu`);
      } else if (placed > 0) {
        reasons.push(
          `Gắn tối đa ${placed}/${selectedInfos.length} Ấn hợp lệ trên bàn cờ Cấp ${boardLevel} (tăng cấp hoặc dùng Vương Miện Chiến Thuật để gắn thêm Ấn dư)`
        );
      }
      const starLevels = {};
      for (const cid of uniqueIds) {
        const ch = state.champById.get(cid);
        const cost = ch ? safeCost(ch.cost) : 1;
        starLevels[cid] = cost >= 5 ? ((coreItems[cid]?.length || 0) > 0 || boardLevel >= 9 ? 2 : 1) : 2;
      }
      return {
        id,
        name,
        strategy_type: strategyType,
        strategy_label: strategyLabel,
        tier,
        fit_score,
        based_on_comp_id: null,
        based_on_comp_name: null,
        avg_placement: null,
        win_rate: null,
        top4_rate: null,
        target_level: boardLevel,
        board_size: uniqueIds.length,
        champions: uniqueIds,
        core_items: coreItems,
        traits: traitsAfter,
        emblem_holders: holders,
        emblem_trait_progress: progress,
        swaps: { cut: [], add: [], summary: "" },
        reasons: Array.from(new Set(reasons)).slice(0, 5),
        positioning,
        playstyle,
        is_synthesized: true,
        star_levels: starLevels,
      };
    };

    const candidates = [];

    // 1. Synthesized focused / vertical boards
    if (orderedTraits.length === 1) {
      const tid = orderedTraits[0];
      const eCnt = emblemTraitCounts.get(tid);
      const tr = state.traitById.get(tid);
      if (tr) {
        const tName = traitDisplayName(tr);
        const poolSz = poolCounts.get(tid) || 0;
        const bestBp = highestReachableBpClient(tr, poolSz, eCnt, targetLevel);
        const nativeNeeded = Math.max(0, bestBp - eCnt);
        const effectiveECnt = Math.min(eCnt, targetLevel);
        const nativeCap = Math.max(0, Math.min(poolSz, targetLevel - effectiveECnt));
        let nativeTake = Math.min(nativeNeeded, nativeCap);
        if (nativeTake === 0 && poolSz > 0 && targetLevel > effectiveECnt) nativeTake = Math.min(1, targetLevel - effectiveECnt);

        const nativeIds = pickBestNativeUnitsClient(
          tid,
          nativeTake,
          metaFreq,
          new Set(),
          new Set(),
          [],
          emblemTraitCounts,
          targetLevel
        );
        const partnerCounts = new Map();
        for (const cid of nativeIds) {
          for (const stid of state.champById.get(cid)?.traits || []) {
            if (stid === tid) continue;
            const st = state.traitById.get(stid);
            if (st && (st.breakpoints || []).length > 1) {
              partnerCounts.set(stid, (partnerCounts.get(stid) || 0) + 1);
            }
          }
        }
        const topPartners = Array.from(partnerCounts.entries())
          .sort((a, b) => b[1] - a[1])
          .map((x) => x[0]);
        const primaryPartner = topPartners[0] || null;

        const fillSlots = Math.max(0, targetLevel - nativeIds.length);
        const board1 = rebalanceBoardRolesClient(
          nativeIds.concat(pickFocusedHoldersClient(nativeIds, fillSlots, emblemTraitCounts, metaFreq, primaryPartner)),
          emblemTraitCounts,
          targetLevel,
          metaFreq,
          null,
          true
        );
        const b1Native = board1.filter((cid) => (state.champById.get(cid)?.traits || []).includes(tid)).length;
        const actualBp1 = activeBpClient(tr.breakpoints, b1Native + Math.min(eCnt, board1.length - b1Native)) || bestBp;
        const dropped = Math.max(0, Math.min(poolSz, actualBp1) - b1Native);
        const extra1 = [];
        if (dropped > 0) {
          extra1.push(`Bỏ ${dropped} tướng ${tName} giá thấp, thay bằng tướng 4–5 vàng cầm Ấn vẫn giữ đủ mốc ${actualBp1} ${tName}`);
        }
        if (eCnt > actualBp1) {
          extra1.push(`Sở hữu ${eCnt}× Ấn ${tName} vượt mốc tối đa (${actualBp1}), kết hợp dàn Tank + Chủ lực 4–5 vàng cực mạnh`);
        }
        const isPrism = actualBp1 >= 10 || actualBp1 > poolSz;
        let partnerSuffix = "";
        if (primaryPartner && state.traitById.has(primaryPartner)) {
          const pTr = state.traitById.get(primaryPartner);
          const pCnt = board1.filter((cid) => (state.champById.get(cid)?.traits || []).includes(primaryPartner)).length;
          const pBp = activeBpClient(pTr.breakpoints, pCnt);
          if (pBp) partnerSuffix = ` · ${pBp} ${traitDisplayName(pTr)}`;
        }
        const r1 = finalizeSynth(
          `synth-v-${tid}-${eCnt}-lv${targetLevel}`,
          `${actualBp1} ${tName} Thuần Hệ${partnerSuffix}`,
          isPrism ? "prismatic" : "vertical",
          isPrism ? "Mốc Kim Cương" : "Thuần Hệ Tối Đa",
          board1,
          targetLevel,
          extra1,
          `Thuần ${tName} (Cấp ${targetLevel})`
        );
        if (r1) candidates.push(r1);

        if (topPartners.length >= 2 && fillSlots >= 2) {
          const altPartner = topPartners[1];
          const board2 = rebalanceBoardRolesClient(
            nativeIds.concat(pickFocusedHoldersClient(nativeIds, fillSlots, emblemTraitCounts, metaFreq, altPartner)),
            emblemTraitCounts,
            targetLevel,
            metaFreq,
            null,
            true
          );
          const s1 = new Set(board1);
          if (board2.some((c) => !s1.has(c))) {
            const altTr = state.traitById.get(altPartner);
            const altCnt = board2.filter((cid) => (state.champById.get(cid)?.traits || []).includes(altPartner)).length;
            const altBp = activeBpClient(altTr.breakpoints, altCnt);
            const b2Native = board2.filter((cid) => (state.champById.get(cid)?.traits || []).includes(tid)).length;
            const actualBp2 = activeBpClient(tr.breakpoints, b2Native + Math.min(eCnt, board2.length - b2Native)) || bestBp;
            const altName = altBp
              ? `${actualBp2} ${tName} · ${altBp} ${traitDisplayName(altTr)}`
              : `${actualBp2} ${tName} · Khung ${traitDisplayName(altTr)}`;
            const r2 = finalizeSynth(
              `synth-v2-${tid}-${altPartner}-${eCnt}-lv${targetLevel}`,
              altName,
              "duo_vertical",
              "Cặp Hệ Trọng Tâm",
              board2,
              targetLevel,
              [`Xoay quanh 2 trục chính ${tName} + ${traitDisplayName(altTr)} gọn gàng, đầy đủ dàn chống chịu và chủ lực`],
              `Trọng tâm Cấp ${targetLevel}`
            );
            if (r2) candidates.push(r2);
          }
        }

        const maxLv10 = highestReachableBpClient(tr, poolSz, eCnt, 10);
        if (maxLv10 > bestBp && maxLv10 >= 10) {
          const chaseNative = pickBestNativeUnitsClient(
            tid,
            Math.min(poolSz, Math.max(0, maxLv10 - eCnt)),
            metaFreq,
            new Set(),
            new Set(),
            [],
            emblemTraitCounts,
            10
          );
          const chaseBoard = rebalanceBoardRolesClient(
            chaseNative.concat(
              pickFocusedHoldersClient(chaseNative, Math.max(0, 10 - chaseNative.length), emblemTraitCounts, metaFreq, primaryPartner)
            ),
            emblemTraitCounts,
            10,
            metaFreq,
            null,
            false
          );
          const rChase = finalizeSynth(
            `synth-prism-${tid}-${maxLv10}-${eCnt}`,
            `${maxLv10} ${tName} Kim Cương (Cấp 10)`,
            "prismatic",
            "Mốc Kim Cương",
            chaseBoard,
            10,
            [`Với ${eCnt}× Ấn ${tName}, lên Cấp 10 (hoặc +1 slot) mở khóa mốc Kim Cương ${maxLv10} ${tName} gần như thắng tuyệt đối`],
            "Fast 10 Kim Cương"
          );
          if (rChase) candidates.push(rChase);
        }
      }
    } else {
      // Multi-trait emblem combo — balanced Tank frontline + Carry backline + strict Set 19 unlock compatibility
      const distinctSet = new Set(orderedTraits);
      const { minTanks: minTanksQ, idealTanks: idealTanksQ, minCarries: minCarriesQ } = roleQuotasClient(targetLevel);
      const planSpecs = [[orderedTraits, idealTanksQ]];
      if (orderedTraits.length >= 2) {
        planSpecs.push([[orderedTraits[1], orderedTraits[0], ...orderedTraits.slice(2)], minTanksQ]);
      }
      if (orderedTraits.length >= 3) {
        planSpecs.push([[orderedTraits[2], orderedTraits[0], orderedTraits[1], ...orderedTraits.slice(3)], minTanksQ]);
      }
      if (idealTanksQ > minTanksQ) {
        planSpecs.push([orderedTraits, minTanksQ]);
      }

      planSpecs.forEach(([traitOrder, reserveTanks], idxOrient) => {
        const primaryTid = traitOrder[0];
        const primaryTr = state.traitById.get(primaryTid);
        if (!primaryTr) return;
        let chosen = [];
        const chosenSet = new Set();

        const canAddBalanced = (cid, current) => {
          if (!canAddUnitUnlockSafeClient(cid, current, emblemTraitCounts, targetLevel)) return false;
          const cand = current.concat(cid);
          const remSlots = targetLevel - cand.length;
          for (const [tid, eCnt] of emblemTraitCounts.entries()) {
            const nonNative = cand.filter((x) => !(state.champById.get(x)?.traits || []).includes(tid)).length;
            const requiredHolders = Math.min(eCnt, targetLevel);
            if (nonNative + remSlots < requiredHolders) return false;
          }
          const candCh = state.champById.get(cid);
          const tanksNow = cand.filter((x) => isTrueTankClient(state.champById.get(x))).length;
          const carriesNow = cand.filter((x) => isTrueCarryClient(state.champById.get(x))).length;
          if (!isTrueTankClient(candCh) && tanksNow + remSlots < reserveTanks) return false;
          if (!isTrueCarryClient(candCh) && carriesNow + remSlots < minCarriesQ) return false;
          return true;
        };

        const bridges = state.champions
          .filter((c) => c.cost < 7 && (c.traits || []).filter((t) => distinctSet.has(t)).length >= 2)
          .sort((a, b) => {
            const ba = (a.traits || []).filter((t) => distinctSet.has(t)).length;
            const bb = (b.traits || []).filter((t) => distinctSet.has(t)).length;
            if (bb !== ba) return bb - ba;
            const ta = isTrueTankClient(a) ? 0 : 1;
            const tb = isTrueTankClient(b) ? 0 : 1;
            if (ta !== tb) return ta - tb;
            const pa = (a.traits || []).includes(primaryTid) ? 0 : 1;
            const pb = (b.traits || []).includes(primaryTid) ? 0 : 1;
            if (pa !== pb) return pa - pb;
            return champPowerClient(b, metaFreq) - champPowerClient(a, metaFreq);
          });

        for (const bc of bridges) {
          if (chosen.length >= targetLevel) break;
          if (canAddBalanced(bc.id, chosen)) {
            chosen.push(bc.id);
            chosenSet.add(bc.id);
          }
        }

        traitOrder.forEach((tid, tidIdx) => {
          const tr = state.traitById.get(tid);
          if (!tr) return;
          const eCnt = emblemTraitCounts.get(tid);
          const poolSz = poolCounts.get(tid) || 0;
          const bps = practicalBpsClient(tr, poolSz, eCnt, targetLevel);
          const curNative = chosen.filter((cid) => (state.champById.get(cid)?.traits || []).includes(tid)).length;
          const curTotal = curNative + eCnt;
          const curTanks = chosen.filter((cid) => isTrueTankClient(state.champById.get(cid))).length;
          const tankSlotsStillNeeded = Math.max(0, reserveTanks - curTanks);
          const poolHasTanks = state.champions.filter(
            (c) => (c.traits || []).includes(tid) && isTrueTankClient(c) && !chosenSet.has(c.id)
          ).length;

          let targetBp;
          if (tidIdx === 0) {
            const reserveSec = traitOrder.slice(1).reduce((acc, ot) => {
              const otr = state.traitById.get(ot);
              if (!otr) return acc;
              const minBp = (otr.breakpoints || [])[0] || 2;
              const curO = chosen.filter((cid) => (state.champById.get(cid)?.traits || []).includes(ot)).length;
              return acc + Math.max(0, minBp - (emblemTraitCounts.get(ot) || 0) - curO);
            }, 0);
            const nonTankBudget = Math.max(
              0,
              targetLevel -
                chosen.length -
                tankSlotsStillNeeded -
                Math.min(reserveSec, Math.max(0, targetLevel - chosen.length - tankSlotsStillNeeded - 1))
            );
            const avail = nonTankBudget + Math.min(poolHasTanks, tankSlotsStillNeeded);
            targetBp = highestReachableBpClient(tr, poolSz, eCnt, Math.min(targetLevel, curNative + avail + eCnt));
          } else {
            const minBp = bps[0] || 2;
            targetBp = minBp;
            if (curTotal >= minBp) {
              const effFree = Math.max(0, targetLevel - chosen.length - Math.max(0, tankSlotsStillNeeded - poolHasTanks));
              for (const bp of bps) {
                if (bp <= curTotal + effFree && bp <= 4) targetBp = bp;
              }
            }
          }
          const need = Math.max(0, targetBp - curTotal);
          if (need <= 0) return;
          const cands = pickBestNativeUnitsClient(
            tid,
            Math.min(need + 5, poolSz),
            metaFreq,
            chosenSet,
            distinctSet,
            chosen,
            emblemTraitCounts,
            targetLevel
          );
          let added = 0;
          for (const cid of cands) {
            if (added >= need || chosen.length >= targetLevel) break;
            if (canAddBalanced(cid, chosen)) {
              chosen.push(cid);
              chosenSet.add(cid);
              added += 1;
            }
          }
        });

        const rem = Math.max(0, targetLevel - chosen.length);
        if (rem > 0) {
          chosen.push(
            ...pickFocusedHoldersClient(chosen, rem, emblemTraitCounts, metaFreq, traitOrder[1] || null)
          );
        }

        chosen = rebalanceBoardRolesClient(
          chosen,
          emblemTraitCounts,
          targetLevel,
          metaFreq,
          null,
          reserveTanks >= idealTanksQ
        );

        const titleParts = [];
        for (const tid of traitOrder.slice(0, 3)) {
          const tr = state.traitById.get(tid);
          if (!tr) continue;
          const nCnt = chosen.filter((cid) => (state.champById.get(cid)?.traits || []).includes(tid)).length;
          const tot = nCnt + Math.min(emblemTraitCounts.get(tid), chosen.length - nCnt);
          const bp = activeBpClient(tr.breakpoints, tot);
          if (bp) titleParts.push(`${bp} ${traitDisplayName(tr)}`);
        }
        const boardName = titleParts.length
          ? titleParts.join(" + ")
          : `Đội Hình Trọng Tâm ${traitDisplayName(primaryTr)}`;
        const bridgeNames = chosen
          .filter((cid) => (state.champById.get(cid)?.traits || []).filter((t) => distinctSet.has(t)).length >= 2)
          .map((cid) => champDisplayName(state.champById.get(cid)));
        const extra = bridgeNames.length
          ? [`Tướng cầu nối ${bridgeNames.slice(0, 3).join(", ")} liên kết trực tiếp bộ Ấn, giữ khung đội hình gọn và sâu`]
          : ["Tập trung tối đa vào đúng tộc/hệ của các Ấn đang có thay vì dàn trải nhiều hệ lẻ"];

        const rec = finalizeSynth(
          `synth-duo-${idxOrient}-${traitOrder.slice(0, 3).join("-")}-lv${targetLevel}`,
          boardName,
          "duo_vertical",
          orderedTraits.length === 2 ? "Cặp Hệ Trọng Tâm" : "Bộ Ấn Trọng Tâm",
          chosen,
          targetLevel,
          extra,
          `Trọng tâm Ấn (Cấp ${targetLevel})`
        );
        if (rec) candidates.push(rec);
      });
    }

    // 2. Adapt live meta comps
    const embTidSet = new Set(emblemTraitCounts.keys());
    for (const comp of state.baseComps) {
      const compChamps = [];
      for (const rawCid of comp.champions || []) {
        const ch = resolveChamp(rawCid);
        const cid = ch ? ch.id : rawCid;
        if (state.champById.has(cid) && !compChamps.includes(cid)) compChamps.push(cid);
      }
      if (!compChamps.length) continue;

      const compCore = {};
      for (const [rawCid, rawItems] of Object.entries(comp.core_items || {})) {
        const ch = resolveChamp(rawCid);
        const cid = ch ? ch.id : rawCid;
        if (compChamps.includes(cid) && Array.isArray(rawItems) && rawItems.length) {
          compCore[cid] = rawItems.map((ri) => resolveItem(ri)?.id || ri);
        }
      }
      const coreSet = new Set(Object.keys(compCore));
      const origTanks = compChamps.filter((cid) => isTrueTankClient(state.champById.get(cid))).length;
      const origCarries = compChamps.filter((cid) => isTrueCarryClient(state.champById.get(cid))).length;
      const minKeepTanks = Math.min(2, origTanks);
      const minKeepCarries = Math.min(2, origCarries);

      const baseTraits = new Map();
      for (const cid of compChamps) {
        for (const tid of state.champById.get(cid).traits || []) {
          baseTraits.set(tid, (baseTraits.get(tid) || 0) + 1);
        }
      }

      let relevant = false;
      for (const [tid, eCnt] of emblemTraitCounts.entries()) {
        const tr = state.traitById.get(tid);
        if (!tr) continue;
        const native = baseTraits.get(tid) || 0;
        const minBp = (tr.breakpoints || [])[0] || 2;
        if (native >= 2 || (native >= 1 && native + eCnt >= minBp)) {
          relevant = true;
          break;
        }
      }
      if (!relevant) continue;

      let adapted = compChamps.slice();
      const cutIds = [];
      const addIds = [];
      const swapNotes = [];
      let strategyType = "meta_upgrade";
      let strategyLabel = "Nâng Cấp Bài Meta";

      const safeToCutRole = (cid, incomingCid = null) => {
        const ch = state.champById.get(cid);
        const inc = incomingCid ? state.champById.get(incomingCid) : null;
        if (isTrueTankClient(ch)) {
          const tanksNow = adapted.filter((x) => isTrueTankClient(state.champById.get(x))).length;
          if (tanksNow - 1 + (inc && isTrueTankClient(inc) ? 1 : 0) < minKeepTanks) return false;
        }
        if (isTrueCarryClient(ch)) {
          const carriesNow = adapted.filter((x) => isTrueCarryClient(state.champById.get(x))).length;
          if (carriesNow - 1 + (inc && isTrueCarryClient(inc) ? 1 : 0) < minKeepCarries) return false;
        }
        const candBoard = adapted.filter((x) => x !== cid).concat(incomingCid ? [incomingCid] : []);
        if (!checkBoardUnlockCompatibilityClient(candBoard, emblemTraitCounts, Math.max(targetLevel, candBoard.length)).valid) {
          return false;
        }
        return true;
      };

      for (const [tid, eCnt] of emblemTraitCounts.entries()) {
        const tr = state.traitById.get(tid);
        if (!tr || !(tr.breakpoints || []).length) continue;
        const bps = tr.breakpoints.slice().sort((a, b) => a - b);
        const natives = adapted.filter((cid) => (state.champById.get(cid)?.traits || []).includes(tid));
        const curBp = activeBpClient(bps, natives.length);
        const withBp = activeBpClient(bps, natives.length + eCnt);

        if (curBp != null && withBp === curBp && natives.length + eCnt > curBp) {
          const surplus = natives.length + eCnt - curBp;
          const removable = natives
            .filter(
              (cid) =>
                !coreSet.has(cid) &&
                (state.champById.get(cid)?.cost || 1) <= 3 &&
                !(getUnlockRuleClient(cid)?.is_hard_commit) &&
                safeToCutRole(cid)
            )
            .sort((a, b) => (state.champById.get(a)?.cost || 1) - (state.champById.get(b)?.cost || 1));
          const toCut = removable.slice(0, Math.min(surplus, 2));
          if (toCut.length) {
            const beforeCut = adapted.slice();
            for (const cid of toCut) {
              const i = adapted.indexOf(cid);
              if (i !== -1) adapted.splice(i, 1);
              cutIds.push(cid);
            }
            const repls = pickFocusedHoldersClient(adapted, toCut.length, emblemTraitCounts, metaFreq);
            for (const rc of repls) {
              if (!adapted.includes(rc)) {
                adapted.push(rc);
                addIds.push(rc);
              }
            }
            if (!checkBoardUnlockCompatibilityClient(adapted, emblemTraitCounts, Math.max(targetLevel, adapted.length)).valid) {
              adapted = beforeCut;
            } else if (repls.length) {
              swapNotes.push(
                `Cắt ${toCut.map((c) => champDisplayName(state.champById.get(c))).join(", ")} (giá thấp), thay bằng ${repls.map((c) => champDisplayName(state.champById.get(c))).join(", ")} cầm Ấn vẫn giữ đủ mốc ${curBp} ${traitDisplayName(tr)}`
              );
              strategyType = "cap_swap";
              strategyLabel = "Cắt Tướng Yếu · Nâng Cap";
            }
          }
        } else {
          const nxt = bps.find((bp) => bp > (withBp || 0) && bp <= Math.min(adapted.length + 1, targetLevel));
          // Do NOT force-splash an unrelated 0-native emblem onto a full meta board (e.g. Teemo onto Mordekaiser!)
          if (nxt && nxt - (natives.length + eCnt) === 1 && !(natives.length === 0 && adapted.length >= targetLevel)) {
            const missingNatives = pickBestNativeUnitsClient(
              tid,
              4,
              metaFreq,
              new Set(adapted),
              new Set(),
              adapted,
              emblemTraitCounts,
              Math.max(targetLevel, adapted.length + 1)
            ).filter((cid) =>
              canAddUnitUnlockSafeClient(cid, adapted, emblemTraitCounts, Math.max(targetLevel, adapted.length + 1), {
                strictFinal: true,
              })
            );
            if (missingNatives.length) {
              const addCid = missingNatives[0];
              if (adapted.length < targetLevel) {
                adapted.push(addCid);
                addIds.push(addCid);
                swapNotes.push(
                  `Thêm ${champDisplayName(state.champById.get(addCid))} (Cấp ${targetLevel}) kết hợp Ấn để bứt lên mốc ${nxt} ${traitDisplayName(tr)}`
                );
              } else {
                const fillers = adapted
                  .filter(
                    (cid) =>
                      !coreSet.has(cid) &&
                      !(getUnlockRuleClient(cid)?.is_hard_commit) &&
                      !(state.champById.get(cid)?.traits || []).some((t) => embTidSet.has(t)) &&
                      safeToCutRole(cid, addCid)
                  )
                  .sort((a, b) => (state.champById.get(a)?.cost || 1) - (state.champById.get(b)?.cost || 1));
                if (fillers.length) {
                  const cutCid = fillers[0];
                  adapted.splice(adapted.indexOf(cutCid), 1);
                  adapted.push(addCid);
                  cutIds.push(cutCid);
                  addIds.push(addCid);
                  swapNotes.push(
                    `Đổi ${champDisplayName(state.champById.get(cutCid))} → ${champDisplayName(state.champById.get(addCid))} + Ấn để bứt mốc ${nxt} ${traitDisplayName(tr)}`
                  );
                }
              }
            }
          }
        }
      }

      // Ensure non-native holder capacity
      for (const [tid, eCnt] of emblemTraitCounts.entries()) {
        const nonNativeNow = adapted.filter((cid) => !(state.champById.get(cid)?.traits || []).includes(tid)).length;
        if (nonNativeNow < eCnt) {
          const shortfall = eCnt - nonNativeNow;
          const natives = adapted
            .filter(
              (cid) =>
                (state.champById.get(cid)?.traits || []).includes(tid) &&
                !coreSet.has(cid) &&
                safeToCutRole(cid)
            )
            .sort((a, b) => (state.champById.get(a)?.cost || 1) - (state.champById.get(b)?.cost || 1));
          for (const cutCid of natives.slice(0, shortfall)) {
            adapted.splice(adapted.indexOf(cutCid), 1);
            cutIds.push(cutCid);
          }
          const newHolders = pickFocusedHoldersClient(
            adapted,
            Math.min(shortfall, Math.max(0, targetLevel - adapted.length)),
            emblemTraitCounts,
            metaFreq
          );
          for (const nh of newHolders) {
            adapted.push(nh);
            addIds.push(nh);
          }
        }
      }

      while (adapted.length > targetLevel) {
        let drops = adapted.filter((cid) => !coreSet.has(cid) && !addIds.includes(cid) && safeToCutRole(cid));
        if (!drops.length) {
          drops = adapted.filter((cid) => !coreSet.has(cid) && !addIds.includes(cid));
        }
        drops.sort((a, b) => {
          const ea = (state.champById.get(a)?.traits || []).some((t) => embTidSet.has(t)) ? 1 : 0;
          const eb = (state.champById.get(b)?.traits || []).some((t) => embTidSet.has(t)) ? 1 : 0;
          return ea - eb || (state.champById.get(a)?.cost || 1) - (state.champById.get(b)?.cost || 1);
        });
        if (!drops.length) break;
        adapted.splice(adapted.indexOf(drops[0]), 1);
      }

      const curTanksMeta = adapted.filter((cid) => isTrueTankClient(state.champById.get(cid))).length;
      const curCarriesMeta = adapted.filter((cid) => isTrueCarryClient(state.champById.get(cid))).length;
      if (
        curTanksMeta < minKeepTanks ||
        curCarriesMeta < minKeepCarries ||
        !checkBoardUnlockCompatibilityClient(adapted, emblemTraitCounts, Math.max(targetLevel, adapted.length)).valid
      ) {
        adapted = rebalanceBoardRolesClient(
          adapted,
          emblemTraitCounts,
          Math.max(targetLevel, adapted.length),
          metaFreq,
          coreSet,
          false
        );
      }

      // Final hard Set 19 unlock legality check — NEVER emit impossible unlock combinations!
      if (!checkBoardUnlockCompatibilityClient(adapted, emblemTraitCounts, Math.max(targetLevel, adapted.length)).valid) {
        continue;
      }

      const traitsAfter = computeTraitsWithEmblemsClient(adapted, emblemTraitCounts);
      const progress = buildTraitProgressClient(adapted, emblemTraitCounts, targetLevel, poolCounts);
      if (!progress.some((p) => p.active_breakpoint != null)) continue;

      const { holders, placed } = assignEmblemsToBoardClient(adapted, selectedInfos, coreSet, metaFreq);
      if (!placed) continue;

      const mergedCore = {};
      for (const [cid, its] of Object.entries(compCore)) {
        if (adapted.includes(cid)) mergedCore[cid] = its.slice();
      }
      for (const h of holders) {
        const list = (mergedCore[h.champion_id] || []).slice();
        for (const eid of h.emblem_ids) {
          if (!list.includes(eid)) list.unshift(eid);
        }
        mergedCore[h.champion_id] = list.slice(0, 3);
      }

      const positioning = {};
      const usedSlots = new Set();
      for (const [rawCid, slotRaw] of Object.entries(comp.positioning || {})) {
        const ch = resolveChamp(rawCid);
        const cid = ch ? ch.id : rawCid;
        const slot = Number(slotRaw);
        if (adapted.includes(cid) && Number.isInteger(slot) && slot >= 0 && slot < BOARD_SIZE && !usedSlots.has(slot)) {
          positioning[cid] = slot;
          usedSlots.add(slot);
        }
      }
      const autoPos = autoPositionClient(adapted, new Set(Object.keys(mergedCore)));
      for (const cid of adapted) {
        if (positioning[cid] !== undefined) continue;
        if (autoPos[cid] !== undefined && !usedSlots.has(autoPos[cid])) {
          positioning[cid] = autoPos[cid];
          usedSlots.add(autoPos[cid]);
        } else {
          for (let s = 0; s < BOARD_SIZE; s += 1) {
            if (!usedSlots.has(s)) {
              positioning[cid] = s;
              usedSlots.add(s);
              break;
            }
          }
        }
      }

      if (progress.some((p) => p.is_prismatic)) {
        strategyType = "prismatic";
        strategyLabel = "Mốc Kim Cương · Meta";
      } else if (progress.some((p) => p.is_max && p.upgraded)) {
        strategyType = "vertical";
        strategyLabel = "Bứt Mốc Tối Đa";
      } else if (progress.some((p) => p.upgraded)) {
        strategyType = "meta_upgrade";
        strategyLabel = "Bứt Mốc Meta";
      }

      const { fit_score, tier } = scoreEmblemRecClient(
        progress,
        traitsAfter,
        placed,
        selectedInfos.length,
        holders,
        adapted,
        focusMode,
        comp,
        cutIds.length + addIds.length,
        emblemTraitCounts
      );

      const reasons = [];
      for (const prog of progress) {
        if (prog.is_prismatic) {
          reasons.push(`Mở khóa mốc tối thượng ${prog.active_breakpoint} ${prog.trait_name} trên nền bài meta ${comp.tier}`);
        } else if (prog.upgraded) {
          reasons.push(`Bứt mốc ${prog.trait_name}: ${prog.base_breakpoint ?? prog.native_count} → ${prog.active_breakpoint} nhờ Ấn`);
        } else if (prog.is_max) {
          reasons.push(`Giữ vững mốc tối đa ${prog.active_breakpoint} ${prog.trait_name} với đội hình chất lượng cao hơn`);
        }
      }
      reasons.push(...swapNotes);
      if ((Number(comp.avg_placement) || 9) <= 4.45) {
        reasons.push(
          `Bài meta hạng ${comp.tier} ổn định (Hạng TB ${formatNumber(comp.avg_placement, 2)} · Top 4 ${formatPercent(comp.top4_rate, 1)})`
        );
      }
      if (placed === selectedInfos.length && selectedInfos.length >= 2) {
        reasons.push(`Tận dụng đủ ${placed}/${selectedInfos.length} Ấn đang có`);
      }

      const maxCoreCost = Array.from(coreSet).reduce(
        (m, cid) => Math.max(m, state.champById.get(cid)?.cost || 1),
        0
      );
      const playstyle = maxCoreCost <= 3 && maxCoreCost > 0 ? "Reroll" : adapted.length >= 9 ? "Fast 9" : "Fast 8";
      const effLvl = Math.max(targetLevel, adapted.length);
      const baseStars = comp.star_levels && typeof comp.star_levels === "object" ? comp.star_levels : {};
      const baseStarTargets = new Set(Array.isArray(comp.star_targets) ? comp.star_targets : []);
      const recStarLevels = {};
      for (const cid of adapted) {
        if (baseStars[cid] != null) recStarLevels[cid] = clampStarLevel(baseStars[cid], 2);
        else if (baseStarTargets.has(cid)) recStarLevels[cid] = 3;
        else {
          const ch = state.champById.get(cid);
          const cost = ch ? safeCost(ch.cost) : 1;
          recStarLevels[cid] = cost >= 5 ? (mergedCore[cid]?.length || effLvl >= 9 ? 2 : 1) : 2;
        }
      }

      candidates.push({
        id: `meta-${comp.id}`,
        name: comp.name,
        strategy_type: strategyType,
        strategy_label: strategyLabel,
        tier,
        fit_score,
        based_on_comp_id: comp.id,
        based_on_comp_name: comp.name,
        avg_placement: comp.avg_placement,
        win_rate: comp.win_rate,
        top4_rate: comp.top4_rate,
        target_level: effLvl,
        board_size: adapted.length,
        champions: adapted,
        core_items: mergedCore,
        traits: traitsAfter,
        emblem_holders: holders,
        emblem_trait_progress: progress,
        swaps: {
          cut: Array.from(new Set(cutIds)),
          add: Array.from(new Set(addIds)),
          summary: swapNotes.join(" · "),
        },
        reasons: Array.from(new Set(reasons)).slice(0, 5),
        positioning,
        playstyle,
        is_synthesized: false,
        star_levels: recStarLevels,
      });
    }

    candidates.sort(
      (a, b) =>
        b.fit_score - a.fit_score ||
        (a.emblem_trait_progress.some((p) => p.is_prismatic) ? 0 : 1) -
          (b.emblem_trait_progress.some((p) => p.is_prismatic) ? 0 : 1) ||
        (a.emblem_trait_progress.some((p) => p.is_max) ? 0 : 1) -
          (b.emblem_trait_progress.some((p) => p.is_max) ? 0 : 1) ||
        (a.avg_placement ?? 4.25) - (b.avg_placement ?? 4.25) ||
        a.name.localeCompare(b.name, "vi")
    );

    const results = [];
    for (const cand of candidates) {
      const cSet = new Set(cand.champions);
      const isDup = results.some((ex) => {
        const eSet = new Set(ex.champions);
        const inter = cand.champions.filter((x) => eSet.has(x)).length;
        return (
          (inter / Math.max(cSet.size, eSet.size, 1) >= 0.85 && cand.target_level === ex.target_level) ||
          (cand.is_synthesized && ex.is_synthesized && cand.name === ex.name)
        );
      });
      if (!isDup) results.push(cand);
      if (results.length >= maxResults) break;
    }

    const parts = Array.from(emblemTraitCounts.entries())
      .sort((a, b) => b[1] - a[1])
      .map(([tid, cnt]) => {
        const tn = state.traitById.has(tid) ? traitDisplayName(state.traitById.get(tid)) : tid;
        return cnt > 1 ? `${cnt}× ${tn}` : `Ấn ${tn}`;
      });
    const label = parts.join(" + ");
    const headline = `Đội hình tối ưu cho ${label} (Cấp ${targetLevel})`;
    let summary = `Chưa có đội hình phù hợp cho ${label}.`;
    if (results.length) {
      const top = results[0];
      const topProg = top.emblem_trait_progress
        .filter((p) => p.active_breakpoint)
        .map((p) => `${p.active_breakpoint} ${p.trait_name}`)
        .join(", ");
      summary = top.emblem_trait_progress.some((p) => p.is_prismatic)
        ? `Ưu tiên đánh sâu ${topProg} (${top.strategy_label}) — tận dụng trọn vẹn ${selectedInfos.length} Ấn mà không cần flex dàn trải nhiều hệ.`
        : `Tìm thấy ${results.length} đội hình tối ưu xoay quanh ${label} (mạnh nhất: ${top.name} — ${topProg || top.strategy_label}), tập trung chiều sâu tộc/hệ thay vì flex nhiều hệ.`;
    }

    return {
      patch: getCurrentPatchLabel(),
      target_level: targetLevel,
      focus_mode: focusMode,
      selected_emblems: selectedInfos,
      headline,
      summary,
      total_candidates: candidates.length,
      results,
    };
  }

  async function refreshEmblemAdvice() {
    if (!state.selectedEmblems.length) {
      state.emblemAdvice = null;
      state.emblemAdviceLoading = false;
      renderEmblemAdvisor();
      return;
    }

    if (state.staticMode) {
      state.emblemAdvice = computeEmblemAdviceStatic(
        state.selectedEmblems,
        state.emblemTargetLevel,
        state.emblemFocusMode,
        12
      );
      state.emblemAdviceLoading = false;
      renderEmblemAdvisor();
      return;
    }

    if (emblemAbortController) emblemAbortController.abort();
    emblemAbortController = new AbortController();
    state.emblemAdviceLoading = true;
    renderEmblemAdvisor();

    try {
      const data = await fetchJson("/api/emblem-advisor", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          emblems: state.selectedEmblems,
          target_level: state.emblemTargetLevel,
          focus_mode: state.emblemFocusMode,
          max_results: 12,
        }),
        signal: emblemAbortController.signal,
      });
      state.emblemAdvice = data;
    } catch (err) {
      if (err && err.name === "AbortError") return;
      // Seamless local engine fallback
      state.emblemAdvice = computeEmblemAdviceStatic(
        state.selectedEmblems,
        state.emblemTargetLevel,
        state.emblemFocusMode,
        12
      );
    } finally {
      state.emblemAdviceLoading = false;
      renderEmblemAdvisor();
    }
  }

  function addSelectedEmblem(emblemId) {
    const allInfos = listEmblemInfosClient();
    const info = resolveEmblemRefClient(emblemId, allInfos);
    if (!info) return;
    state.selectedEmblems = state.selectedEmblems.concat(info.id);
    syncEmblemRouteUrl();
    updateDocumentTitle();
    refreshEmblemAdvice();
  }

  function removeSelectedEmblemAt(slotIdx) {
    const idx = Number(slotIdx);
    if (!Number.isInteger(idx) || idx < 0 || idx >= state.selectedEmblems.length) return;
    state.selectedEmblems = state.selectedEmblems.filter((_, i) => i !== idx);
    syncEmblemRouteUrl();
    updateDocumentTitle();
    refreshEmblemAdvice();
  }

  function clearSelectedEmblems() {
    state.selectedEmblems = [];
    state.emblemAdvice = null;
    state.expandedEmblemHexIds.clear();
    syncEmblemRouteUrl();
    updateDocumentTitle();
    renderEmblemAdvisor();
  }

  function applyEmblemPreset(rawIds) {
    const allInfos = listEmblemInfosClient();
    const ids = String(rawIds || "")
      .split(",")
      .map((s) => resolveEmblemRefClient(s.trim(), allInfos)?.id)
      .filter(Boolean);
    state.selectedEmblems = ids;
    state.expandedEmblemHexIds.clear();
    syncEmblemRouteUrl();
    updateDocumentTitle();
    refreshEmblemAdvice();
  }

  function loadEmblemRecOntoBoard(recId) {
    const rec = (state.emblemAdvice?.results || []).find((r) => r.id === recId);
    if (!rec) return;

    state.board.fill(null);
    state.boardStars.clear();
    state.builderBoardItems.clear();
    state.selectedHex = null;
    state.previewCompId = null;

    const starMap = computeCompStarLevelsClient(rec, "final");
    const posMap = rec.positioning || {};
    const placedSet = new Set();
    for (const [cidRaw, hexRaw] of Object.entries(posMap)) {
      const ch = resolveChamp(cidRaw);
      const cid = ch ? ch.id : cidRaw;
      const idx = Number(hexRaw);
      if (state.champById.has(cid) && Number.isInteger(idx) && idx >= 0 && idx < BOARD_SIZE && !state.board[idx]) {
        state.board[idx] = cid;
        state.boardStars.set(cid, resolveUnitStarFromMap(starMap, cidRaw, ch, 2));
        placedSet.add(cid);
      }
    }
    for (const cidRaw of rec.champions || []) {
      const ch = resolveChamp(cidRaw);
      const cid = ch ? ch.id : cidRaw;
      if (!cid || placedSet.has(cid) || !state.champById.has(cid)) continue;
      const slot = findOptimalEmptySlot(cid);
      if (slot !== -1) {
        state.board[slot] = cid;
        state.boardStars.set(cid, resolveUnitStarFromMap(starMap, cidRaw, ch, 2));
        placedSet.add(cid);
      }
    }

    for (const cid of placedSet) {
      const its = rec.core_items?.[cid] || [];
      if (its.length) state.builderBoardItems.set(cid, its.slice(0, 3));
    }

    state.boardEmblems = state.selectedEmblems.slice();
    for (const eid of state.selectedEmblems) {
      state.ownedItems.add(eid);
    }
    state.level = Math.min(10, Math.max(3, Number(rec.target_level) || 8));
    if (dom.levelSelect) dom.levelSelect.value = String(state.level);
    renderOwnedPickers();
    onBoardChanged();

    navigateTo("/builder");
    showSyncToast(`Đã lắp "${rec.name}" cùng ${state.selectedEmblems.length} Ấn và cấp sao từng tướng lên bàn cờ 4×7!`);
    if (window.innerWidth < 768) {
      switchMobileTab("panelBoard");
    }
  }

  function renderEmblemAdvisor() {
    if (!dom.emblemPickerGrid || !dom.emblemSelectedSlots || !dom.emblemResultsList) return;

    const allInfos = listEmblemInfosClient();
    const infoById = new Map(allInfos.map((e) => [e.id, e]));
    const countMap = new Map();
    for (const eid of state.selectedEmblems) {
      countMap.set(eid, (countMap.get(eid) || 0) + 1);
    }

    if (dom.emblemSelectedCountPill) {
      dom.emblemSelectedCountPill.textContent = `${state.selectedEmblems.length} Ấn đã chọn`;
    }
    if (dom.emblemsTabBadge) {
      if (state.selectedEmblems.length > 0) {
        dom.emblemsTabBadge.hidden = false;
        dom.emblemsTabBadge.textContent = `${state.selectedEmblems.length}`;
      } else {
        dom.emblemsTabBadge.hidden = true;
        dom.emblemsTabBadge.textContent = "0";
      }
      window.requestAnimationFrame(syncNavTabIndicator);
    }
    if (dom.copyEmblemLinkBtn) dom.copyEmblemLinkBtn.disabled = state.selectedEmblems.length === 0;
    if (dom.clearEmblemsBtn) dom.clearEmblemsBtn.disabled = state.selectedEmblems.length === 0;
    if (dom.emblemLevelSelect) dom.emblemLevelSelect.value = String(state.emblemTargetLevel);
    for (const btn of dom.emblemFocusModeBtns) {
      btn.setAttribute("aria-pressed", btn.dataset.emblemMode === state.emblemFocusMode ? "true" : "false");
    }
    for (const btn of dom.emblemCraftBtns) {
      btn.setAttribute("aria-pressed", btn.dataset.emblemCraft === state.emblemCraftFilter ? "true" : "false");
    }

    // 1. Render unlimited dynamic emblem slots + interactive "+ Thêm Ấn" trigger
    const slotsHtml = [];
    for (let i = 0; i < state.selectedEmblems.length; i += 1) {
      const eid = state.selectedEmblems[i];
      const info = eid ? infoById.get(eid) : null;
      if (!info) continue;
      const icons = getEntityIcons(info, "items", info.id);
      slotsHtml.push(`
        <div class="emblem-slot is-filled">
          <div class="emblem-slot-main">
            <img
              class="emblem-slot-icon"
              src="${escapeHtml(icons.src)}"
              alt="${escapeHtml(info.name)}"
              width="34"
              height="34"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(icons)}
            >
            <div class="emblem-slot-meta">
              <span class="emblem-slot-name">${escapeHtml(info.name)}</span>
              <span class="emblem-slot-trait">Mốc: ${escapeHtml((info.trait_breakpoints || []).filter((b) => b <= 10).join("/"))}</span>
            </div>
          </div>
          <div class="emblem-slot-actions">
            <button type="button" class="emblem-slot-btn" data-emblem-dup="${escapeHtml(info.id)}" aria-label="Thêm 1 ${escapeHtml(info.name)} nữa" title="Thêm 1 ấn trùng">+</button>
            <button type="button" class="emblem-slot-btn is-remove" data-emblem-remove="${i}" aria-label="Gỡ ${escapeHtml(info.name)} khỏi ô ${i + 1}" title="Gỡ ấn">✕</button>
          </div>
        </div>
      `);
    }
    slotsHtml.push(`
      <button
        type="button"
        class="emblem-slot emblem-slot-add ${state.selectedEmblems.length === 0 ? "is-empty-wide" : ""}"
        data-emblem-focus-picker="1"
        aria-label="Chọn thêm Ấn tộc hệ từ danh sách bên dưới"
      >
        <span>${
          state.selectedEmblems.length === 0
            ? "+ Nhấn chọn bất kỳ Ấn tộc/hệ nào bên dưới để thêm (không giới hạn số lượng)"
            : "+ Thêm Ấn khác"
        }</span>
      </button>
    `);
    dom.emblemSelectedSlots.innerHTML = slotsHtml.join("");

    // 2. Render 22-emblem picker grid (never capped/disabled)
    const q = normalizeText(state.emblemSearch);
    const filteredEmblems = allInfos.filter((info) => {
      if (state.emblemCraftFilter !== "all" && info.craft_type !== state.emblemCraftFilter) return false;
      if (q) {
        const hay = normalizeText(`${info.name} ${info.name_en} ${info.trait_name} ${info.desc}`);
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    dom.emblemPickerGrid.innerHTML = filteredEmblems.length
      ? filteredEmblems
          .map((info) => {
            const icons = getEntityIcons(info, "items", info.id);
            const qty = countMap.get(info.id) || 0;
            const recipeHtml = info.components.length
              ? `<span class="emblem-recipe-icons">${info.components
                  .slice(0, 2)
                  .map((cid) => {
                    const compIt = resolveItem(cid);
                    const cIcons = getEntityIcons(compIt || { id: cid }, "items", cid);
                    const cName = compIt ? itemDisplayName(compIt) : cid;
                    return `<img src="${escapeHtml(cIcons.src)}" alt="${escapeHtml(cName)}" title="${escapeHtml(cName)}" width="14" height="14" loading="lazy" draggable="false" ${onlineAttrs(cIcons)}>`;
                  })
                  .join("")}</span>`
              : `<span>Độc Nhất</span>`;
            const bpLabel = (info.trait_breakpoints || []).filter((b) => b <= 10).join("/");
            return `
              <button
                type="button"
                class="emblem-pick-card ${qty > 0 ? "is-selected" : ""}"
                data-emblem-add="${escapeHtml(info.id)}"
                title="${escapeHtml(info.desc || info.name)}"
                aria-label="Thêm ${escapeHtml(info.name)} (${escapeHtml(bpLabel)})"
              >
                <img
                  class="emblem-pick-icon"
                  src="${escapeHtml(icons.src)}"
                  alt="${escapeHtml(info.name)}"
                  width="36"
                  height="36"
                  loading="lazy"
                  draggable="false"
                  ${onlineAttrs(icons)}
                >
                <span class="emblem-pick-info">
                  <span class="emblem-pick-name">${escapeHtml(info.name)}</span>
                  <span class="emblem-pick-meta">
                    ${recipeHtml}
                    <span>· Mốc ${escapeHtml(bpLabel)}</span>
                  </span>
                </span>
                ${qty > 0 ? `<span class="emblem-pick-count">×${qty}</span>` : ""}
              </button>
            `;
          })
          .join("")
      : `<div class="empty-state"><span>Không tìm thấy Ấn tộc/hệ nào khớp bộ lọc.</span></div>`;

    // 3. Render summary banner & results
    if (!state.selectedEmblems.length) {
      if (dom.emblemSummaryBanner) dom.emblemSummaryBanner.hidden = true;
      dom.emblemResultsList.innerHTML = `
        <div class="empty-state">
          <span>Chọn bất kỳ <strong>Ấn tộc/hệ</strong> nào bạn có ở phía trên (có thể thêm nhiều Ấn trùng hoặc khác hệ không giới hạn, hoặc nhấn một tình huống mẫu) để xem ngay các đội hình tối ưu nhất, tướng cầm ấn chuẩn và sơ đồ xếp bài 4×7.</span>
        </div>
      `;
      return;
    }

    if (state.emblemAdviceLoading && !state.emblemAdvice) {
      if (dom.emblemSummaryBanner) dom.emblemSummaryBanner.hidden = true;
      dom.emblemResultsList.innerHTML = `<div class="skeleton-card"></div><div class="skeleton-card"></div>`;
      return;
    }

    const advice = state.emblemAdvice;
    if (!advice || !advice.results || !advice.results.length) {
      if (dom.emblemSummaryBanner) dom.emblemSummaryBanner.hidden = true;
      dom.emblemResultsList.innerHTML = `<div class="empty-state"><span>Chưa tìm được đội hình phù hợp cho tổ hợp Ấn này. Hãy thử tăng Cấp mục tiêu lên 9 hoặc 10.</span></div>`;
      return;
    }

    if (dom.emblemSummaryBanner) {
      dom.emblemSummaryBanner.hidden = false;
      dom.emblemSummaryBanner.innerHTML = `
        <h3 class="emblem-summary-headline">${escapeHtml(advice.headline)}</h3>
        <p class="emblem-summary-text">${escapeHtml(advice.summary)}</p>
      `;
    }

    dom.emblemResultsList.innerHTML = advice.results
      .map((rec) => {
        const isPrism = rec.strategy_type === "prismatic";
        const stratCls =
          rec.strategy_type === "prismatic"
            ? "is-prismatic"
            : rec.strategy_type === "vertical" || rec.strategy_type === "duo_vertical"
            ? "is-vertical"
            : rec.strategy_type === "cap_swap"
            ? "is-cap-swap"
            : "";

        const progressChipsHtml = (rec.emblem_trait_progress || [])
          .map((p) => {
            const trObj = resolveTrait(p.trait_id);
            const tIcons = getEntityIcons(
              {
                id: p.trait_id,
                icon_url: p.icon_url || trObj?.icon_url,
                online_icon_url: p.online_icon_url || trObj?.online_icon_url,
              },
              "traits",
              p.trait_id
            );
            const chipCls = p.is_prismatic ? "is-prismatic" : p.is_max ? "is-max" : "";
            const tag = p.is_prismatic ? "KIM CƯƠNG" : p.is_max ? "MAX" : p.upgraded ? "BỨT MỐC" : "";
            const bpTxt = p.active_breakpoint != null ? `${p.active_breakpoint}/${p.max_breakpoint}` : `${p.total_count}`;
            return `
              <span class="emblem-progress-chip ${chipCls}">
                ${
                  tIcons.src
                    ? `<img src="${escapeHtml(tIcons.src)}" alt="${escapeHtml(p.trait_name)}" width="16" height="16" loading="lazy" draggable="false" ${onlineAttrs(tIcons)}>`
                    : ""
                }
                <span>${escapeHtml(p.trait_name)} ${escapeHtml(bpTxt)}${tag ? ` · ${tag}` : ""}</span>
              </span>
            `;
          })
          .join("");

        const sortedRecTraits = normalizeAndSortTraitSummaries(rec.traits || []);
        const otherTraitsHtml = sortedRecTraits
          .filter(
            (t) =>
              (t.active_breakpoint != null || t.style > 0) &&
              !(rec.emblem_trait_progress || []).some((p) => p.trait_id === t.id)
          )
          .slice(0, 4)
          .map((t) => renderTraitChipHexHtml(t, { compact: true }))
          .join("");

        const holderByChamp = new Map((rec.emblem_holders || []).map((h) => [h.champion_id, h]));

        const sortedUnits = (rec.champions || []).slice().sort((a, b) => {
          const ha = holderByChamp.has(a) ? 0 : 1;
          const hb = holderByChamp.has(b) ? 0 : 1;
          const ca = resolveChamp(a)?.cost || 1;
          const cb = resolveChamp(b)?.cost || 1;
          if (ha !== hb) return ha - hb;
          return cb - ca;
        });

        const recStarMap = computeCompStarLevelsClient(rec, "final");
        const boardStripHtml = sortedUnits
          .map((cid) => {
            const ch = resolveChamp(cid);
            const resolvedId = ch?.id || cid;
            const name = ch ? champDisplayName(ch) : cid;
            const cIcons = getEntityIcons(ch, "champions", cid);
            const holder = holderByChamp.get(cid);
            const unitStar = resolveUnitStarFromMap(recStarMap, cid, ch, 2);
            const items = (rec.core_items?.[cid] || []).filter(
              (iid) => !(holder?.emblem_ids || []).includes(iid)
            );
            const holderBadgeHtml = holder
              ? `<span class="emblem-holder-badge" title="Cầm ${escapeHtml(holder.emblem_names.join(" + "))}">${holder.emblem_ids
                  .map((eid) => {
                    const eObj = infoById.get(eid) || resolveItem(eid);
                    const eIcons = getEntityIcons(eObj, "items", eid);
                    const eName = eObj ? eObj.name || itemDisplayName(eObj) : eid;
                    return `<img src="${escapeHtml(eIcons.src)}" alt="${escapeHtml(eName)}" width="15" height="15" loading="lazy" draggable="false" ${onlineAttrs(eIcons)}>`;
                  })
                  .join("")}</span>`
              : "";
            const itemsHtml = items.length
              ? `<div class="ta-unit-items">${items
                  .slice(0, 3)
                  .map((iid) => {
                    const it = resolveItem(iid);
                    const iIcons = getEntityIcons(it, "items", iid);
                    const iName = it ? itemDisplayName(it) : iid;
                    return `<img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" title="${escapeHtml(iName)}" width="15" height="15" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>`;
                  })
                  .join("")}</div>`
              : "";
            return `
              <div
                class="emblem-unit-tile ${holder ? "is-holder" : ""}"
                data-tooltip-champ="${escapeHtml(resolvedId)}"
                data-champ-id="${escapeHtml(resolvedId)}"
                tabindex="0"
                role="button"
                aria-label="${escapeHtml(name)} (${unitStar} sao, ${ch?.cost || 1} vàng) — nhấn xem chi tiết"
              >
                ${renderPortraitStarBadgeHtml(unitStar)}
                ${holderBadgeHtml}
                <div class="ta-unit-avatar ${costClass(ch?.cost || 1)}" title="${escapeHtml(name)} (${unitStar}★ · ${ch?.cost || 1} vàng)">
                  <img
                    src="${escapeHtml(cIcons.src)}"
                    alt="${escapeHtml(name)}"
                    width="44"
                    height="44"
                    loading="lazy"
                    draggable="false"
                    ${onlineAttrs(cIcons)}
                  >
                </div>
                ${itemsHtml}
                <span class="ta-unit-name">${escapeHtml(name)}</span>
              </div>
            `;
          })
          .join("");

        const holdersRowsHtml = (rec.emblem_holders || [])
          .map((h) => {
            const ch = resolveChamp(h.champion_id);
            const cIcons = getEntityIcons(ch, "champions", h.champion_id);
            const embPills = (h.emblem_ids || [])
              .map((eid, idx) => {
                const eObj = infoById.get(eid) || resolveItem(eid);
                const eIcons = getEntityIcons(eObj, "items", eid);
                const eName = (h.emblem_names && h.emblem_names[idx]) || (eObj ? itemDisplayName(eObj) : eid);
                return `
                  <span class="emblem-holder-emblem-pill">
                    <img src="${escapeHtml(eIcons.src)}" alt="${escapeHtml(eName)}" width="14" height="14" loading="lazy" draggable="false" ${onlineAttrs(eIcons)}>
                    <span>${escapeHtml(eName)}</span>
                  </span>
                `;
              })
              .join("");
            return `
              <div class="emblem-holder-row">
                <img
                  class="emblem-holder-avatar ${costClass(h.cost)}"
                  src="${escapeHtml(cIcons.src)}"
                  alt="${escapeHtml(h.champion_name)}"
                  width="28"
                  height="28"
                  loading="lazy"
                  draggable="false"
                  ${onlineAttrs(cIcons)}
                >
                <div class="emblem-holder-text">
                  <div class="emblem-holder-top">
                    <span>${escapeHtml(h.champion_name)} (${escapeHtml(h.cost)}v)</span>
                    ${embPills}
                  </div>
                  ${h.reason ? `<span class="emblem-holder-reason">${escapeHtml(h.reason)}</span>` : ""}
                </div>
              </div>
            `;
          })
          .join("");

        const reasonsHtml = (rec.reasons || []).map((line) => `<li>${escapeHtml(line)}</li>`).join("");
        const metaKpiHtml =
          rec.avg_placement != null
            ? `<span class="panel-meta">Hạng TB ${formatNumber(rec.avg_placement, 2)} · Top 4 ${formatPercent(rec.top4_rate, 1)} · Win ${formatPercent(rec.win_rate, 1)}</span>`
            : `<span class="panel-meta">${escapeHtml(rec.playstyle)} · ${rec.board_size} tướng</span>`;

        const isHexOpen = state.expandedEmblemHexIds.has(rec.id);
        const hexHtml = isHexOpen ? renderStaticHexBoardHtml(rec, { starLevels: recStarMap }) : "";

        return `
          <article class="emblem-rec-card ${isPrism ? "is-prismatic" : ""}">
            <div class="emblem-rec-head">
              <div class="emblem-rec-title-group">
                <span class="tier-badge ${tierClass(rec.tier)}">${escapeHtml(rec.tier)}</span>
                <div>
                  <h3 class="emblem-rec-title">${escapeHtml(rec.name)}</h3>
                  ${metaKpiHtml}
                </div>
                <span class="emblem-strategy-pill ${stratCls}">${escapeHtml(rec.strategy_label)}</span>
                <span class="emblem-fit-pill">Tối ưu ${Math.round(rec.fit_score)}%</span>
              </div>
              <div class="emblem-rec-actions">
                <button
                  type="button"
                  class="btn btn-sm btn-team-code"
                  data-copy-team-code-emblem="${escapeHtml(rec.id)}"
                  aria-label="Sao chép mã Team Planner cho đội hình ${escapeHtml(rec.name)} để dán thẳng vào game TFT"
                  title="Sao chép mã Team Planner (dán thẳng vào game ĐTCL)"
                >
                  Mã Team
                </button>
                <button
                  type="button"
                  class="btn btn-sm"
                  data-emblem-hex-toggle="${escapeHtml(rec.id)}"
                  aria-expanded="${isHexOpen ? "true" : "false"}"
                >
                  ${isHexOpen ? "Ẩn xếp bài" : "Xếp bài 4×7"}
                </button>
                ${
                  rec.based_on_comp_id
                    ? `<a href="${escapeHtml(routeHref(`/comp/${encodeURIComponent(rec.based_on_comp_id)}`))}" data-route="/comp/${escapeHtml(encodeURIComponent(rec.based_on_comp_id))}" class="btn btn-sm">Xem bài gốc</a>`
                    : ""
                }
                <button
                  type="button"
                  class="btn btn-sm btn-primary"
                  data-emblem-load-board="${escapeHtml(rec.id)}"
                >
                  Lắp thử lên bàn cờ
                </button>
              </div>
            </div>

            <div class="emblem-progress-strip">
              ${progressChipsHtml}
              ${otherTraitsHtml}
            </div>

            <div class="emblem-board-strip" aria-label="Danh sách tướng và tướng cầm Ấn trong đội hình ${escapeHtml(rec.name)}">
              ${boardStripHtml}
            </div>

            <div class="emblem-rec-details-grid">
              <div class="emblem-holders-box">
                <h4 class="emblem-subbox-title">Tướng cầm Ấn tối ưu</h4>
                ${holdersRowsHtml || '<span class="panel-meta">Đặt Ấn lên tướng không trùng hệ.</span>'}
              </div>
              <div class="emblem-reasons-box">
                <h4 class="emblem-subbox-title">Lý do tối ưu &amp; Lộ trình</h4>
                <ul class="emblem-reasons-list">${reasonsHtml}</ul>
              </div>
            </div>

            <div class="emblem-hex-collapse" ${isHexOpen ? "" : "hidden"}>
              ${hexHtml}
            </div>
          </article>
        `;
      })
      .join("");
  }

  // ==========================================================================
  // Set 19 Special Champion Unlock & Collab Comp Planner (/unlocks)
  // ==========================================================================
  function solveDynamicSmeechBoardClient(emblemTraitCounts, targetLevel = 9) {
    const lvl = Math.max(9, Math.min(10, Number(targetLevel) || 9));
    const chosen = [];
    const chosenSet = new Set();
    for (const seed of ["DA_Galio19", "DA_KSante19", "DA_Lucian19", "DA_Mel19"]) {
      if (state.champById.has(seed) && !chosenSet.has(seed) && chosen.length < lvl) {
        chosen.push(seed);
        chosenSet.add(seed);
      }
    }
    while (chosen.length < lvl) {
      const rem = lvl - chosen.length;
      const curNu = countActiveNonUniqueTraitsClient(chosen, emblemTraitCounts);
      const curNuIds = new Set(curNu.map((t) => t.id));
      const curTanks = chosen.filter((cid) => isTrueTankClient(state.champById.get(cid))).length;
      const needTanks = Math.max(0, 3 - curTanks);

      const partial = new Map();
      for (const cid of chosen) {
        for (const tid of state.champById.get(cid)?.traits || []) {
          partial.set(tid, (partial.get(tid) || 0) + 1);
        }
      }
      for (const [tid, eCnt] of emblemTraitCounts.entries()) {
        const nonN = chosen.filter((x) => !(state.champById.get(x)?.traits || []).includes(tid)).length;
        partial.set(tid, (partial.get(tid) || 0) + Math.min(eCnt, nonN));
      }

      let bestCid = null;
      let bestScore = -1e9;
      for (const ch of state.champions) {
        if (chosenSet.has(ch.id) || ch.cost >= 7) continue;
        const ul = getUnlockRuleClient(ch.id);
        if (ul && ul.is_hard_commit) continue;
        if (!canAddUnitUnlockSafeClient(ch.id, chosen, emblemTraitCounts, lvl)) continue;

        const candBoard = chosen.concat(ch.id);
        const newNu = countActiveNonUniqueTraitsClient(candBoard, emblemTraitCounts);
        const gained = newNu.length - curNu.length;

        let progressPts = 0;
        for (const tid of ch.traits || []) {
          const tr = state.traitById.get(tid);
          if (!tr || !isNonUniqueTraitClient(tr) || curNuIds.has(tid)) continue;
          const minBp = Math.min(...(tr.breakpoints && tr.breakpoints.length ? tr.breakpoints : [2]));
          const pCur = partial.get(tid) || 0;
          if (pCur + 1 === minBp - 1) progressPts += 7;
          else if (pCur === 0 && minBp === 2) progressPts += 3;
        }
        const isTank = isTrueTankClient(ch);
        let tankBonus = 0;
        if (rem <= needTanks) tankBonus = isTank ? 90 : -80;
        else if (needTanks > 0 && isTank) tankBonus = 24;
        const ulPen = ul && ul.commit_group !== "flex_universal" ? -6 : 0;
        const costPts = { 1: 2, 2: 5, 3: 9, 4: 13, 5: 16 }[ch.cost] || 6;
        const score = gained * 42 + progressPts + tankBonus + costPts + ulPen;
        if (score > bestScore) {
          bestScore = score;
          bestCid = ch.id;
        }
      }
      if (!bestCid) break;
      chosen.push(bestCid);
      chosenSet.add(bestCid);
    }
    const activeNu = countActiveNonUniqueTraitsClient(chosen, emblemTraitCounts);
    if (activeNu.length < 9) return null;
    let swapCands = chosen.filter(
      (cid) => !(state.champById.get(cid)?.traits || []).includes("DA_Jazz19") && !isTrueTankClient(state.champById.get(cid))
    );
    if (!swapCands.length) {
      swapCands = chosen.filter((cid) => !(state.champById.get(cid)?.traits || []).includes("DA_Jazz19"));
    }
    swapCands.sort((a, b) => (state.champById.get(a)?.cost || 1) - (state.champById.get(b)?.cost || 1) || a.localeCompare(b));
    const swapOut = swapCands[0] || chosen[chosen.length - 1];
    const finalBoard = chosen.filter((cid) => cid !== swapOut).concat("DA_Smeech19");
    return {
      unlock_board: chosen,
      final_board: finalBoard,
      swap_out: swapOut,
      active_non_unique_traits: activeNu,
      non_unique_count: activeNu.length,
    };
  }

  function scoreCollabLateUnitClient(cid) {
    const ch = state.champById.get(cid);
    if (!ch) return [0, 0, 0, 0, 0, cid];
    const inCore = EXODIA_CORE_SET_CLIENT.has(cid) ? 1 : 0;
    const ul = getUnlockRuleClient(cid);
    const noUnitLock = ul && (ul.requires_any_units || []).length ? 0 : 1;
    const inWorthy = EXODIA_WORTHY_COLLAB_UNITS_CLIENT.has(cid) ? 1 : 0;
    const isTank = isTrueTankClient(ch) ? 1 : 0;
    return [inCore, noUnitLock, ch.cost || 1, inWorthy, isTank, champDisplayName(ch)];
  }

  function cmpLateUnitDescClient(a, b) {
    const ka = scoreCollabLateUnitClient(a);
    const kb = scoreCollabLateUnitClient(b);
    for (let i = 0; i < 5; i += 1) {
      if (kb[i] !== ka[i]) return kb[i] - ka[i];
    }
    return String(ka[5]).localeCompare(String(kb[5]), "vi");
  }

  function summarizeCollabGroupMetaClient(validCids) {
    const c12 = validCids.filter((c) => (state.champById.get(c)?.cost || 1) <= 2);
    const c3 = validCids.filter((c) => (state.champById.get(c)?.cost || 1) === 3);
    const c45 = validCids.filter((c) => (state.champById.get(c)?.cost || 1) >= 4);
    const earlyLe3 = validCids
      .filter((c) => (state.champById.get(c)?.cost || 1) <= 3)
      .sort((a, b) => {
        const ca = state.champById.get(a);
        const cb = state.champById.get(b);
        return (
          (ca?.cost || 1) - (cb?.cost || 1) ||
          (isTrueTankClient(ca) ? 0 : 1) - (isTrueTankClient(cb) ? 0 : 1) ||
          champDisplayName(ca).localeCompare(champDisplayName(cb), "vi")
        );
      });
    const lateRanked = validCids
      .filter((c) => !(getUnlockRuleClient(c)?.is_hard_commit))
      .slice()
      .sort(cmpLateUnitDescClient);
    const keep2 = lateRanked.slice(0, 2);

    const parts = [];
    if (c12.length) parts.push(`${c12.length} tướng 1–2v`);
    if (c3.length) parts.push(`${c3.length} tướng 3v`);
    if (c45.length) parts.push(`${c45.length} tướng 4–5v`);
    const costSummary = parts.join(" · ");

    const coreHits = validCids.filter((c) => EXODIA_CORE_SET_CLIENT.has(c));
    const earlyTanks = earlyLe3.filter((c) => isTrueTankClient(state.champById.get(c))).length;
    const natural3Collab = coreHits.length >= 2;
    const keep3CollabLate =
      natural3Collab ||
      (keep2.length === 2 &&
        keep2.every((c) => EXODIA_WORTHY_COLLAB_UNITS_CLIENT.has(c)) &&
        Math.max(...keep2.map((c) => state.champById.get(c)?.cost || 1)) >= 4 &&
        keep2.reduce((sum, c) => sum + (state.champById.get(c)?.cost || 1), 0) >= 7);

    let tempoRating = "B";
    if (natural3Collab || (earlyLe3.length >= 5 && earlyTanks >= 1 && c45.length >= 1 && keep3CollabLate)) {
      tempoRating = "S";
    } else if ((earlyLe3.length >= 4 && earlyTanks >= 1) || keep3CollabLate) {
      tempoRating = "A";
    }

    return {
      early_champions: earlyLe3,
      late_champions: c45.slice().sort((a, b) => (state.champById.get(b)?.cost || 1) - (state.champById.get(a)?.cost || 1)),
      cost_summary: costSummary,
      exodia_fit_champions: keep2,
      natural_3collab_in_exodia: natural3Collab,
      keep_3collab_late: keep3CollabLate,
      tempo_rating: tempoRating,
      early_cheap_count: earlyLe3.length,
    };
  }

  function ensureCollabUnlockPrereqsClient(
    seedBoard,
    targetSize,
    { minCost = 1, maxCost = 5, emblemTraitCounts = null, priorityUnits = null } = {}
  ) {
    const board = Array.from(new Set((seedBoard || []).filter((cid) => state.champById.has(cid)))).slice(0, targetSize);
    const boardSet = new Set(board);

    for (const cid of board.slice()) {
      const rule = getUnlockRuleClient(cid);
      if (!rule || board.length >= targetSize) continue;

      const reqUnits = rule.requires_any_units || [];
      if (reqUnits.length && !reqUnits.some((u) => boardSet.has(u))) {
        for (const u of reqUnits) {
          const uch = state.champById.get(u);
          if (uch && uch.cost <= maxCost && !boardSet.has(u) && board.length < targetSize) {
            board.push(u);
            boardSet.add(u);
            break;
          }
        }
      }

      const reqTraits = rule.requires_traits_any || [];
      if (reqTraits.length) {
        const tCounts = new Map();
        for (const x of board) {
          for (const tid of state.champById.get(x)?.traits || []) tCounts.set(tid, (tCounts.get(tid) || 0) + 1);
        }
        if (emblemTraitCounts) {
          for (const [tid, eCnt] of emblemTraitCounts.entries()) {
            const nonN = board.filter((x) => !(state.champById.get(x)?.traits || []).includes(tid)).length;
            tCounts.set(tid, (tCounts.get(tid) || 0) + Math.min(eCnt, nonN));
          }
        }
        const satisfied = reqTraits.some(([tid, minCnt]) => (tCounts.get(tid) || 0) >= minCnt);
        if (!satisfied) {
          const reqTids = new Set(reqTraits.map(([tid]) => tid));
          let bestBridge = null;
          let bestBScore = -1e9;
          for (const ch of state.champions) {
            if (boardSet.has(ch.id) || ch.cost >= 7 || ch.cost > maxCost) continue;
            if (!(ch.traits || []).some((tid) => reqTids.has(tid))) continue;
            const ul = getUnlockRuleClient(ch.id);
            if (ul && (ul.is_hard_commit || (ul.requires_traits_any || []).length || (ul.requires_any_units || []).length)) {
              continue;
            }
            const isTank = isTrueTankClient(ch);
            const inPrio = priorityUnits && priorityUnits.has(ch.id) ? 24 : 0;
            const inBand = ch.cost >= minCost ? 10 : -4;
            const bScore = inPrio + inBand + (isTank ? 14 : 0) + ch.cost * 4;
            if (bScore > bestBScore) {
              bestBScore = bScore;
              bestBridge = ch.id;
            }
          }
          if (bestBridge && board.length < targetSize) {
            board.push(bestBridge);
            boardSet.add(bestBridge);
          }
        }
      }
    }
    return board;
  }

  function fillCollabPhaseBoardClient(
    seedBoard,
    targetSize,
    {
      minCost = 1,
      maxCost = 5,
      minTanks = 3,
      maxTanks = 4,
      emblemTraitCounts = null,
      collabSet = null,
      priorityUnits = null,
      allowTargets = null,
      preferApHolder = false,
    } = {}
  ) {
    const board = ensureCollabUnlockPrereqsClient(seedBoard, targetSize, {
      minCost,
      maxCost,
      emblemTraitCounts,
      priorityUnits,
    });
    const boardSet = new Set(board);

    while (board.length < targetSize) {
      const rem = targetSize - board.length;
      const curTanks = board.filter((cid) => isTrueTankClient(state.champById.get(cid))).length;
      const curCarries = board.length - curTanks;
      const needTanks = Math.max(0, minTanks - curTanks);
      const needCarries = Math.max(0, 2 - curCarries);
      const hasApHolder = board.some((cid) => {
        const ch = state.champById.get(cid);
        return ch && !isTrueTankClient(ch) && String(ch.role || "").toLowerCase().includes("magic");
      });

      const tCounts = new Map();
      for (const cid of board) {
        for (const tid of state.champById.get(cid)?.traits || []) tCounts.set(tid, (tCounts.get(tid) || 0) + 1);
      }
      if (emblemTraitCounts) {
        for (const [tid, eCnt] of emblemTraitCounts.entries()) {
          const nonN = board.filter((x) => !(state.champById.get(x)?.traits || []).includes(tid)).length;
          tCounts.set(tid, (tCounts.get(tid) || 0) + Math.min(eCnt, nonN));
        }
      }

      let bestCid = null;
      let bestScore = -1e9;
      for (const ch of state.champions) {
        if (boardSet.has(ch.id) || ch.cost >= 7 || ch.cost < minCost || ch.cost > maxCost) continue;
        const ul = getUnlockRuleClient(ch.id);
        if (ul && ul.is_hard_commit) continue;
        if (
          !canAddUnitUnlockSafeClient(ch.id, board, emblemTraitCounts, targetSize, {
            allowTargets,
            allowCollabIds: collabSet,
            strictFinal: true,
          })
        ) {
          continue;
        }

        const isTank = isTrueTankClient(ch);
        const isApCarry = !isTank && String(ch.role || "").toLowerCase().includes("magic");
        let syn = 0;
        for (const tid of ch.traits || []) {
          const tr = state.traitById.get(tid);
          if (!tr || !isNonUniqueTraitClient(tr)) continue;
          const cur = tCounts.get(tid) || 0;
          const minBp = Math.min(...(tr.breakpoints && tr.breakpoints.length ? tr.breakpoints : [2]));
          if (cur === 0) {
            if (minBp === 1) syn += 14;
            continue;
          }
          const oldBp = activeBpClient(tr.breakpoints || [], cur);
          const newBp = activeBpClient(tr.breakpoints || [], cur + 1);
          if (newBp != null && (oldBp == null || newBp > oldBp)) syn += 28 + newBp * 2;
          else syn += 7;
          if (emblemTraitCounts && emblemTraitCounts.has(tid)) syn += 14;
        }

        let roleBonus = 0;
        if (rem <= needTanks) roleBonus = isTank ? 150 : -130;
        else if (rem <= needCarries) roleBonus = isTank ? -120 : 130;
        else if (needTanks > 0 && isTank) roleBonus = 58;
        else if (curTanks >= maxTanks && isTank) roleBonus = -55;
        else if (preferApHolder && !hasApHolder && isApCarry) roleBonus += 22;

        const prioBonus = priorityUnits && priorityUnits.has(ch.id) ? 16 : 0;
        const ulPen = ul && ul.commit_group !== "flex_universal" ? -10 : 0;
        let costPts = 18;
        if (maxCost <= 3) costPts = { 1: 8, 2: 15, 3: 20 }[ch.cost] || 10;
        else if (maxCost === 4) costPts = { 1: 4, 2: 10, 3: 20, 4: 34 }[ch.cost] || 16;
        else costPts = { 1: 2, 2: 6, 3: 18, 4: 32, 5: 44 }[ch.cost] || 18;

        const score = syn + roleBonus + prioBonus + costPts + ulPen;
        if (score > bestScore) {
          bestScore = score;
          bestCid = ch.id;
        }
      }
      if (!bestCid) break;
      board.push(bestCid);
      boardSet.add(bestCid);
    }
    return board;
  }

  function buildSonaProducerTipClient(board, emblemTraitCounts) {
    const { traitId, bp } = pickSonaProducerBandClient(board, emblemTraitCounts);
    const hasSmeech = board.includes("DA_Smeech19");
    if (traitId === "DA_KDA19" && bp && bp >= 3) {
      if (hasSmeech) {
        return `Chọn K/DA Sona để kích ${bp} K/DA (giảm năng lượng tung chiêu & đủ 9 tộc/hệ mở Smeech). Mở xong Smeech: giữ K/DA nếu Sona cầm 3 đồ carry, hoặc đổi sang Heartsteel Sona (+2 năng lượng/giây & buff đội).`;
      }
      return `Chọn K/DA Sona để kích ${bp} K/DA — giảm năng lượng tung chiêu (lựa chọn #1 khi Sona cầm 3 đồ carry); hoặc Heartsteel Sona nếu ưu tiên buff chỉ số đội.`;
    }
    if (traitId && state.traitById.has(traitId) && traitId !== "DA_Heartsteel19" && bp) {
      const tn = traitDisplayName(state.traitById.get(traitId));
      return `Chọn ${tn} Sona để kích thẳng mốc ${bp} ${tn}; hoặc ưu tiên K/DA Sona (khi kẹp Ahri + Leona kích 3 K/DA giảm năng lượng) / Heartsteel Sona (+2 năng lượng/giây).`;
    }
    return "Chọn Heartsteel Sona (kích thẳng mốc 1 Heartsteel: +2 năng lượng/giây & buff toàn đội) hoặc kẹp Ahri + Leona chọn K/DA Sona (3 K/DA giảm năng lượng tung chiêu & mở Smeech).";
  }

  function solveCollabSonaBoardsClient(collabChampIds, emblemTraitCounts, groupLabel = "") {
    const collabSet = new Set((collabChampIds || []).filter((cid) => state.champById.has(cid) && cid !== "DA_Sona19"));
    const meta = summarizeCollabGroupMetaClient(Array.from(collabSet));

    // 1. Stage 1A — Early Def Lv.6 (6 units, strictly <= 3g, 3 Collab core + 3 cheap frontline/holder)
    const earlyLe3 = meta.early_champions.slice();
    const early3Collab = [];
    if (earlyLe3.length <= 3) {
      early3Collab.push(...earlyLe3);
    } else {
      const tanksE = earlyLe3.filter((c) => isTrueTankClient(state.champById.get(c)));
      if (tanksE.length) early3Collab.push(tanksE[0]);
      for (const c of earlyLe3) {
        if (early3Collab.length >= 3) break;
        if (!early3Collab.includes(c)) early3Collab.push(c);
      }
    }
    const earlyDefLv6 = fillCollabPhaseBoardClient(early3Collab, 6, {
      minCost: 1,
      maxCost: 3,
      minTanks: 3,
      maxTanks: 3,
      emblemTraitCounts,
      collabSet,
      priorityUnits: EARLY_SONA_PRIORITY_UNITS_CLIENT,
      preferApHolder: true,
    });

    // 2. Stage 1B — Early Print Lv.7 (7 units, up to 5 Collab <= 4g, fillers strictly <= 3g, zero 5g)
    const cheapLe4 = Array.from(collabSet)
      .filter((cid) => (state.champById.get(cid)?.cost || 1) <= 4 && !(getUnlockRuleClient(cid)?.is_hard_commit))
      .sort((a, b) => {
        const ca = state.champById.get(a);
        const cb = state.champById.get(b);
        return (
          (ca?.cost || 1) - (cb?.cost || 1) ||
          (isTrueTankClient(ca) ? 0 : 1) - (isTrueTankClient(cb) ? 0 : 1) ||
          champDisplayName(ca).localeCompare(champDisplayName(cb), "vi")
        );
      });
    const printCollabSeed = cheapLe4.slice(0, 5);
    const earlyPrintLv7 = fillCollabPhaseBoardClient(printCollabSeed, 7, {
      minCost: 1,
      maxCost: 3,
      minTanks: 2,
      maxTanks: 4,
      emblemTraitCounts,
      collabSet,
      priorityUnits: EARLY_SONA_PRIORITY_UNITS_CLIENT,
      preferApHolder: true,
    });

    // 3. Stage 2A — Mid-Game Stabilize Lv.8 (8 units, strictly <= 4g, keeps 3 strongest Collab to finish 20/20)
    const mid3Collab = Array.from(collabSet)
      .filter((cid) => (state.champById.get(cid)?.cost || 1) <= 4 && !(getUnlockRuleClient(cid)?.is_hard_commit))
      .sort(cmpLateUnitDescClient)
      .slice(0, 3);
    const midLv8Board = fillCollabPhaseBoardClient(mid3Collab, 8, {
      minCost: 2,
      maxCost: 4,
      minTanks: 3,
      maxTanks: 4,
      emblemTraitCounts,
      collabSet,
      priorityUnits: EXODIA_CORE_SET_CLIENT,
      preferApHolder: true,
    });

    // 4. Stage 2B — Fast-10 Bridge Lv.9 (9 units, drops weak 1-2g Collab after 20/20 -> Exodia Bridge)
    const keep2Collab = meta.exodia_fit_champions.slice();
    let midLv9Board;
    if (meta.keep_3collab_late && keep2Collab.length) {
      const lv9Seed = ensureCollabUnlockPrereqsClient(keep2Collab, 9, {
        minCost: 2,
        maxCost: 5,
        emblemTraitCounts,
        priorityUnits: EXODIA_CORE_SET_CLIENT,
      });
      for (const cid of EXODIA_SONA_LV9_BRIDGE_CLIENT) {
        if (lv9Seed.length >= 9) break;
        if (state.champById.has(cid) && !lv9Seed.includes(cid)) {
          if (canAddUnitUnlockSafeClient(cid, lv9Seed, emblemTraitCounts, 9, { allowCollabIds: collabSet, strictFinal: true })) {
            lv9Seed.push(cid);
          }
        }
      }
      midLv9Board = fillCollabPhaseBoardClient(lv9Seed, 9, {
        minCost: 3,
        maxCost: 5,
        minTanks: 4,
        maxTanks: 5,
        emblemTraitCounts,
        collabSet,
        priorityUnits: EXODIA_CORE_SET_CLIENT,
      });
    } else {
      midLv9Board = EXODIA_SONA_LV9_BRIDGE_CLIENT.filter((cid) => state.champById.has(cid)).slice(0, 9);
    }

    // 5. Stage 3A — Exodia Sona Lv.10 Full Flex (10 units)
    const exodiaFullFlexLv10 = EXODIA_SONA_FULL_FLEX_CLIENT.filter((cid) => state.champById.has(cid)).slice(0, 10);

    // 6. Stage 3B — Exodia Sona + 3 Collab (Optional) or Exodia + Rakan 7g Mega Cap
    const natural3Collab = Boolean(meta.natural_3collab_in_exodia);
    let exodia3CollabLv10;
    let exodiaAltLv10;
    if (natural3Collab) {
      exodia3CollabLv10 = exodiaFullFlexLv10.slice();
      const swapRakan = keep2Collab.includes("DA_19_Ahri") ? "DA_Garen19" : "DA_19_Ahri";
      exodiaAltLv10 = exodiaFullFlexLv10.map((cid) => (cid === swapRakan && state.champById.has("DA_Rakan19") ? "DA_Rakan19" : cid));
    } else {
      const seed3c = [];
      if (state.champById.has("DA_Sona19")) seed3c.push("DA_Sona19");
      for (const cid of keep2Collab) {
        if (!seed3c.includes(cid) && state.champById.has(cid)) seed3c.push(cid);
      }
      const allowSona = new Set(["DA_Sona19"]);
      const exodia3c9 = fillCollabPhaseBoardClient(seed3c, 9, {
        minCost: 3,
        maxCost: 5,
        minTanks: 4,
        maxTanks: 5,
        emblemTraitCounts,
        collabSet,
        priorityUnits: EXODIA_CORE_SET_CLIENT,
        allowTargets: allowSona,
      });
      let canSlotSmeech = false;
      if (state.champById.has("DA_Smeech19") && !exodia3c9.includes("DA_Smeech19")) {
        const cand10 = exodia3c9.concat("DA_Smeech19");
        const nu10 = countActiveNonUniqueTraitsClient(cand10, emblemTraitCounts, collabSet);
        if (
          nu10.length >= 9 &&
          canAddUnitUnlockSafeClient("DA_Smeech19", exodia3c9, emblemTraitCounts, 10, {
            allowTargets: allowSona,
            allowCollabIds: collabSet,
            strictFinal: true,
          })
        ) {
          canSlotSmeech = true;
        }
      }
      exodia3CollabLv10 = canSlotSmeech
        ? exodia3c9.concat("DA_Smeech19")
        : fillCollabPhaseBoardClient(exodia3c9, 10, {
            minCost: 4,
            maxCost: 5,
            minTanks: 4,
            maxTanks: 5,
            emblemTraitCounts,
            collabSet,
            priorityUnits: EXODIA_CORE_SET_CLIENT,
            allowTargets: allowSona,
          });
      exodiaAltLv10 = exodiaFullFlexLv10.slice();
    }

    const recommend3CollabLate = Boolean(meta.keep_3collab_late);
    const primaryLv10 = recommend3CollabLate ? exodia3CollabLv10 : exodiaFullFlexLv10;
    const secondaryLv10 = natural3Collab ? exodiaAltLv10 : recommend3CollabLate ? exodiaFullFlexLv10 : exodia3CollabLv10;
    const producerTip = buildSonaProducerTipClient(primaryLv10, emblemTraitCounts);
    const keep2Names = keep2Collab.map((c) => champDisplayName(state.champById.get(c))).filter(Boolean);
    const early3Names = early3Collab.map((c) => champDisplayName(state.champById.get(c))).filter(Boolean);
    const earlyPrint4g = printCollabSeed
      .filter((c) => (state.champById.get(c)?.cost || 1) >= 4)
      .map((c) => champDisplayName(state.champById.get(c)));
    const collabOnPrint = earlyPrintLv7.filter((c) => collabSet.has(c)).length;

    let earlyNoteVi;
    if (meta.early_cheap_count >= 5) {
      earlyNoteVi = `Nhóm này có ${meta.early_cheap_count} tướng 1–3 vàng (${meta.cost_summary}) — rất dễ mở 3 Collab (${early3Names.join(", ")}) ở Cấp 5–6 để giữ chuỗi thắng, và có thể đẩy lên ${collabOnPrint} Collab ở Cấp 6–7 in tướng miễn phí mà không cần tướng 4–5 vàng!`;
    } else if (meta.early_cheap_count >= 3) {
      const extra4g = earlyPrint4g.length ? ` (${earlyPrint4g.join(", ")} là 4 vàng — chỉ rate 5% ở Lv.6 / 10% ở Lv.7)` : "";
      earlyNoteVi = `Cấu trúc giá: ${meta.cost_summary}. Cấp 5–6 def chắc bằng 3 Collab rẻ (${early3Names.join(", ")}) + Tank 2–3 vàng; KHÔNG cố ép 5 Collab sớm${extra4g} — chỉ kẹp thêm khi bài thắng chuỗi hoặc in ra tự nhiên.`;
    } else {
      earlyNoteVi = `Nhóm này nhiều tướng đắt (${meta.cost_summary}). Cấp 5–6 def bằng form khỏe nhất giữ chuỗi thắng, đợi Cấp 7–8 (rate 3–4 vàng cao) mới chốt 3 Collab farm đủ 20 Cảm Hứng.`;
    }

    let exodiaNoteVi;
    if (natural3Collab) {
      exodiaNoteVi = `Nhóm Collab này trùng thẳng khung Exodia Sona (${keep2Names.join(" + ")}) → lên Cấp 10 kích sẵn 3 Collab MIỄN PHÍ cùng Sona + Smeech 7 vàng mà không tốn slot rác!`;
    } else if (recommend3CollabLate) {
      exodiaNoteVi = `3 Collab Tùy Chọn rất đáng giữ: Sona + ${keep2Names.join(" + ")} đều là tướng chất lượng cuối trận (+12% SMCK/SMPT & tiếp tục in tướng), hoặc bấm nút chuyển sang Exodia Full Flex nếu roll ra nhiều 5–7 vàng.`;
    } else {
      exodiaNoteVi = `KHÔNG cần giữ 5 Collab (thậm chí nên bán sạch Collab nhỏ sau khi xong 20 Cảm Hứng) để chốt Exodia Sona Full Flex mạnh nhất! Chỉ chọn biến thể 3 Collab Tùy Chọn (giữ ${keep2Names.join(" + ")}) nếu lên sớm 2★ và thiếu carry phụ.`;
    }

    return {
      group_label: groupLabel || `Collab (${collabSet.size} tướng)`,
      collab_champions: Array.from(collabSet).sort(
        (a, b) => (state.champById.get(a)?.cost || 1) - (state.champById.get(b)?.cost || 1) || a.localeCompare(b)
      ),
      early_def_lv6: earlyDefLv6,
      early_print_lv7: earlyPrintLv7,
      early_print_collab_count: collabOnPrint,
      mid_lv8_board: midLv8Board,
      mid_lv9_board: midLv9Board,
      exodia_full_flex_lv10: exodiaFullFlexLv10,
      exodia_3collab_lv10: exodia3CollabLv10,
      primary_lv10: primaryLv10,
      secondary_lv10: secondaryLv10,
      natural_3collab_in_exodia: natural3Collab,
      recommend_3collab_late: recommend3CollabLate,
      keep2_collab: keep2Collab,
      keep2_names: keep2Names,
      cost_summary: meta.cost_summary,
      tempo_rating: meta.tempo_rating,
      early_note_vi: earlyNoteVi,
      exodia_note_vi: exodiaNoteVi,
      producer_tip: producerTip,
      midgame_board: midLv8Board,
      sona_cap_board: primaryLv10,
    };
  }

  function computeUnlockPlansStatic({
    target = "smeech",
    emblems = [],
    collab_group_id = null,
    collab_champions = [],
    target_level = 9,
  } = {}) {
    const cat = state.unlockCatalog;
    if (!cat || !Array.isArray(cat.targets)) return null;
    const targetMeta = cat.targets.find((t) => t.id === target) || cat.targets[0];
    const targetKey = targetMeta.id;
    const champId = targetMeta.champion_id;
    const champObj = state.champById.get(champId);
    const rule = getUnlockRuleClient(champId) || {};

    const allEmbs = listEmblemInfosClient();
    const selectedEmbs = [];
    for (const ref of emblems || []) {
      const info = resolveEmblemRefClient(ref, allEmbs);
      if (info) selectedEmbs.push(info);
    }
    const embTraitCounts = new Map();
    for (const e of selectedEmbs) embTraitCounts.set(e.trait_id, (embTraitCounts.get(e.trait_id) || 0) + 1);
    const { bisMap, metaFreq } = buildChampBisMapClient();

    const makeCard = ({
      id,
      name,
      archetype = "",
      tier = "S",
      targetLevel = 9,
      phaseBadge = "",
      shopOddsBadge = "",
      unlockPhaseLabel = "",
      finalPhaseLabel = "",
      swapSummaryOverride = "",
      unlockBoard = [],
      finalBoard = [],
      swapOut = null,
      collabChamps = [],
      coreItemsOverride = null,
      unlockStarLevelsOverride = null,
      starLevelsOverride = null,
      starReqUnitsOverride = null,
      starReqSummaryOverride = "",
      producerTip = "",
      roadmap = [],
      notes = [],
    }) => {
      const uBoard = Array.from(new Set(unlockBoard.filter((c) => state.champById.has(c))));
      const fBoard = Array.from(new Set(finalBoard.filter((c) => state.champById.has(c))));
      const collabSet = new Set(collabChamps.filter((c) => state.champById.has(c)));
      const evalNu = champId === "DA_Smeech19" ? uBoard : fBoard;
      const nuTraits = countActiveNonUniqueTraitsClient(evalNu, embTraitCounts, collabSet);
      let traitsFinal = computeTraitsWithEmblemsClient(fBoard, embTraitCounts);
      if (collabSet.size && state.traitById.has("DA_Collab19")) {
        const cCnt = fBoard.filter((cid) => collabSet.has(cid) || cid === "DA_Sona19").length;
        if (cCnt > 0) {
          traitsFinal = traitsFinal.filter((t) => t.id !== "DA_Collab19");
          const trC = state.traitById.get("DA_Collab19");
          traitsFinal.unshift({
            id: "DA_Collab19",
            name: traitDisplayName(trC),
            count: cCnt,
            active_breakpoint: activeBpClient(trC.breakpoints || [3, 5], cCnt),
            breakpoints: (trC.breakpoints || [3, 5]).slice(),
            style: cCnt >= 5 ? 3 : cCnt >= 3 ? 2 : 0,
            icon_url: trC.icon_url || "",
            online_icon_url: trC.online_icon_url || "",
          });
        }
      }
      const { holders } = selectedEmbs.length
        ? assignEmblemsToBoardClient(fBoard, selectedEmbs, null, metaFreq)
        : { holders: [] };

      const populateBoardItems = (boardList, targetMap) => {
        const champs = boardList.map((cid) => state.champById.get(cid)).filter(Boolean);
        const carries = champs.filter((c) => isTrueCarryClient(c)).sort((a, b) => b.cost - a.cost);
        const tanks = champs.filter((c) => isTrueTankClient(c)).sort((a, b) => b.cost - a.cost);
        for (const c of [...carries.slice(0, 2), ...tanks.slice(0, 1)]) {
          if (targetMap[c.id]) continue;
          const its = (bisMap.get(c.id) || []).slice(0, 3);
          if (its.length) targetMap[c.id] = its;
        }
      };

      const coreItems = {};
      if (coreItemsOverride) {
        for (const [cid, list] of Object.entries(coreItemsOverride)) {
          if (fBoard.includes(cid) || uBoard.includes(cid)) {
            coreItems[cid] = (list || []).filter((iid) => state.itemById.has(iid)).slice(0, 3);
          }
        }
      } else {
        populateBoardItems(fBoard, coreItems);
        if (uBoard.length && uBoard.join(",") !== fBoard.join(",")) {
          populateBoardItems(uBoard, coreItems);
        }
      }
      for (const h of holders) {
        const cur = (coreItems[h.champion_id] || []).slice();
        for (const eid of h.emblem_ids) {
          if (!cur.includes(eid)) cur.unshift(eid);
        }
        coreItems[h.champion_id] = cur.slice(0, 3);
      }
      if (fBoard.includes("DA_Sona19") || uBoard.includes("DA_Sona19")) {
        const sonaBanned = new Set(["DA_SpearOfShojin", "DA_NashorsTooth"]);
        const cleanSona = (coreItems.DA_Sona19 || []).filter((i) => !sonaBanned.has(i));
        for (const iid of ["DA_BlueBuff", "DA_AdaptiveHelm", "DA_ArchangelsStaff", "DA_RabadonsDeathcap", "DA_JeweledGauntlet"]) {
          if (cleanSona.length >= 3) break;
          if (state.itemById.has(iid) && !cleanSona.includes(iid)) cleanSona.push(iid);
        }
        coreItems.DA_Sona19 = cleanSona.slice(0, 3);
      }
      if ((fBoard.includes("DA_Smeech19") || uBoard.includes("DA_Smeech19")) && !coreItems.DA_Smeech19) {
        coreItems.DA_Smeech19 = ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"].filter((i) => state.itemById.has(i));
      }
      if ((fBoard.includes("DA_BaronNashor19") || uBoard.includes("DA_BaronNashor19")) && !coreItems.DA_BaronNashor19) {
        coreItems.DA_BaronNashor19 = ["DA_InfinityEdge", "DA_Deathblade", "DA_LastWhisper"].filter((i) => state.itemById.has(i));
      }
      if ((fBoard.includes("DA_DrMundo19") || uBoard.includes("DA_DrMundo19")) && !coreItems.DA_DrMundo19) {
        coreItems.DA_DrMundo19 = ["DA_GargoyleStoneplate", "DA_WarmogsArmor", "DA_SpiritVisage"].filter((i) => state.itemById.has(i));
      }

      // Compute exact per-champion unlock & final star levels + summary
      const fStars = {};
      for (const cid of fBoard) {
        if (starLevelsOverride && starLevelsOverride[cid] != null) {
          fStars[cid] = clampStarLevel(starLevelsOverride[cid], 2);
        } else {
          const ch = state.champById.get(cid);
          const cost = ch ? safeCost(ch.cost) : 1;
          fStars[cid] = cost >= 5 ? (coreItems[cid]?.length || targetLevel >= 9 || cid === champId ? 2 : 1) : 2;
        }
      }
      const uStars = {};
      for (const cid of uBoard) {
        if (unlockStarLevelsOverride && unlockStarLevelsOverride[cid] != null) {
          uStars[cid] = clampStarLevel(unlockStarLevelsOverride[cid], 2);
        } else if (champId === "DA_Smeech19") {
          const ch = state.champById.get(cid);
          const cost = ch ? safeCost(ch.cost) : 1;
          if (cid === swapOut || (!coreItems[cid]?.length && cost <= 2) || (cost >= 5 && !coreItems[cid]?.length)) {
            uStars[cid] = 1;
          } else {
            uStars[cid] = 2;
          }
        } else {
          const ch = state.champById.get(cid);
          const cost = ch ? safeCost(ch.cost) : 1;
          if (fStars[cid] != null) {
            uStars[cid] = cost >= 5 && !coreItems[cid]?.length ? 1 : fStars[cid];
          } else {
            uStars[cid] = cost >= 5 ? 1 : 2;
          }
        }
      }

      let starReqUnits = Array.isArray(starReqUnitsOverride)
        ? starReqUnitsOverride.filter((c) => uBoard.includes(c) || fBoard.includes(c))
        : [];
      let starReqSummary = String(starReqSummaryOverride || "");

      if (champId === "DA_Mordekaiser19" && !starReqSummary) {
        const pkUnits = uBoard.filter(
          (cid) => cid !== "DA_Mordekaiser19" && (state.champById.get(cid)?.traits || []).includes("DA_Pentakill19")
        );
        const byCost = pkUnits.slice().sort((a, b) => (state.champById.get(a)?.cost || 1) - (state.champById.get(b)?.cost || 1));
        for (const cid of byCost) {
          if (pkUnits.reduce((s, u) => s + (uStars[u] || 1), 0) >= 9) break;
          if ((uStars[cid] || 1) < 2) uStars[cid] = 2;
        }
        for (const cid of byCost) {
          if (pkUnits.reduce((s, u) => s + (uStars[u] || 1), 0) >= 9) break;
          if ((uStars[cid] || 1) < 3 && (state.champById.get(cid)?.cost || 1) <= 3) uStars[cid] = 3;
        }
        if (pkUnits.length) {
          if (!starReqUnits.length) starReqUnits = pkUnits;
          const totalPk = pkUnits.reduce((s, u) => s + (uStars[u] || 1), 0);
          const parts = pkUnits.map((u) => `${champDisplayName(state.champById.get(u))} ${uStars[u] || 1}★`).join(" + ");
          starReqSummary = `Tổng sao mở Mordekaiser: ${totalPk}★ / 9★ Pentakill (${parts})`;
        }
      } else if (champId === "DA_AkaliKDA19" && !starReqSummary) {
        const kdaUnits = uBoard.filter(
          (cid) => cid !== "DA_AkaliKDA19" && (state.champById.get(cid)?.traits || []).includes("DA_KDA19")
        );
        const byCost = kdaUnits.slice().sort((a, b) => (state.champById.get(a)?.cost || 1) - (state.champById.get(b)?.cost || 1));
        for (const cid of byCost) {
          if (kdaUnits.reduce((s, u) => s + (uStars[u] || 1), 0) >= 12) break;
          if ((uStars[cid] || 1) < 2) uStars[cid] = 2;
        }
        for (const cid of byCost) {
          if (kdaUnits.reduce((s, u) => s + (uStars[u] || 1), 0) >= 12) break;
          if ((uStars[cid] || 1) < 3 && (state.champById.get(cid)?.cost || 1) <= 3) uStars[cid] = 3;
        }
        if (kdaUnits.length) {
          if (!starReqUnits.length) starReqUnits = kdaUnits;
          const totalKda = kdaUnits.reduce((s, u) => s + (uStars[u] || 1), 0);
          const parts = kdaUnits.map((u) => `${champDisplayName(state.champById.get(u))} ${uStars[u] || 1}★`).join(" + ");
          starReqSummary = `Tổng sao mở Akali K/DA: ${totalKda}★ / 12★ K/DA (${parts})`;
        }
      } else if (champId === "DA_Aphelios19" && !starReqSummary) {
        const gates = ["DA_Yone19", "DA_Alune19"].filter((c) => uBoard.includes(c) || fBoard.includes(c));
        for (const g of gates) {
          if (uStars[g] != null) uStars[g] = Math.max(2, uStars[g]);
          if (fStars[g] != null) fStars[g] = Math.max(2, fStars[g]);
        }
        if (!starReqUnits.length) starReqUnits = gates;
        starReqSummary = "Điều kiện cấp sao bắt buộc: Sở hữu Yone 2★ hoặc Alune 2★ để mở khóa Aphelios";
      } else if (champId === "DA_Smeech19" && !starReqSummary) {
        starReqSummary = "Không yêu cầu cấp sao mở khóa: Chỉ cần đủ 9/9 tộc/hệ không duy nhất ở Cấp 9 (tướng kẹp 1★ vẫn mở Smeech!)";
      } else if (champId === "DA_Sona19" && !starReqSummary) {
        starReqSummary = "Mục tiêu cấp sao: Dàn 5 Collab + Tank 2★ ở Cấp 8 để sống lâu farm 20 Cảm Hứng → lên Cấp 10 chốt Sona 2★";
      }

      const positioning = autoPositionClient(fBoard, new Set(Object.keys(coreItems)));
      const swapOutName = swapOut && state.champById.has(swapOut) ? champDisplayName(state.champById.get(swapOut)) : "";
      const tgtName = champObj ? champDisplayName(champObj) : "";
      const swapSummary =
        swapSummaryOverride ||
        (swapOutName && tgtName && fBoard.includes(champId) && uBoard.includes(swapOut) && !fBoard.includes(swapOut)
          ? `Sau khi mở khóa: Thay ${swapOutName} → ${tgtName}`
          : "");
      const tankCount = fBoard.filter((c) => isTrueTankClient(state.champById.get(c))).length;
      const carryCount = fBoard.length - tankCount;
      const holderNotes = holders.length
        ? ["Phân bổ Ấn: " + holders.slice(0, 3).map((h) => `${h.champion_name} cầm ${h.emblem_names.join(", ")}`).join(" · ")]
        : [];
      return {
        id,
        name,
        archetype,
        tier,
        target_level: targetLevel,
        phase_badge: phaseBadge,
        shop_odds_badge: shopOddsBadge,
        unlock_phase_label: unlockPhaseLabel,
        final_phase_label: finalPhaseLabel,
        unlock_board: uBoard,
        final_board: fBoard,
        unlock_star_levels: uStars,
        star_levels: fStars,
        star_requirement_units: starReqUnits,
        star_requirement_summary: starReqSummary,
        swap_out: swapOut,
        swap_out_name: swapOutName,
        swap_summary: swapSummary,
        collab_champions: collabChamps.slice(),
        non_unique_traits: nuTraits,
        non_unique_count: nuTraits.length,
        traits: traitsFinal,
        core_items: coreItems,
        emblem_holders: holders,
        positioning,
        team_planner_code: buildTeamPlannerCode(fBoard),
        unlock_planner_code: buildTeamPlannerCode(uBoard),
        producer_tip: producerTip,
        roadmap: roadmap.slice(),
        notes: Array.from(new Set([...notes, ...holderNotes])),
        tank_count: tankCount,
        carry_count: carryCount,
      };
    };

    const buildCollabThreeStageCards = (idPrefix, grpLabel, sharedTraits, solved) => {
      const collabList = solved.collab_champions || [];
      const collabSetLocal = new Set(collabList);
      const collabOnDef = (solved.early_def_lv6 || []).filter((c) => collabSetLocal.has(c)).length;
      const collabOnPrint = solved.early_print_collab_count || 0;
      const keep2Str = (solved.keep2_names || []).length ? solved.keep2_names.join(" + ") : "2 Collab cao nhất";
      const sharedArch = (sharedTraits || []).slice(0, 3).join(" · ") || "Collab Tempo Flex";

      const cardEarly = makeCard({
        id: `${idPrefix}-early-def`,
        name: `Giai Đoạn 1 (Cấp 6) · Form Def Đầu Game — ${grpLabel}`,
        archetype: `${sharedArch} · Chỉ Tướng 1–3 Vàng`,
        tier: solved.tempo_rating || "S",
        targetLevel: 6,
        phaseBadge: `Stage 2–3 · ${collabOnDef} Collab Giữ Chuỗi Thắng`,
        shopOddsBadge: SET19_SHOP_ODDS_VI_CLIENT[6],
        unlockPhaseLabel: `Cấp 7 · ${collabOnPrint} Collab In Tướng`,
        finalPhaseLabel: `Cấp 6 · ${collabOnDef} Collab Def`,
        swapSummaryOverride:
          "Mặc định: Cấp 6 Def giữ chuỗi (100% tướng 1–3 vàng) · Bật biến thể Cấp 7 nếu bài khỏe muốn in thêm bản sao Collab",
        unlockBoard: solved.early_print_lv7,
        finalBoard: solved.early_def_lv6,
        collabChamps: collabList,
        producerTip: "",
        roadmap: [
          solved.early_note_vi,
          "Cơ chế in tướng: Mỗi 7 lần Truyền Cảm Hứng trong giao tranh người chơi sẽ tặng bản sao tướng Collab miễn phí → ưu tiên lắp đồ sớm (Bùa Xanh, Mũ Thích Nghi, Quỷ Thư, Thú Tượng) lên tướng 2★ cầm hộ đồ Sona/Tank để thắng chuỗi giữ máu.",
        ],
      });

      const cardBridge = makeCard({
        id: `${idPrefix}-fast10-bridge`,
        name: "Giai Đoạn 2 (Cấp 8–9) · Xả Collab Nhỏ & Cầu Nối Fast 10",
        archetype: "Giữ Máu · Bỏ Collab 1–2 Vàng Sau 20 Cảm Hứng",
        tier: "S",
        targetLevel: 9,
        phaseBadge: "Stage 4–5 · Chốt 20 Cảm Hứng → Đẩy Cấp 10",
        shopOddsBadge: SET19_SHOP_ODDS_VI_CLIENT[9],
        unlockPhaseLabel: "Cấp 8 · Chốt 20 Cảm Hứng",
        finalPhaseLabel: "Cấp 9 · Cầu Nối Exodia",
        swapSummaryOverride:
          "Cấp 8 (30% 4v · 3% 5v): giữ 3 Collab chốt 20 Cảm Hứng · Cấp 9 (15% 5v): XẢ Collab nhỏ, xoay khung Exodia giữ máu lên 10",
        unlockBoard: solved.mid_lv8_board,
        finalBoard: solved.mid_lv9_board,
        collabChamps: collabList,
        producerTip: "",
        roadmap: [
          "Đủ 20/20 Truyền Cảm Hứng là KHÔNG cần giữ 5 Collab (hay thậm chí 3 Collab 1–2 vàng) nữa — bán ngay tướng Collab yếu để thay bằng khung 4–5 vàng giữ máu.",
          "Ưu tiên lõi Kinh Tế / XP (Thăng Cấp, Quỹ Phòng Hộ, Chuyên Gia Cuối Trận, Tải Kiến Thức) và kỳ ngộ nhiều tài nguyên để roll nhẹ ở Cấp 9 (rate 15% 5 vàng) rồi up thẳng Cấp 10 (68 XP).",
          "Mẹo mở Smeech sớm: giữ bộ K'Sante + Galio + Swain + Leona + Garen + Mel + Ahri + Lucian để lên 10 kẹp K/DA Sona là đủ 9/9 tộc/hệ mở luôn Smeech!",
        ],
      });

      let lv10Title;
      let lv10Badge;
      let lv10FinalLbl;
      let lv10UnlockLbl;
      let lv10SwapTxt;
      if (solved.natural_3collab_in_exodia) {
        lv10Title = `Giai Đoạn 3 (Cấp 10) · Exodia Sona Flex + 3 Collab Tự Nhiên (${keep2Str})`;
        lv10Badge = "Cấp 10 · Exodia + 3 Collab Miễn Phí";
        lv10FinalLbl = "Exodia + 3 Collab";
        lv10UnlockLbl = "Exodia + Rakan 7v";
        lv10SwapTxt = `Nhóm này trùng sẵn khung Exodia (${keep2Str}) → 3 Collab MIỄN PHÍ! Chuyển nút để xem biến thể Max Cap kẹp Rakan 7 vàng`;
      } else if (solved.recommend_3collab_late) {
        lv10Title = `Giai Đoạn 3 (Cấp 10) · Exodia Sona Flex (3 Collab Tùy Chọn: ${keep2Str})`;
        lv10Badge = "Cấp 10 · Exodia Flex + 3 Collab";
        lv10FinalLbl = "Exodia + 3 Collab";
        lv10UnlockLbl = "Exodia Full Flex (0 Collab)";
        lv10SwapTxt = `3 Collab Tùy Chọn (${keep2Str}) rất mạnh cuối trận · Hoặc chuyển sang Exodia Full Flex (Sona + Smeech 7v) nếu roll nhiều 5 vàng`;
      } else {
        lv10Title = "Giai Đoạn 3 (Cấp 10) · Exodia Sona Lv.10 Flex (3 Collab Tùy Chọn)";
        lv10Badge = "Cấp 10 · Exodia Full Flex (Khuyên Dùng)";
        lv10FinalLbl = "Exodia Full Flex";
        lv10UnlockLbl = `3 Collab Tùy Chọn (${keep2Str})`;
        lv10SwapTxt = `Khuyên dùng Exodia Full Flex (bán sạch Collab nhỏ, kẹp Sona + Smeech 7v) · Bấm nút bên phải nếu muốn giữ 3 Collab (${keep2Str})`;
      }

      const cardExodia = makeCard({
        id: `${idPrefix}-lv10-exodia`,
        name: lv10Title,
        archetype: "Exodia Sona 7v · Smeech 7v · 5 Vàng Flex",
        tier: "S",
        targetLevel: 10,
        phaseBadge: lv10Badge,
        shopOddsBadge: SET19_SHOP_ODDS_VI_CLIENT[10],
        unlockPhaseLabel: lv10UnlockLbl,
        finalPhaseLabel: lv10FinalLbl,
        swapSummaryOverride: lv10SwapTxt,
        unlockBoard: solved.secondary_lv10,
        finalBoard: solved.primary_lv10,
        collabChamps: collabList,
        producerTip: solved.producer_tip,
        roadmap: [
          solved.exodia_note_vi,
          "Đồ chuẩn Sona (2 Năng Lượng + 1 SMPT): Bùa Xanh + Mũ Thích Nghi + Quyền Trượng Thiên Thần / Mũ Phù Thủy / Găng Bảo Thạch (Sona KHÔNG đánh thường → TUYỆT ĐỐI TRÁNH Shojin và Nanh Nashor!).",
          "Linh hoạt cuối trận: Nếu mở được Rakan 7 vàng (thắng 4 / thua 3 ở Cấp 8+), thay thẳng Ahri → Rakan 7v; dàn Tank tuyến trước (Dr. Mundo, Leona, Garen) giúp Sona tung 2–3 đợt sóng âm quét sạch bàn.",
        ],
      });

      return [cardEarly, cardBridge, cardExodia];
    };

    const plans = [];
    let resolvedCollabGroupId = collab_group_id;
    let resolvedCollabLabel = "";
    let resolvedCollabChamps = [];

    if (targetKey === "smeech") {
      const lvl = Math.max(9, Math.min(10, Number(target_level) || 9));
      if (embTraitCounts.size || lvl === 10) {
        const solved = solveDynamicSmeechBoardClient(embTraitCounts, lvl);
        if (solved) {
          const embNames = Array.from(embTraitCounts.keys())
            .filter((tid) => state.traitById.has(tid))
            .map((tid) => traitDisplayName(state.traitById.get(tid)));
          const suffix = embNames.length ? ` + Ấn ${embNames.slice(0, 2).join(" & ")}` : "";
          plans.push(
            makeCard({
              id: "smeech-dynamic-custom",
              name: `Đội Hình Tùy Biến Mở Smeech (${solved.non_unique_count}/9 Tộc/Hệ${suffix})`,
              archetype: "Tối Ưu Tự Động · Jazz · R&B · Heartsteel",
              tier: "S",
              targetLevel: lvl,
              phaseBadge: `Cấp ${lvl} · ${solved.non_unique_count} Tộc/Hệ Không Duy Nhất`,
              unlockBoard: solved.unlock_board,
              finalBoard: solved.final_board,
              swapOut: solved.swap_out,
              roadmap: [
                `Đội hình tự động với ${selectedEmbs.length} Ấn — đạt ${solved.non_unique_count}/9 tộc/hệ không duy nhất ở Cấp ${lvl} (≥3 Tank tuyến trước).`,
                `Đánh 1 vòng ở Cấp ${lvl} để Smeech mở trong shop, sau đó thay ${champDisplayName(state.champById.get(solved.swap_out))} → Smeech.`,
                "Lắp Huyết Kiếm + Quyền Năng Khổng Lồ + Móng Vuốt Sterak cho Smeech.",
              ],
            })
          );
        }
      }
      for (const bp of cat.smeech_blueprints || []) {
        plans.push(
          makeCard({
            id: bp.id,
            name: bp.name,
            archetype: bp.archetype,
            tier: "S",
            targetLevel: 9,
            phaseBadge: "Cấp 9 · 0 Ấn Vẫn Đủ 9/9 Tộc/Hệ",
            unlockBoard: bp.unlock_board,
            finalBoard: bp.final_board,
            swapOut: bp.swap_out,
            coreItemsOverride: bp.core_items,
            unlockStarLevelsOverride: bp.unlock_star_levels || null,
            starLevelsOverride: bp.star_levels || null,
            starReqUnitsOverride: bp.star_requirement_units || null,
            starReqSummaryOverride: bp.star_requirement_summary || "",
            roadmap: bp.roadmap || [],
          })
        );
      }
    } else if (targetKey === "sona_collab") {
      const groups = cat.collab_groups || [];
      const customClean = (collab_champions || []).filter((c) => state.champById.has(c) && c !== "DA_Sona19");
      const selGroup = groups.find((g) => g.id === Number(collab_group_id)) || null;
      if (customClean.length >= 3) {
        resolvedCollabGroupId = null;
        resolvedCollabLabel = `Nhóm Collab Tùy Chọn (${customClean.length} tướng)`;
        resolvedCollabChamps = customClean.slice(0, 6);
        const solved = solveCollabSonaBoardsClient(resolvedCollabChamps, embTraitCounts, resolvedCollabLabel);
        plans.push(...buildCollabThreeStageCards("collab-custom", resolvedCollabLabel, [], solved));
      } else if (selGroup) {
        resolvedCollabGroupId = selGroup.id;
        resolvedCollabLabel = selGroup.label;
        resolvedCollabChamps = selGroup.champions.slice();
        const solved = solveCollabSonaBoardsClient(resolvedCollabChamps, embTraitCounts, resolvedCollabLabel);
        plans.push(...buildCollabThreeStageCards(`collab-g${selGroup.id}`, selGroup.label, selGroup.shared_traits || [], solved));
      } else {
        for (const gid of [33, 36, 19, 15]) {
          const grp = groups.find((g) => g.id === gid);
          if (!grp) continue;
          const solved = solveCollabSonaBoardsClient(grp.champions, embTraitCounts, grp.label);
          plans.push(
            makeCard({
              id: `collab-featured-g${gid}`,
              name: `${grp.label} → Exodia Sona Cấp 10 Flex`,
              archetype: `${grp.cost_summary || solved.cost_summary} · ${(grp.shared_traits || []).slice(0, 2).join(" · ") || "Collab → Exodia Sona"}`,
              tier: grp.tempo_rating || solved.tempo_rating || "S",
              targetLevel: 10,
              phaseBadge: `Nhóm #${gid} · Cấp 6 Def → Cấp 10 Exodia Sona`,
              shopOddsBadge: SET19_SHOP_ODDS_VI_CLIENT[10],
              unlockPhaseLabel: "Cấp 6 · 3 Collab Def",
              finalPhaseLabel: "Cấp 10 · Exodia Sona",
              swapSummaryOverride:
                "Bấm nút để xem Form Def Cấp 6 (chỉ tướng 1–3v) ↔ Form Chốt Exodia Sona Cấp 10 (3 Collab tùy chọn)",
              unlockBoard: solved.early_def_lv6,
              finalBoard: solved.primary_lv10,
              collabChamps: solved.collab_champions,
              producerTip: solved.producer_tip,
              roadmap: [
                solved.early_note_vi,
                solved.exodia_note_vi,
                "Đồ chuẩn Sona: Bùa Xanh + Mũ Thích Nghi + Quyền Trượng / Mũ Phù Thủy (KHÔNG ghép Shojin hay Nanh Nashor).",
              ],
            })
          );
        }
      }
    } else {
      const curated = (cat.curated_blueprints && cat.curated_blueprints[targetKey]) || [];
      for (const bp of curated) {
        plans.push(
          makeCard({
            id: bp.id,
            name: bp.name,
            archetype: bp.archetype || "",
            tier: bp.tier || "S",
            targetLevel: bp.target_level || 8,
            phaseBadge: bp.phase_badge || "Khung Mở Khóa Chuẩn",
            unlockBoard: bp.unlock_board || [],
            finalBoard: bp.final_board || [],
            swapOut: bp.swap_out || null,
            coreItemsOverride: bp.core_items || null,
            unlockStarLevelsOverride: bp.unlock_star_levels || null,
            starLevelsOverride: bp.star_levels || null,
            starReqUnitsOverride: bp.star_requirement_units || null,
            starReqSummaryOverride: bp.star_requirement_summary || "",
            roadmap: bp.roadmap || [],
          })
        );
      }
      const seenSets = plans.map((p) => new Set(p.final_board));
      const allowSet = new Set([champId]);
      for (const comp of state.baseComps.slice().sort((a, b) => (a.avg_placement || 5) - (b.avg_placement || 5))) {
        const cIds = (comp.champions || []).map((c) => resolveChamp(c)?.id || c).filter((c) => state.champById.has(c));
        if (targetKey === "gufeng" ? !cIds.includes("DA_Xayah19") : !cIds.includes(champId)) continue;
        if (!checkBoardUnlockCompatibilityClient(cIds, embTraitCounts, Math.max(8, cIds.length), { allowTargets: allowSet }).valid) {
          continue;
        }
        const cSet = new Set(cIds);
        if (seenSets.some((s) => cIds.filter((x) => s.has(x)).length / Math.max(cSet.size, s.size, 1) >= 0.85)) continue;
        seenSets.push(cSet);
        plans.push(
          makeCard({
            id: `unlock-meta-${targetKey}-${comp.id}`,
            name: `${comp.name} (Bài Meta ${comp.tier})`,
            archetype: comp.playstyle || "Bài Meta Chuẩn",
            tier: comp.tier || "A",
            targetLevel: Math.max(7, cIds.length),
            phaseBadge: `Meta Patch ${getCurrentPatchLabel()} · Hạng TB ${formatNumber(comp.avg_placement, 2)}`,
            unlockBoard: cIds,
            finalBoard: cIds,
            coreItemsOverride: comp.core_items || null,
            starLevelsOverride: comp.star_levels || null,
            roadmap: [
              comp.early_game || `Xây khung sớm hướng tới ${comp.name}.`,
              `Đánh giá Meta: Hạng TB ${formatNumber(comp.avg_placement, 2)} · Top 4 ${formatPercent(comp.top4_rate, 1)} · Win ${formatPercent(comp.win_rate, 1)}.`,
            ],
          })
        );
        if (plans.length >= 4) break;
      }
    }

    return {
      patch: getCurrentPatchLabel(),
      target: targetKey,
      target_name: targetMeta.name,
      champion_id: champId,
      champion_name: champObj ? champDisplayName(champObj) : champId,
      champion_cost: champObj?.cost || 5,
      champion_icon_url: champObj?.icon_url || "",
      champion_online_icon_url: champObj?.online_icon_url || "",
      condition_vi: rule.condition_vi || targetMeta.condition_vi || "",
      tip_vi: rule.tip_vi || "",
      conflict_warning: (cat.conflict_warnings && cat.conflict_warnings[targetKey]) || "",
      selected_emblems: selectedEmbs,
      collab_group_id: resolvedCollabGroupId,
      collab_group_label: resolvedCollabLabel,
      collab_champions: resolvedCollabChamps,
      plans,
    };
  }

  function buildUnlockRouteCanonical() {
    const qs = new URLSearchParams();
    if (state.unlockTarget && state.unlockTarget !== "smeech") qs.set("target", state.unlockTarget);
    if (state.unlockTarget === "sona_collab" && state.unlockCollabGroupId) {
      qs.set("group", String(state.unlockCollabGroupId));
    }
    if (state.unlockEmblems.length) qs.set("e", state.unlockEmblems.join(","));
    if (state.unlockTarget === "smeech" && state.unlockLevel !== 9) qs.set("lvl", String(state.unlockLevel));
    return qs.toString() ? `/unlocks?${qs.toString()}` : "/unlocks";
  }

  function syncUnlockRouteUrl() {
    if (state.activeRoute !== "unlocks") return;
    const canonical = buildUnlockRouteCanonical();
    const targetHref = routeHref(canonical);
    if (IS_FILE_PROTOCOL) {
      window.location.replace(targetHref);
      return;
    }
    try {
      window.history.replaceState({ route: canonical }, "", targetHref);
    } catch {
      // Ignore replaceState restrictions
    }
  }

  async function refreshUnlockPlans() {
    const payload = {
      target: state.unlockTarget || "smeech",
      emblems: state.unlockEmblems.slice(),
      collab_group_id: state.unlockTarget === "sona_collab" && !state.unlockCustomCollabMode ? state.unlockCollabGroupId : null,
      collab_champions: state.unlockTarget === "sona_collab" && state.unlockCustomCollabMode ? state.unlockCustomCollabChamps.slice() : [],
      target_level: state.unlockLevel || 9,
    };

    if (state.staticMode) {
      state.unlockPlanData = computeUnlockPlansStatic(payload);
      state.unlockPlanLoading = false;
      renderUnlockPlanner();
      updateDocumentTitle();
      return;
    }

    if (unlockAbortController) unlockAbortController.abort();
    unlockAbortController = new AbortController();
    state.unlockPlanLoading = true;
    renderUnlockPlanner();

    try {
      const data = await fetchJson("/api/unlock-planner", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: unlockAbortController.signal,
      });
      state.unlockPlanData = data;
    } catch (err) {
      if (err && err.name === "AbortError") return;
      state.unlockPlanData = computeUnlockPlansStatic(payload);
    } finally {
      state.unlockPlanLoading = false;
      renderUnlockPlanner();
      updateDocumentTitle();
    }
  }

  function loadUnlockPlanOntoBoard(planId) {
    const plan = (state.unlockPlanData?.plans || []).find((p) => p.id === planId);
    if (!plan) return;
    const hasTwoBoards =
      plan.unlock_board?.length &&
      plan.final_board?.length &&
      plan.unlock_board.join(",") !== plan.final_board.join(",");
    const defaultPhase = new Set(["mordekaiser", "akali_kda", "aphelios"]).has(state.unlockPlanData?.target) ? "unlock" : "final";
    const activePhase = hasTwoBoards ? state.unlockPlanBoardView.get(planId) || defaultPhase : "final";
    const champs = activePhase === "unlock" && plan.unlock_board?.length ? plan.unlock_board : plan.final_board || [];
    const activeStarMap =
      activePhase === "unlock" && plan.unlock_star_levels && Object.keys(plan.unlock_star_levels).length
        ? plan.unlock_star_levels
        : plan.star_levels && Object.keys(plan.star_levels).length
          ? plan.star_levels
          : computeCompStarLevelsClient({ champions: champs, core_items: plan.core_items, target_level: plan.target_level }, "final");

    state.board.fill(null);
    state.boardStars.clear();
    state.builderBoardItems.clear();
    state.selectedHex = null;
    state.previewCompId = null;

    const usedSlots = new Set();
    const pos = activePhase === "final" ? plan.positioning || {} : autoPositionClient(champs, new Set(Object.keys(plan.core_items || {})));
    for (const cid of champs) {
      const ch = resolveChamp(cid);
      const star = resolveUnitStarFromMap(activeStarMap, cid, ch, 2);
      const slot = Number(pos[cid]);
      if (Number.isInteger(slot) && slot >= 0 && slot < BOARD_SIZE && !usedSlots.has(slot)) {
        state.board[slot] = cid;
        state.boardStars.set(cid, star);
        usedSlots.add(slot);
      } else {
        const fb = findOptimalEmptySlot(cid);
        if (fb !== -1) {
          state.board[fb] = cid;
          state.boardStars.set(cid, star);
          usedSlots.add(fb);
        }
      }
      const its = plan.core_items?.[cid] || [];
      if (its.length) state.builderBoardItems.set(cid, its.slice(0, 3));
    }
    state.level = Math.min(10, Math.max(5, champs.length || Number(plan.target_level) || 8));
    if (dom.levelSelect) dom.levelSelect.value = String(state.level);
    onBoardChanged();
    navigateTo("/builder");
    showSyncToast(`Đã lắp "${plan.name}" (${champs.length} tướng kèm cấp sao) lên bàn cờ 4×7!`);
    if (window.innerWidth < 768) switchMobileTab("panelBoard");
  }

  function renderUnlockPlanner() {
    if (!dom.unlockTargetsSpecialGrid || !dom.unlockResultsList) return;
    const cat = state.unlockCatalog;
    const targets = cat?.targets || [];

    // 1. Target Selector Grids
    const renderTargetBtn = (tgt) => {
      const ch = state.champById.get(tgt.champion_id);
      const icons = getEntityIcons(
        { id: tgt.champion_id, icon_url: tgt.icon_url || ch?.icon_url, online_icon_url: tgt.online_icon_url || ch?.online_icon_url },
        "champions",
        tgt.champion_id
      );
      const isActive = state.unlockTarget === tgt.id;
      return `
        <button
          type="button"
          class="unlock-target-btn ${tgt.category === "7cost" ? "is-7cost" : ""}"
          data-unlock-target="${escapeHtml(tgt.id)}"
          aria-pressed="${isActive ? "true" : "false"}"
          aria-label="Chọn hướng dẫn mở khóa ${escapeHtml(tgt.name)}"
        >
          <img
            class="unlock-target-avatar ${costClass(tgt.cost || ch?.cost || 5)}"
            src="${escapeHtml(icons.src)}"
            alt="${escapeHtml(tgt.short_label)}"
            width="38"
            height="38"
            loading="lazy"
            draggable="false"
            ${onlineAttrs(icons)}
          >
          <span class="unlock-target-meta">
            <span class="unlock-target-label">${escapeHtml(tgt.short_label)}</span>
            <span class="unlock-target-badge">${escapeHtml(tgt.badge || "")}</span>
          </span>
        </button>
      `;
    };
    dom.unlockTargetsSpecialGrid.innerHTML = targets.filter((t) => t.category === "7cost").map(renderTargetBtn).join("");
    if (dom.unlockTargetsClassicGrid) {
      dom.unlockTargetsClassicGrid.innerHTML = targets.filter((t) => t.category !== "7cost").map(renderTargetBtn).join("");
    }

    // 2. Active Target Banner (Condition + Tip + Conflict Warning)
    const planData = state.unlockPlanData;
    const activeTargetMeta = targets.find((t) => t.id === state.unlockTarget) || targets[0];
    if (dom.unlockTargetBanner && activeTargetMeta) {
      const ch = state.champById.get(activeTargetMeta.champion_id);
      const icons = getEntityIcons(
        {
          id: activeTargetMeta.champion_id,
          icon_url: planData?.champion_icon_url || activeTargetMeta.icon_url || ch?.icon_url,
          online_icon_url: planData?.champion_online_icon_url || activeTargetMeta.online_icon_url || ch?.online_icon_url,
        },
        "champions",
        activeTargetMeta.champion_id
      );
      const cond = planData?.condition_vi || activeTargetMeta.condition_vi || "";
      const tip = planData?.tip_vi || getUnlockRuleClient(activeTargetMeta.champion_id)?.tip_vi || "";
      const warn = planData?.conflict_warning || (cat?.conflict_warnings && cat.conflict_warnings[activeTargetMeta.id]) || "";
      dom.unlockTargetBanner.innerHTML = `
        <div class="unlock-banner-top">
          <img
            class="unlock-banner-avatar"
            src="${escapeHtml(icons.src)}"
            alt="${escapeHtml(activeTargetMeta.name)}"
            width="52"
            height="52"
            loading="lazy"
            draggable="false"
            ${onlineAttrs(icons)}
          >
          <div class="unlock-banner-title-wrap">
            <h3 class="unlock-banner-title">${escapeHtml(activeTargetMeta.name)}</h3>
            <p class="unlock-banner-condition"><strong>Điều kiện mở khóa (Patch ${escapeHtml(getCurrentPatchLabel())}):</strong> ${escapeHtml(cond)}</p>
            ${tip ? `<p class="unlock-banner-tip">${escapeHtml(tip)}</p>` : ""}
          </div>
        </div>
        ${warn ? `<div class="unlock-conflict-alert" role="note">${escapeHtml(warn)}</div>` : ""}
      `;
    }

    // 3. Collab 40-Group Search & Custom Picker (shown only for sona_collab)
    const isCollab = state.unlockTarget === "sona_collab";
    if (dom.unlockCollabBox) dom.unlockCollabBox.hidden = !isCollab;
    if (isCollab) {
      if (dom.toggleCustomCollabBtn) {
        dom.toggleCustomCollabBtn.setAttribute("aria-pressed", state.unlockCustomCollabMode ? "true" : "false");
        dom.toggleCustomCollabBtn.textContent = state.unlockCustomCollabMode ? "← Chọn từ 40 nhóm chính thức" : "Tự chọn tướng Collab";
      }
      if (dom.clearCollabSelectionBtn) {
        dom.clearCollabSelectionBtn.hidden = !state.unlockCollabGroupId && !state.unlockCustomCollabChamps.length;
      }
      if (dom.collabPresetPanel) dom.collabPresetPanel.hidden = state.unlockCustomCollabMode;
      if (dom.customCollabBox) dom.customCollabBox.hidden = !state.unlockCustomCollabMode;

      if (!state.unlockCustomCollabMode && dom.collabGroupsGrid) {
        const rawQ = normalizeText(state.unlockCollabSearch);
        const tokens = rawQ ? rawQ.split(/[\s,+/]+/).filter(Boolean) : [];
        const groups = cat?.collab_groups || [];
        const filteredGroups = groups.filter((g) => {
          if (!tokens.length) return true;
          const hay = normalizeText(`#${g.id} ${g.label} ${(g.champion_names || []).join(" ")} ${(g.shared_traits || []).join(" ")}`);
          return tokens.every((tok) => hay.includes(tok));
        });
        dom.collabGroupsGrid.innerHTML = filteredGroups.length
          ? filteredGroups
              .map((g) => {
                const isSel = Number(state.unlockCollabGroupId) === g.id;
                const unitPills = (g.champions || [])
                  .map((cid) => {
                    const c = state.champById.get(cid);
                    const cIcons = getEntityIcons(c, "champions", cid);
                    const cName = c ? champDisplayName(c) : cid;
                    return `<span class="collab-mini-unit"><img src="${escapeHtml(cIcons.src)}" alt="${escapeHtml(cName)}" width="20" height="20" loading="lazy" draggable="false" ${onlineAttrs(cIcons)}><span>${escapeHtml(cName)}</span></span>`;
                  })
                  .join("");
                const gMeta = g.cost_summary ? g : summarizeCollabGroupMetaClient(g.champions || []);
                const fitBadge = gMeta.keep_3collab_late
                  ? `<span class="collab-fit-badge">3 Collab Exodia ✓</span>`
                  : "";
                return `
                  <button
                    type="button"
                    class="collab-group-card"
                    data-collab-group="${g.id}"
                    aria-pressed="${isSel ? "true" : "false"}"
                    aria-label="Chọn ${escapeHtml(g.label)} gồm ${escapeHtml((g.champion_names || []).join(", "))}"
                  >
                    <div class="collab-group-top">
                      <span class="collab-group-label">${escapeHtml(g.label)}</span>
                      <span class="collab-group-size">${g.size} tướng</span>
                    </div>
                    <div class="collab-group-icons">${unitPills}</div>
                    <div class="collab-group-meta-row">
                      ${gMeta.cost_summary ? `<span class="collab-group-traits">${escapeHtml(gMeta.cost_summary)}</span>` : ""}
                      ${fitBadge}
                    </div>
                  </button>
                `;
              })
              .join("")
          : `<div class="empty-state"><span>Không tìm thấy nhóm Collab nào khớp "${escapeHtml(state.unlockCollabSearch)}". Thử gõ tên 1 tướng hoặc dùng "Tự chọn tướng Collab".</span></div>`;
      }

      if (state.unlockCustomCollabMode && dom.customCollabChampGrid) {
        if (dom.customCollabCountLabel) {
          dom.customCollabCountLabel.textContent = `Đã chọn ${state.unlockCustomCollabChamps.length}/6 tướng Collab (chọn ít nhất 3 để tạo bài Sona)`;
        }
        if (dom.customCollabSelectedChips) {
          dom.customCollabSelectedChips.innerHTML = state.unlockCustomCollabChamps
            .map((cid) => {
              const c = state.champById.get(cid);
              const nm = c ? champDisplayName(c) : cid;
              return `<button type="button" class="chip-btn" data-custom-collab-toggle="${escapeHtml(cid)}" aria-pressed="true">${escapeHtml(nm)} ✕</button>`;
            })
            .join("");
        }
        const cq = normalizeText(state.unlockCustomCollabSearch);
        const selSet = new Set(state.unlockCustomCollabChamps);
        const champsList = state.champions
          .filter((c) => c.cost < 7 && (!cq || normalizeText(`${champDisplayName(c)} ${c.name_en}`).includes(cq)))
          .sort((a, b) => a.cost - b.cost || champDisplayName(a).localeCompare(champDisplayName(b), "vi"));
        dom.customCollabChampGrid.innerHTML = champsList
          .map((c) => {
            const icons = getEntityIcons(c, "champions", c.id);
            const nm = champDisplayName(c);
            const on = selSet.has(c.id);
            return `
              <button type="button" class="custom-collab-btn" data-custom-collab-toggle="${escapeHtml(c.id)}" aria-pressed="${on ? "true" : "false"}">
                <img src="${escapeHtml(icons.src)}" alt="${escapeHtml(nm)}" width="24" height="24" loading="lazy" draggable="false" ${onlineAttrs(icons)}>
                <span>${escapeHtml(nm)}</span>
              </button>
            `;
          })
          .join("");
      }
    }

    // 4. Optional Emblems Bar
    if (dom.unlockLevelWrap) dom.unlockLevelWrap.hidden = state.unlockTarget !== "smeech";
    if (dom.unlockLevelSelect) dom.unlockLevelSelect.value = String(state.unlockLevel || 9);
    if (dom.clearUnlockEmblemsBtn) dom.clearUnlockEmblemsBtn.hidden = state.unlockEmblems.length === 0;
    if (dom.unlockEmblemChips) {
      const allInfos = listEmblemInfosClient();
      const embCounts = new Map();
      for (const eid of state.unlockEmblems) embCounts.set(eid, (embCounts.get(eid) || 0) + 1);
      dom.unlockEmblemChips.innerHTML = allInfos
        .map((info) => {
          const icons = getEntityIcons(info, "items", info.id);
          const qty = embCounts.get(info.id) || 0;
          return `
            <button
              type="button"
              class="unlock-emb-chip ${qty > 0 ? "is-active" : ""}"
              data-unlock-emblem-toggle="${escapeHtml(info.id)}"
              aria-pressed="${qty > 0 ? "true" : "false"}"
              aria-label="${qty > 0 ? "Bỏ" : "Thêm"} ${escapeHtml(info.name)}"
            >
              <img src="${escapeHtml(icons.src)}" alt="${escapeHtml(info.name)}" width="18" height="18" loading="lazy" draggable="false" ${onlineAttrs(icons)}>
              <span>${escapeHtml(info.trait_name)}${qty > 1 ? ` ×${qty}` : ""}</span>
            </button>
          `;
        })
        .join("");
    }

    // 5. Render Plan Cards
    if (state.unlockPlanLoading && !planData) {
      dom.unlockResultsList.innerHTML = `<div class="skeleton-card"></div><div class="skeleton-card"></div>`;
      return;
    }
    if (!planData || !planData.plans || !planData.plans.length) {
      dom.unlockResultsList.innerHTML = `<div class="empty-state"><span>Đang chuẩn bị đội hình mở khóa cho mục tiêu này…</span></div>`;
      return;
    }

    const allEmbInfoMap = new Map(listEmblemInfosClient().map((e) => [e.id, e]));
    const STAR_UNLOCK_DEFAULT_TARGETS = new Set(["mordekaiser", "akali_kda", "aphelios"]);
    const activeEmbTraitCounts = new Map();
    for (const eid of state.unlockEmblems || []) {
      const info = allEmbInfoMap.get(eid);
      if (info?.trait_id) {
        activeEmbTraitCounts.set(info.trait_id, (activeEmbTraitCounts.get(info.trait_id) || 0) + 1);
      }
    }
    if (!activeEmbTraitCounts.size) {
      for (const e of planData.selected_emblems || []) {
        if (e.trait_id) activeEmbTraitCounts.set(e.trait_id, (activeEmbTraitCounts.get(e.trait_id) || 0) + 1);
      }
    }

    dom.unlockResultsList.innerHTML = planData.plans
      .map((plan) => {
        const hasTwoBoards =
          plan.unlock_board?.length &&
          plan.final_board?.length &&
          plan.unlock_board.join(",") !== plan.final_board.join(",");
        const defaultPhase = STAR_UNLOCK_DEFAULT_TARGETS.has(planData.target) ? "unlock" : "final";
        const activePhase = hasTwoBoards ? state.unlockPlanBoardView.get(plan.id) || defaultPhase : "final";
        const shownChamps = activePhase === "unlock" ? plan.unlock_board : plan.final_board;
        const activeCode =
          activePhase === "unlock"
            ? buildTeamPlannerCode(plan.unlock_board, plan.unlock_planner_code)
            : buildTeamPlannerCode(plan.final_board, plan.team_planner_code);

        const activeStarMap =
          activePhase === "unlock" && plan.unlock_star_levels && Object.keys(plan.unlock_star_levels).length
            ? plan.unlock_star_levels
            : plan.star_levels && Object.keys(plan.star_levels).length
              ? plan.star_levels
              : computeCompStarLevelsClient({ champions: shownChamps, core_items: plan.core_items, target_level: plan.target_level }, "final");
        const starReqSet = new Set(
          activePhase === "unlock" || !hasTwoBoards ? plan.star_requirement_units || [] : []
        );

        const collabSet = new Set(plan.collab_champions || []);
        const holderByChamp = new Map((plan.emblem_holders || []).map((h) => [h.champion_id, h]));

        // Live stats & traits for the currently visible phase (especially when toggling Lv.6<->Lv.7, Lv.8<->Lv.9, Full Flex<->3 Collab!)
        let displayTraits = plan.traits || [];
        let displayTanks = plan.tank_count;
        let displayCarries = plan.carry_count;
        let displayOdds = plan.shop_odds_badge || "";
        if (activePhase === "unlock" && hasTwoBoards) {
          displayTraits = computeTraitsWithEmblemsClient(shownChamps, activeEmbTraitCounts);
          if (collabSet.size && state.traitById.has("DA_Collab19")) {
            const cCnt = shownChamps.filter((cid) => collabSet.has(cid) || cid === "DA_Sona19").length;
            if (cCnt > 0) {
              displayTraits = displayTraits.filter((t) => t.id !== "DA_Collab19");
              const trC = state.traitById.get("DA_Collab19");
              displayTraits.unshift({
                id: "DA_Collab19",
                name: traitDisplayName(trC),
                count: cCnt,
                active_breakpoint: activeBpClient(trC.breakpoints || [3, 5], cCnt),
                breakpoints: (trC.breakpoints || [3, 5]).slice(),
                style: cCnt >= 5 ? 3 : cCnt >= 3 ? 2 : 0,
                icon_url: trC.icon_url || "",
                online_icon_url: trC.online_icon_url || "",
              });
            }
          }
          displayTanks = shownChamps.filter((c) => isTrueTankClient(state.champById.get(c))).length;
          displayCarries = shownChamps.length - displayTanks;
          if (displayOdds && SET19_SHOP_ODDS_VI_CLIENT[shownChamps.length]) {
            displayOdds = SET19_SHOP_ODDS_VI_CLIENT[shownChamps.length];
          }
        }

        const unitTilesHtml = shownChamps
          .map((cid) => {
            const ch = resolveChamp(cid);
            const resolvedId = ch?.id || cid;
            const nm = ch ? champDisplayName(ch) : cid;
            const cIcons = getEntityIcons(ch, "champions", cid);
            const holder = holderByChamp.get(cid);
            const items = (plan.core_items?.[cid] || []).filter((iid) => !(holder?.emblem_ids || []).includes(iid));
            const isCollabUnit = collabSet.has(cid) || cid === "DA_Sona19";
            const unitStar = resolveUnitStarFromMap(activeStarMap, cid, ch, 2);
            const isStarReq = starReqSet.has(cid) || starReqSet.has(resolvedId);
            const starBadgeHtml = renderPortraitStarBadgeHtml(unitStar, {
              isReq: isStarReq,
              title: isStarReq
                ? `${nm} ${unitStar}★ — Đóng góp vào điều kiện cấp sao mở khóa`
                : `${nm} — Cấp ${unitStar} sao`,
              ariaLabel: `${nm}: ${unitStar} sao`,
            });
            const holderBadgeHtml = holder
              ? `<span class="emblem-holder-badge" title="Cầm ${escapeHtml(holder.emblem_names.join(" + "))}">${holder.emblem_ids
                  .map((eid) => {
                    const eObj = allEmbInfoMap.get(eid) || resolveItem(eid);
                    const eIcons = getEntityIcons(eObj, "items", eid);
                    const eName = eObj ? eObj.name || itemDisplayName(eObj) : eid;
                    return `<img src="${escapeHtml(eIcons.src)}" alt="${escapeHtml(eName)}" width="15" height="15" loading="lazy" draggable="false" ${onlineAttrs(eIcons)}>`;
                  })
                  .join("")}</span>`
              : "";
            const collabTagHtml = isCollabUnit ? `<span class="unlock-unit-collab-tag" title="Tướng Collab">Collab</span>` : "";
            const itemsHtml = items.length
              ? `<div class="ta-unit-items">${items
                  .slice(0, 3)
                  .map((iid) => {
                    const it = resolveItem(iid);
                    const iIcons = getEntityIcons(it, "items", iid);
                    const iName = it ? itemDisplayName(it) : iid;
                    return `<img src="${escapeHtml(iIcons.src)}" alt="${escapeHtml(iName)}" title="${escapeHtml(iName)}" width="15" height="15" loading="lazy" draggable="false" ${onlineAttrs(iIcons)}>`;
                  })
                  .join("")}</div>`
              : "";
            return `
              <div
                class="emblem-unit-tile ${holder ? "is-holder" : ""} ${isStarReq ? "is-star-req-unit" : ""}"
                data-tooltip-champ="${escapeHtml(resolvedId)}"
                data-champ-id="${escapeHtml(resolvedId)}"
                tabindex="0"
                role="button"
                aria-label="${escapeHtml(nm)} (${unitStar} sao, ${ch?.cost || 1} vàng)${isStarReq ? " · Tính vào mốc sao mở khóa" : ""} — nhấn xem chi tiết"
              >
                ${starBadgeHtml}
                ${holderBadgeHtml}
                ${collabTagHtml}
                <div class="ta-unit-avatar ${costClass(ch?.cost || 1)}" title="${escapeHtml(nm)} (${unitStar}★ · ${ch?.cost || 1} vàng)${isStarReq ? " · Tính vào mốc sao mở khóa" : ""}">
                  <img src="${escapeHtml(cIcons.src)}" alt="${escapeHtml(nm)}" width="44" height="44" loading="lazy" draggable="false" ${onlineAttrs(cIcons)}>
                </div>
                ${itemsHtml}
                <span class="ta-unit-name">${escapeHtml(nm)}</span>
              </div>
            `;
          })
          .join("");

        const showSmeechNu = planData.target === "smeech" && plan.non_unique_traits?.length;
        const nuBoxHtml = showSmeechNu
          ? `
            <div class="unlock-nu-box">
              <div class="unlock-nu-header">✓ Đạt ${plan.non_unique_count}/9 Tộc/Hệ Không Duy Nhất (Mở khóa Smeech ngay ở Cấp ${plan.target_level}):</div>
              <div class="unlock-nu-traits">
                ${plan.non_unique_traits
                  .map((t) => {
                    const tIcons = getEntityIcons(t, "traits", t.id);
                    return `<span class="unlock-nu-chip">${tIcons.src ? `<img src="${escapeHtml(tIcons.src)}" alt="${escapeHtml(t.name)}" width="15" height="15" loading="lazy" draggable="false" ${onlineAttrs(tIcons)}>` : ""}<span>${t.active_breakpoint || t.count} ${escapeHtml(t.name)}</span></span>`;
                  })
                  .join("")}
              </div>
            </div>
          `
          : "";

        // Show Sona Producer tip ONLY when Sona 7g is actually on the displayed board!
        const hasSonaOnShown = shownChamps.includes("DA_Sona19");
        const activeProducerTip = hasSonaOnShown
          ? activePhase === "unlock" && hasTwoBoards
            ? buildSonaProducerTipClient(shownChamps, activeEmbTraitCounts)
            : plan.producer_tip || buildSonaProducerTipClient(shownChamps, activeEmbTraitCounts)
          : "";
        const producerHtml = activeProducerTip
          ? `<div class="unlock-producer-tip"><strong>Gợi ý Nhà Sản Xuất (Sona):</strong> ${escapeHtml(activeProducerTip)}</div>`
          : "";

        const totalShownStars = shownChamps.reduce((acc, cid) => acc + resolveUnitStarFromMap(activeStarMap, cid, resolveChamp(cid), 2), 0);
        const rawStarSummary = String(plan.star_requirement_summary || "").trim();
        const isNoStarReq = rawStarSummary.startsWith("Không yêu cầu cấp sao");
        const starSummaryText =
          activePhase === "final" && hasTwoBoards && starReqSet.size === 0 && rawStarSummary && !isNoStarReq && STAR_UNLOCK_DEFAULT_TARGETS.has(planData.target)
            ? `Khung Chốt Đội Hình (Tổng ${totalShownStars}★): Đã mở khóa xong — nâng toàn đội lên cấp sao hiển thị trên từng tướng · (${rawStarSummary})`
            : rawStarSummary || `Tổng cấp sao khung đang xem: ${totalShownStars}★ (${shownChamps.length} tướng)`;
        const starSummaryHtml = `
          <div class="unlock-star-summary ${isNoStarReq ? "is-no-star-req" : ""}" role="note">
            <span class="unlock-star-summary-icon" aria-hidden="true">${isNoStarReq ? "1★ OK" : "★ SAO"}</span>
            <span>${escapeHtml(starSummaryText)}</span>
          </div>
        `;

        const unlockBtnLbl = plan.unlock_phase_label || (planData.target === "sona_collab" ? "Biến Thể Phụ" : "Khung Mở Khóa");
        const finalBtnLbl = plan.final_phase_label || (planData.target === "sona_collab" ? "Khung Chính" : "Khung Chốt");
        const swapOrToggleHtml =
          hasTwoBoards || plan.swap_summary
            ? `
              <div class="unlock-swap-banner">
                <span>${escapeHtml(plan.swap_summary || "Chuyển đổi giữa các biến thể đội hình")}</span>
                ${
                  hasTwoBoards
                    ? `<div class="unlock-board-toggle" role="group" aria-label="Chuyển đổi giữa hai biến thể đội hình">
                        <button type="button" class="chip-btn" data-unlock-phase-plan="${escapeHtml(plan.id)}" data-unlock-phase="final" aria-pressed="${activePhase === "final" ? "true" : "false"}">${escapeHtml(finalBtnLbl)}</button>
                        <button type="button" class="chip-btn" data-unlock-phase-plan="${escapeHtml(plan.id)}" data-unlock-phase="unlock" aria-pressed="${activePhase === "unlock" ? "true" : "false"}">${escapeHtml(unlockBtnLbl)}</button>
                      </div>`
                    : ""
                }
              </div>
            `
            : "";

        const traitsHtml = normalizeAndSortTraitSummaries(displayTraits)
          .filter((t) => t.active_breakpoint != null || t.style > 0)
          .slice(0, 9)
          .map((t) => renderTraitChipHexHtml(t, { compact: true }))
          .join("");

        const roadmapHtml = (plan.roadmap || []).map((line) => `<li>${escapeHtml(line)}</li>`).join("");
        const notesHtml = (plan.notes || []).map((line) => `<li>${escapeHtml(line)}</li>`).join("");
        const isHexOpen = state.expandedUnlockHexIds.has(plan.id);
        const hexPreviewObj = {
          champions: shownChamps,
          core_items: plan.core_items || {},
          star_levels: activeStarMap,
          star_requirement_units: Array.from(starReqSet),
          positioning:
            activePhase === "final" ? plan.positioning || {} : autoPositionClient(shownChamps, new Set(Object.keys(plan.core_items || {}))),
        };
        const hexHtml = isHexOpen
          ? renderStaticHexBoardHtml(hexPreviewObj, {
              starLevels: activeStarMap,
              starReqUnits: Array.from(starReqSet),
            })
          : "";

        return `
          <article class="unlock-plan-card">
            <div class="unlock-plan-head">
              <div class="unlock-plan-title-group">
                <span class="tier-badge ${tierClass(plan.tier)}">${escapeHtml(plan.tier)}</span>
                <div>
                  <h3 class="unlock-plan-name">${escapeHtml(plan.name)}</h3>
                  <span class="panel-meta">${escapeHtml(plan.archetype)} · ${shownChamps.length} tướng</span>
                </div>
              </div>
              <div class="unlock-plan-badges">
                ${plan.phase_badge ? `<span class="unlock-phase-pill">${escapeHtml(plan.phase_badge)}</span>` : ""}
                ${displayOdds ? `<span class="unlock-odds-pill" title="Tỉ lệ ra tướng 1v/2v/3v/4v/5v trong cửa hàng Set 19">${escapeHtml(displayOdds)}</span>` : ""}
                <span class="unlock-balance-pill">${displayTanks} Tank · ${displayCarries} Dame</span>
              </div>
            </div>

            ${nuBoxHtml}
            ${producerHtml}
            ${swapOrToggleHtml}
            ${starSummaryHtml}

            <div class="emblem-rec-traits">${traitsHtml}</div>

            <div class="emblem-board-strip" aria-label="Danh sách tướng và cấp sao trong ${escapeHtml(plan.name)}">
              ${unitTilesHtml}
            </div>

            ${
              roadmapHtml || notesHtml
                ? `<ul class="unlock-roadmap-list">${roadmapHtml}${notesHtml}</ul>`
                : ""
            }

            <div class="unlock-plan-actions">
              <button
                type="button"
                class="btn btn-sm btn-team-code"
                data-copy-team-code-raw="${escapeHtml(activeCode)}"
                data-copy-team-label="${escapeHtml(plan.name)}"
                aria-label="Sao chép mã Team Planner cho ${escapeHtml(plan.name)}"
              >
                Mã Team Planner
              </button>
              <button
                type="button"
                class="btn btn-sm"
                data-unlock-hex-toggle="${escapeHtml(plan.id)}"
                aria-expanded="${isHexOpen ? "true" : "false"}"
              >
                ${isHexOpen ? "Ẩn Xếp Bài 4×7" : "Xem Xếp Bài 4×7"}
              </button>
              <button
                type="button"
                class="btn btn-sm btn-primary"
                data-unlock-load-board="${escapeHtml(plan.id)}"
              >
                Lắp Thử Lên Bàn Cờ
              </button>
            </div>

            <div class="emblem-hex-collapse" ${isHexOpen ? "" : "hidden"}>
              ${hexHtml}
            </div>
          </article>
        `;
      })
      .join("");
  }

  // ==========================================================================
  // Multi-Route Navigation (/tier-list, /emblems, /unlocks, /comp/<id>, /builder, /patch-notes, /pbe, /player)
  // ==========================================================================
  let pendingPlayerRoute = null;
  let pendingEmblemRoute = null;

  function extractRelativeRoutePath() {
    if (IS_FILE_PROTOCOL) {
      const rawHash = (window.location.hash || "").replace(/^#/, "");
      return rawHash || "/tier-list";
    }
    const qs = new URLSearchParams(window.location.search || "");
    const redirected = qs.get("__route");
    if (redirected) {
      return redirected.startsWith("/") ? redirected : `/${redirected}`;
    }
    let path = window.location.pathname || "/";
    if (APP_BASE !== "/" && path.startsWith(APP_BASE)) {
      path = "/" + path.slice(APP_BASE.length);
    } else if (APP_BASE !== "/" && `${path}/` === APP_BASE) {
      path = "/";
    }
    return `${path}${window.location.search || ""}`;
  }

  function parseRouteFromPath(rawPathAndSearch) {
    const rawWithHash = String(rawPathAndSearch || "/tier-list").trim();
    const hashIdx = rawWithHash.indexOf("#");
    const raw = (hashIdx >= 0 ? rawWithHash.slice(0, hashIdx) : rawWithHash).trim() || "/tier-list";
    const qIdx = raw.indexOf("?");
    const pathOnly = (qIdx >= 0 ? raw.slice(0, qIdx) : raw).replace(/\/+$/, "") || "/";
    const searchStr = qIdx >= 0 ? raw.slice(qIdx + 1) : "";
    const params = new URLSearchParams(searchStr);

    if (pathOnly === "/" || pathOnly === "/index.html" || pathOnly === "/tft-live-guide.html" || pathOnly === "/tier-list") {
      return { name: "tier-list", workspaceCls: "route-tier-list", navRoute: "/tier-list", canonical: "/tier-list" };
    }
    if (pathOnly === "/emblems") {
      const rawEmbs = (params.get("e") || "").trim();
      const embList = rawEmbs
        ? rawEmbs
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
        : [];
      const lvlRaw = Number(params.get("lvl"));
      const lvl = Number.isInteger(lvlRaw) && lvlRaw >= 7 && lvlRaw <= 10 ? lvlRaw : 8;
      const modeRaw = (params.get("mode") || "optimal").trim().toLowerCase();
      const mode = ["optimal", "vertical", "meta"].includes(modeRaw) ? modeRaw : "optimal";
      const qs = new URLSearchParams();
      if (embList.length) {
        qs.set("e", embList.join(","));
        if (lvl !== 8) qs.set("lvl", String(lvl));
        if (mode !== "optimal") qs.set("mode", mode);
      }
      const canonical = qs.toString() ? `/emblems?${qs.toString()}` : "/emblems";
      return {
        name: "emblems",
        workspaceCls: "route-emblems",
        navRoute: "/emblems",
        emblems: embList,
        level: lvl,
        mode,
        canonical,
      };
    }
    if (pathOnly === "/unlocks") {
      const target = (params.get("target") || "smeech").trim().toLowerCase() || "smeech";
      const groupRaw = Number(params.get("group"));
      const collabGroupId = Number.isInteger(groupRaw) && groupRaw >= 1 && groupRaw <= 40 ? groupRaw : null;
      const rawEmbs = (params.get("e") || "").trim();
      const embList = rawEmbs ? rawEmbs.split(",").map((s) => s.trim()).filter(Boolean) : [];
      const lvlRaw = Number(params.get("lvl"));
      const lvl = Number.isInteger(lvlRaw) && lvlRaw >= 8 && lvlRaw <= 10 ? lvlRaw : 9;
      const qs = new URLSearchParams();
      if (target !== "smeech") qs.set("target", target);
      if (target === "sona_collab" && collabGroupId) qs.set("group", String(collabGroupId));
      if (embList.length) qs.set("e", embList.join(","));
      if (target === "smeech" && lvl !== 9) qs.set("lvl", String(lvl));
      const canonical = qs.toString() ? `/unlocks?${qs.toString()}` : "/unlocks";
      return {
        name: "unlocks",
        workspaceCls: "route-unlocks",
        navRoute: "/unlocks",
        target,
        collabGroupId,
        emblems: embList,
        level: lvl,
        canonical,
      };
    }
    if (pathOnly === "/builder") {
      const preview = (params.get("preview") || "").trim();
      return {
        name: "builder",
        workspaceCls: "route-builder",
        navRoute: "/builder",
        previewCompId: preview || null,
        canonical: preview ? `/builder?preview=${encodeURIComponent(preview)}` : "/builder",
      };
    }
    if (pathOnly.startsWith("/comp/")) {
      const rawSlug = pathOnly.slice("/comp/".length).split("/")[0] || "";
      const compId = rawSlug ? safeDecodeURIComponent(rawSlug) : "";
      if (compId) {
        return {
          name: "comp-detail",
          workspaceCls: "route-comp-detail",
          navRoute: "/tier-list",
          compId,
          canonical: `/comp/${encodeURIComponent(compId)}`,
        };
      }
    }
    if (pathOnly === "/patch-notes") {
      return { name: "patch-notes", workspaceCls: "route-changes", navRoute: "/patch-notes", canonical: "/patch-notes" };
    }
    if (pathOnly === "/pbe") {
      return { name: "pbe", workspaceCls: "route-changes", navRoute: "/pbe", canonical: "/pbe" };
    }
    if (pathOnly === "/player" || pathOnly.startsWith("/player/")) {
      const rest = pathOnly.startsWith("/player/") ? pathOnly.slice("/player/".length) : "";
      const parts = rest.split("/").filter(Boolean);
      let region = "vn";
      let riotId = "";
      if (parts.length >= 2) {
        region = safeDecodeURIComponent(parts[0]).toLowerCase() || "vn";
        riotId = parsePlayerRouteSlug(parts.slice(1).join("/"));
      } else if (parts.length === 1) {
        riotId = parsePlayerRouteSlug(parts[0]);
      }
      return {
        name: "player",
        workspaceCls: "route-player",
        navRoute: "/player",
        region,
        riotId,
        canonical: riotId ? buildPlayerRoute(region, riotId) : "/player",
      };
    }
    return { name: "tier-list", workspaceCls: "route-tier-list", navRoute: "/tier-list", canonical: "/tier-list" };
  }

  function syncStaticRouteLinks() {
    for (const el of document.querySelectorAll("a[data-route]")) {
      const r = el.dataset.route;
      if (r) el.setAttribute("href", routeHref(r));
    }
  }

  function syncNavTabIndicator() {
    const ind = dom.navTabIndicator;
    if (!ind) return;
    const container = ind.parentElement;
    if (!container) return;
    const activeLink = container.querySelector('.view-tab-btn[aria-current="page"]');
    if (!activeLink || !activeLink.offsetWidth) {
      ind.style.opacity = "0";
      return;
    }
    const left = activeLink.offsetLeft;
    const top = activeLink.offsetTop;
    const width = activeLink.offsetWidth;
    const height = activeLink.offsetHeight;
    ind.style.transform = `translate3d(${left}px, ${top}px, 0)`;
    ind.style.width = `${width}px`;
    ind.style.height = `${height}px`;
    ind.style.opacity = "1";
  }

  function triggerRouteEnterAnimation(elements) {
    for (const el of elements) {
      if (!el || el.hidden) continue;
      el.classList.remove("is-route-entering");
      // Force single reflow on entering panel so animation restarts cleanly across route switches
      void el.offsetWidth;
      el.classList.add("is-route-entering");
    }
  }

  function updateActiveNavLinks(navRoute) {
    for (const link of dom.navLinks) {
      if (link.dataset.route === navRoute) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    for (const link of dom.mobileRouteLinks) {
      if (link.dataset.route === navRoute) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    window.requestAnimationFrame(syncNavTabIndicator);
  }

  function applyRoute(info) {
    hideChampionTooltip();
    hideTraitTooltip(true);
    if (state.lockedTraitId) {
      state.lockedTraitId = null;
      applyTraitUnitHighlight(dom.mainWorkspace, null);
    }
    const prevRoute = state.activeRoute;
    state.activeRoute = info.name;

    if (dom.mainWorkspace) {
      dom.mainWorkspace.className = `workspace ${info.workspaceCls}`;
    }
    if (dom.panels.panelTierList) dom.panels.panelTierList.hidden = info.name !== "tier-list";
    if (dom.panels.panelEmblems) dom.panels.panelEmblems.hidden = info.name !== "emblems";
    if (dom.panels.panelUnlocks) dom.panels.panelUnlocks.hidden = info.name !== "unlocks";
    if (dom.panels.panelCompDetail) dom.panels.panelCompDetail.hidden = info.name !== "comp-detail";
    if (dom.panels.panelChanges) dom.panels.panelChanges.hidden = info.name !== "patch-notes" && info.name !== "pbe";
    if (dom.panels.panelPlayer) dom.panels.panelPlayer.hidden = info.name !== "player";
    if (dom.builderMobileTabs) dom.builderMobileTabs.hidden = info.name !== "builder";

    updateActiveNavLinks(info.navRoute);

    if (prevRoute !== info.name) {
      const activePanels =
        info.name === "builder"
          ? [dom.panels.panelCatalog, dom.panels.panelBoard, dom.panels.panelComps]
          : info.name === "tier-list"
            ? [dom.panels.panelTierList]
            : info.name === "emblems"
              ? [dom.panels.panelEmblems]
              : info.name === "unlocks"
                ? [dom.panels.panelUnlocks]
                : info.name === "comp-detail"
                  ? [dom.panels.panelCompDetail]
                  : info.name === "player"
                    ? [dom.panels.panelPlayer]
                    : [dom.panels.panelChanges];
      triggerRouteEnterAnimation(activePanels);
    }

    if (info.name === "tier-list") {
      state.routeCompId = null;
      renderTierList();
    } else if (info.name === "emblems") {
      state.routeCompId = null;
      if (info.emblems && info.emblems.length) {
        state.emblemTargetLevel = info.level || 8;
        state.emblemFocusMode = info.mode || "optimal";
        if (state.isLoadingInitial) {
          pendingEmblemRoute = { emblems: info.emblems, level: state.emblemTargetLevel, mode: state.emblemFocusMode };
        } else {
          const allInfos = listEmblemInfosClient();
          const resolved = info.emblems.map((ref) => resolveEmblemRefClient(ref, allInfos)?.id).filter(Boolean);
          if (resolved.length) {
            state.selectedEmblems = resolved;
            refreshEmblemAdvice();
          } else {
            renderEmblemAdvisor();
          }
        }
      } else {
        renderEmblemAdvisor();
      }
    } else if (info.name === "unlocks") {
      state.routeCompId = null;
      if (info.target) state.unlockTarget = info.target;
      if (info.collabGroupId) {
        state.unlockCollabGroupId = info.collabGroupId;
        state.unlockCustomCollabMode = false;
      }
      if (info.level) state.unlockLevel = info.level;
      if (state.isLoadingInitial) {
        pendingUnlockRoute = {
          target: state.unlockTarget,
          collabGroupId: info.collabGroupId || null,
          emblems: info.emblems || [],
          level: state.unlockLevel,
        };
      } else {
        if (info.emblems && info.emblems.length) {
          const allInfos = listEmblemInfosClient();
          state.unlockEmblems = info.emblems.map((ref) => resolveEmblemRefClient(ref, allInfos)?.id).filter(Boolean);
        }
        refreshUnlockPlans();
      }
    } else if (info.name === "comp-detail") {
      state.routeCompId = info.compId;
      renderCompDetailPage(info.compId);
    } else if (info.name === "builder") {
      state.routeCompId = null;
      if (info.previewCompId) {
        state.previewCompId = info.previewCompId;
      }
      renderHexBoard();
      renderCompsList();
      switchMobileTab(state.activeMobileTab || "panelCatalog");
    } else if (info.name === "patch-notes") {
      state.routeCompId = null;
      state.changesTab = "patch";
      renderChangesPanel();
    } else if (info.name === "pbe") {
      state.routeCompId = null;
      state.changesTab = "pbe";
      renderChangesPanel();
    } else if (info.name === "player") {
      state.routeCompId = null;
      if (info.riotId) {
        if (info.region) setPlayerRegionSelects(info.region);
        if (dom.riotIdInput) dom.riotIdInput.value = info.riotId;
        if (dom.playerPageRiotInput) dom.playerPageRiotInput.value = info.riotId;
        if (state.isLoadingInitial) {
          pendingPlayerRoute = { region: info.region, riotId: info.riotId };
        } else if (
          state.lastSearchedRiotId !== info.riotId ||
          state.lastSearchedRegion !== info.region ||
          (!state.playerAnalysis && !state.isPlayerLoading)
        ) {
          handlePlayerLookup(false, { rawId: info.riotId, region: info.region, skipNav: true });
        }
      }
      renderPlayerCoach();
    }

    updateDocumentTitle();
  }

  function navigateTo(routePath, { replace = false, scrollTop = true } = {}) {
    const info = parseRouteFromPath(routePath);
    const targetHref = routeHref(info.canonical);
    if (IS_FILE_PROTOCOL) {
      if (window.location.hash !== targetHref) {
        if (replace) window.location.replace(targetHref);
        else window.location.hash = targetHref;
      }
    } else {
      const currentFull = `${window.location.pathname}${window.location.search}`;
      if (currentFull !== targetHref) {
        try {
          if (replace) window.history.replaceState({ route: info.canonical }, "", targetHref);
          else window.history.pushState({ route: info.canonical }, "", targetHref);
        } catch {
          // Ignore pushState restrictions
        }
      }
    }
    applyRoute(info);
    if (scrollTop) {
      window.scrollTo({ top: 0, behavior: "auto" });
    }
  }

  function syncRouteAfterDataReady() {
    if (state.activeRoute === "comp-detail" && state.routeCompId) {
      renderCompDetailPage(state.routeCompId);
    } else if (state.activeRoute === "tier-list") {
      renderTierList();
    } else if (state.activeRoute === "emblems") {
      if (pendingEmblemRoute) {
        const req = pendingEmblemRoute;
        pendingEmblemRoute = null;
        const allInfos = listEmblemInfosClient();
        state.emblemTargetLevel = req.level || 8;
        state.emblemFocusMode = req.mode || "optimal";
        state.selectedEmblems = (req.emblems || [])
          .map((ref) => resolveEmblemRefClient(ref, allInfos)?.id)
          .filter(Boolean);
        if (state.selectedEmblems.length) {
          refreshEmblemAdvice();
        } else {
          renderEmblemAdvisor();
        }
      } else if (state.selectedEmblems.length) {
        refreshEmblemAdvice();
      } else {
        renderEmblemAdvisor();
      }
    } else if (state.activeRoute === "unlocks") {
      if (pendingUnlockRoute) {
        const req = pendingUnlockRoute;
        pendingUnlockRoute = null;
        const allInfos = listEmblemInfosClient();
        state.unlockTarget = req.target || "smeech";
        if (req.collabGroupId) state.unlockCollabGroupId = req.collabGroupId;
        state.unlockLevel = req.level || 9;
        state.unlockEmblems = (req.emblems || []).map((ref) => resolveEmblemRefClient(ref, allInfos)?.id).filter(Boolean);
      }
      refreshUnlockPlans();
    } else if (state.activeRoute === "builder") {
      renderHexBoard();
      renderCompsList();
    } else if (state.activeRoute === "patch-notes" || state.activeRoute === "pbe") {
      renderChangesPanel();
    } else if (state.activeRoute === "player" && pendingPlayerRoute) {
      const req = pendingPlayerRoute;
      pendingPlayerRoute = null;
      handlePlayerLookup(false, { rawId: req.riotId, region: req.region, skipNav: true });
    }
    updateDocumentTitle();
  }

  function switchMobileTab(panelId) {
    const valid = panelId === "panelBoard" || panelId === "panelComps" ? panelId : "panelCatalog";
    state.activeMobileTab = valid;
    for (const btn of dom.mobileTabBtns) {
      btn.setAttribute("aria-selected", btn.dataset.panel === valid ? "true" : "false");
    }
    for (const key of ["panelCatalog", "panelBoard", "panelComps"]) {
      const el = dom.panels[key];
      if (el) el.classList.toggle("is-mobile-active", key === valid);
    }
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // Fall through to execCommand fallback
      }
    }
    try {
      const tmp = document.createElement("textarea");
      tmp.value = text;
      tmp.setAttribute("readonly", "");
      tmp.style.position = "fixed";
      tmp.style.opacity = "0";
      document.body.appendChild(tmp);
      tmp.select();
      const ok = document.execCommand("copy");
      tmp.remove();
      return Boolean(ok);
    } catch {
      return false;
    }
  }

  async function copyCurrentUrlToClipboard(successMsg) {
    const url = window.location.href;
    const ok = await copyTextToClipboard(url);
    showSyncToast(ok ? successMsg || "Đã sao chép đường dẫn!" : `Đường dẫn hiện tại: ${url}`);
  }

  function normalizeTeamPlannerHexClient(raw) {
    if (raw == null || typeof raw === "boolean") return "";
    if (typeof raw === "number" && Number.isInteger(raw) && raw > 0 && raw <= 0xfff) {
      return raw.toString(16).padStart(3, "0");
    }
    const cleaned = String(raw).trim().toLowerCase().replace(/^0x/, "");
    if (!/^[0-9a-f]{1,3}$/.test(cleaned)) return "";
    const val = parseInt(cleaned, 16);
    return val > 0 && val <= 0xfff ? val.toString(16).padStart(3, "0") : "";
  }

  function buildTeamPlannerCode(championRefs, precomputedCode = "") {
    const pre = String(precomputedCode || "").trim();
    if (/^02[0-9a-f]{30}TFTSet\d+$/i.test(pre)) {
      return pre;
    }
    const slots = [];
    const seen = new Set();
    for (const ref of championRefs || []) {
      const cid = typeof ref === "string" ? ref : ref?.id || ref?.name || "";
      const champ = resolveChamp(cid);
      if (!champ) continue;
      const hex = normalizeTeamPlannerHexClient(champ.team_planner_code);
      if (!hex || seen.has(hex)) continue;
      seen.add(hex);
      slots.push(hex);
      if (slots.length >= 10) break;
    }
    if (!slots.length) return "";
    while (slots.length < 10) slots.push("000");
    return `02${slots.join("")}TFTSet19`;
  }

  async function copyTeamPlannerCode(code, compName = "", triggerBtn = null) {
    if (!code) {
      showSyncToast("Chưa đủ dữ liệu tướng để tạo mã Team Planner.");
      return;
    }
    const ok = await copyTextToClipboard(code);
    if (triggerBtn) {
      if (!triggerBtn.dataset.origLabel) {
        triggerBtn.dataset.origLabel = triggerBtn.textContent.trim();
      }
      triggerBtn.classList.add("is-copied");
      triggerBtn.textContent = "✓ Đã chép mã!";
      if (triggerBtn._copyResetTimer) clearTimeout(triggerBtn._copyResetTimer);
      triggerBtn._copyResetTimer = setTimeout(() => {
        triggerBtn.classList.remove("is-copied");
        if (triggerBtn.dataset.origLabel) {
          triggerBtn.textContent = triggerBtn.dataset.origLabel;
        }
      }, 1900);
    }
    const labelPart = compName ? ` "${compName}"` : "";
    showSyncToast(
      ok
        ? `Đã chép mã Team Planner${labelPart}: ${code} — Mở Team Planner trong TFT và bấm Dán!`
        : `Mã Team Planner${labelPart}: ${code}`
    );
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
              const overwritten = state.board[toHex];
              if (overwritten && overwritten !== session.champId) {
                state.boardStars.delete(overwritten);
                state.builderBoardItems.delete(overwritten);
              }
              state.board[toHex] = session.champId;
              if (!state.boardStars.has(session.champId)) {
                state.boardStars.set(session.champId, 1);
              }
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
      const dIcons = getEntityIcons(champ, "champions", dragSession.champId);
      const ghost = document.createElement("div");
      ghost.className = `drag-ghost ${costClass(champ?.cost || 1)}`;
      ghost.innerHTML = `<img src="${escapeHtml(dIcons.src)}" alt="${escapeHtml(name)}" width="56" height="56" loading="lazy" draggable="false" ${onlineAttrs(dIcons)}>`;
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

  // Global SPA route link delegation (keeps Ctrl/Cmd/Middle-click opening new tabs natively!)
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const link = e.target.closest("a[data-route]");
    if (!link) return;
    if (link.target && link.target !== "_self") return;
    const targetRoute = link.dataset.route;
    if (!targetRoute) return;
    e.preventDefault();
    navigateTo(targetRoute);
  });

  window.addEventListener("popstate", () => {
    applyRoute(parseRouteFromPath(extractRelativeRoutePath()));
  });

  window.addEventListener("hashchange", () => {
    if (IS_FILE_PROTOCOL) {
      applyRoute(parseRouteFromPath(extractRelativeRoutePath()));
    }
  });

  // Event Bindings
  if (dom.refreshBtn) dom.refreshBtn.addEventListener("click", handleRefreshData);
  if (dom.retryBtn) dom.retryBtn.addEventListener("click", loadInitialData);

  if (dom.syncNowBtn) {
    dom.syncNowBtn.addEventListener("click", handleRefreshData);
  }
  if (dom.autoSyncBtn) {
    dom.autoSyncBtn.addEventListener("click", toggleAutoSync);
  }
  if (dom.envLiveBtn) {
    dom.envLiveBtn.addEventListener("click", () => switchCatalogEnv("live"));
  }
  if (dom.envPbeBtn) {
    dom.envPbeBtn.addEventListener("click", () => switchCatalogEnv("pbe"));
  }
  if (dom.switchBackLiveBtn) {
    dom.switchBackLiveBtn.addEventListener("click", () => switchCatalogEnv("live"));
  }

  // Tier List filter, search, sort & row interactions
  for (const btn of dom.tierFilterBtns) {
    btn.addEventListener("click", () => {
      state.tierFilter = btn.dataset.tierFilter || "all";
      renderTierList();
    });
  }
  for (const btn of dom.playstyleFilterBtns) {
    btn.addEventListener("click", () => {
      state.playstyleFilter = btn.dataset.playstyle || "all";
      renderTierList();
    });
  }
  for (const btn of dom.tierDamageFilterBtns) {
    btn.addEventListener("click", () => {
      state.tierDamageFilter = btn.dataset.dmg || "all";
      renderTierList();
    });
  }
  if (dom.tierToggleNames) {
    dom.tierToggleNames.addEventListener("click", () => {
      state.hideUnitNames = !state.hideUnitNames;
      saveBoolPref(HIDE_NAMES_STORAGE_KEY, state.hideUnitNames);
      syncBoardPreferenceButtons();
    });
  }
  if (dom.tierSearch) {
    dom.tierSearch.addEventListener("input", () => {
      state.tierSearch = dom.tierSearch.value;
      if (dom.clearTierSearchBtn) dom.clearTierSearchBtn.hidden = !state.tierSearch;
      renderTierList();
    });
  }
  if (dom.clearTierSearchBtn) {
    dom.clearTierSearchBtn.addEventListener("click", () => {
      state.tierSearch = "";
      if (dom.tierSearch) {
        dom.tierSearch.value = "";
        dom.tierSearch.focus();
      }
      dom.clearTierSearchBtn.hidden = true;
      renderTierList();
    });
  }
  if (dom.tierSortSelect) {
    dom.tierSortSelect.addEventListener("change", () => {
      state.tierSort = dom.tierSortSelect.value || "rating";
      renderTierList();
    });
  }
  function applyTierExpandBoardHexHighlights(rowEl, compId, hexList, showCoordsTemporarily = false) {
    if (!rowEl) return;
    const boardEl = rowEl.querySelector(".ta-expand-body .comp-hex-board");
    if (!boardEl) return;
    const rowState = getTierExpandBoardState(compId);
    const mappedSet = new Set(
      (hexList || [])
        .map(Number)
        .filter((n) => Number.isInteger(n) && n >= 0 && n < BOARD_SIZE)
        .map((n) => (rowState.mirrored ? mirrorHexIndex(n) : n))
    );
    const cells = boardEl.querySelectorAll(".hex-cell[data-hex-index]");
    for (const cell of cells) {
      const idx = Number(cell.dataset.hexIndex);
      cell.classList.toggle("hex-cell--highlight", mappedSet.has(idx));
    }
    boardEl.classList.toggle("board-show-coords", Boolean(rowState.showCoords || showCoordsTemporarily || mappedSet.size > 0));
  }

  function rerenderTierExpandRowInPlace(rowEl, compId) {
    if (!rowEl || !compId) return;
    const comp = findCompById(compId);
    if (!comp) return;
    const existingBody = rowEl.querySelector(".ta-expand-body");
    const nextHtml = renderTierExpandBodyHtml(comp);
    if (existingBody) {
      existingBody.outerHTML = nextHtml;
    } else {
      rowEl.insertAdjacentHTML("beforeend", nextHtml);
    }
    const rowState = getTierExpandBoardState(compId);
    const freshBody = rowEl.querySelector(".ta-expand-body");
    if (freshBody && rowState.lockedTraitId) {
      applyTraitUnitHighlight(freshBody, rowState.lockedTraitId);
    }
  }

  function toggleTierRowExpandInPlace(rowEl, compId) {
    if (!rowEl || !compId) return;
    const willExpand = !state.expandedTierCompIds.has(compId);
    if (willExpand) {
      state.expandedTierCompIds.add(compId);
      rowEl.classList.add("is-expanded");
      rerenderTierExpandRowInPlace(rowEl, compId);
    } else {
      state.expandedTierCompIds.delete(compId);
      rowEl.classList.remove("is-expanded");
      const existingBody = rowEl.querySelector(".ta-expand-body");
      if (existingBody) existingBody.remove();
    }
    const toggleBtn = rowEl.querySelector("[data-expand-tier-comp]");
    if (toggleBtn) {
      toggleBtn.setAttribute("aria-expanded", willExpand ? "true" : "false");
      toggleBtn.textContent = willExpand ? "Thu gọn ▲" : "Xem nhanh ▼";
    }
  }

  if (dom.tierListContainer) {
    const tierTooltipSel = ".ta-unit-tile[data-champ-id], .ta-kb-pill[data-champ-id], .static-hex-unit[data-champ-id]";

    dom.tierListContainer.addEventListener("click", (e) => {
      if (e.target.closest("[data-open-augment-modal]")) {
        return;
      }

      // Per-row Stage switch (early / mid / final)
      const stageBtn = e.target.closest("[data-expand-stage][data-expand-comp-id]");
      if (stageBtn) {
        const cid = stageBtn.dataset.expandCompId;
        const nextStage = stageBtn.dataset.expandStage || "final";
        const rowState = getTierExpandBoardState(cid);
        if (rowState.stage !== nextStage) {
          rowState.stage = nextStage;
          rerenderTierExpandRowInPlace(stageBtn.closest(".ta-comp-row"), cid);
        }
        return;
      }

      // Per-row Mirror toggle
      const mirrorBtn = e.target.closest("[data-expand-mirror]");
      if (mirrorBtn) {
        const cid = mirrorBtn.dataset.expandMirror;
        const rowState = getTierExpandBoardState(cid);
        rowState.mirrored = !rowState.mirrored;
        rerenderTierExpandRowInPlace(mirrorBtn.closest(".ta-comp-row"), cid);
        return;
      }

      // Per-row Coords toggle
      const coordsBtn = e.target.closest("[data-expand-coords]");
      if (coordsBtn) {
        const cid = coordsBtn.dataset.expandCoords;
        const rowState = getTierExpandBoardState(cid);
        rowState.showCoords = !rowState.showCoords;
        rerenderTierExpandRowInPlace(coordsBtn.closest(".ta-comp-row"), cid);
        return;
      }

      // Per-row Hide/Show Names toggle
      const namesBtn = e.target.closest("[data-expand-names]");
      if (namesBtn) {
        const cid = namesBtn.dataset.expandNames;
        const rowState = getTierExpandBoardState(cid);
        rowState.hideNames = !rowState.hideNames;
        if (!rowState.hideNames && state.hideUnitNames) {
          state.hideUnitNames = false;
          saveBoolPref(HIDE_NAMES_STORAGE_KEY, false);
          syncBoardPreferenceButtons();
        }
        rerenderTierExpandRowInPlace(namesBtn.closest(".ta-comp-row"), cid);
        return;
      }

      // Per-row Open in Builder
      const openBuilderBtn = e.target.closest("[data-expand-open-builder]");
      if (openBuilderBtn) {
        const cid = openBuilderBtn.dataset.expandOpenBuilder;
        const comp = findCompById(cid);
        if (comp) {
          const rowState = getTierExpandBoardState(cid);
          openCompInBuilder(comp, {
            stage: rowState.stage || "final",
            mirrored: Boolean(rowState.mirrored),
          });
        }
        return;
      }

      // Row-scoped Trait click lock inside inline 4x7 board traits bar
      const expandTraitBtn = e.target.closest(".ta-expand-traits-bar [data-trait-id]");
      if (expandTraitBtn) {
        e.preventDefault();
        e.stopPropagation();
        const cid = expandTraitBtn.dataset.expandTraitComp || expandTraitBtn.closest(".ta-comp-row")?.dataset.tierCompId;
        const tid = expandTraitBtn.dataset.traitId;
        const expandBody = expandTraitBtn.closest(".ta-expand-body");
        if (cid && tid && expandBody) {
          const rowState = getTierExpandBoardState(cid);
          rowState.lockedTraitId = rowState.lockedTraitId === tid ? null : tid;
          applyTraitUnitHighlight(expandBody, rowState.lockedTraitId);
          for (const chip of expandBody.querySelectorAll(".ta-expand-traits-bar [data-trait-id]")) {
            const locked = Boolean(rowState.lockedTraitId && chip.dataset.traitId === rowState.lockedTraitId);
            chip.classList.toggle("trait-row--locked", locked);
            chip.setAttribute("aria-pressed", locked ? "true" : "false");
          }
        }
        return;
      }

      // Row-scoped KB positioning tip hex highlight click lock
      const tipCard = e.target.closest(".ta-expand-body .kb-pos-tip-card[data-hexes]");
      if (tipCard) {
        const rowEl = tipCard.closest(".ta-comp-row");
        const cid = tipCard.dataset.expandCompId || rowEl?.dataset.tierCompId;
        const tipKey = tipCard.dataset.tipKey || "";
        const hexNums = String(tipCard.dataset.hexes || "")
          .split(",")
          .filter(Boolean)
          .map(Number)
          .filter((n) => Number.isInteger(n) && n >= 0 && n < BOARD_SIZE);
        if (!cid || !hexNums.length) return;
        const rowState = getTierExpandBoardState(cid);
        if (rowState.lockedTipKey === tipKey) {
          rowState.lockedTipKey = null;
          rowState.highlightedHexes = [];
          applyTierExpandBoardHexHighlights(rowEl, cid, [], false);
        } else {
          rowState.lockedTipKey = tipKey;
          rowState.highlightedHexes = hexNums;
          applyTierExpandBoardHexHighlights(rowEl, cid, hexNums, true);
        }
        for (const el of rowEl.querySelectorAll(".ta-expand-body .kb-pos-tip-card[data-tip-key]")) {
          const active = Boolean(rowState.lockedTipKey && el.dataset.tipKey === rowState.lockedTipKey);
          el.classList.toggle("is-active", active);
          el.setAttribute("aria-pressed", active ? "true" : "false");
        }
        return;
      }

      // Let global click listener open Champion Modal cleanly for [data-open-champ-modal]
      if (e.target.closest("[data-open-champ-modal]")) {
        return;
      }

      const expandBtn = e.target.closest("[data-expand-tier-comp]");
      if (expandBtn) {
        const cid = expandBtn.dataset.expandTierComp;
        const rowEl = expandBtn.closest(".ta-comp-row");
        if (rowEl && cid) {
          toggleTierRowExpandInPlace(rowEl, cid);
        } else {
          if (state.expandedTierCompIds.has(cid)) state.expandedTierCompIds.delete(cid);
          else state.expandedTierCompIds.add(cid);
          renderTierList();
        }
        return;
      }

      const prevBtn = e.target.closest("[data-tier-preview-comp]");
      if (prevBtn) {
        togglePreviewComp(prevBtn.dataset.tierPreviewComp, { jumpToBuilder: true });
        return;
      }

      const unitTile = e.target.closest(".ta-unit-tile[data-champ-id]");
      if (unitTile) {
        openChampionModal(unitTile.dataset.champId, unitTile);
        return;
      }

      // Click anywhere on .ta-comp-row-main header to expand/collapse inline 4x7 board
      const rowMain = e.target.closest(".ta-comp-row-main");
      if (
        rowMain &&
        !e.target.closest(
          "button, a, [data-open-champ-modal], [data-open-augment-modal], [data-trait-id], .ta-unit-tile"
        )
      ) {
        const rowEl = rowMain.closest(".ta-comp-row");
        const cid = rowEl?.dataset.tierCompId;
        if (rowEl && cid) {
          toggleTierRowExpandInPlace(rowEl, cid);
        }
      }
    });

    dom.tierListContainer.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const modalChampEl = e.target.closest("[data-open-champ-modal]");
      if (modalChampEl) {
        e.preventDefault();
        openChampionModal(modalChampEl.dataset.openChampModal, modalChampEl);
        return;
      }
      const unitTile = e.target.closest(".ta-unit-tile[data-champ-id], .static-hex-unit[data-champ-id]");
      if (unitTile) {
        e.preventDefault();
        openChampionModal(unitTile.dataset.champId, unitTile);
        return;
      }
      const tipCard = e.target.closest(".ta-expand-body .kb-pos-tip-card[data-hexes]");
      if (tipCard) {
        e.preventDefault();
        tipCard.click();
      }
    });

    dom.tierListContainer.addEventListener("mouseover", (e) => {
      const unitTile = e.target.closest(tierTooltipSel);
      if (unitTile) {
        showChampionTooltip(unitTile.dataset.champId, unitTile);
        return;
      }
      const tipCard = e.target.closest(".ta-expand-body .kb-pos-tip-card[data-hexes]");
      if (tipCard) {
        const rowEl = tipCard.closest(".ta-comp-row");
        const cid = tipCard.dataset.expandCompId || rowEl?.dataset.tierCompId;
        const hexNums = String(tipCard.dataset.hexes || "")
          .split(",")
          .filter(Boolean)
          .map(Number);
        if (rowEl && cid && hexNums.length) {
          applyTierExpandBoardHexHighlights(rowEl, cid, hexNums, true);
        }
      }
    });

    dom.tierListContainer.addEventListener("mouseout", (e) => {
      const unitTile = e.target.closest(tierTooltipSel);
      if (unitTile && !unitTile.contains(e.relatedTarget)) {
        hideChampionTooltip();
        return;
      }
      const tipCard = e.target.closest(".ta-expand-body .kb-pos-tip-card[data-hexes]");
      if (tipCard && !tipCard.contains(e.relatedTarget)) {
        const rowEl = tipCard.closest(".ta-comp-row");
        const cid = tipCard.dataset.expandCompId || rowEl?.dataset.tierCompId;
        if (rowEl && cid) {
          const rowState = getTierExpandBoardState(cid);
          applyTierExpandBoardHexHighlights(rowEl, cid, rowState.highlightedHexes || [], false);
        }
      }
    });
  }

  function applyCompDetailBoardHexHighlights(hexList, showCoordsTemporarily = false) {
    if (!dom.compDetailContent) return;
    const boardEl = dom.compDetailContent.querySelector(".comp-hex-board");
    if (!boardEl) return;
    const mappedSet = new Set(
      (hexList || [])
        .map(Number)
        .filter((n) => Number.isInteger(n) && n >= 0 && n < BOARD_SIZE)
        .map((n) => (state.compDetailMirrored ? mirrorHexIndex(n) : n))
    );
    const cells = boardEl.querySelectorAll(".hex-cell[data-hex-index]");
    for (const cell of cells) {
      const idx = Number(cell.dataset.hexIndex);
      cell.classList.toggle("hex-cell--highlight", mappedSet.has(idx));
    }
    if (showCoordsTemporarily || state.showHexCoords || mappedSet.size > 0) {
      boardEl.classList.toggle("board-show-coords", state.showHexCoords || mappedSet.size > 0);
    }
  }

  function applyBuilderBoardHexHighlights(hexList) {
    if (!dom.hexBoard) return;
    const set = new Set(
      (hexList || []).map(Number).filter((n) => Number.isInteger(n) && n >= 0 && n < BOARD_SIZE)
    );
    const cells = dom.hexBoard.querySelectorAll(".hex-cell[data-hex-index]");
    for (const cell of cells) {
      const idx = Number(cell.dataset.hexIndex);
      cell.classList.toggle("hex-cell--highlight", set.has(idx));
    }
    dom.hexBoard.classList.toggle("board-show-coords", state.showHexCoords || set.size > 0);
  }

  // Dedicated Comp Detail Page controls
  if (dom.compCopyLinkBtn) {
    dom.compCopyLinkBtn.addEventListener("click", () => {
      copyCurrentUrlToClipboard("Đã sao chép đường dẫn bài đấu!");
    });
  }
  if (dom.compDetailPreviewBtn) {
    dom.compDetailPreviewBtn.addEventListener("click", () => {
      if (state.routeCompId) {
        togglePreviewComp(state.routeCompId, { jumpToBuilder: true });
      }
    });
  }
  if (dom.compDetailContent) {
    const compDetailTooltipSel =
      ".static-hex-unit[data-champ-id], .transfer-unit[data-champ-id], .core-item-champ-head[data-champ-id], .kb-flex-champ-pill[data-champ-id], .early-unit-pill[data-champ-id], .kb-champ-note-head[data-champ-id]";

    dom.compDetailContent.addEventListener("click", (e) => {
      const stageBtn = e.target.closest(".stage-tab-btn[data-stage]");
      if (stageBtn && state.routeCompId) {
        const nextStage = stageBtn.dataset.stage || "final";
        if (nextStage !== state.compDetailStage) {
          state.compDetailStage = nextStage;
          renderCompDetailPage(state.routeCompId);
        }
        return;
      }

      const mirrorBtn = e.target.closest("[data-comp-mirror-board]");
      if (mirrorBtn && state.routeCompId) {
        state.compDetailMirrored = !state.compDetailMirrored;
        renderCompDetailPage(state.routeCompId);
        return;
      }

      const coordsBtn = e.target.closest("[data-comp-toggle-coords]");
      if (coordsBtn && state.routeCompId) {
        state.showHexCoords = !state.showHexCoords;
        saveBoolPref(SHOW_COORDS_STORAGE_KEY, state.showHexCoords);
        syncBoardPreferenceButtons();
        renderCompDetailPage(state.routeCompId);
        return;
      }

      const namesBtn = e.target.closest("[data-comp-toggle-names]");
      if (namesBtn && state.routeCompId) {
        state.hideUnitNames = !state.hideUnitNames;
        saveBoolPref(HIDE_NAMES_STORAGE_KEY, state.hideUnitNames);
        syncBoardPreferenceButtons();
        renderCompDetailPage(state.routeCompId);
        return;
      }

      const openBuilderBtn = e.target.closest("[data-comp-open-builder]");
      if (openBuilderBtn && state.routeCompId) {
        const comp = findCompById(state.routeCompId);
        if (comp) {
          openCompInBuilder(comp, {
            stage: state.compDetailStage || "final",
            mirrored: state.compDetailMirrored,
          });
        }
        return;
      }

      const streakBtn = e.target.closest("[data-streak-mode]");
      if (streakBtn && state.routeCompId) {
        const mode = streakBtn.dataset.streakMode || "win";
        if (mode !== state.compDetailStreakMode) {
          state.compDetailStreakMode = mode;
          renderCompDetailPage(state.routeCompId);
        }
        return;
      }

      if (e.target.closest("[data-open-champ-modal]")) {
        return;
      }

      const tipCard = e.target.closest(".kb-pos-tip-card[data-hexes]");
      if (tipCard) {
        const tipKey = tipCard.dataset.tipKey || "";
        const hexNums = String(tipCard.dataset.hexes || "")
          .split(",")
          .filter(Boolean)
          .map(Number)
          .filter((n) => Number.isInteger(n) && n >= 0 && n < BOARD_SIZE);
        if (!hexNums.length) return;
        if (state.compDetailLockedTipKey === tipKey) {
          state.compDetailLockedTipKey = null;
          state.compDetailHighlightedHexes.clear();
          applyCompDetailBoardHexHighlights([]);
        } else {
          state.compDetailLockedTipKey = tipKey;
          state.compDetailHighlightedHexes = new Set(hexNums);
          applyCompDetailBoardHexHighlights(hexNums, true);
          const boardCard = document.getElementById("compDetailBoardCard");
          if (boardCard) {
            boardCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
          }
        }
        const allTipCards = dom.compDetailContent.querySelectorAll(".kb-pos-tip-card[data-tip-key]");
        for (const c of allTipCards) {
          const active = Boolean(state.compDetailLockedTipKey && c.dataset.tipKey === state.compDetailLockedTipKey);
          c.classList.toggle("is-active", active);
          c.setAttribute("aria-pressed", active ? "true" : "false");
        }
        return;
      }

      const unit = e.target.closest(".static-hex-unit[data-champ-id], .kb-flex-champ-pill[data-champ-id]");
      if (unit) {
        openChampionModal(unit.dataset.champId, unit);
      }
    });

    dom.compDetailContent.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const modalEl = e.target.closest("[data-open-champ-modal]");
      if (modalEl) {
        e.preventDefault();
        openChampionModal(modalEl.dataset.openChampModal, modalEl);
        return;
      }
      const unit = e.target.closest(".static-hex-unit[data-champ-id], .kb-flex-champ-pill[data-champ-id]");
      if (unit) {
        e.preventDefault();
        openChampionModal(unit.dataset.champId, unit);
        return;
      }
      const tipCard = e.target.closest(".kb-pos-tip-card[data-hexes]");
      if (tipCard) {
        e.preventDefault();
        tipCard.click();
      }
    });

    dom.compDetailContent.addEventListener("mouseover", (e) => {
      const unit = e.target.closest(compDetailTooltipSel);
      if (unit) {
        showChampionTooltip(unit.dataset.champId, unit);
        return;
      }
      const tipCard = e.target.closest(".kb-pos-tip-card[data-hexes]");
      if (tipCard) {
        const hexNums = String(tipCard.dataset.hexes || "")
          .split(",")
          .filter(Boolean)
          .map(Number);
        if (hexNums.length) applyCompDetailBoardHexHighlights(hexNums, true);
      }
    });

    dom.compDetailContent.addEventListener("mouseout", (e) => {
      const unit = e.target.closest(compDetailTooltipSel);
      if (unit && !unit.contains(e.relatedTarget)) {
        hideChampionTooltip();
        return;
      }
      const tipCard = e.target.closest(".kb-pos-tip-card[data-hexes]");
      if (tipCard && !tipCard.contains(e.relatedTarget)) {
        applyCompDetailBoardHexHighlights(Array.from(state.compDetailHighlightedHexes));
      }
    });
  }

  // Changes Panel filter controls
  if (dom.changesSearch) {
    dom.changesSearch.addEventListener("input", () => {
      state.changesSearch = dom.changesSearch.value;
      renderChangesPanel();
    });
  }
  for (const btn of dom.changesCatFilterBtns) {
    btn.addEventListener("click", () => {
      state.changesCatFilter = btn.dataset.changeCat || "all";
      renderChangesPanel();
    });
  }
  for (const btn of dom.changesTypeFilterBtns) {
    btn.addEventListener("click", () => {
      state.changesTypeFilter = btn.dataset.changeType || "all";
      renderChangesPanel();
    });
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && state.autoSyncEnabled && Date.now() - lastAutoCheckAt >= AUTO_SYNC_INTERVAL_MS) {
      runAutoSyncCheck();
    }
  });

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

  // Champion grid pointerdown, click, dblclick, hover/focus tooltip
  dom.championGrid.addEventListener("pointerdown", (e) => {
    if (e.target.closest("[data-open-champ-modal]")) return;
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (!card) return;
    startPointerTracking(e, card.dataset.champId, -1);
  });

  dom.championGrid.addEventListener("click", (e) => {
    const infoBtn = e.target.closest("[data-open-champ-modal]");
    if (infoBtn) {
      e.stopPropagation();
      openChampionModal(infoBtn.dataset.openChampModal, infoBtn);
      return;
    }
    if (Date.now() < suppressNextClickUntil) return;
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (!card) return;
    const cid = card.dataset.champId;
    const existingIdx = state.board.indexOf(cid);
    if (existingIdx !== -1) {
      state.board[existingIdx] = null;
      state.boardStars.delete(cid);
      state.builderBoardItems.delete(cid);
      onBoardChanged();
      return;
    }
    const slot = findOptimalEmptySlot(cid);
    if (slot !== -1) {
      state.board[slot] = cid;
      if (!state.boardStars.has(cid)) state.boardStars.set(cid, 1);
      onBoardChanged();
    }
  });

  dom.championGrid.addEventListener("dblclick", (e) => {
    const card = e.target.closest(".champ-card[data-champ-id]");
    if (card) {
      openChampionModal(card.dataset.champId, card);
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
    if (state.ownedItems.has(iid)) {
      state.ownedItems.delete(iid);
      state.boardEmblems = state.boardEmblems.filter((eid) => eid !== iid);
    } else {
      state.ownedItems.add(iid);
    }
    renderOwnedPickers();
    renderActiveTraits();
    renderPositioningTips();
    scheduleSuggest();
  });

  dom.augmentsPicker.addEventListener("click", (e) => {
    if (e.target.closest("[data-open-augment-modal]")) return;
    const btn = e.target.closest(".augment-pick-btn[data-augment]");
    if (!btn) return;
    const aug = btn.dataset.augment;
    if (state.ownedAugments.has(aug)) {
      state.ownedAugments.delete(aug);
    } else if (state.ownedAugments.size < MAX_AUGMENTS) {
      state.ownedAugments.add(aug);
    }
    renderOwnedPickers();
    renderPositioningTips();
    scheduleSuggest();
  });

  dom.clearOwnedBtn.addEventListener("click", () => {
    state.ownedItems.clear();
    state.boardEmblems = [];
    state.ownedAugments.clear();
    renderOwnedPickers();
    renderActiveTraits();
    renderPositioningTips();
    scheduleSuggest(true);
  });

  // Board controls & Hex Grid interactions
  dom.levelSelect.addEventListener("change", () => setLevel(dom.levelSelect.value));
  dom.levelDownBtn.addEventListener("click", () => setLevel(state.level - 1));
  dom.levelUpBtn.addEventListener("click", () => setLevel(state.level + 1));
  dom.autoPositionBtn.addEventListener("click", autoArrangeBoard);
  dom.clearBoardBtn.addEventListener("click", () => {
    state.board.fill(null);
    state.boardStars.clear();
    state.builderBoardItems.clear();
    state.builderHighlightedHexes.clear();
    state.builderLockedTipKey = null;
    state.selectedHex = null;
    onBoardChanged();
  });
  if (dom.builderMirrorBtn) {
    dom.builderMirrorBtn.addEventListener("click", mirrorBuilderBoard);
  }
  if (dom.builderCoordsBtn) {
    dom.builderCoordsBtn.addEventListener("click", () => {
      state.showHexCoords = !state.showHexCoords;
      saveBoolPref(SHOW_COORDS_STORAGE_KEY, state.showHexCoords);
      syncBoardPreferenceButtons();
    });
  }
  if (dom.builderNamesBtn) {
    dom.builderNamesBtn.addEventListener("click", () => {
      state.hideUnitNames = !state.hideUnitNames;
      saveBoolPref(HIDE_NAMES_STORAGE_KEY, state.hideUnitNames);
      syncBoardPreferenceButtons();
    });
  }
  if (dom.builderStarBar) {
    dom.builderStarBar.addEventListener("click", (e) => {
      const selStarBtn = e.target.closest("[data-set-selected-star]");
      if (selStarBtn) {
        const starVal = Number(selStarBtn.dataset.setSelectedStar);
        const targetCid = selStarBtn.dataset.targetChamp || (state.selectedHex !== null ? state.board[state.selectedHex] : null);
        if (targetCid) setBoardChampStar(targetCid, starVal);
        return;
      }
      const allBtn = e.target.closest("[data-set-all-stars]");
      if (allBtn) {
        setAllBoardStars(Number(allBtn.dataset.setAllStars));
      }
    });
  }
  dom.clearPreviewBtn.addEventListener("click", () => {
    state.previewCompId = null;
    renderHexBoard();
    renderCompsList();
  });

  dom.hexBoard.addEventListener("pointerdown", (e) => {
    if (e.target.closest(".hex-remove-btn") || e.target.closest(".hex-unit-stars--interactive")) return;
    const unitBtn = e.target.closest(".hex-unit-btn[data-hex-index]");
    if (!unitBtn) return;
    startPointerTracking(e, unitBtn.dataset.champId, Number(unitBtn.dataset.hexIndex));
  });

  dom.hexBoard.addEventListener("dblclick", (e) => {
    if (e.target.closest(".hex-unit-stars--interactive")) return;
    const unitBtn = e.target.closest(".hex-unit-btn[data-champ-id]");
    if (unitBtn) {
      openChampionModal(unitBtn.dataset.champId, unitBtn);
    }
  });

  dom.hexBoard.addEventListener("click", (e) => {
    if (Date.now() < suppressNextClickUntil) return;

    const starBtn = e.target.closest(".hex-unit-stars--interactive[data-cycle-star-hex]");
    if (starBtn) {
      e.stopPropagation();
      const hexIdx = Number(starBtn.dataset.cycleStarHex);
      const cid = starBtn.dataset.champId || state.board[hexIdx];
      if (cid) cycleBoardChampStar(cid);
      return;
    }

    const removeBtn = e.target.closest(".hex-remove-btn[data-remove-hex]");
    if (removeBtn) {
      const idx = Number(removeBtn.dataset.removeHex);
      const removedId = state.board[idx];
      state.board[idx] = null;
      if (removedId) {
        state.boardStars.delete(removedId);
        state.builderBoardItems.delete(removedId);
      }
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
    else if ((e.key === "1" || e.key === "2" || e.key === "3") && state.board[idx]) {
      e.preventDefault();
      setBoardChampStar(state.board[idx], Number(e.key));
      return;
    } else if (e.key === "Delete" || e.key === "Backspace") {
      if (state.board[idx]) {
        e.preventDefault();
        const removedId = state.board[idx];
        state.board[idx] = null;
        if (removedId) {
          state.boardStars.delete(removedId);
          state.builderBoardItems.delete(removedId);
        }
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

  if (dom.positioningTips) {
    dom.positioningTips.addEventListener("mouseover", (e) => {
      const tipCard = e.target.closest(".kb-pos-tip-card[data-hexes]");
      if (!tipCard) return;
      const hexNums = String(tipCard.dataset.hexes || "")
        .split(",")
        .filter(Boolean)
        .map(Number);
      if (hexNums.length) applyBuilderBoardHexHighlights(hexNums);
    });
    dom.positioningTips.addEventListener("mouseout", (e) => {
      const tipCard = e.target.closest(".kb-pos-tip-card[data-hexes]");
      if (tipCard && !tipCard.contains(e.relatedTarget)) {
        applyBuilderBoardHexHighlights(Array.from(state.builderHighlightedHexes));
      }
    });
    dom.positioningTips.addEventListener("click", (e) => {
      const tipCard = e.target.closest(".kb-pos-tip-card[data-hexes]");
      if (!tipCard) return;
      const tipKey = tipCard.dataset.tipKey || "";
      const hexNums = String(tipCard.dataset.hexes || "")
        .split(",")
        .filter(Boolean)
        .map(Number)
        .filter((n) => Number.isInteger(n) && n >= 0 && n < BOARD_SIZE);
      if (!hexNums.length) return;
      if (state.builderLockedTipKey === tipKey) {
        state.builderLockedTipKey = null;
        state.builderHighlightedHexes.clear();
        applyBuilderBoardHexHighlights([]);
      } else {
        state.builderLockedTipKey = tipKey;
        state.builderHighlightedHexes = new Set(hexNums);
        applyBuilderBoardHexHighlights(hexNums);
      }
      for (const el of dom.positioningTips.querySelectorAll(".kb-pos-tip-card[data-tip-key]")) {
        el.classList.toggle("is-active", Boolean(state.builderLockedTipKey && el.dataset.tipKey === state.builderLockedTipKey));
      }
    });
  }

  // Panel 3: Match tabs & comp cards actions (plus upgraded roster tooltips & modal clicks)
  for (const btn of dom.matchTabBtns) {
    btn.addEventListener("click", () => setMinMatchScore(btn.dataset.minMatch));
  }

  dom.compsList.addEventListener("click", (e) => {
    const previewBtn = e.target.closest("[data-preview-comp]");
    if (previewBtn) {
      togglePreviewComp(previewBtn.dataset.previewComp);
      return;
    }
    const rosterUnit = e.target.closest(".roster-unit[data-champ-id]");
    if (rosterUnit) {
      openChampionModal(rosterUnit.dataset.champId, rosterUnit);
    }
  });
  dom.compsList.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const rosterUnit = e.target.closest(".roster-unit[data-champ-id]");
    if (rosterUnit) {
      e.preventDefault();
      openChampionModal(rosterUnit.dataset.champId, rosterUnit);
    }
  });
  dom.compsList.addEventListener("mouseover", (e) => {
    const rosterUnit = e.target.closest(".roster-unit[data-champ-id]");
    if (rosterUnit) showChampionTooltip(rosterUnit.dataset.champId, rosterUnit);
  });
  dom.compsList.addEventListener("mouseout", (e) => {
    const rosterUnit = e.target.closest(".roster-unit[data-champ-id]");
    if (rosterUnit && !rosterUnit.contains(e.relatedTarget)) hideChampionTooltip();
  });

  // Champion Detail Inspector Modal Events
  if (dom.champModalClose) {
    dom.champModalClose.addEventListener("click", closeChampionModal);
  }
  if (dom.champDetailModal) {
    dom.champDetailModal.addEventListener("click", (e) => {
      if (e.target === dom.champDetailModal) {
        closeChampionModal();
        return;
      }
      const starBtn = e.target.closest("[data-modal-star]");
      if (starBtn) {
        state.champModal.star = Math.min(3, Math.max(1, Number(starBtn.dataset.modalStar) || 2));
        renderChampionModal();
        return;
      }
      const tabBtn = e.target.closest("[data-modal-tab]");
      if (tabBtn) {
        state.champModal.tab = tabBtn.dataset.modalTab === "stats" ? "stats" : "ability";
        renderChampionModal();
      }
    });
  }

  // In-Game TFT Hextech Augment Card Modal Events
  if (dom.augmentDetailModal) {
    dom.augmentDetailModal.addEventListener("click", (e) => {
      if (
        e.target === dom.augmentDetailModal ||
        e.target === dom.augmentModalBody ||
        e.target.closest("#augment-modal-close")
      ) {
        closeAugmentModal();
      }
    });
  }

  // Pin-to-Play Sticky HUD Events
  if (dom.pinnedCompHud) {
    dom.pinnedCompHud.addEventListener("click", (e) => {
      if (e.target.closest("[data-unpin-comp]")) {
        unpinComp();
        return;
      }
      if (e.target.closest("[data-pinned-toggle-collapse]")) {
        state.pinnedHudCollapsed = !state.pinnedHudCollapsed;
        renderPinnedCompHud();
      }
    });
  }

  // Trait Tooltip hover persistence (allows clicking unit portraits inside #trait-tooltip)
  if (dom.traitTooltip) {
    dom.traitTooltip.addEventListener("mouseenter", () => {
      clearTimeout(traitTooltipHideTimer);
    });
    dom.traitTooltip.addEventListener("mouseleave", () => {
      hideTraitTooltip(false);
    });
  }

  // Global Interactive Trait Hover/Click Highlighting + Pin Comp + Open Champion/Augment Modal
  document.addEventListener("mouseover", (e) => {
    const traitEl = e.target.closest("[data-trait-id]");
    if (!traitEl) return;
    const tid = traitEl.dataset.traitId;
    if (!tid) return;
    state.hoveredTraitId = tid;
    showTraitTooltip(tid, traitEl.dataset.traitCount || 0, traitEl.dataset.traitBp || "", traitEl);
    const expandBody = traitEl.closest(".ta-expand-body");
    if (expandBody) {
      applyTraitUnitHighlight(expandBody, tid);
      return;
    }
    const scope = getTraitHighlightScope(traitEl);
    applyTraitUnitHighlight(scope, tid);
    if (state.activeRoute === "builder") {
      applyTraitUnitHighlight(dom.panels.panelCatalog, tid);
      applyTraitUnitHighlight(dom.panels.panelBoard, tid);
    }
  });

  document.addEventListener("mouseout", (e) => {
    const traitEl = e.target.closest("[data-trait-id]");
    if (!traitEl || traitEl.contains(e.relatedTarget)) return;
    if (dom.traitTooltip && e.relatedTarget && dom.traitTooltip.contains(e.relatedTarget)) return;
    state.hoveredTraitId = null;
    hideTraitTooltip(false);
    const expandBody = traitEl.closest(".ta-expand-body");
    if (expandBody) {
      const cid = traitEl.dataset.expandTraitComp || expandBody.dataset.expandBodyComp;
      const rowState = cid ? state.tierExpandBoardState.get(cid) : null;
      applyTraitUnitHighlight(expandBody, rowState?.lockedTraitId || null);
      return;
    }
    const scope = getTraitHighlightScope(traitEl);
    applyTraitUnitHighlight(scope, state.lockedTraitId);
    if (state.activeRoute === "builder") {
      applyTraitUnitHighlight(dom.panels.panelCatalog, state.lockedTraitId);
      applyTraitUnitHighlight(dom.panels.panelBoard, state.lockedTraitId);
    }
  });

  document.addEventListener("click", (e) => {
    const pinBtn = e.target.closest("[data-pin-comp]");
    if (pinBtn) {
      e.preventDefault();
      pinComp(pinBtn.dataset.pinComp);
      return;
    }

    const augTrigger = e.target.closest("[data-open-augment-modal]");
    if (augTrigger) {
      e.preventDefault();
      openAugmentModal(augTrigger.dataset.openAugmentModal, augTrigger);
      return;
    }

    const modalTrigger = e.target.closest("[data-open-champ-modal]");
    if (modalTrigger && !modalTrigger.closest("#championGrid")) {
      e.preventDefault();
      openChampionModal(modalTrigger.dataset.openChampModal, modalTrigger);
      return;
    }

    const traitEl = e.target.closest("[data-trait-id]");
    if (traitEl && !traitEl.closest(".ta-expand-traits-bar")) {
      e.preventDefault();
      toggleTraitLock(traitEl.dataset.traitId, traitEl);
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (state.augmentModal.open) {
        closeAugmentModal();
        return;
      }
      if (state.champModal.open) {
        e.preventDefault();
        e.stopImmediatePropagation();
        closeChampionModal();
        return;
      }
      hideChampionTooltip();
      hideTraitTooltip(true);
      if (state.lockedTraitId) {
        toggleTraitLock(state.lockedTraitId, null);
      }
      if (state.selectedHex !== null) {
        state.selectedHex = null;
        renderHexBoard();
      }
      return;
    }

    if (e.key === "Enter" || e.key === " ") {
      const targetTag = e.target?.tagName;
      if (targetTag === "BUTTON" || targetTag === "A" || targetTag === "INPUT" || targetTag === "TEXTAREA" || targetTag === "SELECT") {
        return;
      }
      const augTrigger = e.target.closest?.("[data-open-augment-modal]");
      if (augTrigger) {
        e.preventDefault();
        openAugmentModal(augTrigger.dataset.openAugmentModal, augTrigger);
        return;
      }
      const champTrigger = e.target.closest?.("[data-open-champ-modal]");
      if (champTrigger && !champTrigger.closest("#championGrid") && !champTrigger.closest("#tierListContainer") && !champTrigger.closest("#compDetailContent")) {
        e.preventDefault();
        openChampionModal(champTrigger.dataset.openChampModal, champTrigger);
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
    br: "BR1",
    lan: "LA1",
    las: "LA2",
    tr: "TR1",
    ru: "RU1",
    me: "ME1",
  };
  const STATIC_MT_TO_REGION = Object.fromEntries(
    Object.entries(STATIC_REGION_TO_MT).map(([k, v]) => [v.toLowerCase(), k])
  );
  const STATIC_DEFAULT_TAGS = {
    vn: ["VN2", "VN", "0000"],
    sg: ["SG2", "SG", "SEA"],
    tw: ["TW2", "TW"],
    kr: ["KR1", "KR"],
    na: ["NA1", "NA"],
    euw: ["EUW", "EUW1"],
    eune: ["EUNE", "EUN1"],
    jp: ["JP1", "JP"],
    oce: ["OCE", "OC1"],
  };
  const PLAYER_QUEUE_LABELS = {
    1100: "Xếp hạng",
    1160: "Cặp Đôi",
    1130: "Siêu Tốc",
    1090: "Đấu Thường",
  };
  const TIER_VI_MAP = {
    IRON: "Sắt",
    BRONZE: "Đồng",
    SILVER: "Bạc",
    GOLD: "Vàng",
    PLATINUM: "Bạch Kim",
    EMERALD: "Lục Bảo",
    DIAMOND: "Kim Cương",
    MASTER: "Cao Thủ",
    GRANDMASTER: "Đại Cao Thủ",
    CHALLENGER: "Thách Đấu",
  };
  const TANK_ITEM_HINTS = [
    "warmog", "gargoyle", "bramble", "dragonclaw", "sunfire", "redemption",
    "protectorsvow", "steadfast", "evenshroud", "ionic", "crownguard", "adaptivehelm",
    "giáp", "thú tượng", "nỏ sét", "vuốt rồng", "dây chuyền",
  ];

  function isSupportedRegionClient(region) {
    const r = String(region || "").trim().toLowerCase();
    return Boolean(r && STATIC_REGION_TO_MT[r]);
  }

  function normalizeSupportedRegionClient(region) {
    const raw = String(region || "").trim().toLowerCase();
    if (!raw) return "";
    if (STATIC_MT_TO_REGION[raw]) return STATIC_MT_TO_REGION[raw];
    if (STATIC_REGION_TO_MT[raw]) return raw;
    return "";
  }

  function setRegionSelectValue(selectEl, region) {
    if (!selectEl) return;
    const raw = String(region || "").trim().toLowerCase();
    const target = raw === "auto" ? "auto" : normalizeSupportedRegionClient(raw) || "vn";
    const opts = Array.from(selectEl.options || []);
    if (opts.some((o) => o.value === target)) {
      selectEl.value = target;
      return;
    }
    if (isSupportedRegionClient(target)) {
      const opt = document.createElement("option");
      opt.value = target;
      opt.textContent = target.toUpperCase();
      selectEl.appendChild(opt);
      selectEl.value = target;
      return;
    }
    selectEl.value = opts.some((o) => o.value === "auto") ? "auto" : opts[0]?.value || "vn";
  }

  function setPlayerRegionSelects(region) {
    setRegionSelectValue(dom.playerRegion, region);
    setRegionSelectValue(dom.playerPageRegion, region);
  }

  function profileIconUrlClient(iconId) {
    const id = Number(iconId) > 0 ? Number(iconId) : 29;
    return `https://cdn.metatft.com/file/metatft/profileicons/profileicon${id}.png`;
  }

  function getProfileAvatarIcons(iconId, declaredUrl = "") {
    const id = Number(iconId) > 0 ? Number(iconId) : 29;
    const primaryCdn = profileIconUrlClient(id);
    const defaultCdn = profileIconUrlClient(29);
    const ddVer = String(state.syncMeta?.ddragonVersion || "").trim();
    const ddragonUrl = ddVer
      ? `https://ddragon.leagueoflegends.com/cdn/${encodeURIComponent(ddVer)}/img/profileicon/${id}.png`
      : "";
    const cleanDeclared = typeof declaredUrl === "string" && isTrustedCdnUrl(declaredUrl) ? declaredUrl.trim() : "";
    const isDdragonDeclared = cleanDeclared.includes("ddragon.leagueoflegends.com/cdn/");
    const src = cleanDeclared && !isDdragonDeclared ? cleanDeclared : primaryCdn;
    const onlineSrc = ddragonUrl && ddragonUrl !== src ? ddragonUrl : defaultCdn !== src ? defaultCdn : "";
    const altOnlineSrc = defaultCdn !== src && defaultCdn !== onlineSrc ? defaultCdn : "";
    return { src, onlineSrc, altOnlineSrc };
  }

  function rankIconUrlClient(tier) {
    const t = String(tier || "").trim().toLowerCase();
    return t ? `https://cdn.metatft.com/file/metatft/ranks/${encodeURIComponent(t)}.png` : "";
  }

  function formatCompactTimeAgoClient(isoText) {
    if (!isoText) return "";
    const dt = new Date(isoText);
    if (Number.isNaN(dt.getTime())) return "";
    const diffSec = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
    if (diffSec < 60) return "mới";
    const mins = Math.floor(diffSec / 60);
    if (mins < 60) return `${mins}p`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours}g`;
    const days = Math.floor(hours / 24);
    return `${days}ng`;
  }

  function formatTftRoundClient(lastRound) {
    const r = Math.round(Number(lastRound) || 0);
    if (r <= 0) return "—";
    if (r <= 4) return `1-${r}`;
    const rem = r - 4;
    const stage = 2 + Math.floor((rem - 1) / 7);
    const sub = ((rem - 1) % 7) + 1;
    return `${stage}-${sub}`;
  }

  function scoreToRadarGradeClient(score) {
    const s = Number(score) || 0;
    if (s >= 92) return "S++";
    if (s >= 85) return "S+";
    if (s >= 78) return "S";
    if (s >= 68) return "A";
    if (s >= 56) return "B";
    if (s >= 44) return "C";
    return "D";
  }

  function parseRiotIdClient(raw) {
    const cleaned = String(raw || "").trim();
    if (!cleaned) {
      throw new Error("Vui lòng nhập tên người chơi (ví dụ: RF N6M#139 hoặc Iplay2134).");
    }
    if (cleaned.includes("#")) {
      const parts = cleaned.split("#");
      if (parts.length !== 2) {
        throw new Error("Riot ID chỉ được chứa duy nhất một dấu '#'.");
      }
      const name = parts[0].trim();
      const tag = parts[1].trim();
      if (!name || name.length > 32 || !tag || tag.length > 10 || /\s/.test(tag)) {
        throw new Error("Riot ID không hợp lệ (ví dụ: RF N6M#139 hoặc Iplay2134).");
      }
      return { name, tag };
    }
    if (cleaned.length > 32) {
      throw new Error("Tên người chơi quá dài (tối đa 32 ký tự).");
    }
    return { name: cleaned, tag: "" };
  }

  function mapAndSortSearchCandidates(rows, query, region, limit = 8) {
    const qBase = String(query || "").trim().toLowerCase().split("#")[0].trim();
    const normReg = String(region || "vn").trim().toLowerCase();
    const seen = new Set();
    const items = [];
    for (const row of rows || []) {
      if (!row || typeof row !== "object") continue;
      const rawId = String(row.riot_id || "").trim();
      if (!rawId.includes("#")) continue;
      const [gNameRaw, gTagRaw] = rawId.split("#", 2);
      const gName = (gNameRaw || "").trim();
      const gTag = (gTagRaw || "").trim();
      if (!gName || !gTag) continue;
      const candReg = normalizeSupportedRegionClient(row.region);
      if (!candReg || !isSupportedRegionClient(candReg)) continue;
      const dedup = `${candReg}:${gName.toLowerCase()}#${gTag.toLowerCase()}`;
      if (seen.has(dedup)) continue;
      seen.add(dedup);
      const iconId = Number(row.profile_icon_id) || 29;
      const games = Number(row.rating_num_played ?? row.games) || 0;
      const ratingNum = Number(row.rating_numeric) || 0;
      const cand = {
        riot_id: `${gName}#${gTag}`,
        game_name: gName,
        tag_line: gTag,
        region: candReg,
        profile_icon_id: iconId,
        profile_icon_url: row.profile_icon_url || profileIconUrlClient(iconId),
        summoner_level: Number(row.summoner_level) || 1,
        rating: String(row.rating || ""),
        rating_numeric: ratingNum,
        games,
      };
      const exactName = gName.toLowerCase() === qBase ? 0 : 1;
      const sameReg = normReg === "auto" || candReg === normReg ? 0 : 1;
      const prefixName = gName.toLowerCase().startsWith(qBase) ? 0 : 1;
      items.push({
        cand,
        k0: exactName === 0 && sameReg === 0 ? 0 : 1,
        k1: exactName,
        k2: sameReg,
        k3: prefixName,
        k4: -games,
        k5: -ratingNum,
      });
    }
    items.sort((a, b) => a.k0 - b.k0 || a.k1 - b.k1 || a.k2 - b.k2 || a.k3 - b.k3 || a.k4 - b.k4 || a.k5 - b.k5);
    return items.slice(0, limit).map((x) => x.cand);
  }

  async function searchPlayersClient(query, region = "vn", limit = 8) {
    const q = String(query || "").trim();
    if (!q) return [];
    if (!state.staticMode) {
      try {
        const params = new URLSearchParams({ q, region, limit: String(limit) });
        const data = await fetchJson(`/api/player/search?${params.toString()}`);
        if (Array.isArray(data)) {
          return data.filter((c) => c && isSupportedRegionClient(c.region));
        }
      } catch {
        // Fallback to direct public search index below
      }
    }
    try {
      const resp = await fetch(`https://api.metatft.com/public/search/${encodeURIComponent(q)}`);
      if (!resp.ok) return [];
      const payload = await resp.json();
      return mapAndSortSearchCandidates(payload?.data || [], q, region, limit);
    } catch {
      return [];
    }
  }

  async function fetchStaticPlayerFromMetaTFT(name, tag, region, forceRefresh = false) {
    let targetName = name;
    let targetTag = tag;
    let targetRegion = region;
    let searchAlts = [];
    const regionsToTry = region === "auto" ? ["vn", "sg", "kr", "na", "euw", "tw", "jp", "oce"] : [region];

    if (!targetTag) {
      const candidates = await searchPlayersClient(name, region, 8);
      if (candidates.length) {
        const primary = candidates[0];
        targetName = primary.game_name;
        targetTag = primary.tag_line;
        targetRegion = STATIC_REGION_TO_MT[primary.region] ? primary.region : regionsToTry[0];
        searchAlts = candidates.slice(1, 7);
      }
    }

    const attempts = [];
    if (targetTag) {
      const regs = targetRegion === "auto" ? regionsToTry : [targetRegion, ...regionsToTry.filter((r) => r !== targetRegion)];
      for (const r of regs) attempts.push({ reg: r, n: targetName, t: targetTag });
    } else {
      for (const r of regionsToTry.slice(0, 3)) {
        for (const defTag of STATIC_DEFAULT_TAGS[r] || ["VN2"]) {
          attempts.push({ reg: r, n: targetName, t: defTag });
        }
      }
    }

    for (const att of attempts) {
      const server = STATIC_REGION_TO_MT[att.reg] || "VN2";
      const qName = encodeURIComponent(att.n);
      const qTag = encodeURIComponent(att.t);
      const lookupUrl = `https://api.metatft.com/public/profile/lookup_by_riotid/${server}/${qName}/${qTag}?source=full_profile&tft_set=TFTSet19`;
      const refreshUrl = `https://api.metatft.com/public/profile/refresh_by_riotid/${server}/${qName}/${qTag}`;
      if (forceRefresh) {
        await fetch(refreshUrl).catch(() => null);
        await new Promise((res) => setTimeout(res, 1100));
      }
      for (let retry = 0; retry < 2; retry += 1) {
        const resp = await fetch(lookupUrl);
        if (resp.ok) {
          const data = await resp.json();
          if (data && data.summoner) {
            return buildStaticPlayerAnalysis(data, att.reg, att.n, att.t, searchAlts);
          }
        }
        if (resp.status === 404 && retry === 0 && targetTag) {
          await fetch(refreshUrl).catch(() => null);
          await new Promise((res) => setTimeout(res, 1300));
          continue;
        }
        break;
      }
    }
    throw new Error(
      targetTag
        ? `Không tìm thấy tài khoản '${targetName}#${targetTag}'.`
        : `Không tìm thấy tài khoản '${name}' ở khu vực '${region.toUpperCase()}'. Hãy thử chọn 'Tự động' hoặc thêm #Tag.`
    );
  }

  function buildFlexPivotBranchesClient() {
    const comps = (state.baseComps || []).slice().sort((a, b) => (a.avg_placement || 4.8) - (b.avg_placement || 4.8));
    const apHints = ["shojin", "bluebuff", "jeweled", "rabadon", "morello", "archangel", "nashor", "voidstaff"];
    const adHints = ["infinity", "lastwhisper", "guinsoo", "deathblade", "giant", "bloodthirster", "kraken", "redbuff", "runaan"];

    function scoreBranch(comp, hints) {
      let hits = 0;
      for (const items of Object.values(comp.core_items || {})) {
        for (const it of items || []) {
          const low = String(it || "").toLowerCase();
          if (hints.some((h) => low.includes(h))) hits += 1;
        }
      }
      return hits;
    }

    const apComp = comps.find((c) => scoreBranch(c, apHints) >= 2) || comps[0] || null;
    const adComp = comps.find((c) => c !== apComp && scoreBranch(c, adHints) >= 2) || comps[1] || comps[0] || null;
    const embComp = comps.find((c) => c !== apComp && c !== adComp && (c.tier === "S+" || c.tier === "S")) || comps[2] || comps[0] || null;

    function packBranch(key, title, triggerLabel, openerIds, targetComp, howToPivot, routeLink = "") {
      const openerItems = openerIds.map((id) => {
        const it = resolveItem(id);
        return {
          id: it ? it.id : id,
          name: it ? itemDisplayName(it) : id,
          icon_url: it ? it.icon_url : "",
          online_icon_url: it ? it.online_icon_url || "" : buildMetaTftCdnUrl("items", id),
        };
      });
      const units = targetComp
        ? (targetComp.champions || []).slice(0, 6).map((cid) => {
            const ch = resolveChamp(cid);
            return {
              id: ch ? ch.id : cid,
              name: ch ? champDisplayName(ch) : cid,
              cost: ch ? ch.cost : 3,
              icon_url: ch ? ch.icon_url : "",
              online_icon_url: ch ? ch.online_icon_url || "" : buildMetaTftCdnUrl("champions", cid),
            };
          })
        : [];
      return {
        key,
        title,
        trigger_label: triggerLabel,
        opener_items: openerItems,
        target_comp_id: targetComp ? targetComp.id : "",
        target_comp_name: targetComp ? targetComp.name : "Đội hình Meta",
        target_comp_tier: targetComp ? targetComp.tier : "S",
        target_units: units,
        how_to_pivot: howToPivot,
        route_link: routeLink,
      };
    }

    return [
      packBranch(
        "ap",
        "Nhánh Phép Thuật (AP Opener)",
        "Mở đầu ra Nước Mắt / Gậy Quá Khổ / Đai Máu",
        ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
        apComp,
        "Ghép sớm Bùa Xanh, Quỷ Thư Morello hoặc Găng Bảo Thạch (nhóm S-tier Mùa 19) cho tướng phép 2★ giữ đồ ở Stage 2–3, tích 50 vàng lên cấp 8 vòng 4-2 rồi xoay sang chủ lực chính."
      ),
      packBranch(
        "ad",
        "Nhánh Vật Lý / Tốc Đánh (AD Opener)",
        "Mở đầu ra Cung / Kiếm BF / Găng Đấu Tập",
        ["DA_GuinsoosRageblade", "DA_InfinityEdge", "DA_LastWhisper"],
        adComp,
        "Ghép sớm Cuồng Đao hoặc Vô Cực cho xạ thủ/đấu sĩ 2★ giữ máu. Nếu bị tranh bài ở vòng 4-1, xoay ngay sang chủ lực AD 4–5 vàng còn trống."
      ),
      packBranch(
        "emblem",
        "Nhánh Có Ấn Tộc/Hệ (Thuần Hệ)",
        "Nhặt Ấn từ Lõi hoặc Xẻng / Chảo Vàng",
        ["DA_Component_Spatula", "DA_Component_FryingPan", "DA_KDA19_Emblem"],
        embComp,
        "Khi có Ấn mạnh ở 2-1 hoặc 3-2, không cần ép flex nhiều hệ — ưu tiên đánh thẳng mốc cao thuần tộc/hệ tối ưu nhất trong mục Ấn Tộc/Hệ.",
        "/emblems"
      ),
    ];
  }

  function buildStaticPlayerAnalysis(mtData, region, fallbackName, fallbackTag, searchAlts = []) {
    const summoner = mtData.summoner || {};
    const riotIdRaw = String(summoner.riot_id || `${fallbackName}#${fallbackTag}`);
    const [gName, gTag] = riotIdRaw.includes("#") ? riotIdRaw.split("#", 2) : [fallbackName, fallbackTag];
    const ranked = mtData.ranked || {};
    const seasonStats = (mtData.ranked_season_stats && mtData.ranked_season_stats["1100"]) || {};
    const placementsRaw = Array.isArray(seasonStats.placements) && seasonStats.placements.length === 8 ? seasonStats.placements : [];
    const totalGamesSeason = Number(seasonStats.total || ranked.num_games || 0);
    const activePatch = getCurrentPatchLabel();

    const champPerf = new Map();
    const traitPerf = new Map();
    const traitMaxCount = new Map();
    const itemPerf = new Map();
    const carryPerf = new Map();
    const carryItemCounts = new Map();
    const compFreq = new Map();
    const compPlacements = new Map();
    const bisScores = [];
    let fullItemCarryGames = 0;
    let contestedGames = 0;

    const matches = (mtData.matches || [])
      .filter((m) => !m.tft_set || m.tft_set === "TFTSet19")
      .slice(0, 50)
      .map((m) => {
        const summary = m.summary || {};
        const placement = Number(m.placement || 8);
        let teamCost = 0;
        let starSum = 0;
        let maxItems = 0;
        const unitItemsById = new Map();
        const seenUnits = new Set();

        const units = (summary.units || []).map((u) => {
          const champ = resolveChamp(u.character_id);
          const cid = champ ? champ.id : u.character_id;
          const ccost = champ ? Number(champ.cost || 1) : 1;
          const star = Math.min(3, Math.max(1, Number(u.tier || 1)));
          teamCost += ccost * (star === 1 ? 1 : star === 2 ? 3 : 9);
          starSum += star;

          const itemIds = [];
          const itemNames = [];
          const itemIcons = [];
          const itemOnlineIcons = [];
          for (const rawIt of u.itemNames || []) {
            const it = resolveItem(rawIt);
            const iid = it ? it.id : rawIt;
            itemIds.push(iid);
            itemNames.push(it ? itemDisplayName(it) : rawIt);
            itemIcons.push(it ? it.icon_url : "");
            itemOnlineIcons.push(it ? it.online_icon_url || "" : buildMetaTftCdnUrl("items", rawIt));
            if (it) {
              if (!itemPerf.has(it.id)) itemPerf.set(it.id, []);
              itemPerf.get(it.id).push(placement);
            }
          }
          if (!seenUnits.has(cid)) {
            seenUnits.add(cid);
            if (!champPerf.has(cid)) champPerf.set(cid, []);
            champPerf.get(cid).push(placement);
          }
          if (itemIds.length) {
            unitItemsById.set(cid, itemIds);
            if (itemIds.length > maxItems) maxItems = itemIds.length;
            if (itemIds.length >= 2) {
              if (!carryPerf.has(cid)) carryPerf.set(cid, []);
              carryPerf.get(cid).push(placement);
              if (!carryItemCounts.has(cid)) carryItemCounts.set(cid, new Map());
              const cMap = carryItemCounts.get(cid);
              for (const iid of itemIds) cMap.set(iid, (cMap.get(iid) || 0) + 1);
            }
          }
          return {
            id: cid,
            name: champ ? champDisplayName(champ) : u.character_id,
            cost: ccost,
            star,
            icon_url: champ ? champ.icon_url : "",
            online_icon_url: champ ? champ.online_icon_url || "" : buildMetaTftCdnUrl("champions", u.character_id),
            items: itemIds,
            item_names: itemNames,
            item_icons: itemIcons,
            item_online_icons: itemOnlineIcons,
          };
        });

        if (maxItems >= 3) fullItemCarryGames += 1;
        const avgStar = units.length ? Math.round((starSum / units.length) * 100) / 100 : 1.0;

        // Compute active traits from fielded units
        const traitCounts = new Map();
        for (const uid of seenUnits) {
          const ch = resolveChamp(uid);
          for (const tid of ch?.traits || []) {
            traitCounts.set(tid, (traitCounts.get(tid) || 0) + 1);
          }
        }
        const traitsOut = [];
        for (const [tid, cnt] of traitCounts.entries()) {
          const tr = resolveTrait(tid);
          const bps = Array.isArray(tr?.breakpoints) ? tr.breakpoints : [];
          let activeBp = null;
          for (const bp of bps) {
            if (cnt >= bp) activeBp = bp;
          }
          if (activeBp != null) {
            const style = bps.length && activeBp >= bps[bps.length - 1] ? 3 : 2;
            traitsOut.push({
              id: tr ? tr.id : tid,
              name: tr ? traitDisplayName(tr) : tid,
              count: cnt,
              style,
              icon_url: tr ? tr.icon_url : "",
              online_icon_url: tr ? tr.online_icon_url || "" : buildMetaTftCdnUrl("traits", tid),
            });
            if (!traitPerf.has(tid)) traitPerf.set(tid, []);
            traitPerf.get(tid).push(placement);
            traitMaxCount.set(tid, Math.max(traitMaxCount.get(tid) || 0, activeBp));
          }
        }
        traitsOut.sort((a, b) => b.style - a.style || b.count - a.count);

        // Match closest meta comp + BIS alignment
        let matchedComp = null;
        let bestScore = 0;
        for (const c of state.baseComps || []) {
          const cSet = new Set((c.champions || []).map((cid) => resolveChamp(cid)?.id || cid));
          if (!cSet.size) continue;
          let hits = 0;
          for (const id of seenUnits) if (cSet.has(id)) hits += 1;
          const jaccard = hits / new Set([...seenUnits, ...cSet]).size;
          let coreHits = 0;
          for (const cid of Object.keys(c.core_items || {})) if (seenUnits.has(cid)) coreHits += 1;
          const sc = jaccard + 0.08 * coreHits;
          if (sc > bestScore) {
            bestScore = sc;
            matchedComp = c;
          }
        }
        let bisAlign = null;
        if (matchedComp && bestScore >= 0.35) {
          compFreq.set(matchedComp.id, (compFreq.get(matchedComp.id) || 0) + 1);
          if (!compPlacements.has(matchedComp.id)) compPlacements.set(matchedComp.id, []);
          compPlacements.get(matchedComp.id).push(placement);
          if ((matchedComp.pick_rate || 0) >= 0.45 || matchedComp.tier === "S+" || matchedComp.tier === "S") {
            contestedGames += 1;
          }
          let totItems = 0;
          let matchedItems = 0;
          for (const [cid, recItems] of Object.entries(matchedComp.core_items || {})) {
            const pItems = unitItemsById.get(cid);
            if (!pItems || !pItems.length) continue;
            const recSet = new Set((recItems || []).map((r) => resolveItem(r)?.id || r));
            for (const pi of pItems) {
              totItems += 1;
              if (recSet.has(pi)) matchedItems += 1;
            }
          }
          if (totItems > 0) {
            bisAlign = Math.round((matchedItems / totItems) * 1000) / 10;
            bisScores.push(bisAlign);
          }
        } else {
          matchedComp = null;
        }

        const rawAugs = (summary.augments || []).map((a) => String(a)).filter(Boolean);
        const qId = Number(m.queue_id) || 1100;
        const lastRound = Number(summary.last_round || 0);
        return {
          id: m.riot_match_id || String(m.match_timestamp || ""),
          played_at: m.match_timestamp ? new Date(m.match_timestamp).toISOString() : "",
          placement,
          level: Number(summary.level || 7),
          last_round: lastRound,
          round_label: formatTftRoundClient(lastRound),
          gold_left: 0,
          damage_dealt: Number(summary.total_damage_to_players || 0),
          players_eliminated: Number(summary.players_eliminated || 0),
          duration_seconds: Math.round(Number(m.game_duration || summary.time_eliminated || 0)),
          queue_id: qId,
          queue_name: PLAYER_QUEUE_LABELS[qId] || "Xếp hạng",
          patch: m.patch || activePatch,
          team_cost: teamCost,
          avg_star: avgStar,
          player_rating: String(summary.player_rating || ""),
          player_rating_numeric: summary.player_rating_numeric != null ? Number(summary.player_rating_numeric) : null,
          lobby_avg_rating: localizeRatingTextClient(m.avg_rating || ""),
          match_data_shard: (String(m.match_data_url || "").match(/matches(\d*)\./) || [])[1] || "",
          matched_comp_id: matchedComp ? matchedComp.id : null,
          matched_comp_name: matchedComp ? matchedComp.name : null,
          bis_alignment: bisAlign,
          units,
          traits: traitsOut.slice(0, 6),
          augments: rawAugs.map((a) => augmentDisplayName(a)),
          augment_ids: rawAugs,
        };
      });

    let totalGames = totalGamesSeason;
    let placements = placementsRaw.slice();
    if (totalGames === 0 && matches.length) {
      totalGames = matches.length;
      placements = [0, 0, 0, 0, 0, 0, 0, 0];
      for (const m of matches) placements[Math.min(7, Math.max(0, m.placement - 1))] += 1;
    }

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

    const nRecent = matches.length;
    const avgLevel = nRecent ? Math.round((matches.reduce((s, m) => s + m.level, 0) / nRecent) * 100) / 100 : 0;
    const avgBis = bisScores.length ? Math.round((bisScores.reduce((a, b) => a + b, 0) / bisScores.length) * 10) / 10 : 0;
    const validDmgs = matches.map((m) => m.damage_dealt).filter((v) => v > 0);
    const avgDamage = validDmgs.length ? Math.round((validDmgs.reduce((a, b) => a + b, 0) / validDmgs.length) * 10) / 10 : 0;
    const validRnds = matches.map((m) => m.last_round).filter((v) => v > 0);
    const avgLastRound = validRnds.length ? Math.round((validRnds.reduce((a, b) => a + b, 0) / validRnds.length) * 10) / 10 : 0;
    const avgEliminatedRound = avgLastRound > 0 ? formatTftRoundClient(avgLastRound) : "—";
    const avgStarLevel = nRecent ? Math.round((matches.reduce((s, m) => s + m.avg_star, 0) / nRecent) * 100) / 100 : 0;
    const validCosts = matches.map((m) => m.team_cost).filter((v) => v > 0);
    const avgTeamCost = validCosts.length ? Math.round((validCosts.reduce((a, b) => a + b, 0) / validCosts.length) * 10) / 10 : 0;
    const contestedRate = nRecent ? Math.round((contestedGames / nRecent) * 1000) / 10 : 0;

    // Rating history aligned with ranked placements
    const ratingHistory = (mtData.ranked_rating_changes || [])
      .filter((rc) => rc && (!rc.tft_set_name || rc.tft_set_name === "TFTSet19") && rc.rating_numeric != null)
      .map((rc) => ({
        timestamp: rc.created_timestamp || "",
        num_games: Number(rc.num_games) || 0,
        rating_text: String(rc.rating_text || ""),
        rating_numeric: Number(rc.rating_numeric) || 0,
        queue_id: Number(rc.queue_id) || 1100,
        placement: null,
      }))
      .sort((a, b) => a.num_games - b.num_games || String(a.timestamp).localeCompare(String(b.timestamp)))
      .slice(-50);

    const rankedAsc = matches.slice().reverse().filter((m) => m.queue_id === 1100);
    if (ratingHistory.length && rankedAsc.length) {
      const offset = Math.max(0, ratingHistory.length - rankedAsc.length);
      rankedAsc.forEach((rm, idx) => {
        const pIdx = offset + idx;
        if (pIdx >= 0 && pIdx < ratingHistory.length) ratingHistory[pIdx].placement = rm.placement;
      });
    }
    const recent20LpDelta =
      ratingHistory.length >= 2
        ? ratingHistory[ratingHistory.length - 1].rating_numeric -
          ratingHistory[Math.max(0, ratingHistory.length - 20)].rating_numeric
        : null;

    const srObj = mtData.server_rank || {};
    const serverRank = srObj.rank ? Number(srObj.rank) : null;
    const serverTotal = srObj.total ? Number(srObj.total) : null;
    const serverPercentile =
      serverRank && serverTotal > 0 ? Math.round(Math.min(99.9, Math.max(0.01, (serverRank / serverTotal) * 100)) * 10) / 10 : null;

    function buildMpEntry(id, name, kind, iconUrl, onlineUrl, plList, cost = 1, topTier = null) {
      const g = plList.length;
      return {
        id,
        name,
        kind,
        cost,
        icon_url: iconUrl || "",
        online_icon_url: onlineUrl || "",
        games: g,
        avg_placement: g ? Math.round((plList.reduce((a, b) => a + b, 0) / g) * 100) / 100 : 4.5,
        top4_rate: g ? Math.round((plList.filter((p) => p <= 4).length / g) * 1000) / 10 : 0,
        win_rate: g ? Math.round((plList.filter((p) => p === 1).length / g) * 1000) / 10 : 0,
        top_tier_count: topTier,
      };
    }

    const mpChamps = Array.from(champPerf.entries())
      .sort((a, b) => b[1].length - a[1].length || a[1].reduce((x, y) => x + y, 0) / a[1].length - b[1].reduce((x, y) => x + y, 0) / b[1].length)
      .slice(0, 7)
      .map(([cid, pl]) => {
        const ch = resolveChamp(cid);
        return buildMpEntry(cid, ch ? champDisplayName(ch) : cid, "champion", ch?.icon_url, ch?.online_icon_url, pl, ch?.cost || 1);
      });
    const mpTraits = Array.from(traitPerf.entries())
      .sort((a, b) => b[1].length - a[1].length || a[1].reduce((x, y) => x + y, 0) / a[1].length - b[1].reduce((x, y) => x + y, 0) / b[1].length)
      .slice(0, 6)
      .map(([tid, pl]) => {
        const tr = resolveTrait(tid);
        return buildMpEntry(tid, tr ? traitDisplayName(tr) : tid, "trait", tr?.icon_url, tr?.online_icon_url, pl, 1, traitMaxCount.get(tid) || null);
      });
    const mpItems = Array.from(itemPerf.entries())
      .sort((a, b) => b[1].length - a[1].length || a[1].reduce((x, y) => x + y, 0) / a[1].length - b[1].reduce((x, y) => x + y, 0) / b[1].length)
      .slice(0, 6)
      .map(([iid, pl]) => {
        const it = resolveItem(iid);
        return buildMpEntry(iid, it ? itemDisplayName(it) : iid, "item", it?.icon_url, it?.online_icon_url, pl);
      });

    function isOffensiveCarry(cid) {
      const cMap = carryItemCounts.get(cid);
      if (!cMap) return false;
      let off = 0;
      let tot = 0;
      for (const [iid, cnt] of cMap.entries()) {
        const it = resolveItem(iid);
        const txt = `${iid} ${it ? itemDisplayName(it) : ""}`.toLowerCase();
        tot += cnt;
        if (!TANK_ITEM_HINTS.some((h) => txt.includes(h))) off += cnt;
      }
      return tot > 0 && off / tot >= 0.45;
    }

    let topCarry = mpChamps[0] || null;
    if (carryPerf.size) {
      const offCarries = Array.from(carryPerf.entries()).filter(([cid]) => isOffensiveCarry(cid));
      const pool = offCarries.length ? offCarries : Array.from(carryPerf.entries());
      pool.sort((a, b) => b[1].length - a[1].length || a[1].reduce((x, y) => x + y, 0) / a[1].length - b[1].reduce((x, y) => x + y, 0) / b[1].length);
      const [tcId, tcPl] = pool[0];
      const ch = resolveChamp(tcId);
      topCarry = buildMpEntry(tcId, ch ? champDisplayName(ch) : tcId, "champion", ch?.icon_url, ch?.online_icon_url, tcPl, ch?.cost || 4);
    }

    const ranks = [];
    if (ranked.rating_text || totalGames > 0) {
      const rm = String(ranked.rating_text || "")
        .trim()
        .toUpperCase()
        .match(/^([A-Z]+)(?:\s+(IV|III|II|I)(?=\s|$))?(?:\s+(-?\d+)\s*LP)?/);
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
        rank_position: serverRank,
        peak_rating: ranked.peak_rating || null,
      });
    }

    const isFresh = totalGames === 0 && !matches.length;
    const distinctComps = compFreq.size;
    const metaMatchPct = nRecent ? (matches.filter((m) => m.matched_comp_id).length / nRecent) * 100 : 50;
    const fullItemRate = nRecent ? (fullItemCarryGames / nRecent) * 100 : 50;
    const compScore = isFresh ? 55 : Math.round(Math.min(98, Math.max(22, metaMatchPct * 0.55 + Math.max(0, (5.5 - avgPlace) * 18) + (top4Rate - 45) * 0.45)) * 10) / 10;
    const econScore = isFresh
      ? 55
      : Math.round(
          Math.min(
            98,
            Math.max(
              22,
              Math.max(0, Math.min(42, (avgLevel - 6.2) * 19)) +
                (avgTeamCost > 0 ? Math.max(0, Math.min(38, (avgTeamCost - 38) * 0.72)) : 24) +
                (avgLastRound > 0 ? Math.max(0, Math.min(20, (avgLastRound - 22) * 1.8)) : 12)
            )
          ) * 10
        ) / 10;
    const flexScore = isFresh
      ? 55
      : Math.round(
          Math.min(
            98,
            Math.max(24, Math.min(60, distinctComps * 13) + Math.min(24, carryPerf.size * 3.5) + Math.max(0, (100 - contestedRate) * 0.22))
          ) * 10
        ) / 10;
    const execScore = isFresh
      ? 55
      : Math.round(
          Math.min(
            98,
            Math.max(20, Math.max(0, (6.0 - avgPlace) * 26) + (top4Rate - 45) * 0.65 + (winRate - 10) * 0.8 + Math.max(0, (avgStarLevel - 1.65) * 18))
          ) * 10
        ) / 10;
    const itemScore = isFresh
      ? 55
      : Math.round(Math.min(98, Math.max(25, (bisScores.length ? avgBis : 55) * 0.65 + fullItemRate * 0.35)) * 10) / 10;

    const radarAxes = [
      {
        key: "compositions",
        label: "Đội hình",
        label_en: "Compositions",
        score: compScore,
        grade: scoreToRadarGradeClient(compScore),
        current_metric: isFresh ? "0 trận Mùa 19" : `${Math.round(metaMatchPct)}% khớp Meta · ${distinctComps} bài`,
        benchmark: "Khớp Meta ≥70%",
        how_measured: "Đo tỷ lệ hoàn thiện khung đội hình meta chuẩn, kích đúng tộc/hệ chủ lực và chuyển hoá thành thứ hạng cao.",
        diagnosis: compScore >= 75 ? "Bạn chọn và hoàn thiện khung bài meta tốt, ít bị kẹt bài nửa vời." : "Một số trận khung bài chưa đủ mốc tộc/hệ chủ chốt.",
        action_plan: "Chốt hướng bài ở vòng 3-2 dựa trên mảnh đồ + tướng 2★, tránh đổi hướng đột ngột ở Stage 4 khi hết tiền.",
      },
      {
        key: "econ",
        label: "Kinh tế",
        label_en: "Econ",
        score: econScore,
        grade: scoreToRadarGradeClient(econScore),
        current_metric: isFresh ? "Chuẩn mốc 50g" : `Lv.${avgLevel.toFixed(2)} · Đội ${avgTeamCost.toFixed(1)}g · Vòng ${avgEliminatedRound}`,
        benchmark: "Cấp TB ≥8.0 · Đội ≥80g",
        how_measured: "Đo nhịp lên cấp (Cấp TB), tổng giá trị vàng đội hình cuối trận (1★/2★/3★) và vòng sống sót trung bình.",
        diagnosis: econScore >= 75 ? `Nhịp kinh tế tốt (Cấp TB ${avgLevel.toFixed(2)}, giá trị đội ${avgTeamCost.toFixed(1)} vàng).` : `Giá trị đội (${avgTeamCost.toFixed(1)}g) và cấp độ cuối trận còn thấp.`,
        action_plan: "Giữ kỷ luật 50 vàng ở Stage 3, chỉ roll nhẹ giữ máu ở 3-2 (Lv.6) rồi lên Lv.8 ở 4-2.",
      },
      {
        key: "flexibility",
        label: "Linh hoạt",
        label_en: "Flexibility",
        score: flexScore,
        grade: scoreToRadarGradeClient(flexScore),
        current_metric: isFresh ? "Chưa ghi nhận" : `${distinctComps} bài · ${carryPerf.size} chủ lực · Tranh ${Math.round(contestedRate)}%`,
        benchmark: "Xoay 3–6 bài · Tranh <60%",
        how_measured: "Đo độ đa dạng khung bài, số tướng chủ lực bạn biết cầm đồ và mức độ né các bài bị tranh nhiều trong lobby.",
        diagnosis:
          distinctComps >= 5
            ? `Bạn chơi rất linh hoạt (${distinctComps} khung bài khác nhau), dễ thích nghi theo mảnh đồ.`
            : distinctComps >= 3
              ? `Bể bài cân bằng (${distinctComps} khung bài tủ), tối ưu giữa thuần thục và xoay bài.`
              : `Đang đánh tập trung (${Math.max(1, distinctComps)} bài) — dễ bị hụt điểm nếu bị tranh tướng.`,
        action_plan: "Luôn cầm sẵn 1 bài Phép (AP) + 1 bài Vật Lý (AD) để xoay tự nhiên theo mảnh đồ Stage 2; khi nhặt Ấn hãy đánh thẳng thuần hệ.",
      },
      {
        key: "execution",
        label: "Vận hành",
        label_en: "Execution",
        score: execScore,
        grade: scoreToRadarGradeClient(execScore),
        current_metric: isFresh ? "Mục tiêu Top 4 ≥50%" : `Hạng TB ${avgPlace.toFixed(2)} · Top 4 ${top4Rate}% · ${avgStarLevel.toFixed(2)}★`,
        benchmark: "Hạng TB ≤4.30 · Top 4 ≥52%",
        how_measured: "Đo khả năng giữ máu và chuyển hoá sức mạnh đội hình thành Top 4, tỷ lệ chốt Top 1 và độ nâng sao trung bình.",
        diagnosis: execScore >= 72 ? `Vận hành ổn định với Top 4 ${top4Rate}% và hạng TB ${avgPlace.toFixed(2)}.` : `Hạng TB ${avgPlace.toFixed(2)} bị kéo xuống bởi các trận out-top sớm.`,
        action_plan: "Soi nhà đối thủ (Scout) từ vòng 4-5 để đặt Carry lệch góc sát thủ/khống chế và nâng 2★ hàng Tank trước.",
      },
      {
        key: "items",
        label: "Trang bị",
        label_en: "Items",
        score: itemScore,
        grade: scoreToRadarGradeClient(itemScore),
        current_metric: isFresh ? "Mục tiêu BIS ≥65%" : `Khớp BIS ${Math.round(avgBis)}% · Đủ 3 đồ ${Math.round(fullItemRate)}%`,
        benchmark: "BIS ≥65% · Đủ 3 đồ Carry",
        how_measured: "Đo độ khớp trang bị chuẩn (BIS) của chủ lực so với bài meta và tỷ lệ trận ghép đủ 3 món cho Carry chính.",
        diagnosis: itemScore >= 72 ? `Ghép đồ chuẩn xác (BIS ${Math.round(avgBis)}%, đủ 3 đồ ${Math.round(fullItemRate)}% số trận).` : `Độ khớp BIS còn thấp (${Math.round(avgBis)}%) khiến chủ lực thiếu sát thương cuối trận.`,
        action_plan: "Ghép sớm 1 đồ Tank + 1 đồ Carry đa dụng (Shojin/Cuồng Đao/Giáp Máu), vòng đi chợ Stage 3–4 lấy mảnh còn thiếu cho Carry.",
      },
    ];

    // Flex Profile (Archetype + Top Carry BIS + Pivot Branches + Best/Worst Match)
    const archetype = distinctComps >= 5 ? "flexible" : distinctComps >= 3 ? "balanced" : "one_trick";
    const archetypeLabel =
      archetype === "flexible"
        ? "Flex Linh Hoạt (Đa Khung Bài)"
        : archetype === "balanced"
          ? "Core Flex Cân Bằng (3–4 Bài Tủ)"
          : "Chuyên Sâu / One-Trick (1–2 Bài)";
    const archetypeSummary =
      archetype === "flexible"
        ? `Bạn xoay ${distinctComps} khung bài khác nhau trong ${nRecent} trận. Hãy giữ Top 3 bài có hạng TB tốt nhất làm bài chốt khi lobby mạnh.`
        : archetype === "balanced"
          ? `Bạn duy trì ${distinctComps} khung bài tủ — đây là điểm ngọt để leo rank ổn định nhất.`
          : `Bạn đang tập trung ${Math.max(1, distinctComps)} bài chính. Hãy học thêm 1 nhánh bài khác mảnh đồ (AP ↔ AD) để xoay ngay khi bị tranh.`;

    let topCarryBis = null;
    if (topCarry) {
      const pCounts = carryItemCounts.get(topCarry.id) || new Map();
      const playerBuilt = Array.from(pCounts.entries())
        .sort((a, b) => b[1] - a[1])
        .slice(0, 4)
        .map(([iid, count]) => {
          const it = resolveItem(iid);
          return {
            id: iid,
            name: it ? itemDisplayName(it) : iid,
            icon_url: it ? it.icon_url : "",
            online_icon_url: it ? it.online_icon_url || "" : buildMetaTftCdnUrl("items", iid),
            count,
          };
        });
      let metaBis = [];
      let bisCompName = "";
      for (const c of state.baseComps || []) {
        if (c.core_items && c.core_items[topCarry.id]) {
          bisCompName = c.name;
          metaBis = c.core_items[topCarry.id].slice(0, 3).map((rawId) => {
            const it = resolveItem(rawId);
            return {
              id: it ? it.id : rawId,
              name: it ? itemDisplayName(it) : rawId,
              icon_url: it ? it.icon_url : "",
              online_icon_url: it ? it.online_icon_url || "" : buildMetaTftCdnUrl("items", rawId),
            };
          });
          break;
        }
      }
      const kbBisEntry = resolveKbChampionBis(state.knowledgeBase, topCarry.id);
      const kbSynEntry = resolveKbChampSynergy(state.knowledgeBase, topCarry.id);
      const kbBisItems = (kbBisEntry?.items || kbSynEntry?.recommended_items || [])
        .map(normalizeKbItemRef)
        .filter((x) => x.id)
        .map((x) => ({ id: x.id, name: x.name, icon_url: x.icon_url, online_icon_url: x.online_icon_url }));
      const avoidSeen = new Set();
      const kbAvoidItems = [...(kbBisEntry?.avoid_items || []), ...(kbSynEntry?.avoid_items || [])]
        .map(normalizeKbItemRef)
        .filter((x) => {
          if (!x.id || avoidSeen.has(x.id)) return false;
          avoidSeen.add(x.id);
          return true;
        })
        .map((x) => ({ id: x.id, name: x.name, icon_url: x.icon_url, online_icon_url: x.online_icon_url }));
      const kbNote = [kbSynEntry?.mechanic, kbBisEntry?.note].filter(Boolean).join(" · ");
      if (!metaBis.length && kbBisItems.length) {
        metaBis = kbBisItems.slice(0, 3);
      }
      topCarryBis = {
        champion: topCarry,
        comp_name: bisCompName,
        player_items: playerBuilt,
        meta_bis_items: metaBis,
        kb_bis_items: kbBisItems,
        kb_avoid_items: kbAvoidItems,
        kb_note: kbNote,
      };
    }

    const bestMatch = matches.length
      ? matches.slice().sort((a, b) => a.placement - b.placement || b.team_cost - a.team_cost)[0]
      : null;
    const worstMatch = matches.length > 1
      ? matches.slice().sort((a, b) => b.placement - a.placement || a.team_cost - b.team_cost)[0]
      : null;

    const topCompsList = Array.from(compPlacements.entries())
      .sort((a, b) => b[1].length - a[1].length)
      .slice(0, 4)
      .map(([cid, pl]) => {
        const c = (state.baseComps || []).find((x) => x.id === cid);
        return {
          comp_id: cid,
          name: c ? c.name : cid,
          tier: c ? c.tier : "A",
          games: pl.length,
          avg_placement: Math.round((pl.reduce((x, y) => x + y, 0) / pl.length) * 100) / 100,
          top4_rate: Math.round((pl.filter((p) => p <= 4).length / pl.length) * 1000) / 10,
        };
      });

    const kbInsights = analyzePlayerWithKbClient(
      matches,
      { champions: mpChamps, traits: mpTraits, items: mpItems },
      topCarry,
      topCompsList,
      carryItemCounts
    );

    const flexProfile = {
      archetype,
      archetype_label: archetypeLabel,
      archetype_summary: archetypeSummary,
      flex_spectrum_pct: Math.min(96, Math.max(12, Math.round((distinctComps / 6) * 100))),
      distinct_comps: distinctComps,
      contested_rate: contestedRate,
      top_comps: topCompsList,
      top_carry_bis: topCarryBis,
      pivot_branches: buildFlexPivotBranchesClient(),
      level_timeline: [
        { stage: "2-1", target_lvl: 4, note: "Lên Lv.4 giữ chuỗi thắng, ghép 1 đồ đa dụng sớm" },
        { stage: "3-2", target_lvl: 6, note: "Lên Lv.6 ổn định hàng thủ 2★, giữ lợi tức 50 vàng" },
        { stage: "4-2", target_lvl: 8, note: "Xả vàng chốt Carry 4 vàng 2★ + Tank chính" },
        { stage: "5-1+", target_lvl: 9, note: "Lên Lv.9 kẹp tướng 5 vàng / kích mốc cuối" },
      ],
      best_match: bestMatch
        ? {
            placement: bestMatch.placement,
            level: bestMatch.level,
            round_label: bestMatch.round_label,
            team_cost: bestMatch.team_cost,
            comp_name: bestMatch.matched_comp_name || "Đội hình Flex",
            units: bestMatch.units.slice(0, 8),
          }
        : null,
      worst_match: worstMatch
        ? {
            placement: worstMatch.placement,
            level: worstMatch.level,
            round_label: worstMatch.round_label,
            team_cost: worstMatch.team_cost,
            comp_name: worstMatch.matched_comp_name || "Đội hình chưa hoàn thiện",
            units: worstMatch.units.slice(0, 8),
          }
        : null,
      kb_insights: kbInsights,
    };

    const starterComps = (state.baseComps || [])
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
            advice: "Ưu tiên ghép trang bị đa dụng bậc S (Quỷ Thư Morello, Bùa Xanh, Thú Tượng, Vương Miện) cho tướng 2 sao giữ hộ.",
          },
        ]
      : [
          {
            severity: top4Rate >= 52 ? "strength" : "warning",
            category: "Ổn định Top 4",
            title: top4Rate >= 52 ? "Khả năng giữ Top 4 rất ổn định" : "Cần cải thiện giữ máu Stage 3–4",
            metric: `Top 4 ${top4Rate}% · Hạng TB ${avgPlace}`,
            advice: top4Rate >= 52
              ? "Duy trì khả năng giữ máu và ưu tiên lên cấp 8/9 sớm để tăng tỷ lệ chốt Top 1."
              : "Roll nhẹ ở 3-2 (Lv.6) hoặc 4-1 (Lv.7) để có hàng Tank 2★ trước khi tích tiền lên cấp 8.",
          },
          {
            severity: avgBis >= 60 ? "strength" : "warning",
            category: "Trang bị BIS",
            title: avgBis >= 60 ? "Ghép đồ chuẩn cho chủ lực" : "Tối ưu lại trang bị chuẩn (BIS) cho Carry",
            metric: `Khớp BIS ${Math.round(avgBis)}%`,
            advice: "Ưu tiên ghép sớm đồ đa dụng bậc S (Quỷ Thư Morello, Bùa Xanh, Cung Xanh, Vương Miện) thay vì ghép đồ bậc C cho tướng phụ.",
          },
          {
            severity: distinctComps >= 3 ? "strength" : "info",
            category: "Xoay bài Flex",
            title: archetypeLabel,
            metric: `${distinctComps} bài · Độ tranh ${Math.round(contestedRate)}%`,
            advice: archetypeSummary,
          },
        ];

    if (kbInsights && kbInsights.item_audit) {
      const kbAlerts = [
        ...(kbInsights.item_audit.warnings || []).map((w) => ({
          severity: "warning",
          category: "Cẩm Nang Mùa 19",
          title: typeof w === "string" ? "Cảnh báo trang bị Meta Mùa 19" : w.title || "Cảnh báo Meta Mùa 19",
          metric: `S/A/B/C: ${kbInsights.item_audit.s_tier_count}/${kbInsights.item_audit.a_tier_count}/${kbInsights.item_audit.b_tier_count}/${kbInsights.item_audit.c_tier_count}`,
          advice: typeof w === "string" ? w : w.detail || w.title || "",
        })),
        ...(kbInsights.item_audit.highlights || []).map((h) => ({
          severity: "strength",
          category: "Cẩm Nang Mùa 19",
          title: typeof h === "string" ? "Điểm sáng Meta Mùa 19" : h.title || "Điểm sáng Meta Mùa 19",
          metric: `Giảm hồi máu ${kbInsights.item_audit.anti_heal_games}/${kbInsights.item_audit.total_games} trận`,
          advice: typeof h === "string" ? h : h.detail || h.title || "",
        })),
      ];
      for (const extraTip of kbAlerts.slice(0, 2)) {
        tips.push(extraTip);
      }
    }

    const topTier = ranks[0]?.tier || null;
    return {
      found: true,
      puuid: String(summoner.puuid || ""),
      riot_id: `${gName}#${gTag}`,
      game_name: gName,
      tag_line: gTag,
      region,
      summoner_level: Number(summoner.summoner_level || 1),
      profile_icon_id: Number(summoner.profile_icon_id || 29),
      profile_icon_url: profileIconUrlClient(summoner.profile_icon_id),
      rank_icon_url: rankIconUrlClient(topTier),
      server_rank: serverRank,
      server_total: serverTotal,
      server_percentile: serverPercentile,
      top_carry: topCarry,
      updated_at: new Date().toISOString(),
      sources_used: ["live_profile"],
      ranks,
      previous_seasons: [],
      stats_summary: {
        games: totalGames,
        recent_games_analyzed: nRecent,
        win_rate: winRate,
        top4_rate: top4Rate,
        bot2_rate: bot2Rate,
        avg_placement: avgPlace,
        avg_level: avgLevel,
        avg_bis_alignment: avgBis,
        avg_damage: avgDamage,
        avg_last_round: avgLastRound,
        avg_eliminated_round: avgEliminatedRound,
        avg_star_level: avgStarLevel,
        avg_team_cost: avgTeamCost,
        contested_rate: contestedRate,
        recent20_lp_delta: recent20LpDelta,
        placements,
      },
      rating_history: ratingHistory,
      most_played: { champions: mpChamps, traits: mpTraits, items: mpItems },
      radar_axes: radarAxes,
      flex_profile: flexProfile,
      search_alternatives: searchAlts,
      playstyle_tag: isFresh ? "Tài khoản mới / Chưa có trận Mùa 19" : archetypeLabel,
      playstyle_summary: isFresh
        ? `Đã xác thực tài khoản ${gName}#${gTag} tại máy chủ ${region.toUpperCase()} (Cấp ${summoner.summoner_level || 1}). Tài khoản hiện chưa có trận Mùa 19.`
        : `${gName}#${gTag} (${region.toUpperCase()}) có ${totalGames} trận Mùa 19 · Hạng TB ${avgPlace} · Top 4 ${top4Rate}% · Win ${winRate}%.`,
      playstyle_metrics: radarAxes.map((ax) => ({
        key: ax.key,
        label: ax.label,
        score: ax.score,
        benchmark: ax.benchmark,
        summary: ax.diagnosis,
      })),
      coaching_tips: tips,
      recommended_comps: starterComps,
      matches,
      coach_method: `AI Coach Phân Tích 5 Trục · Patch ${activePatch}`,
    };
  }

  function placementBadgeClass(placement) {
    const p = Number(placement) || 8;
    if (p === 1) return "is-p1";
    if (p === 2) return "is-p2";
    if (p === 3) return "is-p3";
    if (p === 4) return "is-p4";
    return "is-pbot";
  }

  function placementDotColor(placement) {
    const p = Number(placement) || 8;
    if (p === 1) return "#F59E0B";
    if (p === 2) return "#E879F9";
    if (p === 3) return "#38BDF8";
    if (p === 4) return "#34D399";
    return "#94A3B8";
  }

  function radarGradeClass(grade) {
    const g = String(grade || "B").toUpperCase();
    if (g === "S++") return "grade-spp";
    if (g === "S+") return "grade-sp";
    if (g === "S") return "grade-s";
    if (g === "A") return "grade-a";
    if (g === "B") return "grade-b";
    if (g === "C") return "grade-c";
    return "grade-d";
  }

  function formatRatingTick(num) {
    const n = Number(num) || 0;
    const tiers = ["I", "B", "S", "G", "P", "E", "D"];
    const divs = ["IV", "III", "II", "I"];
    if (n >= 2800) return `M ${n - 2800}`;
    const clamped = Math.max(0, n);
    const tIdx = Math.min(tiers.length - 1, Math.floor(clamped / 400));
    const dIdx = Math.min(3, Math.floor((clamped % 400) / 100));
    return `${tiers[tIdx]} ${divs[dIdx]}`;
  }

  function formatShortDate(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const dd = String(d.getDate()).padStart(2, "0");
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    return `${dd}/${mm}`;
  }

  function getFilteredPlayerView(p) {
    const allMatches = Array.isArray(p.matches) ? p.matches : [];
    const qFilter = state.playerQueueFilter || "all";
    const filteredMatches =
      qFilter === "all" ? allMatches : allMatches.filter((m) => String(m.queue_id || 1100) === qFilter);

    const queueCounts = { all: allMatches.length, "1100": 0, "1160": 0, "1130": 0, "1090": 0 };
    for (const m of allMatches) {
      const qk = String(m.queue_id || 1100);
      if (Object.prototype.hasOwnProperty.call(queueCounts, qk)) queueCounts[qk] += 1;
    }

    const sum = p.stats_summary || {};
    const useSeasonSummary =
      qFilter === "all" ||
      (qFilter === "1100" && queueCounts["1100"] === allMatches.length);

    let games = 0;
    let placements = [0, 0, 0, 0, 0, 0, 0, 0];
    let avgPlace = 0;
    let top4Count = 0;
    let winCount = 0;
    let top4Rate = 0;
    let winRate = 0;

    if (useSeasonSummary && Number(sum.games || 0) > 0 && Array.isArray(sum.placements) && sum.placements.length === 8) {
      games = Number(sum.games);
      placements = sum.placements.map((v) => Number(v) || 0);
      winCount = placements[0];
      top4Count = placements[0] + placements[1] + placements[2] + placements[3];
      avgPlace = Number(sum.avg_placement || 0);
      top4Rate = Number(sum.top4_rate || 0);
      winRate = Number(sum.win_rate || 0);
    } else if (filteredMatches.length) {
      games = filteredMatches.length;
      for (const m of filteredMatches) {
        const idx = Math.min(7, Math.max(0, Number(m.placement || 8) - 1));
        placements[idx] += 1;
      }
      winCount = placements[0];
      top4Count = placements[0] + placements[1] + placements[2] + placements[3];
      avgPlace = Math.round((filteredMatches.reduce((s, m) => s + Number(m.placement || 8), 0) / games) * 100) / 100;
      top4Rate = Math.round((top4Count / games) * 1000) / 10;
      winRate = Math.round((winCount / games) * 1000) / 10;
    }

    const n = filteredMatches.length;
    const avgLevel = n
      ? Math.round((filteredMatches.reduce((s, m) => s + Number(m.level || 7), 0) / n) * 100) / 100
      : Number(sum.avg_level || 0);
    const dmgValid = filteredMatches.map((m) => Number(m.damage_dealt || 0)).filter((v) => v > 0);
    const avgDamage = dmgValid.length
      ? Math.round((dmgValid.reduce((a, b) => a + b, 0) / dmgValid.length) * 10) / 10
      : useSeasonSummary
        ? Number(sum.avg_damage || 0)
        : 0;
    const rndValid = filteredMatches.map((m) => Number(m.last_round || 0)).filter((v) => v > 0);
    const avgLastRnd = rndValid.length
      ? rndValid.reduce((a, b) => a + b, 0) / rndValid.length
      : useSeasonSummary
        ? Number(sum.avg_last_round || 0)
        : 0;
    const avgElimRound = avgLastRnd > 0 ? formatTftRoundClient(avgLastRnd) : sum.avg_eliminated_round || "—";
    const avgStar = n
      ? Math.round((filteredMatches.reduce((s, m) => s + Number(m.avg_star || 1), 0) / n) * 100) / 100
      : Number(sum.avg_star_level || 0);
    const costValid = filteredMatches.map((m) => Number(m.team_cost || 0)).filter((v) => v > 0);
    const avgTeamCost = costValid.length
      ? Math.round((costValid.reduce((a, b) => a + b, 0) / costValid.length) * 10) / 10
      : useSeasonSummary
        ? Number(sum.avg_team_cost || 0)
        : 0;
    const contestedRate = useSeasonSummary ? Number(sum.contested_rate || 0) : Number(sum.contested_rate || 0);

    return {
      queueFilter: qFilter,
      queueCounts,
      matches: filteredMatches,
      games,
      placements,
      avgPlace,
      top4Count,
      winCount,
      top4Rate,
      winRate,
      avgLevel,
      avgDamage,
      avgElimRound,
      avgStar,
      avgTeamCost,
      contestedRate,
      recent20LpDelta: sum.recent20_lp_delta ?? null,
    };
  }

  function renderLpProgressionSvg(points, windowSize) {
    const sliced = Array.isArray(points) ? points.slice(-windowSize) : [];
    if (sliced.length < 2) {
      return `
        <div class="lp-empty-state">
          <span>Chưa đủ dữ liệu biến động điểm LP Xếp hạng Mùa 19 để vẽ biểu đồ tiến trình.</span>
        </div>
      `;
    }

    const W = 580;
    const H = 224;
    const padL = 52;
    const padR = 18;
    const padT = 18;
    const padB = 30;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const vals = sliced.map((pt) => Number(pt.rating_numeric) || 0);
    const rawMin = Math.min(...vals);
    const rawMax = Math.max(...vals);
    const minY = Math.max(0, Math.floor((rawMin - 60) / 200) * 200);
    let maxY = Math.ceil((rawMax + 60) / 200) * 200;
    if (maxY <= minY) maxY = minY + 400;

    const toX = (i) => padL + (sliced.length === 1 ? plotW / 2 : (i / (sliced.length - 1)) * plotW);
    const toY = (v) => padT + plotH - ((v - minY) / (maxY - minY)) * plotH;

    // Horizontal tier gridlines (every 200 LP -> S IV, S II, G IV, G II, P IV...)
    const step = maxY - minY > 1200 ? 400 : 200;
    const gridLines = [];
    for (let v = minY; v <= maxY; v += step) {
      const y = toY(v).toFixed(1);
      gridLines.push(`
        <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#27324A" stroke-dasharray="3 4" stroke-width="1"/>
        <text x="${padL - 8}" y="${(Number(y) + 4).toFixed(1)}" text-anchor="end" fill="#AEBACD" font-size="11" font-weight="600">${escapeHtml(formatRatingTick(v))}</text>
      `);
    }

    const coords = sliced.map((pt, i) => ({
      x: toX(i),
      y: toY(Number(pt.rating_numeric) || 0),
      pt,
    }));

    const pathD = coords.map((c, idx) => `${idx === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
    const areaD = `${pathD} L${coords[coords.length - 1].x.toFixed(1)},${(padT + plotH).toFixed(1)} L${coords[0].x.toFixed(1)},${(padT + plotH).toFixed(1)} Z`;

    const dotsHtml = coords
      .map((c) => {
        const fill = c.pt.placement != null ? placementDotColor(c.pt.placement) : "#9D8BFF";
        const tip = [
          c.pt.rating_text || formatRatingTick(c.pt.rating_numeric),
          c.pt.placement != null ? `Hạng #${c.pt.placement}` : "",
          formatShortDate(c.pt.timestamp),
        ]
          .filter(Boolean)
          .join(" · ");
        return `
          <circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="4.2" fill="${fill}" stroke="#121722" stroke-width="1.6">
            <title>${escapeHtml(tip)}</title>
          </circle>
        `;
      })
      .join("");

    // X-axis date ticks (up to 5 evenly spaced)
    const tickCount = Math.min(5, sliced.length);
    const xTicks = [];
    for (let t = 0; t < tickCount; t += 1) {
      const idx = Math.round((t / Math.max(1, tickCount - 1)) * (sliced.length - 1));
      const lbl = formatShortDate(sliced[idx].timestamp) || `#${sliced[idx].num_games || idx + 1}`;
      xTicks.push(
        `<text x="${coords[idx].x.toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="#AEBACD" font-size="11">${escapeHtml(lbl)}</text>`
      );
    }

    return `
      <svg class="lp-chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Biểu đồ tiến trình hạng và điểm LP theo ${sliced.length} trận gần nhất">
        <defs>
          <linearGradient id="lpAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#8B7BFF" stop-opacity="0.34"/>
            <stop offset="100%" stop-color="#8B7BFF" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        ${gridLines.join("")}
        <path d="${areaD}" fill="url(#lpAreaGrad)"/>
        <path d="${pathD}" fill="none" stroke="#9D8BFF" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>
        ${dotsHtml}
        ${xTicks.join("")}
      </svg>
    `;
  }

  function renderRadarPentagonSvg(axes, selectedKey) {
    const safeAxes = Array.isArray(axes) && axes.length === 5 ? axes : [];
    if (!safeAxes.length) return "";

    const cx = 190;
    const cy = 158;
    const R = 94;
    const angles = safeAxes.map((_, i) => -Math.PI / 2 + (i * 2 * Math.PI) / 5);

    function pt(radius, idx) {
      const a = angles[idx];
      return [cx + radius * Math.cos(a), cy + radius * Math.sin(a)];
    }

    // Concentric pentagons at 25%, 50%, 75%, 100%
    const webs = [0.25, 0.5, 0.75, 1.0]
      .map((f) => {
        const pts = angles.map((_, i) => pt(R * f, i).map((v) => v.toFixed(1)).join(",")).join(" ");
        return `<polygon points="${pts}" fill="none" stroke="#2D3A54" stroke-width="${f === 1 ? 1.5 : 1}"/>`;
      })
      .join("");

    const spokes = angles
      .map((_, i) => {
        const [x2, y2] = pt(R, i);
        return `<line x1="${cx}" y1="${cy}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="#2D3A54" stroke-width="1"/>`;
      })
      .join("");

    const dataCoords = safeAxes.map((ax, i) => {
      const frac = Math.max(0.14, Math.min(1.0, (Number(ax.score) || 50) / 100));
      return pt(R * frac, i);
    });
    const dataPoly = dataCoords.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");

    const vertexDots = dataCoords
      .map(([x, y], i) => {
        const ax = safeAxes[i];
        const isSel = ax.key === selectedKey;
        return `
          <circle
            cx="${x.toFixed(1)}"
            cy="${y.toFixed(1)}"
            r="${isSel ? 6 : 4.2}"
            fill="${isSel ? "#FBBF24" : "#9D8BFF"}"
            stroke="#121722"
            stroke-width="2"
            data-radar-axis="${escapeHtml(ax.key)}"
            class="radar-vertex-dot"
          >
            <title>${escapeHtml(ax.label)}: ${escapeHtml(ax.grade)} (${Math.round(ax.score)}/100)</title>
          </circle>
        `;
      })
      .join("");

    // Outer label + grade badge positions tuned for 5 vertices (Top, Right-Top, Right-Bot, Left-Bot, Left-Top)
    const labelOffsets = [
      { dx: 0, dy: -28, anchor: "middle" },
      { dx: 42, dy: -4, anchor: "start" },
      { dx: 30, dy: 24, anchor: "start" },
      { dx: -30, dy: 24, anchor: "end" },
      { dx: -42, dy: -4, anchor: "end" },
    ];
    const gradeFillMap = {
      "S++": "#9D174D",
      "S+": "#B91C1C",
      S: "#92400E",
      A: "#047857",
      B: "#1D4ED8",
      C: "#475569",
      D: "#334155",
    };

    const outerLabels = safeAxes
      .map((ax, i) => {
        const [vx, vy] = pt(R + 10, i);
        const off = labelOffsets[i];
        const lx = vx + off.dx;
        const ly = vy + off.dy;
        const isSel = ax.key === selectedKey;
        const gFill = gradeFillMap[ax.grade] || "#475569";
        const badgeW = ax.grade.length >= 3 ? 34 : 26;
        const bx = off.anchor === "middle" ? lx - badgeW / 2 : off.anchor === "start" ? lx : lx - badgeW;
        const by = ly + 5;
        return `
          <g class="radar-axis-group ${isSel ? "is-selected" : ""}" data-radar-axis="${escapeHtml(ax.key)}" role="button" tabindex="0" aria-label="Xem giải thích AI Coach cho trục ${escapeHtml(ax.label)} bậc ${escapeHtml(ax.grade)}">
            <text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="${off.anchor}" fill="${isSel ? "#FFFFFF" : "#D6E0EE"}" font-size="12" font-weight="700">${escapeHtml(ax.label)}</text>
            <rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${badgeW}" height="19" rx="9.5" fill="${gFill}" stroke="${isSel ? "#FBBF24" : "#0B0E14"}" stroke-width="${isSel ? 1.8 : 1}"/>
            <text x="${(bx + badgeW / 2).toFixed(1)}" y="${(by + 13.5).toFixed(1)}" text-anchor="middle" fill="#FFFFFF" font-size="11" font-weight="800">${escapeHtml(ax.grade)}</text>
          </g>
        `;
      })
      .join("");

    return `
      <svg class="radar-pentagon-svg" viewBox="0 0 380 318" role="img" aria-label="Biểu đồ Radar 5 trục đánh giá Đội hình, Kinh tế, Linh hoạt, Vận hành và Trang bị">
        ${webs}
        ${spokes}
        <polygon points="${dataPoly}" fill="rgba(139, 123, 255, 0.30)" stroke="#9D8BFF" stroke-width="2.4" stroke-linejoin="round"/>
        ${vertexDots}
        ${outerLabels}
      </svg>
    `;
  }

  function renderMostPlayedCard(p) {
    if (!dom.playerMostPlayedCard) return;
    const mp = p.most_played || { champions: [], traits: [], items: [] };
    const champs = Array.isArray(mp.champions) ? mp.champions : [];
    const traits = Array.isArray(mp.traits) ? mp.traits : [];
    const items = Array.isArray(mp.items) ? mp.items : [];

    // Resolve currently inspected entry
    const sel = state.playerSelectedMostPlayed;
    let activeEntry = null;
    if (sel) {
      const pool = sel.kind === "trait" ? traits : sel.kind === "item" ? items : champs;
      activeEntry = pool.find((x) => x.id === sel.id) || null;
    }
    if (!activeEntry) activeEntry = champs[0] || traits[0] || items[0] || null;

    const champRow = champs
      .map((c) => {
        const ch = resolveChamp(c.id);
        const icons = getEntityIcons(
          { id: c.id, icon_url: c.icon_url || ch?.icon_url, online_icon_url: c.online_icon_url || ch?.online_icon_url },
          "champions",
          c.id
        );
        const isSel = activeEntry && activeEntry.kind === "champion" && activeEntry.id === c.id;
        return `
          <button
            type="button"
            class="mp-icon-btn mp-champ-btn ${costClass(c.cost)} ${isSel ? "is-selected" : ""}"
            data-mp-kind="champion"
            data-mp-id="${escapeHtml(c.id)}"
            title="${escapeHtml(c.name)} · ${c.games} trận · Hạng TB ${formatNumber(c.avg_placement, 2)}"
            aria-label="Xem thông số tướng ${escapeHtml(c.name)}: ${c.games} trận, hạng trung bình ${formatNumber(c.avg_placement, 2)}"
          >
            <img
              src="${escapeHtml(icons.src)}"
              alt="${escapeHtml(c.name)}"
              width="42"
              height="42"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(icons)}
            >
            <span class="mp-count-pill">${escapeHtml(c.games)}</span>
          </button>
        `;
      })
      .join("");

    const traitRow = traits
      .map((t) => {
        const tr = resolveTrait(t.id);
        const icons = getEntityIcons(
          { id: t.id, icon_url: t.icon_url || tr?.icon_url, online_icon_url: t.online_icon_url || tr?.online_icon_url },
          "traits",
          t.id
        );
        const isSel = activeEntry && activeEntry.kind === "trait" && activeEntry.id === t.id;
        return `
          <button
            type="button"
            class="mp-icon-btn mp-trait-btn ${isSel ? "is-selected" : ""}"
            data-mp-kind="trait"
            data-mp-id="${escapeHtml(t.id)}"
            title="${escapeHtml(t.name)} · ${t.games} trận · Hạng TB ${formatNumber(t.avg_placement, 2)}"
            aria-label="Xem thông số tộc hệ ${escapeHtml(t.name)}: ${t.games} trận, hạng trung bình ${formatNumber(t.avg_placement, 2)}"
          >
            <img
              src="${escapeHtml(icons.src)}"
              alt="${escapeHtml(t.name)}"
              width="24"
              height="24"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(icons)}
            >
            ${t.top_tier_count ? `<span class="mp-tier-badge">${escapeHtml(t.top_tier_count)}</span>` : ""}
          </button>
        `;
      })
      .join("");

    const itemRow = items
      .map((it) => {
        const meta = resolveItem(it.id);
        const icons = getEntityIcons(
          { id: it.id, icon_url: it.icon_url || meta?.icon_url, online_icon_url: it.online_icon_url || meta?.online_icon_url },
          "items",
          it.id
        );
        const isSel = activeEntry && activeEntry.kind === "item" && activeEntry.id === it.id;
        return `
          <button
            type="button"
            class="mp-icon-btn mp-item-btn ${isSel ? "is-selected" : ""}"
            data-mp-kind="item"
            data-mp-id="${escapeHtml(it.id)}"
            title="${escapeHtml(it.name)} · ${it.games} trận · Hạng TB ${formatNumber(it.avg_placement, 2)}"
            aria-label="Xem thông số trang bị ${escapeHtml(it.name)}: ${it.games} trận, hạng trung bình ${formatNumber(it.avg_placement, 2)}"
          >
            <img
              src="${escapeHtml(icons.src)}"
              alt="${escapeHtml(it.name)}"
              width="34"
              height="34"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(icons)}
            >
          </button>
        `;
      })
      .join("");

    let inspectorHtml = "";
    if (activeEntry) {
      const kindLbl = activeEntry.kind === "trait" ? "Tộc/Hệ" : activeEntry.kind === "item" ? "Trang bị" : "Tướng";
      const kName = activeEntry.kind === "trait" ? "traits" : activeEntry.kind === "item" ? "items" : "champions";
      const icons = getEntityIcons(activeEntry, kName, activeEntry.id);
      inspectorHtml = `
        <div class="mp-inspector" role="region" aria-label="Chi tiết mục chơi nhiều nhất đang chọn">
          <div class="mp-inspector-head">
            ${
              icons.src
                ? `<img class="mp-inspector-img" src="${escapeHtml(icons.src)}" alt="${escapeHtml(activeEntry.name)}" width="32" height="32" loading="lazy" draggable="false" ${onlineAttrs(icons)}>`
                : ""
            }
            <div>
              <div class="mp-inspector-name">${escapeHtml(activeEntry.name)} <span class="mp-kind-pill">${kindLbl}</span></div>
              <div class="mp-inspector-sub">${escapeHtml(activeEntry.games)} trận gần đây</div>
            </div>
          </div>
          <div class="mp-inspector-stats">
            <div class="mp-stat"><span class="mp-stat-lbl">Hạng TB</span><strong>${formatNumber(activeEntry.avg_placement, 2)}</strong></div>
            <div class="mp-stat"><span class="mp-stat-lbl">Top 4</span><strong>${formatPercent(activeEntry.top4_rate, 1)}</strong></div>
            <div class="mp-stat"><span class="mp-stat-lbl">Top 1</span><strong>${formatPercent(activeEntry.win_rate, 1)}</strong></div>
          </div>
        </div>
      `;
    }

    dom.playerMostPlayedCard.innerHTML = `
      <h3 class="coach-card-title">
        <span>Chơi nhiều nhất (Most Played)</span>
        <span class="panel-meta">Nhấn để xem chi tiết</span>
      </h3>
      ${
        champs.length || traits.length || items.length
          ? `
        <div class="mp-group">
          <span class="mp-group-label">Tướng tủ</span>
          <div class="mp-strip">${champRow || '<span class="panel-meta">Chưa có dữ liệu</span>'}</div>
        </div>
        <div class="mp-group">
          <span class="mp-group-label">Tộc / Hệ hay kích</span>
          <div class="mp-strip">${traitRow || '<span class="panel-meta">Chưa có dữ liệu</span>'}</div>
        </div>
        <div class="mp-group">
          <span class="mp-group-label">Trang bị ưa dùng</span>
          <div class="mp-strip">${itemRow || '<span class="panel-meta">Chưa có dữ liệu</span>'}</div>
        </div>
        ${inspectorHtml}
      `
          : `<div class="empty-state"><span>Chưa có dữ liệu tướng/tộc/trang bị Mùa 19.</span></div>`
      }
    `;
  }

  function renderAiPlaybookCard(p, view) {
    if (!dom.playerAiPlaybookCard) return;
    const axes = Array.isArray(p.radar_axes) ? p.radar_axes : [];
    const flex = p.flex_profile || {};
    const activeAxis = axes.find((a) => a.key === state.playerSelectedRadarAxis) || axes[0] || null;

    // 1. Interactive 5-Axis "How AI Coaches You" tabs + breakdown
    const axisTabsHtml = axes
      .map((ax) => {
        const isSel = activeAxis && ax.key === activeAxis.key;
        return `
          <button
            type="button"
            class="ai-axis-tab ${isSel ? "is-active" : ""}"
            data-radar-axis="${escapeHtml(ax.key)}"
            aria-pressed="${isSel ? "true" : "false"}"
            aria-label="Xem giải thích AI chấm trục ${escapeHtml(ax.label)} bậc ${escapeHtml(ax.grade)}"
          >
            <span>${escapeHtml(ax.label)}</span>
            <span class="radar-grade-pill ${radarGradeClass(ax.grade)}">${escapeHtml(ax.grade)}</span>
          </button>
        `;
      })
      .join("");

    const axisDetailHtml = activeAxis
      ? `
        <div class="ai-axis-detail-box">
          <div class="ai-axis-detail-top">
            <div class="ai-axis-title-row">
              <span class="radar-grade-pill radar-grade-lg ${radarGradeClass(activeAxis.grade)}">${escapeHtml(activeAxis.grade)}</span>
              <div>
                <h4 class="ai-sub-title">${escapeHtml(activeAxis.label)} (${escapeHtml(activeAxis.label_en)}) — ${Math.round(activeAxis.score)}/100</h4>
                <p class="ai-axis-metrics-line">
                  <span>Hiện tại: <strong>${escapeHtml(activeAxis.current_metric)}</strong></span>
                  <span aria-hidden="true">·</span>
                  <span>Mục tiêu chuẩn: <strong>${escapeHtml(activeAxis.benchmark)}</strong></span>
                </p>
              </div>
            </div>
            <div class="ai-score-bar-wrap" aria-label="Điểm trục ${escapeHtml(activeAxis.label)} ${Math.round(activeAxis.score)} trên 100">
              <div class="ai-score-bar-track"><div class="ai-score-bar-fill" style="width:${Math.min(100, Math.max(4, Math.round(activeAxis.score)))}%"></div></div>
            </div>
          </div>
          <div class="ai-axis-3col">
            <div class="ai-step-card">
              <span class="ai-step-tag">1. AI chấm như thế nào?</span>
              <p>${escapeHtml(activeAxis.how_measured)}</p>
            </div>
            <div class="ai-step-card">
              <span class="ai-step-tag">2. Chẩn đoán thực tế</span>
              <p>${escapeHtml(activeAxis.diagnosis)}</p>
            </div>
            <div class="ai-step-card is-action">
              <span class="ai-step-tag">3. Cách khắc phục ngay</span>
              <p>${escapeHtml(activeAxis.action_plan)}</p>
            </div>
          </div>
        </div>
      `
      : "";

    // 2. Flex Spectrum + Top Carry BIS comparison
    const spectrumPct = Math.min(96, Math.max(6, Number(flex.flex_spectrum_pct ?? 50)));
    const topCompsHtml = (flex.top_comps || [])
      .map(
        (tc) => `
          <div class="flex-topcomp-pill">
            <span class="tier-badge ${tierClass(tc.tier)}">${escapeHtml(tc.tier)}</span>
            <span class="flex-topcomp-name">${escapeHtml(tc.name)}</span>
            <span class="flex-topcomp-stat">${escapeHtml(tc.games)} trận · TB ${formatNumber(tc.avg_placement, 2)}</span>
          </div>
        `
      )
      .join("");

    let bisCardHtml = "";
    const bis = flex.top_carry_bis;
    if (bis && bis.champion) {
      const ch = bis.champion;
      const chMeta = resolveChamp(ch.id);
      const chIcons = getEntityIcons(
        { id: ch.id, icon_url: ch.icon_url || chMeta?.icon_url, online_icon_url: ch.online_icon_url || chMeta?.online_icon_url },
        "champions",
        ch.id
      );
      const effectiveMetaBis =
        Array.isArray(bis.meta_bis_items) && bis.meta_bis_items.length
          ? bis.meta_bis_items
          : Array.isArray(bis.kb_bis_items) && bis.kb_bis_items.length
            ? bis.kb_bis_items
            : (resolveKbChampionBis(state.knowledgeBase, ch.id)?.items || []).map(normalizeKbItemRef);
      const metaBisIds = new Set(effectiveMetaBis.map((x) => x.id || x.item_id));
      const avoidItemsList = (
        Array.isArray(bis.kb_avoid_items) && bis.kb_avoid_items.length
          ? bis.kb_avoid_items
          : [
              ...(resolveKbChampionBis(state.knowledgeBase, ch.id)?.avoid_items || []),
              ...(resolveKbChampSynergy(state.knowledgeBase, ch.id)?.avoid_items || []),
            ]
      )
        .map(normalizeKbItemRef)
        .filter((x) => x.id);
      const avoidIds = new Set(avoidItemsList.map((x) => x.id));
      const kbCarryProf = getChampionKbProfile(ch.id);
      const kbCarryNote =
        kbCarryProf?.oneLiner ||
        bis.kb_note ||
        resolveKbChampSynergy(state.knowledgeBase, ch.id)?.mechanic ||
        resolveKbChampionBis(state.knowledgeBase, ch.id)?.note ||
        "";

      const playerBuiltHtml = (bis.player_items || [])
        .map((it) => {
          const itMeta = resolveItem(it.id);
          const ic = getEntityIcons({ id: it.id, icon_url: it.icon_url || itMeta?.icon_url, online_icon_url: it.online_icon_url || itMeta?.online_icon_url }, "items", it.id);
          const matched = metaBisIds.has(it.id);
          const isAvoid = avoidIds.has(it.id);
          return `
            <div class="bis-item-chip ${isAvoid ? "is-avoid" : matched ? "is-matched" : ""}" title="${escapeHtml(it.name)} (${it.count} lần)${isAvoid ? " — Nên tránh ghép trên tướng này" : ""}">
              <img src="${escapeHtml(ic.src)}" alt="${escapeHtml(it.name)}" width="28" height="28" loading="lazy" draggable="false" ${onlineAttrs(ic)}>
              <span>${escapeHtml(it.name)}</span>
              <span class="bis-count">×${escapeHtml(it.count)}</span>
            </div>
          `;
        })
        .join("");

      const metaBisHtml = effectiveMetaBis
        .slice(0, 4)
        .map((rawIt) => {
          const it = normalizeKbItemRef(rawIt);
          const itMeta = resolveItem(it.id);
          const ic = getEntityIcons({ id: it.id, icon_url: it.icon_url || itMeta?.icon_url, online_icon_url: it.online_icon_url || itMeta?.online_icon_url }, "items", it.id);
          return `
            <div class="bis-item-chip is-bis" title="Đồ chuẩn BIS: ${escapeHtml(it.name)}">
              <img src="${escapeHtml(ic.src)}" alt="${escapeHtml(it.name)}" width="28" height="28" loading="lazy" draggable="false" ${onlineAttrs(ic)}>
              <span>${escapeHtml(it.name)}</span>
            </div>
          `;
        })
        .join("");

      const avoidRowHtml = avoidItemsList.length
        ? `
          <div class="kb-avoid-row">
            <span class="kb-avoid-label">Tránh ghép trên ${escapeHtml(ch.name)}:</span>
            ${avoidItemsList
              .slice(0, 4)
              .map((it) => `<span class="kb-avoid-chip" title="Tránh ghép ${escapeHtml(it.name)}">${renderKbIconImg(it, "items", 20)}<span>${escapeHtml(it.name)}</span></span>`)
              .join("")}
          </div>
        `
        : "";

      bisCardHtml = `
        <div class="ai-bis-card">
          <div class="ai-bis-head">
            <div class="ai-bis-carry-id">
              <img class="ai-bis-carry-img ${costClass(ch.cost)}" src="${escapeHtml(chIcons.src)}" alt="${escapeHtml(ch.name)}" width="44" height="44" loading="lazy" draggable="false" ${onlineAttrs(chIcons)}>
              <div>
                <h4 class="ai-sub-title">So sánh Trang bị Chủ lực: ${escapeHtml(ch.name)}</h4>
                <p class="panel-meta">${escapeHtml(ch.games)} trận · Hạng TB ${formatNumber(ch.avg_placement, 2)} · Top 4 ${formatPercent(ch.top4_rate, 1)}</p>
              </div>
            </div>
          </div>
          <div class="ai-bis-compare-grid">
            <div class="ai-bis-col">
              <span class="ai-bis-col-lbl">Bạn thường ghép</span>
              <div class="bis-items-wrap">${playerBuiltHtml || '<span class="panel-meta">Chưa đủ dữ liệu</span>'}</div>
            </div>
            <div class="ai-bis-arrow" aria-hidden="true">→</div>
            <div class="ai-bis-col">
              <span class="ai-bis-col-lbl">Đồ chuẩn Meta (BIS)${bis.comp_name ? ` · ${escapeHtml(bis.comp_name)}` : ""}</span>
              <div class="bis-items-wrap">${metaBisHtml || '<span class="panel-meta">Linh hoạt theo mảnh đồ</span>'}</div>
            </div>
          </div>
          ${avoidRowHtml}
          ${kbCarryNote ? `<p class="kb-carry-callout"><strong>Ghi chú Mùa 19:</strong> ${escapeHtml(kbCarryNote)}</p>` : ""}
        </div>
      `;
    }

    // 3. Illustrated Flex Decision Tree (AP Opener / AD Opener / Emblem Vertical)
    const branchesHtml = (flex.pivot_branches || [])
      .map((br) => {
        const openers = (br.opener_items || [])
          .map((it) => {
            const itMeta = resolveItem(it.id);
            const ic = getEntityIcons({ id: it.id, icon_url: it.icon_url || itMeta?.icon_url, online_icon_url: it.online_icon_url || itMeta?.online_icon_url }, "items", it.id);
            return `<img class="flex-opener-icon" src="${escapeHtml(ic.src)}" alt="${escapeHtml(it.name)}" title="${escapeHtml(it.name)}" width="28" height="28" loading="lazy" draggable="false" ${onlineAttrs(ic)}>`;
          })
          .join("");
        const units = (br.target_units || [])
          .map((u) => {
            const ch = resolveChamp(u.id);
            const ic = getEntityIcons({ id: u.id, icon_url: u.icon_url || ch?.icon_url, online_icon_url: u.online_icon_url || ch?.online_icon_url }, "champions", u.id);
            return `<img class="flex-unit-icon ${costClass(u.cost)}" src="${escapeHtml(ic.src)}" alt="${escapeHtml(u.name)}" title="${escapeHtml(u.name)}" width="32" height="32" loading="lazy" draggable="false" ${onlineAttrs(ic)}>`;
          })
          .join("");

        const actionBtn = br.route_link
          ? `<a href="${escapeHtml(routeHref(br.route_link))}" data-route="${escapeHtml(br.route_link)}" class="btn btn-sm btn-primary" aria-label="Mở trang Tư vấn Ấn Tộc Hệ">Mở Tư Vấn Ấn →</a>`
          : br.target_comp_id
            ? `<button type="button" class="btn btn-sm btn-team-code" data-copy-team-code-comp="${escapeHtml(br.target_comp_id)}" aria-label="Sao chép mã Team Planner đội hình ${escapeHtml(br.target_comp_name)}">Mã Team</button><button type="button" class="btn btn-sm" data-coach-preview="${escapeHtml(br.target_comp_id)}" aria-label="Lắp thử đội hình ${escapeHtml(br.target_comp_name)} lên bàn cờ">Lắp thử lên bàn cờ</button>`
            : "";

        return `
          <div class="flex-branch-card branch-${escapeHtml(br.key)}">
            <div class="flex-branch-head">
              <strong>${escapeHtml(br.title)}</strong>
              <span class="tier-badge ${tierClass(br.target_comp_tier || "S")}">${escapeHtml(br.target_comp_tier || "S")}</span>
            </div>
            <p class="flex-branch-trigger">${escapeHtml(br.trigger_label)}</p>
            <div class="flex-branch-flow">
              <div class="flex-branch-items" aria-label="Trang bị kích hoạt nhánh xoay bài">${openers}</div>
              <span class="flex-branch-arrow" aria-hidden="true">→</span>
              <div class="flex-branch-units" aria-label="Tướng khung bài mục tiêu">${units}</div>
            </div>
            <div class="flex-branch-target">Chốt bài: <strong>${escapeHtml(br.target_comp_name)}</strong></div>
            <p class="flex-branch-guide">${escapeHtml(br.how_to_pivot)}</p>
            <div class="flex-branch-actions">${actionBtn}</div>
          </div>
        `;
      })
      .join("");

    // 4. Level Timeline (Stage 2-1 -> 5-1+) & Best vs Worst Match Diagnosis
    const timelineHtml = (flex.level_timeline || [])
      .map(
        (step) => `
          <div class="level-node">
            <span class="level-stage-pill">Vòng ${escapeHtml(step.stage)}</span>
            <strong class="level-target">Lv.${escapeHtml(step.target_lvl)}</strong>
            <p class="level-note">${escapeHtml(step.note)}</p>
          </div>
        `
      )
      .join("");

    function renderMiniMatchBox(matchObj, title, badgeCls, takeaway) {
      if (!matchObj) return "";
      const uHtml = (matchObj.units || [])
        .slice(0, 8)
        .map((u) => {
          const ch = resolveChamp(u.id);
          const ic = getEntityIcons({ id: u.id, icon_url: u.icon_url || ch?.icon_url, online_icon_url: u.online_icon_url || ch?.online_icon_url }, "champions", u.id);
          return `
            <div class="mini-unit-pill ${costClass(u.cost)}" title="${escapeHtml(u.name)} (${u.star}★)">
              <img src="${escapeHtml(ic.src)}" alt="${escapeHtml(u.name)}" width="30" height="30" loading="lazy" draggable="false" ${onlineAttrs(ic)}>
              <span>${escapeHtml(u.star)}★</span>
            </div>
          `;
        })
        .join("");
      return `
        <div class="match-diag-box ${badgeCls}">
          <div class="match-diag-head">
            <strong>${escapeHtml(title)}</strong>
            <span class="match-place-pill ${placementBadgeClass(matchObj.placement)}">Top #${escapeHtml(matchObj.placement)}</span>
          </div>
          <div class="match-diag-meta">
            <span>${escapeHtml(matchObj.comp_name || "Đội hình")}</span> ·
            <span>Lv.${escapeHtml(matchObj.level)}</span> ·
            <span>Vòng ${escapeHtml(matchObj.round_label || "—")}</span> ·
            <span>Giá trị ${escapeHtml(matchObj.team_cost || 0)}g</span>
          </div>
          <div class="match-diag-units">${uHtml}</div>
          <p class="match-diag-lesson">${escapeHtml(takeaway)}</p>
        </div>
      `;
    }

    const bestWorstHtml =
      flex.best_match || flex.worst_match
        ? `
          <div class="ai-diag-grid">
            ${renderMiniMatchBox(
              flex.best_match,
              "Trận đánh mẫu mực nhất",
              "is-best",
              "Đội hình hoàn chỉnh, giá trị vàng cao và sống sót sâu tới Stage cuối — hãy lặp lại nhịp kinh tế & cách chọn khung bài này."
            )}
            ${renderMiniMatchBox(
              flex.worst_match,
              "Trận cần rút kinh nghiệm",
              "is-worst",
              "Bị hụt máu sớm hoặc chưa kịp nâng 2★ hàng Tank/Carry trước Stage 4 — cần roll ổn định sớm hơn ở 3-2 hoặc xoay bài ít bị tranh."
            )}
          </div>
        `
        : "";

    const kbPlaybookBlockHtml = renderPlayerKbPlaybookBlockHtml(p, flex);

    dom.playerAiPlaybookCard.innerHTML = `
      <div class="ai-playbook-header">
        <div>
          <h3 class="coach-card-title">
            <span>Giáo Án AI Coaching &amp; Minh Hoạ Cách Chơi / Xoay Bài (Flex)</span>
            <span class="panel-meta">${escapeHtml(p.coach_method || "AI Coach 5 Trục")}</span>
          </h3>
          <p class="ai-playbook-intro">Giải thích điểm Radar 5 trục, phổ lối chơi Flex, kiểm định đồ Mùa 19 và hướng xoay bài.</p>
        </div>
      </div>

      <div class="ai-block">
        <div class="ai-axis-tabs" role="group" aria-label="Chọn 1 trong 5 trục để xem cách AI Coach chấm điểm">${axisTabsHtml}</div>
        ${axisDetailHtml}
      </div>

      <div class="ai-block ai-flex-bis-grid">
        <div class="ai-flex-spectrum-card">
          <div class="ai-flex-head">
            <h4 class="ai-sub-title">Bản Đồ Lối Chơi Flex của bạn</h4>
            <span class="player-tag-pill">${escapeHtml(flex.archetype_label || p.playstyle_tag)}</span>
          </div>
          <p class="ai-flex-summary">${escapeHtml(flex.archetype_summary || p.playstyle_summary)}</p>
          <div class="flex-spectrum-bar" aria-label="Vị trí lối chơi trên phổ One-Trick đến Flex Linh Hoạt: ${spectrumPct}%">
            <div class="flex-spectrum-track">
              <div class="flex-spectrum-pin" style="left:${spectrumPct}%"></div>
            </div>
            <div class="flex-spectrum-labels">
              <span>One-Trick (1–2 bài)</span>
              <span>Core Flex (3–4 bài · Tối ưu)</span>
              <span>Flex Rộng (5+ bài)</span>
            </div>
          </div>
          ${
            topCompsHtml
              ? `<div class="flex-topcomps-box"><span class="ai-bis-col-lbl">Khung bài hay chốt nhất:</span><div class="flex-topcomps-list">${topCompsHtml}</div></div>`
              : ""
          }
        </div>
        ${bisCardHtml}
      </div>

      ${kbPlaybookBlockHtml}

      <div class="ai-block">
        <h4 class="ai-sub-title">Sơ Đồ Quyết Định Xoay Bài (Flex Decision Tree — AP / AD / Ấn)</h4>
        <p class="panel-meta">Đừng cố ép 1 bài khi đồ xấu — nhìn 3 mảnh đồ đầu tiên ở Stage 2-1 để rẽ đúng nhánh:</p>
        <div class="flex-branches-grid">${branchesHtml}</div>
      </div>

      <div class="ai-block">
        <div class="ai-timeline-head">
          <h4 class="ai-sub-title">Lộ Trình Lên Cấp &amp; Giữ Máu Chuẩn Set 19</h4>
          <span class="player-tag-pill">Hiện tại của bạn: Cấp TB ${view.avgLevel ? formatNumber(view.avgLevel, 2) : "—"} · Vòng dừng TB ${escapeHtml(view.avgElimRound)}</span>
        </div>
        <div class="level-timeline-grid">${timelineHtml}</div>
        ${bestWorstHtml}
      </div>
    `;
  }

  function renderPlayerKbPlaybookBlockHtml(p, flex) {
    const kbInsights =
      flex.kb_insights ||
      analyzePlayerWithKbClient(p.matches || [], p.most_played || {}, p.top_carry || null, flex.top_comps || []);
    const kb = state.knowledgeBase;
    if (!kbInsights && !kb) return "";

    const audit = kbInsights?.item_audit || {};
    const sCnt = Number(audit.s_tier_count || 0);
    const aCnt = Number(audit.a_tier_count || 0);
    const bCnt = Number(audit.b_tier_count || 0);
    const cCnt = Number(audit.c_tier_count || 0);
    const totalTiered = sCnt + aCnt + bCnt + cCnt;
    const totalGames = Number(audit.total_games || 0);
    const antiHealGames = Number(audit.anti_heal_games || 0);
    const antiHealPct = totalGames > 0 ? Math.round((antiHealGames / totalGames) * 100) : 0;

    const sPct = totalTiered ? Math.round((sCnt / totalTiered) * 100) : 0;
    const aPct = totalTiered ? Math.round((aCnt / totalTiered) * 100) : 0;
    const bPct = totalTiered ? Math.round((bCnt / totalTiered) * 100) : 0;
    const cPct = totalTiered ? Math.max(0, 100 - sPct - aPct - bPct) : 0;

    const tierBarHtml = totalTiered
      ? `
        <div class="kb-tier-bar-wrap">
          <div class="kb-tier-bar" role="img" aria-label="Phân bổ trang bị Mùa 19: Bậc S ${sPct} phần trăm, Bậc A ${aPct} phần trăm, Bậc B ${bPct} phần trăm, Bậc C ${cPct} phần trăm">
            ${sPct > 0 ? `<div class="kb-tier-seg kb-tier-seg-s" style="width:${sPct}%" title="Bậc S: ${sCnt} (${sPct}%)"></div>` : ""}
            ${aPct > 0 ? `<div class="kb-tier-seg kb-tier-seg-a" style="width:${aPct}%" title="Bậc A: ${aCnt} (${aPct}%)"></div>` : ""}
            ${bPct > 0 ? `<div class="kb-tier-seg kb-tier-seg-b" style="width:${bPct}%" title="Bậc B: ${bCnt} (${bPct}%)"></div>` : ""}
            ${cPct > 0 ? `<div class="kb-tier-seg kb-tier-seg-c" style="width:${cPct}%" title="Bậc C: ${cCnt} (${cPct}%)"></div>` : ""}
          </div>
          <div class="kb-tier-legend">
            <span class="kb-tier-stat"><span class="kb-tier-dot is-s">S</span> ${sCnt} (${sPct}%)</span>
            <span class="kb-tier-stat"><span class="kb-tier-dot is-a">A</span> ${aCnt} (${aPct}%)</span>
            <span class="kb-tier-stat"><span class="kb-tier-dot is-b">B</span> ${bCnt} (${bPct}%)</span>
            <span class="kb-tier-stat"><span class="kb-tier-dot is-c">C</span> ${cCnt} (${cPct}%)</span>
          </div>
        </div>
      `
      : '<p class="panel-meta">Chưa có dữ liệu trang bị Mùa 19 — ưu tiên slam đồ bậc S (Quỷ Thư, Bùa Xanh, Thú Tượng, Vương Miện).</p>';

    const antiHealCls = totalGames >= 3 ? (antiHealPct >= 50 ? "is-ok" : antiHealPct < 40 ? "is-warn" : "") : "";
    const antiHealPillHtml =
      totalGames > 0
        ? `<span class="kb-antiheal-pill ${antiHealCls}">Giảm Hồi Máu: <strong>${antiHealGames}/${totalGames} (${antiHealPct}%)</strong></span>`
        : `<span class="kb-antiheal-pill">Mục tiêu Giảm Hồi Máu: <strong>≥ 50%</strong></span>`;

    // Show at most 3 high-signal alerts (prioritize real match warnings, fill with strengths)
    const prioritizedAlerts = [
      ...(audit.warnings || []).slice(0, 2).map((w) => ({ entry: w, fb: "warning" })),
      ...(audit.highlights || []).slice(0, 2).map((h) => ({ entry: h, fb: "synergy" })),
    ].slice(0, 3);

    const alertsHtml = prioritizedAlerts
      .map(({ entry, fb }) => {
        if (!entry) return "";
        const isStr = typeof entry === "string";
        const rawSev = isStr ? fb : String(entry.severity || fb).toLowerCase();
        const sev = rawSev === "critical" || rawSev === "danger" ? "danger" : rawSev === "warning" ? "warning" : "synergy";
        const title = isStr ? "" : entry.title || "";
        const detail = isStr ? entry : entry.detail || entry.tip || entry.message || "";
        const iconsHtml = !isStr && Array.isArray(entry.icons) ? renderKbIconsStrip(entry.icons, 20, 3) : "";
        const badgeText = sev === "danger" ? "Cần Tránh" : sev === "warning" ? "Lưu Ý" : "Điểm Mạnh";
        return `
          <div class="kb-audit-alert kb-alert-${sev}">
            <div class="kb-audit-alert-head">
              <span class="kb-tip-badge kb-badge-${sev}">${badgeText}</span>
              ${iconsHtml}
              ${title ? `<strong>${escapeHtml(title)}</strong>` : ""}
            </div>
            ${detail ? `<p class="kb-audit-alert-body">${escapeHtml(detail)}</p>` : ""}
          </div>
        `;
      })
      .join("");

    // Compact collapsible Set 19 Item Tier List (icon + name pills, full note on hover)
    let itemRefPanelHtml = "";
    if (kb && kb.item_tier_list) {
      const expanded = Boolean(state.kbItemRefExpanded);
      const tierRowsHtml = expanded
        ? ["S", "A", "B", "C"]
            .map((tier) => {
              const entries = Array.isArray(kb.item_tier_list?.[tier]) ? kb.item_tier_list[tier] : [];
              if (!entries.length) return "";
              const chips = entries
                .map((raw) => {
                  const it = normalizeKbItemRef(raw);
                  return `
                    <span class="kb-ref-item-pill" title="${escapeHtml(it.name)}${it.note ? " — " + escapeHtml(it.note) : ""}">
                      ${renderKbIconImg(it, "items", 20)}
                      <span>${escapeHtml(it.name)}</span>
                    </span>
                  `;
                })
                .join("");
              return `
                <div class="kb-tierlist-row is-compact">
                  <span class="kb-tierlist-emblem is-tier-${tier.toLowerCase()}">${tier}</span>
                  <div class="kb-tierlist-pills">${chips}</div>
                </div>
              `;
            })
            .join("")
        : "";

      itemRefPanelHtml = `
        <div class="kb-ref-wrap">
          <button
            type="button"
            class="btn btn-sm kb-ref-toggle-btn"
            data-toggle-kb-items="1"
            aria-expanded="${expanded ? "true" : "false"}"
            aria-controls="kbItemRefPanel"
          >
            <span>${expanded ? "▾ Ẩn" : "▸ Xem nhanh"} Bảng Trang Bị Mùa 19 (S / A / B / C)</span>
          </button>
          <div id="kbItemRefPanel" class="kb-item-ref-panel"${expanded ? "" : " hidden"}>
            <p class="panel-meta" style="margin:0;">Di chuột vào từng trang bị để xem ghi chú chi tiết.</p>
            <div class="kb-tierlist-rows">${tierRowsHtml}</div>
          </div>
        </div>
      `;
    }

    // Curated Quick Notes for Player's Top Played Champions ONLY (max 3 compact 1-line rows)
    const quickNotes = [];
    const seenQuickChamp = new Set();
    const flexTankNotes = kbInsights?.flex_tank_notes || {};

    // 1. Detected Tank Trap in match history (only if actually triggered)
    for (const trap of flexTankNotes.detected_traps || []) {
      if (quickNotes.length >= 3) break;
      const cid = resolveChamp(trap.champion_id || trap.id)?.id || trap.champion_id || trap.id;
      if (!cid || seenQuickChamp.has(cid)) continue;
      seenQuickChamp.add(cid);
      const prof = getChampionKbProfile(cid);
      quickNotes.push({
        cid,
        name: trap.champion_name || prof?.champion_name || champDisplayName(cid),
        cost: trap.cost || prof?.cost || 4,
        icon_url: trap.icon_url || prof?.icon_url || "",
        online_icon_url: trap.online_icon_url || prof?.online_icon_url || "",
        badge: cid === "DA_DrMundo19" ? "Bẫy 1–2 vòng đầu" : "Bẫy Solo Tank",
        badgeKind: "warning",
        text: prof?.oneLiner || trap.note || "",
      });
    }

    // 2. Top played champions with crisp hex / mechanic / avoid notes
    const candidateChamps = [];
    if (p.top_carry?.id) candidateChamps.push(p.top_carry.id);
    for (const mp of p.most_played?.champions || []) {
      if (mp?.id) candidateChamps.push(mp.id);
    }
    for (const rawCid of candidateChamps) {
      if (quickNotes.length >= 3) break;
      const cid = resolveChamp(rawCid)?.id || rawCid;
      if (!cid || seenQuickChamp.has(cid)) continue;
      const prof = getChampionKbProfile(cid);
      if (!prof || !prof.oneLiner) continue;
      seenQuickChamp.add(cid);
      const primaryBadge = prof.badges[0] || { kind: "info", text: "Mẹo Mùa 19" };
      quickNotes.push({
        cid,
        name: prof.champion_name,
        cost: prof.cost,
        icon_url: prof.icon_url,
        online_icon_url: prof.online_icon_url,
        badge: primaryBadge.text,
        badgeKind: primaryBadge.kind,
        text: prof.oneLiner,
      });
    }

    // Starter fallback (0 games): only 2 ultra-short highlights
    if (!quickNotes.length && totalGames === 0) {
      for (const cid of ["DA_Sona19", "DA_Alistar19"]) {
        const prof = getChampionKbProfile(cid);
        if (!prof) continue;
        const primaryBadge = prof.badges[0] || { kind: "info", text: "Lưu ý" };
        quickNotes.push({
          cid,
          name: prof.champion_name,
          cost: prof.cost,
          icon_url: prof.icon_url,
          online_icon_url: prof.online_icon_url,
          badge: primaryBadge.text,
          badgeKind: primaryBadge.kind,
          text: prof.oneLiner,
        });
      }
    }

    const quickNotesHtml = quickNotes.length
      ? `
        <div class="kb-player-quick-box">
          <div class="kb-player-quick-head">
            <span class="ai-bis-col-lbl">Lưu ý nhanh theo tướng bạn hay chơi</span>
            <a href="${escapeHtml(routeHref("/tier-list"))}" data-route="/tier-list" class="kb-quick-more-link">
              Xem xếp bài &amp; Tank Flex theo từng đội hình →
            </a>
          </div>
          <div class="kb-player-quick-list">
            ${quickNotes
              .map(
                (q) => `
                  <div class="kb-quick-row is-${escapeHtml(q.badgeKind)}" data-champ-id="${escapeHtml(q.cid)}">
                    ${renderKbIconImg({ id: q.cid, name: q.name, cost: q.cost, icon_url: q.icon_url, online_icon_url: q.online_icon_url }, "champions", 22)}
                    <strong class="kb-quick-name">${escapeHtml(q.name)}</strong>
                    <span class="${q.badgeKind === "hex" ? "kb-hex-badge" : `kb-tip-badge kb-badge-${escapeHtml(q.badgeKind)}`}">${escapeHtml(q.badge)}</span>
                    <span class="kb-quick-text">${escapeHtml(q.text)}</span>
                  </div>
                `
              )
              .join("")}
          </div>
        </div>
      `
      : "";

    return `
      <div class="ai-block ai-kb-block is-compact">
        <div class="kb-item-audit-card is-compact">
          <div class="kb-item-audit-head">
            <div>
              <h4 class="ai-sub-title">Kiểm Định Trang Bị &amp; Mẹo Nhanh Mùa 19</h4>
              <p class="panel-meta">${escapeHtml(kbInsights?.summary || "Đánh giá nhanh trang bị theo Meta Mùa 19.")}</p>
            </div>
            ${antiHealPillHtml}
          </div>
          ${tierBarHtml}
          ${alertsHtml ? `<div class="kb-audit-alerts">${alertsHtml}</div>` : ""}
          ${quickNotesHtml}
          ${itemRefPanelHtml}
        </div>
      </div>
    `;
  }

  function renderPlayerCoach() {
    if (!dom.playerCoachSection) return;
    const hasContent = Boolean(state.isPlayerLoading || state.playerError || state.playerAnalysis);
    if (dom.playerLandingCard) {
      dom.playerLandingCard.hidden = hasContent;
    }
    if (!hasContent) {
      dom.playerCoachSection.hidden = true;
      return;
    }

    dom.playerCoachSection.hidden = false;

    if (state.isPlayerLoading) {
      syncWatchPlayerButton();
      dom.playerIdentity.innerHTML = `
        <div class="player-avatar-badge">…</div>
        <div>
          <h2 class="player-id-title">Đang phân tích ${escapeHtml(state.lastSearchedRiotId)}…</h2>
          <p class="player-id-sub">Đang tự động định danh tài khoản, tổng hợp 50 trận gần nhất &amp; chạy AI Coach 5 trục…</p>
        </div>
      `;
      dom.playerCoachStatus.className = "player-coach-status";
      dom.playerCoachStatus.textContent = "Đang tải dữ liệu tài khoản, biểu đồ LP và giáo án AI Coaching…";
      dom.playerCoachStatus.hidden = false;
      dom.playerCoachBody.hidden = true;
      return;
    }

    if (state.playerError) {
      syncWatchPlayerButton();
      dom.playerIdentity.innerHTML = `
        <div class="player-avatar-badge">!</div>
        <div>
          <h2 class="player-id-title">Không thể tra cứu ${escapeHtml(state.lastSearchedRiotId || "tài khoản")}</h2>
          <p class="player-id-sub">Hãy kiểm tra lại tên người chơi, thử chọn máy chủ Tự động hoặc thêm #Tag (vd: RF N6M#139).</p>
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

    const view = getFilteredPlayerView(p);
    const primaryRank = (p.ranks || [])[0] || null;
    const profAv = getProfileAvatarIcons(p.profile_icon_id, p.profile_icon_url);
    const rankUrl = p.rank_icon_url || rankIconUrlClient(primaryRank?.tier);

    // Header Identity
    dom.playerIdentity.innerHTML = `
      <img
        class="player-avatar-img"
        src="${escapeHtml(profAv.src)}"
        alt="Ảnh đại diện ${escapeHtml(p.game_name)}"
        width="48"
        height="48"
        loading="lazy"
        draggable="false"
        ${onlineAttrs(profAv)}
      >
      <div>
        <h2 class="player-id-title">
          <span>${escapeHtml(p.game_name)}</span>
          <span class="player-tagline-muted">#${escapeHtml(p.tag_line)}</span>
          <span class="player-tag-pill">${escapeHtml(p.region.toUpperCase())} · Lv.${escapeHtml(p.summoner_level)}</span>
          <span class="player-tag-pill is-accent">${escapeHtml(p.playstyle_tag)}</span>
        </h2>
        <p class="player-id-sub">${escapeHtml(p.playstyle_summary)}</p>
      </div>
    `;

    // Alternatives bar (if multiple accounts matched name-only search)
    const alts = (Array.isArray(p.search_alternatives) ? p.search_alternatives : []).filter(
      (a) => a && isSupportedRegionClient(a.region)
    );
    if (dom.playerAlternativesBar) {
      if (alts.length) {
        dom.playerAlternativesBar.hidden = false;
        dom.playerAlternativesBar.innerHTML = `
          <span class="player-alts-label">Tài khoản khác trùng tên:</span>
          <div class="player-alts-chips">
            ${alts
              .map(
                (a) => `
                  <button
                    type="button"
                    class="chip-btn player-alt-chip"
                    data-switch-player="${escapeHtml(a.riot_id)}"
                    data-switch-region="${escapeHtml(a.region)}"
                    aria-label="Chuyển sang tài khoản ${escapeHtml(a.riot_id)} máy chủ ${escapeHtml(a.region.toUpperCase())}"
                  >
                    <strong>${escapeHtml(a.riot_id)}</strong>
                    <span>${escapeHtml(a.region.toUpperCase())}${a.rating ? ` · ${escapeHtml(a.rating)}` : ""}</span>
                  </button>
                `
              )
              .join("")}
          </div>
        `;
      } else {
        dom.playerAlternativesBar.hidden = true;
        dom.playerAlternativesBar.innerHTML = "";
      }
    }

    // Queue Filter Tabs (Tactics.tools top strip: ALL / RANKED / DOUBLE UP / HYPERROLL / NORMAL)
    if (dom.playerQueueTabs) {
      const tabs = [
        { key: "all", label: "Tất cả", count: view.queueCounts.all },
        { key: "1100", label: "Xếp hạng", count: view.queueCounts["1100"] },
        { key: "1160", label: "Cặp Đôi", count: view.queueCounts["1160"] },
        { key: "1130", label: "Siêu Tốc", count: view.queueCounts["1130"] },
        { key: "1090", label: "Đấu Thường", count: view.queueCounts["1090"] },
      ];
      dom.playerQueueTabs.innerHTML = tabs
        .map((t) => {
          const isSel = view.queueFilter === t.key;
          return `
            <button
              type="button"
              role="tab"
              class="queue-tab-btn ${isSel ? "is-active" : ""}"
              data-queue-filter="${escapeHtml(t.key)}"
              aria-selected="${isSel ? "true" : "false"}"
              aria-label="Lọc theo chế độ ${escapeHtml(t.label)} (${t.count} trận)"
            >
              <span>${escapeHtml(t.label)}</span>
              <span class="queue-tab-count">${escapeHtml(t.count)}</span>
            </button>
          `;
        })
        .join("");
    }

    syncWatchPlayerButton();
    renderLiveMatchCard(p);
    renderSpectatorTheaterCard(p);

    // Band 1A: Hero Rank Crest Card + 2x3 KPIs + Top Carry Banner
    if (dom.playerHeroRankCard) {
      const tierEn = primaryRank?.tier ? String(primaryRank.tier).toUpperCase() : "";
      const tierVi = TIER_VI_MAP[tierEn] || tierEn || "Chưa xếp hạng";
      const rankLine = primaryRank?.tier
        ? `${tierVi}${primaryRank.division ? " " + primaryRank.division : ""} · ${primaryRank.lp} LP`
        : "Chưa xếp hạng (Unranked)";
      let pctBadge = "";
      const regUpper = escapeHtml(String(p.region || "").toUpperCase());
      const rawPct = p.server_percentile != null ? Number(p.server_percentile) : null;
      const rawRank = p.server_rank != null && Number(p.server_rank) > 0 ? Math.round(Number(p.server_rank)) : null;
      if (rawPct != null && !Number.isNaN(rawPct)) {
        if (rawPct < 0.1) {
          pctBadge = rawRank
            ? `<span class="player-percentile-pill">Hạng #${escapeHtml(rawRank.toLocaleString("vi-VN"))} ${regUpper}</span>`
            : `<span class="player-percentile-pill">Top ${Math.max(0.01, rawPct).toFixed(2)}% ${regUpper}</span>`;
        } else {
          pctBadge = `<span class="player-percentile-pill">Top ${formatNumber(rawPct, 1)}% ${regUpper}</span>`;
        }
      } else if (rawRank) {
        pctBadge = `<span class="player-percentile-pill">Hạng #${escapeHtml(rawRank.toLocaleString("vi-VN"))} ${regUpper}</span>`;
      }
      const peakBadge = primaryRank?.peak_rating
        ? `<span class="player-peak-text">Đỉnh: ${escapeHtml(primaryRank.peak_rating)}</span>`
        : "";

      let topCarryHtml = "";
      if (p.top_carry) {
        const tc = p.top_carry;
        const chMeta = resolveChamp(tc.id);
        const tcIcons = getEntityIcons(
          { id: tc.id, icon_url: tc.icon_url || chMeta?.icon_url, online_icon_url: tc.online_icon_url || chMeta?.online_icon_url },
          "champions",
          tc.id
        );
        topCarryHtml = `
          <div class="hero-top-carry">
            <img class="hero-top-carry-img ${costClass(tc.cost)}" src="${escapeHtml(tcIcons.src)}" alt="Chủ lực tủ ${escapeHtml(tc.name)}" width="46" height="46" loading="lazy" draggable="false" ${onlineAttrs(tcIcons)}>
            <div class="hero-top-carry-info">
              <span class="hero-top-carry-tag">Chủ lực tủ (Top Carry)</span>
              <strong>${escapeHtml(tc.name)}</strong>
              <span class="panel-meta">${escapeHtml(tc.games)} trận · Hạng TB ${formatNumber(tc.avg_placement, 2)} · Top 4 ${formatPercent(tc.top4_rate, 1)}</span>
            </div>
          </div>
        `;
      }

      dom.playerHeroRankCard.innerHTML = `
        <div class="hero-crest-row">
          <div class="hero-crest-left">
            ${
              rankUrl
                ? `<img class="hero-rank-emblem" src="${escapeHtml(rankUrl)}" alt="Huy hiệu hạng ${escapeHtml(rankLine)}" width="68" height="68" loading="lazy" draggable="false">`
                : `<div class="hero-rank-emblem-fallback" aria-hidden="true">TFT</div>`
            }
            <div>
              <div class="hero-rank-title">${escapeHtml(rankLine)}</div>
              <div class="hero-rank-sub">
                ${pctBadge}
                ${peakBadge}
              </div>
            </div>
          </div>
        </div>
        <div class="hero-kpi-grid">
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Số trận</span><strong class="hero-kpi-val">${escapeHtml(view.games)}</strong></div>
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Hạng TB</span><strong class="hero-kpi-val">${view.games ? formatNumber(view.avgPlace, 2) : "—"}</strong></div>
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Top 4</span><strong class="hero-kpi-val">${escapeHtml(view.top4Count)}</strong></div>
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Top 4%</span><strong class="hero-kpi-val">${formatPercent(view.top4Rate, 1)}</strong></div>
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Thắng (#1)</span><strong class="hero-kpi-val">${escapeHtml(view.winCount)}</strong></div>
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Tỉ lệ Thắng</span><strong class="hero-kpi-val">${formatPercent(view.winRate, 1)}</strong></div>
        </div>
        ${topCarryHtml}
      `;
    }

    // Band 1B: Recent 20 Matches (2x10 Color-Coded Squares + 4 KPI Tiles)
    if (dom.playerRecent20Card) {
      const r20 = view.matches.slice(0, 20);
      const r20Avg = r20.length ? Math.round((r20.reduce((s, m) => s + Number(m.placement || 8), 0) / r20.length) * 100) / 100 : 0;
      const r20Top4 = r20.filter((m) => m.placement <= 4).length;
      const r20Won = r20.filter((m) => m.placement === 1).length;
      const lpDelta = view.recent20LpDelta;
      const lpText = lpDelta == null ? "—" : `${lpDelta >= 0 ? "+" : ""}${lpDelta} LP`;
      const lpCls = lpDelta == null ? "" : lpDelta >= 0 ? "is-pos" : "is-neg";

      const squaresHtml = r20
        .map(
          (m) => `
            <button
              type="button"
              class="recent20-sq ${placementBadgeClass(m.placement)}"
              data-jump-match="${escapeHtml(m.id)}"
              title="Top #${m.placement} · Lv.${m.level} · ${m.matched_comp_name || m.queue_name}"
              aria-label="Trận hạng ${m.placement}, nhấn để xem chi tiết trong lịch sử đấu"
            >
              ${escapeHtml(m.placement)}
            </button>
          `
        )
        .join("");

      dom.playerRecent20Card.innerHTML = `
        <h3 class="coach-card-title">
          <span>20 Trận Gần Nhất</span>
          <span class="panel-meta">${r20.length} trận · Nhấn ô để xem trận</span>
        </h3>
        ${
          r20.length
            ? `<div class="recent20-grid" role="group" aria-label="Lưới kết quả 20 trận gần nhất">${squaresHtml}</div>`
            : `<div class="empty-state"><span>Chưa có trận nào ở chế độ này.</span></div>`
        }
        <div class="recent20-summary-grid">
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Hạng TB</span><strong class="hero-kpi-val">${r20.length ? formatNumber(r20Avg, 2) : "—"}</strong></div>
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Top 4</span><strong class="hero-kpi-val">${escapeHtml(r20Top4)}</strong></div>
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Thắng</span><strong class="hero-kpi-val">${escapeHtml(r20Won)}</strong></div>
          <div class="hero-kpi-cell"><span class="hero-kpi-lbl">Biến động LP</span><strong class="hero-kpi-val ${lpCls}">${escapeHtml(lpText)}</strong></div>
        </div>
      `;
    }

    // Band 2A: LP Progression Line Chart
    if (dom.playerLpChartCard) {
      const w = state.playerLpWindow || 50;
      const pts = Array.isArray(p.rating_history) ? p.rating_history : [];
      dom.playerLpChartCard.innerHTML = `
        <div class="lp-card-head">
          <h3 class="coach-card-title">
            <span>Tiến Trình Rank &amp; Điểm LP</span>
          </h3>
          <div class="lp-window-group" role="group" aria-label="Chọn số trận hiển thị trên biểu đồ LP">
            <button type="button" class="chip-btn" data-lp-window="20" aria-pressed="${w === 20 ? "true" : "false"}" aria-label="Xem tiến trình 20 trận gần nhất">20 trận</button>
            <button type="button" class="chip-btn" data-lp-window="50" aria-pressed="${w === 50 ? "true" : "false"}" aria-label="Xem tiến trình 50 trận gần nhất">50 trận</button>
          </div>
        </div>
        <div class="lp-chart-wrap">${renderLpProgressionSvg(pts, w)}</div>
      `;
    }

    // Band 2B: Most Played Interactive Strip
    renderMostPlayedCard(p);

    // Band 3A: Pentagonal 5-Axis Radar Chart
    if (dom.playerRadarCard) {
      const axes = Array.isArray(p.radar_axes) ? p.radar_axes : [];
      dom.playerRadarCard.innerHTML = `
        <h3 class="coach-card-title">
          <span>Radar 5 Trục Lối Chơi (AI Coach)</span>
          <span class="panel-meta">Nhấn trục để xem giải thích</span>
        </h3>
        <div class="radar-wrap">${renderRadarPentagonSvg(axes, state.playerSelectedRadarAxis)}</div>
      `;
    }

    // Band 3B: 10-Metric Detailed Stats Table + 8-Bar Color-Coded Histogram
    if (dom.playerDetailStatsCard) {
      const maxH = Math.max(1, ...view.placements);
      const histHtml = view.placements
        .map((cnt, idx) => {
          const pct = Math.round((cnt / maxH) * 100);
          const pCls = placementBadgeClass(idx + 1);
          return `
            <div class="hist-col ${pCls}" title="Hạng #${idx + 1}: ${cnt} trận">
              <span class="hist-val">${escapeHtml(cnt)}</span>
              <div class="hist-bar-track"><div class="hist-bar-fill ${pCls}" style="height:${pct}%"></div></div>
              <span class="hist-lbl">#${idx + 1}</span>
            </div>
          `;
        })
        .join("");

      const dmgStr = view.avgDamage > 0 ? formatNumber(view.avgDamage, 1) : "—";
      const costStr = view.avgTeamCost > 0 ? `${formatNumber(view.avgTeamCost, 1)}g` : "—";
      const starStr = view.avgStar > 0 ? `${formatNumber(view.avgStar, 2)}★` : "—";
      const lvlStr = view.avgLevel > 0 ? formatNumber(view.avgLevel, 2) : "—";

      dom.playerDetailStatsCard.innerHTML = `
        <h3 class="coach-card-title">
          <span>Thông Số Chi Tiết &amp; Phân Bố Hạng</span>
          <span class="panel-meta">${escapeHtml(view.games)} trận</span>
        </h3>
        <div class="detail-metrics-grid">
          <div class="detail-metric-row"><span>Số trận</span><strong>${escapeHtml(view.games)}</strong></div>
          <div class="detail-metric-row"><span>Sát thương TB</span><strong title="Sát thương trung bình gây lên người chơi mỗi trận">${escapeHtml(dmgStr)}</strong></div>
          <div class="detail-metric-row"><span>Hạng TB</span><strong>${view.games ? formatNumber(view.avgPlace, 2) : "—"}</strong></div>
          <div class="detail-metric-row"><span>Vòng dừng TB</span><strong>${escapeHtml(view.avgElimRound)}</strong></div>
          <div class="detail-metric-row"><span>Top 4</span><strong>${formatPercent(view.top4Rate, 1)}</strong></div>
          <div class="detail-metric-row"><span>Sao trung bình</span><strong>${escapeHtml(starStr)}</strong></div>
          <div class="detail-metric-row"><span>Thắng (#1)</span><strong>${formatPercent(view.winRate, 1)}</strong></div>
          <div class="detail-metric-row"><span>Giá trị đội TB</span><strong>${escapeHtml(costStr)}</strong></div>
          <div class="detail-metric-row"><span>Cấp trung bình</span><strong>${escapeHtml(lvlStr)}</strong></div>
          <div class="detail-metric-row">
            <span title="Tỷ lệ trận bạn chơi các khung bài meta có tỷ lệ chọn cao / dễ bị tranh trong lobby">Độ tranh bài (?)</span>
            <strong>${formatPercent(view.contestedRate, 1)}</strong>
          </div>
        </div>
        <div class="placement-hist placement-hist-colored" aria-label="Biểu đồ phân bố thứ hạng từ 1 đến 8">${histHtml}</div>
      `;
    }

    // Band 4: Illustrated AI Coaching & Flex Playbook
    renderAiPlaybookCard(p, view);

    // Band 5: Full-Width Personalized Coaching Tips (Generic Comps Recs Removed)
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
    if (dom.playerTipsCard) {
      dom.playerTipsCard.innerHTML = `
        <h3 class="coach-card-title">
          <span>Nhận Xét &amp; Hành Động Cải Thiện</span>
          <span class="panel-meta">${(p.coaching_tips || []).length} nhận xét</span>
        </h3>
        <div class="coach-tips-grid">${tipsHtml}</div>
      `;
    }

    // Band 6: Full Match History with Expandable Top 1-8 Lobby Details
    const filteredMatches = view.matches;
    const visLimit = state.playerMatchesVisible || 15;
    const shownMatches = filteredMatches.slice(0, visLimit);
    const allMatchesRef = p.matches || [];

    const matchesHtml = shownMatches.length
      ? shownMatches
          .map((m) => {
            const origIdx = allMatchesRef.indexOf(m);
            const pCls = placementBadgeClass(m.placement);
            const isHighlighted = state.playerHighlightedMatchId && state.playerHighlightedMatchId === m.id;
            const isExpanded = state.expandedMatchIds.has(m.id);
            const augIds = Array.isArray(m.augment_ids) ? m.augment_ids : [];
            const augLabels = Array.isArray(m.augments) ? m.augments : [];
            const augCount = Math.max(augIds.length, augLabels.length);
            const augChips = [];
            for (let aIdx = 0; aIdx < augCount; aIdx += 1) {
              const rawRef = augIds[aIdx] || augLabels[aIdx];
              const fallbackLabel = augLabels[aIdx] || augIds[aIdx] || "";
              if (!rawRef && !fallbackLabel) continue;
              const augObj = resolveAugment(rawRef) || resolveAugment(fallbackLabel);
              const tileHtml = renderAugmentCrestTileHtml(
                augObj || { id: rawRef || fallbackLabel, name: fallbackLabel || rawRef },
                { mini: true }
              );
              if (tileHtml) augChips.push(tileHtml);
            }
            const augmentsStrip = augChips.length
              ? `<div class="match-augments-row" aria-label="Lõi nâng cấp đã chọn">${augChips.join("")}</div>`
              : "";

            const unitsStrip = (m.units || [])
              .map((u) => {
                const champMeta = resolveChamp(u.id) || resolveChamp(u.name);
                const cIcons = getEntityIcons(
                  {
                    id: u.id || champMeta?.id,
                    icon_url: u.icon_url || champMeta?.icon_url,
                    online_icon_url: u.online_icon_url || champMeta?.online_icon_url,
                  },
                  "champions",
                  u.id
                );
                const itemsHtml = (u.item_icons || [])
                  .slice(0, 3)
                  .map((icon, iIdx) => {
                    const itemId = String((u.items && u.items[iIdx]) || "").trim();
                    if (itemId.startsWith("$")) return "";
                    const itMeta = resolveItem(itemId);
                    const iName = (u.item_names && u.item_names[iIdx]) || (itMeta ? itemDisplayName(itMeta) : "Trang bị");
                    const iOnline = (u.item_online_icons && u.item_online_icons[iIdx]) || itMeta?.online_icon_url || "";
                    const iIcons = getEntityIcons(
                      {
                        id: itemId || itMeta?.id,
                        icon_url: icon || itMeta?.icon_url,
                        online_icon_url: iOnline,
                      },
                      "items",
                      itemId
                    );
                    if (!iIcons.src) return "";
                    return `
                      <img
                        src="${escapeHtml(iIcons.src)}"
                        alt="${escapeHtml(iName)}"
                        title="${escapeHtml(iName)}"
                        width="12"
                        height="12"
                        loading="lazy"
                        draggable="false"
                        ${onlineAttrs(iIcons)}
                      >
                    `;
                  })
                  .join("");
                const modalAttrs = champMeta
                  ? ` data-champ-id="${escapeHtml(champMeta.id)}" data-open-champ-modal="${escapeHtml(champMeta.id)}" tabindex="0" role="button" aria-label="Xem chi tiết tướng ${escapeHtml(u.name)} (${u.star} sao)"`
                  : "";
                return `
                  <div class="match-unit-chip"${modalAttrs} title="${escapeHtml(u.name)} (${u.star}★)">
                    <div class="match-unit-avatar ${costClass(u.cost)}">
                      <img
                        src="${escapeHtml(cIcons.src)}"
                        alt="${escapeHtml(u.name)}"
                        width="36"
                        height="36"
                        loading="lazy"
                        draggable="false"
                        ${onlineAttrs(cIcons)}
                      >
                      <span class="match-unit-star">${escapeHtml(u.star)}★</span>
                    </div>
                    ${itemsHtml ? `<div class="match-unit-items">${itemsHtml}</div>` : ""}
                  </div>
                `;
              })
              .join("");

            const metaBits = [
              `Lv.${m.level}`,
              m.round_label ? `Vòng ${m.round_label}` : "",
              m.duration_seconds ? formatDurationMmSs(m.duration_seconds) : "",
              m.team_cost ? `${m.team_cost}g` : "",
              m.avg_star ? `${formatNumber(m.avg_star, 1)}★` : "",
              m.queue_name,
              formatShortDate(m.played_at),
            ]
              .filter(Boolean)
              .join(" · ");

            const drawerHtml = isExpanded ? renderMatchLobbyDrawer(m, p) : "";

            return `
              <div class="match-row ${isHighlighted ? "is-highlighted" : ""} ${isExpanded ? "is-expanded" : ""}" data-match-id="${escapeHtml(m.id)}">
                <div class="match-row-head">
                  <div class="comp-title-wrap">
                    <span class="match-place-pill ${pCls}">Top #${escapeHtml(m.placement)}</span>
                    <span class="match-meta-text">${escapeHtml(metaBits)}</span>
                    ${m.lobby_avg_rating ? `<span class="match-lobby-pill">Phòng <strong>${escapeHtml(m.lobby_avg_rating)}</strong></span>` : ""}
                    ${m.matched_comp_name ? `<span class="patch-pill">${escapeHtml(m.matched_comp_name)}</span>` : ""}
                    ${m.bis_alignment != null ? `<span class="match-meta-text">BIS ${Math.round(m.bis_alignment)}%</span>` : ""}
                  </div>
                  <div class="comp-actions">
                    <button
                      type="button"
                      class="btn btn-sm btn-spectate-match ${state.spectatorMatchId === m.id ? "is-active" : ""}"
                      data-spectate-match="${escapeHtml(m.id)}"
                      aria-pressed="${state.spectatorMatchId === m.id ? "true" : "false"}"
                      aria-label="Mở trình xem bàn cờ 4x7 kiểu Spectator đủ 8 nhà cho trận hạng ${escapeHtml(m.placement)}"
                    >
                      Ngắm bàn cờ 4×7
                    </button>
                    <button
                      type="button"
                      class="btn btn-sm btn-match-detail-toggle"
                      data-toggle-match-detail="${escapeHtml(m.id)}"
                      aria-expanded="${isExpanded ? "true" : "false"}"
                      aria-label="${isExpanded ? "Thu gọn" : "Xem"} chi tiết bảng xếp hạng Top 1 đến Top 8 trận này"
                    >
                      ${isExpanded ? "Thu gọn Top 1–8 ▴" : "Chi tiết Top 1–8 ▾"}
                    </button>
                    <button
                      type="button"
                      class="btn btn-sm btn-team-code"
                      data-copy-team-code-match="${origIdx >= 0 ? origIdx : 0}"
                      aria-label="Sao chép mã Team Planner đội hình trận hạng ${escapeHtml(m.placement)} để dán thẳng vào game TFT"
                      title="Sao chép mã Team Planner của trận này"
                    >
                      Mã Team
                    </button>
                    <button
                      type="button"
                      class="btn btn-sm"
                      data-load-match="${origIdx >= 0 ? origIdx : 0}"
                      aria-label="Đưa đội hình trận hạng ${escapeHtml(m.placement)} lên bàn cờ 4x7"
                    >
                      Đưa lên bàn cờ
                    </button>
                  </div>
                </div>
                ${augmentsStrip}
                <div class="match-units-strip">${unitsStrip}</div>
                ${drawerHtml}
              </div>
            `;
          })
          .join("")
      : `<div class="empty-state"><span>Không có trận nào trong chế độ này. Hãy chuyển tab chế độ ở phía trên!</span></div>`;

    const remaining = filteredMatches.length - shownMatches.length;
    const loadMoreHtml =
      remaining > 0
        ? `
          <div class="matches-load-more">
            <button type="button" class="btn btn-sm" id="loadMoreMatchesBtn" data-load-more-matches="1" aria-label="Xem thêm ${remaining} trận đấu cũ hơn">
              Xem thêm ${remaining} trận (${shownMatches.length}/${filteredMatches.length})
            </button>
          </div>
        `
        : "";

    dom.playerMatchesCard.innerHTML = `
      <h3 class="coach-card-title">
        <span>Lịch Sử Đấu Chi Tiết Mùa 19 (Nhấn “Chi tiết Top 1–8” để soi đủ 8 nhà)</span>
        <span class="panel-meta">Hiển thị ${shownMatches.length} / ${filteredMatches.length} trận</span>
      </h3>
      <div class="player-matches-list">${matchesHtml}</div>
      ${loadMoreHtml}
    `;
  }

  function formatDurationMmSs(seconds) {
    const n = Math.max(0, Math.round(Number(seconds) || 0));
    if (!n) return "—";
    const mins = Math.floor(n / 60);
    const secs = n % 60;
    return `${mins}:${secs < 10 ? "0" : ""}${secs}`;
  }

  function localizeRatingTextClient(rawText) {
    const txt = String(rawText || "").trim();
    if (!txt) return "";
    const m = txt
      .toUpperCase()
      .match(/^(IRON|BRONZE|SILVER|GOLD|PLATINUM|EMERALD|DIAMOND|MASTER|GRANDMASTER|CHALLENGER)(?:\s+(IV|III|II|I)(?=\s|$))?(?:\s+(-?\d+)\s*LP)?/);
    if (!m) return txt;
    const viTier = TIER_VI_MAP[m[1]] || m[1];
    const div = m[2] || "";
    const lp = m[3] != null ? Number(m[3]) : null;
    const base = div ? `${viTier} ${div}` : viTier;
    return lp != null ? `${base} · ${lp} LP` : base;
  }

  function parseRawMatchDetailStatic(matchId, rawPayload, regionFallback = "vn", focusRiotId = "") {
    const info = rawPayload && typeof rawPayload.info === "object" ? rawPayload.info : {};
    const metaExtra = rawPayload && typeof rawPayload._metatft === "object" ? rawPayload._metatft : {};
    const pinfoByPuuid = new Map();
    for (const pi of metaExtra.participant_info || []) {
      if (pi && pi.puuid) pinfoByPuuid.set(String(pi.puuid), pi);
    }

    const prefix = String(matchId || "").split("_")[0].toLowerCase();
    const serverToReg = {
      vn2: "vn", vn: "vn", sg2: "sg", sg: "sg", tw2: "tw", tw: "tw", ph2: "ph", ph: "ph",
      th2: "th", th: "th", kr: "kr", na1: "na", na: "na", euw1: "euw", euw: "euw",
      eun1: "eune", eune: "eune", jp1: "jp", jp: "jp", oc1: "oce", oce: "oce",
      br1: "br", br: "br", la1: "lan", lan: "lan", la2: "las", las: "las",
      tr1: "tr", tr: "tr", ru1: "ru", ru: "ru", me1: "me", me: "me",
    };
    const defaultRegion = serverToReg[prefix] || regionFallback || "vn";
    const focusNorm = String(focusRiotId || "").trim().toLowerCase();
    const ratingNums = [];
    let maxLastRound = 0;

    const participants = (info.participants || [])
      .filter((rp) => rp && typeof rp === "object")
      .map((rp) => {
        const puuid = String(rp.puuid || "");
        const pinfo = pinfoByPuuid.get(puuid) || {};
        let gName = String(rp.riotIdGameName || "").trim();
        let tLine = String(rp.riotIdTagline || "").trim();
        if (!gName && pinfo.riot_id) {
          const parts = String(pinfo.riot_id).split("#");
          gName = (parts[0] || "").trim();
          tLine = (parts[1] || "").trim();
        }
        if (!gName) gName = "Người chơi";
        const riotIdFull = tLine ? `${gName}#${tLine}` : gName;
        const pReg = serverToReg[String(pinfo.summoner_region || "").toLowerCase()] || defaultRegion;
        const iconId = Number(pinfo.profile_icon_id || 29);
        const sLevel = Number(pinfo.summoner_level || 0);
        const rk = pinfo.ranked && typeof pinfo.ranked === "object" ? pinfo.ranked : {};
        const rawRating = String(rk.rating_text || "");
        const rankTextVi = localizeRatingTextClient(rawRating);
        const tierMatch = rawRating.toUpperCase().match(/^(IRON|BRONZE|SILVER|GOLD|PLATINUM|EMERALD|DIAMOND|MASTER|GRANDMASTER|CHALLENGER)/);
        const rankTier = tierMatch ? tierMatch[1] : "";
        if (rk.rating_numeric != null && !Number.isNaN(Number(rk.rating_numeric))) {
          ratingNums.push(Number(rk.rating_numeric));
        }

        const unitIds = [];
        const unitItemsById = new Map();
        let teamCost = 0;
        let starSum = 0;
        const units = [];

        for (const ru of rp.units || []) {
          if (!ru || typeof ru !== "object") continue;
          const rawCid = String(ru.character_id || ru.key || "");
          const ch = resolveChamp(rawCid) || (ru.name ? resolveChamp(ru.name) : null);
          const cid = ch ? ch.id : rawCid;
          if (!cid) continue;
          const cost = ch ? Number(ch.cost || 1) : Math.max(1, Number(ru.rarity || 0) + 1);
          const star = Math.max(1, Math.min(3, Number(ru.tier || ru.star || 1)));
          const mult = star === 1 ? 1 : star === 2 ? 3 : 9;
          teamCost += cost * mult;
          starSum += star;

          const itemIds = [];
          const itemNames = [];
          const itemIcons = [];
          const itemOnlineIcons = [];
          for (const rawIt of ru.itemNames || ru.items || []) {
            const rawStr = String(rawIt || "").trim();
            if (!rawStr || rawStr.startsWith("$")) continue;
            const it = resolveItem(rawStr);
            if (it) {
              itemIds.push(it.id);
              itemNames.push(itemDisplayName(it));
              itemIcons.push(it.icon_url || "");
              itemOnlineIcons.push(it.online_icon_url || "");
            } else {
              itemIds.push(rawStr);
              itemNames.push(rawStr);
              itemIcons.push("");
              itemOnlineIcons.push("");
            }
          }
          if (!unitIds.includes(cid)) unitIds.push(cid);
          if (itemIds.length) unitItemsById.set(cid, itemIds);
          units.push({
            id: cid,
            name: ch ? champDisplayName(ch) : String(ru.name || cid),
            cost,
            star,
            icon_url: ch?.icon_url || "",
            online_icon_url: ch?.online_icon_url || "",
            items: itemIds,
            item_names: itemNames,
            item_icons: itemIcons,
            item_online_icons: itemOnlineIcons,
          });
        }
        units.sort((a, b) => b.items.length - a.items.length || b.cost - a.cost || b.star - a.star || a.name.localeCompare(b.name));
        const avgStar = units.length ? Math.round((starSum / units.length) * 100) / 100 : 1.0;

        const rawActiveTraits = (Array.isArray(rp.traits) ? rp.traits : [])
          .filter((rt) => rt && typeof rt === "object" && (Number(rt.tier_current || 0) > 0 || Number(rt.style || 0) > 0))
          .sort((a, b) => Number(b.style || 0) - Number(a.style || 0) || Number(b.num_units || 0) - Number(a.num_units || 0))
          .map((rt) => {
            const rawKey = String(rt.name || "");
            const trMeta = resolveTrait(rawKey);
            return {
              id: trMeta ? trMeta.id : rawKey,
              name: trMeta ? traitDisplayName(trMeta) : rawKey,
              count: Number(rt.num_units || 1),
              style: Number(rt.style || rt.tier_current || 1),
              icon_url: trMeta?.icon_url || "",
              online_icon_url: trMeta?.online_icon_url || "",
            };
          });
        let computedTraits = rawActiveTraits;
        if (!computedTraits.length) {
          const unitEmblemCounts = new Map();
          for (const u of units) {
            for (const iid of u.items || []) {
              const it = resolveItem(iid);
              if (it && isEmblemItemClient(it)) {
                const tr = resolveEmblemTraitClient(it);
                if (tr) unitEmblemCounts.set(tr.id, (unitEmblemCounts.get(tr.id) || 0) + 1);
              }
            }
          }
          const computedTraitRows = unitEmblemCounts.size
            ? computeTraitsWithEmblemsClient(unitIds, unitEmblemCounts)
            : computeLocalTraits(unitIds, false);
          computedTraits = computedTraitRows
            .filter((t) => t.active_breakpoint != null)
            .map((t) => ({
              id: t.id,
              name: t.name,
              count: t.count,
              style: t.breakpoints && t.active_breakpoint >= t.breakpoints[t.breakpoints.length - 1] ? 3 : 2,
              icon_url: t.icon_url || "",
              online_icon_url: t.online_icon_url || "",
            }));
        }

        let bestComp = null;
        let bestOverlap = 0;
        for (const comp of state.baseComps || []) {
          const cSet = new Set(comp.champions || []);
          let overlap = 0;
          for (const uid of unitIds) if (cSet.has(uid)) overlap += 1;
          if (overlap > bestOverlap) {
            bestOverlap = overlap;
            bestComp = comp;
          }
        }
        if (bestOverlap < 3) bestComp = null;
        let bisAlign = null;
        if (bestComp && bestComp.core_items) {
          let hits = 0;
          let totalSlots = 0;
          for (const [rawU, rawIts] of Object.entries(bestComp.core_items)) {
            const chR = resolveChamp(rawU);
            const uid = chR ? chR.id : rawU;
            const built = unitItemsById.get(uid);
            if (!built || !built.length) continue;
            const targetSet = new Set((rawIts || []).map((ri) => resolveItem(ri)?.id || ri));
            totalSlots += Math.min(3, built.length);
            for (const bi of built) if (targetSet.has(bi)) hits += 1;
          }
          if (totalSlots > 0) bisAlign = Math.round((hits / totalSlots) * 1000) / 10;
        }

        const lastRnd = Number(rp.last_round || 0);
        if (lastRnd > maxLastRound) maxLastRound = lastRnd;
        const timeElim = Math.round(Number(rp.time_eliminated || 0));
        const isFocus =
          Boolean(focusNorm) && (riotIdFull.toLowerCase() === focusNorm || gName.toLowerCase() === focusNorm);

        const rawAugs = Array.isArray(rp.augments) ? rp.augments.filter(Boolean) : [];
        return {
          placement: Math.max(1, Math.min(8, Number(rp.placement || 8))),
          puuid,
          riot_id: riotIdFull,
          game_name: gName,
          tag_line: tLine,
          region: pReg,
          profile_icon_id: iconId,
          profile_icon_url: profileIconUrlClient(iconId),
          summoner_level: sLevel,
          rank_text: rankTextVi,
          rank_tier: rankTier,
          rank_icon_url: rankIconUrlClient(rankTier),
          is_focused_player: isFocus,
          level: Number(rp.level || 7),
          last_round: lastRnd,
          round_label: formatTftRoundClient(lastRnd),
          time_eliminated: timeElim,
          time_label: formatDurationMmSs(timeElim),
          gold_left: Number(rp.gold_left || 0),
          damage_dealt: Number(rp.total_damage_to_players || 0),
          players_eliminated: Number(rp.players_eliminated || 0),
          team_cost: teamCost,
          avg_star: avgStar,
          matched_comp_id: bestComp ? bestComp.id : null,
          matched_comp_name: bestComp ? bestComp.name : null,
          bis_alignment: bisAlign,
          team_planner_code: buildTeamPlannerCode(unitIds),
          units,
          traits: computedTraits.slice(0, 8),
          augments: rawAugs.map((a) => augmentDisplayName(a)),
          augment_ids: rawAugs,
        };
      })
      .sort((a, b) => a.placement - b.placement || b.last_round - a.last_round || b.team_cost - a.team_cost);

    let lobbyAvgRating = "";
    if (ratingNums.length) {
      const avgR = ratingNums.reduce((s, v) => s + v, 0) / ratingNums.length;
      let bestText = "";
      let bestDiff = 1e9;
      for (const pi of pinfoByPuuid.values()) {
        const rk = pi && typeof pi.ranked === "object" ? pi.ranked : {};
        if (rk.rating_numeric != null && rk.rating_text) {
          const diff = Math.abs(Number(rk.rating_numeric) - avgR);
          if (diff < bestDiff) {
            bestDiff = diff;
            bestText = String(rk.rating_text);
          }
        }
      }
      if (bestText) lobbyAvgRating = localizeRatingTextClient(bestText);
    }

    const qId = Number(info.queue_id || info.queueId || 1100);
    const durSec = Math.round(Number(info.game_length || 0)) || (participants.length ? Math.max(...participants.map((x) => x.time_eliminated)) : 0);
    const avgTeamCost = participants.length
      ? Math.round((participants.reduce((s, x) => s + x.team_cost, 0) / participants.length) * 10) / 10
      : 0;

    return {
      match_id: matchId,
      region: defaultRegion,
      patch: String(metaExtra.patch || state.syncMeta.livePatch || ""),
      queue_id: qId,
      queue_name: PLAYER_QUEUE_LABELS[qId] || "Xếp hạng",
      played_at: info.game_datetime ? new Date(info.game_datetime).toISOString() : "",
      duration_seconds: durSec,
      duration_label: formatDurationMmSs(durSec),
      lobby_avg_rating: lobbyAvgRating,
      avg_team_cost: avgTeamCost,
      max_round_label: maxLastRound ? formatTftRoundClient(maxLastRound) : "",
      participants,
    };
  }

  async function fetchMatchDetail(matchObj) {
    if (!matchObj || !matchObj.id) return;
    const mid = matchObj.id;
    if (state.matchDetailCache.has(mid) || state.matchDetailLoadingIds.has(mid)) return;

    state.matchDetailLoadingIds.add(mid);
    state.matchDetailErrors.delete(mid);
    renderPlayerCoach();

    const focusRiotId = state.playerAnalysis?.riot_id || "";
    const region = state.playerAnalysis?.region || state.lastSearchedRegion || "vn";
    const shardHint = ["1", "2", "3"].includes(String(matchObj.match_data_shard || "").trim())
      ? String(matchObj.match_data_shard).trim()
      : "";

    try {
      let detail = null;
      if (!state.staticMode) {
        try {
          const qs = new URLSearchParams({ region, focus_riot_id: focusRiotId });
          if (shardHint) qs.set("shard", shardHint);
          const payload = await fetchJson(`/api/match/${encodeURIComponent(mid)}?${qs.toString()}`);
          if (payload && Array.isArray(payload.participants) && payload.participants.length) {
            detail = payload;
          }
        } catch {
          // Fall through to direct CORS fetch for static GitHub Pages parity
        }
      }

      if (!detail) {
        const baseByShard = {
          "3": "https://matches3.metatft.com/",
          "2": "https://matches2.metatft.com/",
          "1": "https://matches1.metatft.com/",
        };
        const orderedBases = [];
        if (shardHint && baseByShard[shardHint]) orderedBases.push(baseByShard[shardHint]);
        for (const base of [
          "https://matches3.metatft.com/",
          "https://matches2.metatft.com/",
          "https://matches1.metatft.com/",
        ]) {
          if (!orderedBases.includes(base)) orderedBases.push(base);
        }
        const directUrls = orderedBases.map((base) => `${base}${encodeURIComponent(mid)}.json`);
        for (const u of directUrls) {
          try {
            const resp = await fetch(u);
            if (resp.ok) {
              const raw = await resp.json();
              if (raw && raw.info && Array.isArray(raw.info.participants)) {
                detail = parseRawMatchDetailStatic(mid, raw, region, focusRiotId);
                break;
              }
            }
          } catch {
            continue;
          }
        }
      }

      if (!detail || !Array.isArray(detail.participants) || !detail.participants.length) {
        throw new Error("Không tải được bảng chi tiết 8 người chơi của trận đấu này.");
      }
      state.matchDetailCache.set(mid, detail);
    } catch (err) {
      state.matchDetailErrors.set(mid, err?.message || "Không thể tải chi tiết trận đấu lúc này.");
    } finally {
      state.matchDetailLoadingIds.delete(mid);
      renderPlayerCoach();
    }
  }

  function toggleMatchDetail(matchId) {
    if (!matchId) return;
    if (state.expandedMatchIds.has(matchId)) {
      state.expandedMatchIds.delete(matchId);
      renderPlayerCoach();
      return;
    }
    state.expandedMatchIds.add(matchId);
    const matchObj = (state.playerAnalysis?.matches || []).find((m) => m.id === matchId);
    if (matchObj && !state.matchDetailCache.has(matchId)) {
      fetchMatchDetail(matchObj);
    } else {
      renderPlayerCoach();
    }
  }

  // ==========================================================================
  // Live Match Scout (Riot Spectator v5) + Auto-Watch + 8-Player 4x7 Spectator
  // ==========================================================================
  const LIVE_WATCH_POLL_SEC = 45;

  function estimateTftStageClient(elapsedSeconds) {
    const sec = Math.max(0, Math.round(Number(elapsedSeconds) || 0));
    if (sec < 90) return "Vòng 1-1 ~ 1-3 (Mở màn)";
    if (sec < 240) return "Vòng 2-1 ~ 2-3 (Lõi 1)";
    if (sec < 420) return "Vòng 2-4 ~ 2-7 (Chợ & Quái)";
    if (sec < 630) return "Vòng 3-1 ~ 3-3 (Lõi 2)";
    if (sec < 810) return "Vòng 3-4 ~ 3-7 (Giữa trận)";
    if (sec < 1050) return "Vòng 4-1 ~ 4-3 (Lõi 3 · Roll Lv.8)";
    if (sec < 1260) return "Vòng 4-4 ~ 4-7 (Chốt khung)";
    if (sec < 1560) return "Vòng 5-1 ~ 5-6 (Cuối trận)";
    if (sec < 1860) return "Vòng 6-1 ~ 6-6 (Top 4)";
    return "Vòng 7-1+ (Chung kết)";
  }

  function formatRelativeTimeAgoClient(isoText) {
    if (!isoText) return "";
    const dt = new Date(isoText);
    if (Number.isNaN(dt.getTime())) return "";
    const diffSec = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
    if (diffSec < 60) return "vừa xong";
    const mins = Math.floor(diffSec / 60);
    if (mins < 60) return `${mins} phút trước`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours} giờ trước`;
    const days = Math.floor(hours / 24);
    return `${days} ngày trước`;
  }

  function currentLiveElapsedSeconds() {
    if (!state.liveMatchData || !state.liveMatchData.in_game) return 0;
    const base = Number(state.liveMatchElapsedBaseSec || state.liveMatchData.elapsed_seconds || 0);
    const delta = state.liveMatchFetchedAtMs ? Math.max(0, Math.floor((Date.now() - state.liveMatchFetchedAtMs) / 1000)) : 0;
    return base + delta;
  }

  function syncWatchPlayerButton() {
    const btn = dom.watchPlayerBtn;
    if (!btn) return;
    const canWatch = Boolean(state.playerAnalysis && !state.isPlayerLoading && !state.playerError);
    btn.disabled = !canWatch;
    if (canWatch && state.liveWatchActive) {
      btn.classList.add("is-watching");
      btn.setAttribute("aria-pressed", "true");
      btn.innerHTML = `<span class="live-pulse-dot" aria-hidden="true"></span><span>${
        state.liveWatchChecking ? "Đang kiểm tra…" : `Đang theo dõi · ${state.liveWatchCountdown}s`
      }</span>`;
    } else {
      btn.classList.remove("is-watching");
      btn.setAttribute("aria-pressed", "false");
      btn.textContent = "Theo dõi trận";
    }
  }

  function stopLiveWatch({ keepLiveData = false } = {}) {
    state.liveWatchActive = false;
    state.liveWatchCountdown = LIVE_WATCH_POLL_SEC;
    state.liveWatchNextPollAtMs = 0;
    if (!keepLiveData) {
      state.liveMatchData = null;
      state.isLiveMatchLoading = false;
      state.liveWatchNewMatchAlert = null;
      state.liveMatchElapsedBaseSec = 0;
      state.liveMatchFetchedAtMs = 0;
      state.liveWatchChecking = false;
    } else {
      const curRid = state.playerAnalysis?.riot_id || "";
      state.liveWatchChecking = Boolean(curRid && liveWatchInFlightKey === curRid);
    }
    if (liveWatchTickTimer && !(state.liveMatchData && state.liveMatchData.in_game)) {
      window.clearInterval(liveWatchTickTimer);
      liveWatchTickTimer = null;
    }
    syncWatchPlayerButton();
  }

  function syncLiveTickerStep() {
    if (state.activeRoute !== "player" || !state.playerAnalysis) {
      if (!state.liveWatchActive && liveWatchTickTimer) {
        window.clearInterval(liveWatchTickTimer);
        liveWatchTickTimer = null;
      }
      return;
    }

    if (state.liveMatchData && state.liveMatchData.in_game) {
      const elapsed = currentLiveElapsedSeconds();
      const clockEl = document.getElementById("liveMatchClockVal");
      if (clockEl) clockEl.textContent = formatDurationMmSs(elapsed);
      const stageEl = document.getElementById("liveMatchStageVal");
      if (stageEl) stageEl.textContent = estimateTftStageClient(elapsed);
    }

    if (state.liveWatchActive && !state.liveWatchChecking) {
      if (document.hidden) return;
      if (!state.liveWatchNextPollAtMs) {
        state.liveWatchNextPollAtMs = Date.now() + (state.liveWatchCountdown || LIVE_WATCH_POLL_SEC) * 1000;
      }
      const remSec = Math.max(0, Math.ceil((state.liveWatchNextPollAtMs - Date.now()) / 1000));
      state.liveWatchCountdown = remSec;
      syncWatchPlayerButton();
      const barCd = document.getElementById("liveWatchBarCountdown");
      if (barCd) barCd.textContent = `${state.liveWatchCountdown}s`;
      if (remSec <= 0) {
        pollLiveWatchCycle();
      }
    } else if (!state.liveWatchActive && !(state.liveMatchData && state.liveMatchData.in_game)) {
      if (liveWatchTickTimer) {
        window.clearInterval(liveWatchTickTimer);
        liveWatchTickTimer = null;
      }
    }
  }

  function ensureLiveTickerRunning() {
    if (liveWatchTickTimer) return;
    liveWatchTickTimer = window.setInterval(syncLiveTickerStep, 1000);
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    if (state.activeRoute === "player" && state.playerAnalysis) {
      syncLiveTickerStep();
    }
  });

  async function fetchLiveMatchForCurrentPlayer({ refresh = false, silent = false } = {}) {
    const p = state.playerAnalysis;
    if (!p || !p.riot_id) return null;
    const expectedRiotId = p.riot_id;

    if (state.staticMode) {
      state.liveMatchData = {
        status: "static_mode",
        in_game: false,
        riot_api_configured: false,
        checked_at: new Date().toISOString(),
        region: p.region || "vn",
        riot_id: p.riot_id,
      };
      state.isLiveMatchLoading = false;
      if (!silent) renderLiveMatchCard(p);
      return state.liveMatchData;
    }

    if (!silent) {
      state.isLiveMatchLoading = true;
      renderLiveMatchCard(p);
    }

    try {
      const qs = new URLSearchParams({
        riot_id: p.riot_id,
        region: p.region || state.lastSearchedRegion || "vn",
        refresh: refresh ? "true" : "false",
      });
      const data = await fetchJson(`/api/player/live?${qs.toString()}`);
      if (!state.playerAnalysis || state.playerAnalysis.riot_id !== expectedRiotId) return null;
      state.liveMatchData = data;
      if (data && data.in_game) {
        state.liveMatchElapsedBaseSec = Number(data.elapsed_seconds || 0);
        state.liveMatchFetchedAtMs = Date.now();
        ensureLiveTickerRunning();
      } else {
        state.liveMatchElapsedBaseSec = 0;
        state.liveMatchFetchedAtMs = 0;
      }
      return data;
    } catch (err) {
      if (!state.playerAnalysis || state.playerAnalysis.riot_id !== expectedRiotId) return null;
      const isMissingApi = err && err.status === 404;
      state.liveMatchData = isMissingApi
        ? {
            status: "static_mode",
            in_game: false,
            riot_api_configured: false,
            checked_at: new Date().toISOString(),
            region: p.region || "vn",
            riot_id: p.riot_id,
          }
        : {
            status: "unavailable",
            in_game: false,
            riot_api_configured: true,
            note: err?.message || "Tạm thời không kiểm tra được trạng thái trận trực tiếp từ máy chủ.",
            checked_at: new Date().toISOString(),
            region: p.region || "vn",
            riot_id: p.riot_id,
          };
      return state.liveMatchData;
    } finally {
      state.isLiveMatchLoading = false;
      if (state.playerAnalysis && state.playerAnalysis.riot_id === expectedRiotId) {
        renderLiveMatchCard(state.playerAnalysis);
      }
    }
  }

  async function pollLiveWatchCycle({ manual = false } = {}) {
    const p = state.playerAnalysis;
    if (!p || !p.riot_id) return;
    const expectedRiotId = p.riot_id;
    if (liveWatchInFlightKey === expectedRiotId || state.liveWatchChecking) {
      if (manual) {
        showSyncToast("Đang kiểm tra trạng thái trận đấu, vui lòng đợi…");
      }
      return;
    }
    const pollSeq = ++liveWatchPollSeq;
    liveWatchInFlightKey = expectedRiotId;
    const prevTopId = (p.matches && p.matches[0] && p.matches[0].id) || "";
    const wasInGame = Boolean(state.liveMatchData && state.liveMatchData.in_game);
    let toasted = false;

    state.liveWatchChecking = true;
    syncWatchPlayerButton();
    renderLiveMatchCard(p);

    try {
      const liveResp = await fetchLiveMatchForCurrentPlayer({ refresh: true, silent: true });
      if (!state.playerAnalysis || state.playerAnalysis.riot_id !== expectedRiotId) return;

      // Quietly check for a newly completed match so Spectator 4x7 updates automatically
      let freshAnalysis = null;
      const parsed = parseRiotIdClient(p.riot_id);
      if (state.staticMode) {
        freshAnalysis = await fetchStaticPlayerFromMetaTFT(parsed.name, parsed.tag, p.region || "vn", true).catch(() => null);
      } else {
        const params = new URLSearchParams({
          riot_id: p.riot_id,
          region: p.region || "vn",
          refresh: "true",
        });
        freshAnalysis = await fetchJson(`/api/player?${params.toString()}`).catch(() => null);
      }

      if (!state.playerAnalysis || state.playerAnalysis.riot_id !== expectedRiotId) return;
      if (freshAnalysis && Array.isArray(freshAnalysis.matches) && freshAnalysis.matches.length) {
        const newTop = freshAnalysis.matches[0];
        if (newTop && newTop.id && newTop.id !== prevTopId) {
          state.playerAnalysis = freshAnalysis;
          state.liveWatchNewMatchAlert = {
            matchId: newTop.id,
            placement: newTop.placement,
            compName: newTop.matched_comp_name || "Đội hình Flex",
            detectedAt: new Date().toISOString(),
          };
          showSyncToast(`Ván mới vừa kết thúc: Top #${newTop.placement} (${newTop.matched_comp_name || "Set 19"})!`);
          toasted = true;
          fetchMatchDetail(newTop);
        } else if (wasInGame && liveResp && !liveResp.in_game) {
          showSyncToast("Trận đấu vừa kết thúc — đang chờ Riot đồng bộ kết quả cuối trận…");
          toasted = true;
        }
      }

      if (manual && !toasted) {
        if (liveResp && liveResp.in_game) {
          showSyncToast("Đã cập nhật dữ liệu trận đang diễn ra!");
        } else if (liveResp && liveResp.status === "unavailable") {
          showSyncToast(liveResp.note || "Tạm thời không kiểm tra được trạng thái trận trực tiếp.");
        } else {
          showSyncToast("Đã kiểm tra xong — hiện chưa có ván mới hơn.");
        }
      }
    } finally {
      if (pollSeq === liveWatchPollSeq) {
        liveWatchInFlightKey = "";
        state.liveWatchChecking = false;
      }
      if (state.liveWatchActive && state.playerAnalysis && state.playerAnalysis.riot_id === expectedRiotId) {
        state.liveWatchCountdown = LIVE_WATCH_POLL_SEC;
        state.liveWatchNextPollAtMs = Date.now() + LIVE_WATCH_POLL_SEC * 1000;
      } else {
        state.liveWatchCountdown = LIVE_WATCH_POLL_SEC;
        state.liveWatchNextPollAtMs = 0;
      }
      syncWatchPlayerButton();
      if (state.playerAnalysis && state.playerAnalysis.riot_id === expectedRiotId) {
        renderPlayerCoach();
      }
    }
  }

  function toggleLiveWatch(forceEnable = null) {
    if (!state.playerAnalysis || state.isPlayerLoading || state.playerError) return;
    const next = forceEnable != null ? Boolean(forceEnable) : !state.liveWatchActive;
    if (next) {
      state.liveWatchActive = true;
      state.liveWatchCountdown = LIVE_WATCH_POLL_SEC;
      state.liveWatchNextPollAtMs = Date.now() + LIVE_WATCH_POLL_SEC * 1000;
      syncWatchPlayerButton();
      ensureLiveTickerRunning();
      renderLiveMatchCard(state.playerAnalysis);
      pollLiveWatchCycle();
    } else {
      stopLiveWatch({ keepLiveData: true });
      renderLiveMatchCard(state.playerAnalysis);
    }
  }

  function classifySpectatorUnitRole(unit, champ) {
    const baseRole = classifyRole(champ);
    const itemsLow = (unit.items || []).map((id) => String(id || "").toLowerCase()).join(" ");
    const hasTankItems =
      /warmog|bramble|dragonclaw|gargoyle|sunfire|steadfast|protector|evenshroud|crownguard|redemption|ionic|adaptivehelm|spiritvisage/.test(
        itemsLow
      );
    const hasCarryItems =
      /guinsoo|infinityedge|lastwhisper|shojin|jeweled|rabadon|bluebuff|deathblade|giantslayer|kraken|nashor|archangel|redbuff|voidstaff|statikk|runaan/.test(
        itemsLow
      );
    if (hasTankItems && !hasCarryItems) return 0;
    if (hasCarryItems && baseRole === 0 && (champ?.range || 1) >= 2) return 2;
    return baseRole;
  }

  function buildSpectatorBoardSlots(participant) {
    const slots = Array(BOARD_SIZE).fill(null);
    if (!participant || !Array.isArray(participant.units)) return slots;

    const matchedComp = participant.matched_comp_id ? findCompById(participant.matched_comp_id) : null;
    const compPosMap = new Map();
    if (matchedComp && matchedComp.positioning) {
      for (const [rawCid, hexRaw] of Object.entries(matchedComp.positioning)) {
        const ch = resolveChamp(rawCid);
        const cid = ch ? ch.id : rawCid;
        const hexIdx = Number(hexRaw);
        if (cid && Number.isInteger(hexIdx) && hexIdx >= 0 && hexIdx < BOARD_SIZE) {
          compPosMap.set(cid, hexIdx);
        }
      }
    }

    const kbPosMap = new Map();
    const kbChamps = state.knowledgeBase?.champions || {};
    for (const [k, entry] of Object.entries(kbChamps)) {
      if (!entry || !entry.positioning) continue;
      const ch = resolveChamp(k) || resolveChamp(entry.name || "");
      const cid = ch ? ch.id : k;
      const m = String(entry.positioning).match(/Hàng\s*([1-4])\s*[-–·,\s]*Cột\s*([1-7])/i);
      if (m) {
        const row = Number(m[1]) - 1;
        const col = Number(m[2]) - 1;
        const idx = row * BOARD_COLS + col;
        if (idx >= 0 && idx < BOARD_SIZE) kbPosMap.set(cid, idx);
      }
    }

    const unitsSorted = participant.units
      .slice()
      .sort((a, b) => (b.items?.length || 0) - (a.items?.length || 0) || (b.cost || 1) - (a.cost || 1) || (b.star || 1) - (a.star || 1));

    const remaining = [];
    for (const u of unitsSorted) {
      const ch = resolveChamp(u.id) || resolveChamp(u.name);
      const cid = ch ? ch.id : u.id;
      const preferredHex = kbPosMap.has(cid) ? kbPosMap.get(cid) : compPosMap.has(cid) ? compPosMap.get(cid) : null;
      if (preferredHex != null && !slots[preferredHex]) {
        slots[preferredHex] = u;
      } else {
        remaining.push({ unit: u, champ: ch });
      }
    }

    remaining.sort((a, b) => classifySpectatorUnitRole(a.unit, a.champ) - classifySpectatorUnitRole(b.unit, b.champ));
    for (const { unit, champ } of remaining) {
      const roleTier = classifySpectatorUnitRole(unit, champ);
      const order =
        roleTier === 0
          ? [3, 2, 4, 1, 5, 0, 6, 10, 9, 11, 8, 12, 7, 13]
          : roleTier === 1
          ? [10, 9, 11, 8, 12, 7, 13, 3, 2, 4, 1, 5, 0, 6]
          : [21, 27, 22, 26, 23, 25, 24, 14, 20, 15, 19, 16, 18, 17];
      let slot = order.find((idx) => !slots[idx]);
      if (slot === undefined) slot = slots.indexOf(null);
      if (slot !== -1) slots[slot] = unit;
    }
    return slots;
  }

  function analyzeLobbyContention(participants) {
    const compCounts = new Map();
    const carryCounts = new Map();
    for (const pt of participants || []) {
      if (pt.matched_comp_name) {
        if (!compCounts.has(pt.matched_comp_name)) compCounts.set(pt.matched_comp_name, []);
        compCounts.get(pt.matched_comp_name).push(`#${pt.placement} ${pt.game_name}`);
      }
      const seenU = new Set();
      for (const u of pt.units || []) {
        if (!u || !u.id || seenU.has(u.id)) continue;
        if ((u.items && u.items.length >= 2) || Number(u.cost || 1) >= 4) {
          seenU.add(u.id);
          if (!carryCounts.has(u.id)) carryCounts.set(u.id, { unit: u, players: [] });
          carryCounts.get(u.id).players.push(`#${pt.placement} ${pt.game_name}`);
        }
      }
    }
    const contestedComps = Array.from(compCounts.entries())
      .filter(([, pl]) => pl.length >= 2)
      .sort((a, b) => b[1].length - a[1].length)
      .slice(0, 3);
    const contestedUnits = Array.from(carryCounts.values())
      .filter((entry) => entry.players.length >= 2)
      .sort((a, b) => b.players.length - a.players.length || (b.unit.cost || 1) - (a.unit.cost || 1))
      .slice(0, 5);
    return { contestedComps, contestedUnits };
  }

  function resolveFocusedParticipantIndex(detail, playerAnalysis, matchObj = null) {
    const parts = detail?.participants || [];
    if (!parts.length) return -1;
    const focusRiotId = String(playerAnalysis?.riot_id || "").trim().toLowerCase();
    const focusPuuid = String(playerAnalysis?.puuid || "").trim();
    const focusGameName = String(playerAnalysis?.game_name || "").trim().toLowerCase();
    if (focusRiotId) {
      const byId = parts.findIndex((pt) => String(pt.riot_id || "").trim().toLowerCase() === focusRiotId);
      if (byId >= 0) return byId;
    }
    if (focusPuuid) {
      const byPuuid = parts.findIndex((pt) => pt.puuid && String(pt.puuid).trim() === focusPuuid);
      if (byPuuid >= 0) return byPuuid;
    }
    if (focusGameName) {
      const byName = parts.findIndex((pt) => String(pt.game_name || "").trim().toLowerCase() === focusGameName);
      if (byName >= 0) return byName;
    }
    if (matchObj && matchObj.placement != null) {
      const byPl = parts.findIndex((pt) => pt.placement === matchObj.placement);
      if (byPl >= 0) return byPl;
    }
    return parts.findIndex((pt) => pt.is_focused_player);
  }

  function findFocusedParticipantIdx(detail, playerAnalysis, matchObj = null) {
    const idx = resolveFocusedParticipantIndex(detail, playerAnalysis, matchObj);
    return idx >= 0 ? idx : 0;
  }

  function openSpectatorMatch(matchId, { scroll = true, playerIdx = null } = {}) {
    const p = state.playerAnalysis;
    if (!p || !Array.isArray(p.matches) || !p.matches.length) return;
    const targetMatch = matchId ? p.matches.find((m) => m.id === matchId) : p.matches[0];
    if (!targetMatch) return;

    state.spectatorMatchId = targetMatch.id;
    state.liveWatchNewMatchAlert = null;
    const cached = state.matchDetailCache.get(targetMatch.id);
    if (cached) {
      state.spectatorPlayerIdx =
        playerIdx != null ? Math.max(0, Math.min(cached.participants.length - 1, Number(playerIdx))) : findFocusedParticipantIdx(cached, p, targetMatch);
      renderPlayerCoach();
    } else {
      state.spectatorPlayerIdx = playerIdx != null ? Number(playerIdx) : -1;
      if (state.matchDetailLoadingIds.has(targetMatch.id)) {
        renderPlayerCoach();
      } else {
        fetchMatchDetail(targetMatch);
      }
    }

    if (scroll && dom.playerSpectatorCard) {
      window.requestAnimationFrame(() => {
        dom.playerSpectatorCard.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    }
  }

  function closeSpectatorMatch() {
    state.spectatorMatchId = null;
    state.spectatorPlayerIdx = 0;
    renderPlayerCoach();
  }

  function renderLiveMatchCard(p) {
    if (!dom.playerLiveMatchCard) return;
    const live = state.liveMatchData;
    const latestMatch = (p.matches || [])[0] || null;
    const alert = state.liveWatchNewMatchAlert;

    const newMatchBannerHtml = alert
      ? `
        <div class="live-new-match-alert" role="status">
          <div class="live-new-match-copy">
            <span class="live-new-badge">VÁN MỚI VỪA XONG</span>
            <strong>Top #${escapeHtml(alert.placement)} · ${escapeHtml(alert.compName)}</strong>
          </div>
          <button
            type="button"
            class="btn btn-sm btn-primary"
            data-open-spectator-match="${escapeHtml(alert.matchId)}"
            aria-label="Mở trình xem bàn cờ 4x7 đủ 8 nhà của trận vừa kết thúc"
          >
            Ngắm bàn cờ 4×7 ngay
          </button>
        </div>
      `
      : "";

    // Case 1: Confirmed LIVE IN-GAME via Riot spectator-tft-v5
    if (live && live.in_game) {
      const elapsed = currentLiveElapsedSeconds();
      const stageTxt = estimateTftStageClient(elapsed);
      const parts = Array.isArray(live.participants) ? live.participants : [];

      const contestedPills = [
        ...(live.contested_comps || []).map(
          (c) => `
            <span class="live-contest-pill is-comp">
              <strong>${escapeHtml(c.contesters)} nhà</strong> hay đánh ${escapeHtml(c.comp_name)}
            </span>
          `
        ),
        ...(live.contested_units || []).slice(0, 4).map((u) => {
          const chMeta = resolveChamp(u.champion_id);
          const uIcons = getEntityIcons(
            { id: u.champion_id, icon_url: u.icon_url || chMeta?.icon_url, online_icon_url: u.online_icon_url || chMeta?.online_icon_url },
            "champions",
            u.champion_id
          );
          return `
            <span class="live-contest-pill is-unit" title="Hay chơi bởi: ${escapeHtml((u.players || []).join(", "))}">
              ${
                uIcons.src
                  ? `<img src="${escapeHtml(uIcons.src)}" alt="${escapeHtml(u.champion_name)}" width="16" height="16" loading="lazy" draggable="false" ${onlineAttrs(uIcons)}>`
                  : ""
              }
              <span>${escapeHtml(u.champion_name)} (${escapeHtml(u.contesters)} nhà)</span>
            </span>
          `;
        }),
      ].join("");

      const lobbyCardsHtml = parts
        .map((lp) => {
          const lpAv = getProfileAvatarIcons(lp.profile_icon_id, lp.profile_icon_url);
          const favUnitsHtml = (lp.favorite_units || [])
            .map((u) => {
              const chMeta = resolveChamp(u.id);
              const uIcons = getEntityIcons(
                { id: u.id, icon_url: u.icon_url || chMeta?.icon_url, online_icon_url: u.online_icon_url || chMeta?.online_icon_url },
                "champions",
                u.id
              );
              if (!uIcons.src) return "";
              return `
                <img
                  class="live-fav-unit ${costClass(u.cost)}"
                  src="${escapeHtml(uIcons.src)}"
                  alt="${escapeHtml(u.name)}"
                  title="Tướng tủ: ${escapeHtml(u.name)}"
                  width="24"
                  height="24"
                  loading="lazy"
                  draggable="false"
                  ${onlineAttrs(uIcons)}
                >
              `;
            })
            .join("");

          return `
            <div class="live-lobby-player ${lp.is_focused_player ? "is-me" : ""} ${lp.is_streamer_mode ? "is-anon" : ""}">
              <div class="live-lp-head">
                <img
                  class="live-lp-avatar"
                  src="${escapeHtml(lpAv.src)}"
                  alt="${escapeHtml(lp.riot_id)}"
                  width="28"
                  height="28"
                  loading="lazy"
                  draggable="false"
                  ${onlineAttrs(lpAv)}
                >
                <div class="live-lp-id">
                  ${
                    lp.is_streamer_mode
                      ? `<span class="live-lp-name">${escapeHtml(lp.game_name)}</span>`
                      : `<button
                          type="button"
                          class="lobby-scout-btn"
                          data-scout-player="${escapeHtml(lp.riot_id)}"
                          data-scout-region="${escapeHtml(lp.region || p.region || "vn")}"
                          aria-label="Tra cứu hồ sơ đối thủ ${escapeHtml(lp.riot_id)}"
                        >${escapeHtml(lp.riot_id)}</button>`
                  }
                  <span class="live-lp-rank">
                    ${escapeHtml(lp.rank_text || (lp.is_streamer_mode ? "Chế độ Streamer Mode" : "Chưa có hạng"))}
                  </span>
                </div>
                ${lp.is_focused_player ? '<span class="lobby-me-tag">ĐANG XEM</span>' : ""}
                ${
                  lp.playstyle_badge && !lp.is_focused_player
                    ? `<span class="live-style-badge">${escapeHtml(lp.playstyle_badge)}</span>`
                    : ""
                }
              </div>
              <div class="live-lp-body">
                <div class="live-lp-metrics">
                  ${
                    lp.avg_placement != null
                      ? `<span>TB <strong>${formatNumber(lp.avg_placement, 2)}</strong></span><span>Top 4 <strong>${formatPercent(lp.top4_rate, 0)}</strong></span>`
                      : `<span>${lp.is_streamer_mode ? "Ẩn thông tin trong trận" : "Ít dữ liệu mùa 19"}</span>`
                  }
                </div>
                ${
                  lp.likely_comps && lp.likely_comps.length
                    ? `<div class="live-lp-comps">${lp.likely_comps.map((c) => `<span class="live-comp-chip">${escapeHtml(c)}</span>`).join("")}</div>`
                    : ""
                }
                ${favUnitsHtml ? `<div class="live-lp-units">${favUnitsHtml}</div>` : ""}
              </div>
            </div>
          `;
        })
        .join("");

      dom.playerLiveMatchCard.className = "coach-card player-live-card is-live-active";
      dom.playerLiveMatchCard.innerHTML = `
        ${newMatchBannerHtml}
        <div class="live-card-top">
          <div class="live-status-lead">
            <span class="live-pill-badge">
              <span class="live-pulse-dot" aria-hidden="true"></span>
              <span>LIVE · ĐANG TRONG TRẬN</span>
            </span>
            <span class="live-meta-pill"><strong>${escapeHtml(live.queue_name || "Đấu Trường Chân Lý")}</strong></span>
            <span class="live-meta-pill">Thời gian <strong id="liveMatchClockVal">${escapeHtml(formatDurationMmSs(elapsed))}</strong></span>
            <span class="live-meta-pill"><strong id="liveMatchStageVal">${escapeHtml(stageTxt)}</strong></span>
            ${live.lobby_avg_rating ? `<span class="live-meta-pill">Phòng <strong>${escapeHtml(live.lobby_avg_rating)}</strong></span>` : ""}
          </div>
          <div class="live-card-actions">
            <button
              type="button"
              class="btn btn-sm ${state.liveWatchActive ? "is-watching-btn" : ""}"
              data-toggle-live-watch="1"
              aria-pressed="${state.liveWatchActive ? "true" : "false"}"
              aria-label="${state.liveWatchActive ? "Tắt chế độ tự động theo dõi trận đấu" : "Bật chế độ tự động theo dõi trận đấu mỗi 45 giây"}"
            >
              ${
                state.liveWatchActive
                  ? `Tắt theo dõi (<span id="liveWatchBarCountdown">${state.liveWatchCountdown}s</span>)`
                  : "Bật Theo dõi (45s)"
              }
            </button>
            <button
              type="button"
              class="btn btn-sm"
              data-live-check-now="1"
              ${state.liveWatchChecking ? "disabled" : ""}
              aria-label="Cập nhật lại dữ liệu trận đang diễn ra"
            >
              ${state.liveWatchChecking ? "Đang quét…" : "Làm mới Live"}
            </button>
            ${
              latestMatch
                ? `<button
                    type="button"
                    class="btn btn-sm btn-primary"
                    data-open-spectator-match="${escapeHtml(latestMatch.id)}"
                    aria-label="Mở trình xem bàn cờ 4x7 trận gần nhất"
                  >
                    Bàn cờ 4×7 ván trước
                  </button>`
                : ""
            }
          </div>
        </div>
        ${
          contestedPills
            ? `<div class="live-contested-strip"><span class="live-contest-lbl">Soi tranh bài Lobby:</span>${contestedPills}</div>`
            : ""
        }
        <div class="live-lobby-grid">${lobbyCardsHtml}</div>
        <p class="live-footnote">${escapeHtml(live.note || "")}</p>
      `;
      return;
    }

    // Case 2: Idle / Static GitHub Pages / No Riot Key / Unavailable — Compact bar with Spectator CTA & Auto-Watch
    const recencyTxt = latestMatch ? formatRelativeTimeAgoClient(latestMatch.played_at) : "";
    const unavailableNote =
      live && live.status === "unavailable"
        ? String(live.note || "Tạm thời không kiểm tra được trạng thái trận trực tiếp từ Riot API.")
        : "";
    let statusLabel = "";
    if (state.isLiveMatchLoading) {
      statusLabel = "Đang kiểm tra trạng thái trong trận…";
    } else if (state.liveWatchActive) {
      statusLabel = `Đang tự động theo dõi · kiểm tra trận mới sau <strong id="liveWatchBarCountdown">${state.liveWatchCountdown}s</strong>${
        unavailableNote ? ` · <span class="live-unavailable-inline">${escapeHtml(unavailableNote)}</span>` : ""
      }`;
    } else if (unavailableNote) {
      statusLabel = `<span class="live-unavailable-inline">${escapeHtml(unavailableNote)}</span>${
        latestMatch
          ? ` · Ván gần nhất ${escapeHtml(recencyTxt || "vừa cập nhật")} (Top #${escapeHtml(latestMatch.placement)})`
          : ""
      }`;
    } else if (live && live.status === "not_in_game") {
      statusLabel = latestMatch
        ? `Hiện chưa vào trận · Ván gần nhất ${escapeHtml(recencyTxt)} (Top #${escapeHtml(latestMatch.placement)}${
            latestMatch.matched_comp_name ? ` · ${escapeHtml(latestMatch.matched_comp_name)}` : ""
          })`
        : "Hiện không ở trong trận Đấu Trường Chân Lý nào.";
    } else if (latestMatch) {
      statusLabel = `Ván gần nhất ${escapeHtml(recencyTxt || "vừa cập nhật")} · Top #${escapeHtml(latestMatch.placement)}${
        latestMatch.matched_comp_name ? ` · ${escapeHtml(latestMatch.matched_comp_name)}` : ""
      }`;
    } else {
      statusLabel = "Chưa có trận Mùa 19 nào để hiển thị bàn cờ.";
    }

    const isSpectatorOpen = Boolean(state.spectatorMatchId);
    dom.playerLiveMatchCard.className = `coach-card player-live-card ${state.liveWatchActive ? "is-watching-bar" : ""} ${
      unavailableNote ? "is-live-unavailable" : ""
    }`;
    dom.playerLiveMatchCard.innerHTML = `
      ${newMatchBannerHtml}
      <div class="live-compact-bar">
        <div class="live-compact-left">
          <span class="live-status-dot ${state.liveWatchActive ? "is-watching" : ""}" aria-hidden="true"></span>
          <div class="live-compact-text">
            <span class="live-compact-title">Xem Trận &amp; Soi Bàn Cờ 8 Nhà</span>
            <span class="live-compact-sub">${statusLabel}</span>
          </div>
        </div>
        <div class="live-card-actions">
          ${
            latestMatch
              ? `<button
                  type="button"
                  class="btn btn-sm btn-primary"
                  data-open-spectator-match="${escapeHtml(latestMatch.id)}"
                  aria-label="Mở trình xem bàn cờ 4x7 kiểu Spectator đủ 8 nhà cho trận mới nhất"
                >
                  ${isSpectatorOpen ? "Đang mở Bàn Cờ 4×7" : "Ngắm Bàn Cờ 4×7 (8 nhà)"}
                </button>`
              : ""
          }
          <button
            type="button"
            class="btn btn-sm ${state.liveWatchActive ? "is-watching-btn" : ""}"
            data-toggle-live-watch="1"
            aria-pressed="${state.liveWatchActive ? "true" : "false"}"
            aria-label="${state.liveWatchActive ? "Tắt chế độ tự động theo dõi trận mới" : "Bật chế độ tự động theo dõi trận mới mỗi 45 giây"}"
          >
            ${state.liveWatchActive ? "Tắt theo dõi" : "Bật Theo dõi (45s)"}
          </button>
          <button
            type="button"
            class="btn btn-sm"
            data-live-check-now="1"
            ${state.liveWatchChecking ? "disabled" : ""}
            aria-label="Kiểm tra trận đang đánh hoặc ván mới ngay bây giờ"
          >
            ${state.liveWatchChecking ? "Đang quét…" : "Kiểm tra ngay"}
          </button>
          <details class="live-limit-details">
            <summary class="live-limit-trigger" aria-label="Giải thích cơ chế xem trận trực tiếp">Giới hạn Riot?</summary>
            <div class="live-limit-box">
              Riot khóa API vị trí bàn cờ &amp; cửa hàng trong lúc trận đang đánh. Bật <strong>Theo dõi (45s)</strong> để tự cập nhật ngay khi xong ván &amp; mở <strong>Bàn Cờ 4×7 đủ 8 nhà</strong>; khi backend cấu hình <code>RIOT_API_KEY</code> sẽ tự động bật thêm <strong>Live Lobby Scout 8 người</strong> ngay trong trận.
            </div>
          </details>
        </div>
      </div>
    `;
  }

  function renderSpectatorTheaterCard(p) {
    if (!dom.playerSpectatorCard) return;
    if (!state.spectatorMatchId) {
      dom.playerSpectatorCard.hidden = true;
      dom.playerSpectatorCard.innerHTML = "";
      return;
    }

    const matches = p.matches || [];
    const matchObj = matches.find((m) => m.id === state.spectatorMatchId) || matches[0];
    if (!matchObj) {
      dom.playerSpectatorCard.hidden = true;
      return;
    }

    dom.playerSpectatorCard.hidden = false;
    const mid = matchObj.id;

    const matchOptionsHtml = matches
      .slice(0, 50)
      .map((m, idx) => {
        const rawComp = String(m.matched_comp_name || "").trim();
        const shortComp = rawComp.length > 20 ? `${rawComp.slice(0, 19).trim()}…` : rawComp;
        const timeTxt = formatCompactTimeAgoClient(m.played_at);
        return `<option value="${escapeHtml(m.id)}" ${m.id === mid ? "selected" : ""}>#${idx + 1} · Top ${m.placement}${shortComp ? ` · ${escapeHtml(shortComp)}` : ""}${timeTxt ? ` (${escapeHtml(timeTxt)})` : ""}</option>`;
      })
      .join("");

    const topBarHtml = `
      <div class="spectator-top-hud">
        <div class="spectator-hud-left">
          <span class="spectator-mode-pill">SPECTATOR 4×7 · 8 NHÀ</span>
          <label for="spectatorMatchSelect" class="sr-only">Chọn trận đấu để xem bàn cờ 8 nhà</label>
          <select id="spectatorMatchSelect" class="spectator-match-select" aria-label="Chọn trận đấu để ngắm bàn cờ 8 nhà">
            ${matchOptionsHtml}
          </select>
        </div>
        <div class="spectator-hud-right">
          <span class="spectator-kbd-hint">Phím 1–8 chuyển nhanh 8 nhà</span>
          <button
            type="button"
            class="btn btn-sm"
            data-close-spectator="1"
            aria-label="Đóng trình xem bàn cờ 4x7"
          >
            Đóng ✕
          </button>
        </div>
      </div>
    `;

    if (state.matchDetailLoadingIds.has(mid)) {
      dom.playerSpectatorCard.innerHTML = `
        ${topBarHtml}
        <div class="spectator-loading-box">
          <span>Đang dựng bàn cờ 4×7 và danh sách 8 nhà trong lobby…</span>
        </div>
      `;
      return;
    }

    const errMsg = state.matchDetailErrors.get(mid);
    const detail = state.matchDetailCache.get(mid);
    if (errMsg || !detail || !Array.isArray(detail.participants) || !detail.participants.length) {
      dom.playerSpectatorCard.innerHTML = `
        ${topBarHtml}
        <div class="spectator-loading-box is-error">
          <span>${escapeHtml(errMsg || "Chưa tải được dữ liệu đủ 8 nhà cho trận đấu này.")}</span>
          <button type="button" class="btn btn-sm" data-retry-spectator="${escapeHtml(mid)}" aria-label="Thử tải lại bàn cờ 8 nhà">Thử lại</button>
        </div>
      `;
      return;
    }

    const parts = detail.participants;
    const focusedIdx = resolveFocusedParticipantIndex(detail, p, matchObj);
    let activeIdx = Number(state.spectatorPlayerIdx);
    if (!Number.isInteger(activeIdx) || activeIdx < 0 || activeIdx >= parts.length) {
      activeIdx = focusedIdx >= 0 ? focusedIdx : 0;
      state.spectatorPlayerIdx = activeIdx;
    }
    const activePt = parts[activeIdx] || parts[0];

    // Build 4x7 hex board for active participant
    const slots = buildSpectatorBoardSlots(activePt);
    const hexRowsHtml = [];
    for (let r = 0; r < BOARD_ROWS; r += 1) {
      const rowRoleClass = r <= 1 ? "hex-cell--front" : "hex-cell--back";
      const rowCls = r % 2 === 1 ? "hex-row hex-row--offset" : "hex-row";
      const cellsHtml = [];
      for (let c = 0; c < BOARD_COLS; c += 1) {
        const idx = r * BOARD_COLS + c;
        const unit = slots[idx];
        const cellClasses = ["hex-cell", rowRoleClass, "spectator-hex-cell"];
        let inner = "";
        if (unit) {
          const chMeta = resolveChamp(unit.id) || resolveChamp(unit.name);
          const uCost = Number(unit.cost || chMeta?.cost || 1);
          const uStar = Math.max(1, Math.min(3, Number(unit.star || 1)));
          const uName = unit.name || (chMeta ? champDisplayName(chMeta) : unit.id);
          const cIcons = getEntityIcons(
            { id: unit.id || chMeta?.id, icon_url: unit.icon_url || chMeta?.icon_url, online_icon_url: unit.online_icon_url || chMeta?.online_icon_url },
            "champions",
            unit.id
          );
          cellClasses.push("is-occupied", costClass(uCost));
          const starsTxt = "★".repeat(uStar);
          const starCls = uStar >= 3 ? "star-3" : uStar === 2 ? "star-2" : "star-1";

          const itemImgsHtml = (unit.items || [])
            .slice(0, 3)
            .map((iid, iIdx) => {
              const rawIid = String(iid || "").trim();
              if (!rawIid || rawIid.startsWith("$")) return "";
              const itMeta = resolveItem(rawIid);
              const iName = (unit.item_names && unit.item_names[iIdx]) || (itMeta ? itemDisplayName(itMeta) : "Trang bị");
              const iIcons = getEntityIcons(
                {
                  id: rawIid || itMeta?.id,
                  icon_url: (unit.item_icons && unit.item_icons[iIdx]) || itMeta?.icon_url,
                  online_icon_url: (unit.item_online_icons && unit.item_online_icons[iIdx]) || itMeta?.online_icon_url,
                },
                "items",
                rawIid
              );
              if (!iIcons.src) return "";
              return `
                <img
                  class="spectator-hex-item"
                  src="${escapeHtml(iIcons.src)}"
                  alt="${escapeHtml(iName)}"
                  title="${escapeHtml(iName)}"
                  width="16"
                  height="16"
                  loading="lazy"
                  draggable="false"
                  ${onlineAttrs(iIcons)}
                >
              `;
            })
            .join("");

          const titleItems = (unit.item_names || []).filter((n) => n && !String(n).startsWith("$")).join(", ");
          const fullTitle = `${uName} (${uStar}★ · ${uCost} vàng)${titleItems ? ` · Đồ: ${titleItems}` : ""}`;
          const champIdAttr = escapeHtml(chMeta?.id || unit.id);

          inner = `
            <div class="static-hex-unit spectator-hex-unit" data-champ-id="${champIdAttr}" title="${escapeHtml(fullTitle)}">
              <img
                src="${escapeHtml(cIcons.src)}"
                alt="${escapeHtml(uName)}"
                width="64"
                height="64"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(cIcons)}
              >
              <span class="hex-unit-name">${escapeHtml(uName)}</span>
            </div>
          `;
          cellsHtml.push(`
            <div
              class="${cellClasses.join(" ")}"
              role="button"
              tabindex="0"
              data-champ-id="${champIdAttr}"
              title="${escapeHtml(fullTitle)}"
              aria-label="${escapeHtml(fullTitle)} — Nhấn để xem chi tiết tướng"
            >
              <div class="hex-outer">
                <div class="hex-inner">${inner}</div>
              </div>
              <span class="spectator-hex-stars ${starCls}" aria-label="${uStar} sao">${starsTxt}</span>
              ${itemImgsHtml ? `<div class="spectator-hex-items">${itemImgsHtml}</div>` : ""}
            </div>
          `);
          continue;
        }
        cellsHtml.push(`
          <div class="${cellClasses.join(" ")}">
            <div class="hex-outer">
              <div class="hex-inner">${inner}</div>
            </div>
          </div>
        `);
      }
      hexRowsHtml.push(`<div class="${rowCls}">${cellsHtml.join("")}</div>`);
    }

    // Active Traits strip
    const traitsHtml = (activePt.traits || [])
      .slice(0, 8)
      .map((tr) => {
        const trMeta = state.traitById.get(tr.id);
        const tIcons = getEntityIcons(
          { id: tr.id, icon_url: tr.icon_url || trMeta?.icon_url, online_icon_url: tr.online_icon_url || trMeta?.online_icon_url },
          "traits",
          tr.id
        );
        const tierCls = tr.style >= 3 ? "tier-gold" : "";
        return `
          <span class="lobby-trait-pill ${tierCls}" title="${escapeHtml(tr.name)} (${tr.count})">
            ${
              tIcons.src
                ? `<img src="${escapeHtml(tIcons.src)}" alt="${escapeHtml(tr.name)}" width="14" height="14" loading="lazy" draggable="false" ${onlineAttrs(tIcons)}>`
                : ""
            }
            <span>${escapeHtml(tr.count)} ${escapeHtml(tr.name)}</span>
          </span>
        `;
      })
      .join("");

    // Augments strip
    const augsHtml = (activePt.augments || [])
      .map((aName, aIdx) => {
        const rawId = (activePt.augment_ids || [])[aIdx] || "";
        const augMeta = resolveAugment(rawId) || resolveAugment(aName);
        const aIcons = augMeta ? getEntityIcons(augMeta, "augments", augMeta.id) : { src: "" };
        return `
          <span class="spectator-aug-pill">
            ${
              aIcons.src
                ? `<img src="${escapeHtml(aIcons.src)}" alt="${escapeHtml(aName)}" width="16" height="16" loading="lazy" draggable="false" ${onlineAttrs(aIcons)}>`
                : ""
            }
            <span>${escapeHtml(aName)}</span>
          </span>
        `;
      })
      .join("");

    // Contention analysis across all 8 boards in this lobby
    const { contestedComps, contestedUnits } = analyzeLobbyContention(parts);
    const contestHtml = [
      ...contestedComps.map(
        ([cname, plist]) =>
          `<span class="live-contest-pill is-comp" title="${escapeHtml(plist.join(", "))}"><strong>${plist.length} nhà</strong> đánh ${escapeHtml(cname)}</span>`
      ),
      ...contestedUnits.map((entry) => {
        const u = entry.unit;
        const chMeta = resolveChamp(u.id);
        const uIcons = getEntityIcons(
          { id: u.id, icon_url: u.icon_url || chMeta?.icon_url, online_icon_url: u.online_icon_url || chMeta?.online_icon_url },
          "champions",
          u.id
        );
        return `
          <span class="live-contest-pill is-unit" title="Tranh bởi: ${escapeHtml(entry.players.join(", "))}">
            ${
              uIcons.src
                ? `<img src="${escapeHtml(uIcons.src)}" alt="${escapeHtml(u.name)}" width="15" height="15" loading="lazy" draggable="false" ${onlineAttrs(uIcons)}>`
                : ""
            }
            <span>${escapeHtml(u.name)} (${entry.players.length} nhà)</span>
          </span>
        `;
      }),
    ].join("");

    // Interactive 8-Player Match Progression / Elimination Timeline (#8 first out -> #1 winner)
    const timelineEntries = parts
      .map((pt, idx) => ({ pt, idx }))
      .sort(
        (a, b) =>
          b.pt.placement - a.pt.placement ||
          (Number(a.pt.last_round) || 0) - (Number(b.pt.last_round) || 0) ||
          (Number(a.pt.time_eliminated) || 0) - (Number(b.pt.time_eliminated) || 0)
      );
    const elimRoundCounts = new Map();
    const elimRoundPlacements = new Map();
    let maxElimSec = 0;
    for (const { pt } of timelineEntries) {
      const tSec = Number(pt.time_eliminated || 0);
      if (tSec > maxElimSec) maxElimSec = tSec;
      const rLbl = String(pt.round_label || "").trim();
      if (pt.placement >= 2 && rLbl && rLbl !== "—") {
        elimRoundCounts.set(rLbl, (elimRoundCounts.get(rLbl) || 0) + 1);
        if (!elimRoundPlacements.has(rLbl)) elimRoundPlacements.set(rLbl, []);
        elimRoundPlacements.get(rLbl).push(`#${pt.placement}`);
      }
    }
    const multiKoSummaryHtml = Array.from(elimRoundCounts.entries())
      .filter(([, cnt]) => cnt >= 2)
      .map(([rLbl, cnt]) => {
        const plList = (elimRoundPlacements.get(rLbl) || []).join(", ");
        return `<span class="spectator-ko-summary-pill">×${cnt} loại cùng vòng ${escapeHtml(rLbl)} (${escapeHtml(plList)})</span>`;
      })
      .join("");

    const timelineNodesHtml = timelineEntries
      .map(({ pt, idx }) => {
        const isSelected = idx === activeIdx;
        const isMe = idx === focusedIdx;
        const rLbl = String(pt.round_label || "").trim();
        const tLbl = pt.time_label && pt.time_label !== "—" ? pt.time_label : "";
        const isWinner = pt.placement === 1;
        const koCount = !isWinner && rLbl && rLbl !== "—" ? elimRoundCounts.get(rLbl) || 0 : 0;
        const isDoubleKo = koCount >= 2;
        const badgeCls = isWinner ? "place-1" : pt.placement <= 4 ? "place-top4" : "";
        const pctSurv = maxElimSec > 0 && pt.time_eliminated ? Math.max(12, Math.min(100, Math.round((Number(pt.time_eliminated) / maxElimSec) * 100))) : isWinner ? 100 : 50;
        const roundTimeTxt = [rLbl && rLbl !== "—" ? rLbl : "", tLbl].filter(Boolean).join(" · ") || "—";
        return `
          <button
            type="button"
            class="spectator-timeline-node ${isSelected ? "is-selected" : ""} ${isMe ? "is-me" : ""} ${isWinner ? "is-winner" : ""} ${isDoubleKo ? "is-double-ko" : ""}"
            data-spectator-player-idx="${idx}"
            aria-pressed="${isSelected ? "true" : "false"}"
            aria-label="Hạng ${pt.placement} ${escapeHtml(pt.game_name)}, vòng ${escapeHtml(roundTimeTxt)}, bấm để xem bàn cờ 4x7"
          >
            <div class="spectator-tl-top">
              <span class="spectator-tl-place ${badgeCls}">#${escapeHtml(pt.placement)}</span>
              <span class="spectator-tl-round">${escapeHtml(roundTimeTxt)}</span>
              ${
                isWinner
                  ? '<span class="spectator-tl-tag is-win">Top 1</span>'
                  : isDoubleKo
                  ? `<span class="spectator-tl-tag is-ko" title="Loại cùng vòng ${escapeHtml(rLbl)}">×${koCount} KO</span>`
                  : ""
              }
            </div>
            <div class="spectator-tl-mid">
              <span class="spectator-tl-name">${escapeHtml(pt.game_name)}</span>
              ${isMe ? '<span class="lobby-me-tag">BẠN</span>' : ""}
            </div>
            <div class="spectator-tl-meta">
              <span>Lv.${escapeHtml(pt.level)}</span>
              <span>· ${escapeHtml(pt.team_cost)}g</span>
            </div>
            <span class="spectator-tl-bar" aria-hidden="true"><span class="spectator-tl-bar-fill" style="width:${pctSurv}%"></span></span>
          </button>
        `;
      })
      .join("");

    // Right-side 8-player Lobby Scout Rail
    const railRowsHtml = parts
      .map((pt, idx) => {
        const isSelected = idx === activeIdx;
        const isMe = idx === focusedIdx;
        const railAv = getProfileAvatarIcons(pt.profile_icon_id, pt.profile_icon_url);
        const badgeCls = pt.placement === 1 ? "place-1" : pt.placement <= 4 ? "place-top4" : "";
        const leadUnit = (pt.units || [])[0] || null;
        const leadCh = leadUnit ? resolveChamp(leadUnit.id) || resolveChamp(leadUnit.name) : null;
        const leadIcons = leadUnit
          ? getEntityIcons(
              { id: leadUnit.id, icon_url: leadUnit.icon_url || leadCh?.icon_url, online_icon_url: leadUnit.online_icon_url || leadCh?.online_icon_url },
              "champions",
              leadUnit.id
            )
          : { src: "" };
        const railRoundTime = [
          pt.round_label && pt.round_label !== "—" ? `Vòng ${pt.round_label}` : "",
          pt.time_label && pt.time_label !== "—" ? pt.time_label : "",
        ]
          .filter(Boolean)
          .join(" · ");
        return `
          <button
            type="button"
            class="spectator-rail-row ${isSelected ? "is-selected" : ""} ${isMe ? "is-me" : ""}"
            data-spectator-player-idx="${idx}"
            aria-pressed="${isSelected ? "true" : "false"}"
            aria-label="Xem bàn cờ 4x7 của hạng ${pt.placement} ${escapeHtml(pt.riot_id)}"
          >
            <span class="match-place-pill ${badgeCls}">#${escapeHtml(pt.placement)}</span>
            <img
              class="spectator-rail-avatar"
              src="${escapeHtml(railAv.src)}"
              alt="${escapeHtml(pt.game_name)}"
              width="26"
              height="26"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(railAv)}
            >
            <div class="spectator-rail-info">
              <div class="spectator-rail-name-line">
                <span class="spectator-rail-name">${escapeHtml(pt.game_name)}</span>
                ${isMe ? '<span class="lobby-me-tag">BẠN</span>' : ""}
              </div>
              <span class="spectator-rail-sub">
                Lv.${escapeHtml(pt.level)} · ${escapeHtml(pt.team_cost)}g${railRoundTime ? ` · ${escapeHtml(railRoundTime)}` : ""}
              </span>
              ${pt.matched_comp_name ? `<span class="spectator-rail-comp">${escapeHtml(pt.matched_comp_name)}</span>` : ""}
            </div>
            ${
              leadIcons.src
                ? `<img
                    class="spectator-rail-carry ${costClass(leadUnit.cost)}"
                    src="${escapeHtml(leadIcons.src)}"
                    alt="${escapeHtml(leadUnit.name)}"
                    width="24"
                    height="24"
                    loading="lazy"
                    draggable="false"
                    ${onlineAttrs(leadIcons)}
                  >`
                : ""
            }
          </button>
        `;
      })
      .join("");

    const activeAv = getProfileAvatarIcons(activePt.profile_icon_id, activePt.profile_icon_url);
    const activeBadgeCls = activePt.placement === 1 ? "place-1" : activePt.placement <= 4 ? "place-top4" : "";
    const activeTeamCode = activePt.team_planner_code || buildTeamPlannerCode(activePt.units || []);
    const activeTimeTxt = activePt.time_label && activePt.time_label !== "—" ? activePt.time_label : "";
    const hasAnyAugments = parts.some((pt) => Array.isArray(pt.augments) && pt.augments.length > 0);
    const spectatorFooterNote = hasAnyAugments
      ? "Đội hình, số sao, trang bị & lõi công nghệ lấy 100% từ dữ liệu trận thật; tọa độ ô 4×7 được tự xếp theo chuẩn vị trí Mùa 19 (do API sau trận không lưu tọa độ hex từng round)."
      : "Đội hình, số sao, trang bị & mốc vòng loại lấy 100% từ dữ liệu trận thật; tọa độ ô 4×7 được tự xếp theo chuẩn vị trí Mùa 19 (do API sau trận không lưu tọa độ hex từng round).";

    dom.playerSpectatorCard.innerHTML = `
      ${topBarHtml}
      <div class="spectator-meta-bar">
        <span class="match-lobby-pill">Chế độ: <strong>${escapeHtml(detail.queue_name || matchObj.queue_name)}</strong></span>
        ${detail.patch ? `<span class="patch-pill">Patch ${escapeHtml(detail.patch)}</span>` : ""}
        ${detail.lobby_avg_rating ? `<span class="match-lobby-pill">Rank phòng: <strong>${escapeHtml(detail.lobby_avg_rating)}</strong></span>` : ""}
        <span class="match-lobby-pill">Thời lượng: <strong>${escapeHtml(detail.duration_label || "—")}</strong></span>
        ${detail.max_round_label ? `<span class="match-lobby-pill">Vòng chốt: <strong>${escapeHtml(detail.max_round_label)}</strong></span>` : ""}
        <span class="match-lobby-pill">TB giá trị đội: <strong>${escapeHtml(detail.avg_team_cost)}g</strong></span>
      </div>

      <div class="spectator-timeline-panel" role="region" aria-label="Diễn biến loại 8 nhà theo thứ tự từ hạng 8 đến hạng 1">
        <div class="spectator-timeline-head">
          <span class="spectator-timeline-title">Diễn biến loại 8 nhà (#8 → #1)</span>
          <div class="spectator-timeline-badges">
            ${multiKoSummaryHtml || '<span class="spectator-timeline-hint">Bấm từng nhà để nhảy tới bàn cờ 4×7</span>'}
          </div>
        </div>
        <div class="spectator-timeline-grid">${timelineNodesHtml}</div>
      </div>

      <div class="spectator-arena-grid">
        <div class="spectator-stage">
          <div class="spectator-player-banner">
            <div class="spectator-player-left">
              <span class="match-place-pill ${activeBadgeCls}">Top #${escapeHtml(activePt.placement)}</span>
              <img
                class="spectator-stage-avatar"
                src="${escapeHtml(activeAv.src)}"
                alt="${escapeHtml(activePt.riot_id)}"
                width="34"
                height="34"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(activeAv)}
              >
              <div class="spectator-stage-id">
                <div class="spectator-stage-name-row">
                  <button
                    type="button"
                    class="lobby-scout-btn"
                    data-scout-player="${escapeHtml(activePt.riot_id)}"
                    data-scout-region="${escapeHtml(activePt.region || detail.region || "vn")}"
                    aria-label="Chuyển sang tra cứu hồ sơ ${escapeHtml(activePt.riot_id)}"
                  >${escapeHtml(activePt.riot_id)}</button>
                  ${activePt.matched_comp_name ? `<span class="patch-pill">${escapeHtml(activePt.matched_comp_name)}</span>` : ""}
                  ${activePt.bis_alignment != null ? `<span class="lobby-stat-chip">BIS <strong>${Math.round(activePt.bis_alignment)}%</strong></span>` : ""}
                </div>
                <div class="spectator-stage-stats">
                  <span>${escapeHtml(activePt.rank_text || "Chưa xếp hạng")}</span>
                  <span>· Lv.<strong>${escapeHtml(activePt.level)}</strong></span>
                  <span>· Vòng <strong>${escapeHtml(activePt.round_label || "—")}</strong>${activeTimeTxt ? ` · ${escapeHtml(activeTimeTxt)}` : ""}</span>
                  <span>· Đội <strong>${escapeHtml(activePt.team_cost)}g</strong></span>
                  <span>· Dư <strong>${escapeHtml(activePt.gold_left)}g</strong></span>
                  ${activePt.damage_dealt > 0 ? `<span>· DMG <strong>${escapeHtml(activePt.damage_dealt)}</strong></span>` : ""}
                  ${activePt.players_eliminated > 0 ? `<span>· Loại <strong>${escapeHtml(activePt.players_eliminated)}</strong></span>` : ""}
                </div>
              </div>
            </div>
            <div class="spectator-stage-actions">
              ${
                activeTeamCode
                  ? `<button
                      type="button"
                      class="btn btn-sm btn-team-code"
                      data-copy-team-code-raw="${escapeHtml(activeTeamCode)}"
                      data-copy-team-label="Top #${escapeHtml(activePt.placement)} · ${escapeHtml(activePt.game_name)}"
                      aria-label="Sao chép mã Team Planner của bàn cờ đang xem"
                    >
                      Mã Team
                    </button>`
                  : ""
              }
              <button
                type="button"
                class="btn btn-sm btn-primary"
                data-load-lobby-board="${escapeHtml(mid)}"
                data-lobby-pidx="${activeIdx}"
                aria-label="Đưa đội hình này sang Bàn Cờ 4x7 để tự xếp lại vị trí"
              >
                Chỉnh ở Bàn Cờ
              </button>
            </div>
          </div>

          ${traitsHtml ? `<div class="spectator-traits-bar">${traitsHtml}</div>` : ""}

          <div class="spectator-hex-wrap">
            <div class="hex-board spectator-hex-board" aria-label="Bàn cờ 4x7 của ${escapeHtml(activePt.riot_id)}">
              ${hexRowsHtml.join("")}
            </div>
          </div>

          ${augsHtml ? `<div class="spectator-augs-bar"><span class="spectator-sub-lbl">Lõi công nghệ:</span>${augsHtml}</div>` : ""}

          ${
            contestHtml
              ? `<div class="spectator-contest-bar"><span class="spectator-sub-lbl">Tranh bài trong phòng:</span>${contestHtml}</div>`
              : ""
          }

          <p class="spectator-board-note">${escapeHtml(spectatorFooterNote)}</p>
        </div>

        <aside class="spectator-lobby-rail" aria-label="Danh sách 8 nhà trong lobby để chuyển nhanh bàn cờ">
          <div class="spectator-rail-title">
            <span>Lobby 8 Nhà (Bấm để soi)</span>
            <span class="panel-meta">${activeIdx + 1}/${parts.length}</span>
          </div>
          <div class="spectator-rail-list">${railRowsHtml}</div>
        </aside>
      </div>
    `;
  }

  function renderMatchLobbyDrawer(matchObj, playerAnalysis) {
    const mid = matchObj.id;
    if (state.matchDetailLoadingIds.has(mid)) {
      return `
        <div class="match-lobby-drawer" role="region" aria-label="Đang tải chi tiết Top 1 đến Top 8">
          <div class="match-lobby-loading">
            <span>Đang tải chi tiết toàn bộ 8 người chơi (Top 1 – Top 8) của trận đấu…</span>
          </div>
        </div>
      `;
    }
    const errMsg = state.matchDetailErrors.get(mid);
    if (errMsg) {
      return `
        <div class="match-lobby-drawer" role="region" aria-label="Lỗi tải chi tiết trận đấu">
          <div class="match-lobby-error">
            <span>${escapeHtml(errMsg)}</span>
            <button type="button" class="btn btn-sm" data-retry-match-detail="${escapeHtml(mid)}" aria-label="Thử tải lại chi tiết trận đấu">Thử lại</button>
          </div>
        </div>
      `;
    }
    const detail = state.matchDetailCache.get(mid);
    if (!detail || !Array.isArray(detail.participants) || !detail.participants.length) {
      return "";
    }

    const parts = detail.participants;
    const top1 = parts[0] || null;
    const focusedIdx = resolveFocusedParticipantIndex(detail, playerAnalysis, matchObj);
    const me = focusedIdx >= 0 ? parts[focusedIdx] : null;

    let compareHtml = "";
    if (me && top1) {
      if (me.placement === 1) {
        compareHtml = `
          <div class="match-lobby-compare is-winner">
            <span class="match-lobby-compare-title">Top 1 trận đấu!</span>
            <div class="match-lobby-compare-stats">
              <span>Cấp <strong>Lv.${me.level}</strong></span>
              <span>Giá trị bàn cờ <strong>${me.team_cost}g</strong> (TB phòng ${detail.avg_team_cost}g)</span>
              <span>Vòng chốt <strong>${escapeHtml(me.round_label || detail.max_round_label || "—")}</strong></span>
              ${me.matched_comp_name ? `<span>Bài đấu <strong>${escapeHtml(me.matched_comp_name)}</strong></span>` : ""}
            </div>
          </div>
        `;
      } else {
        const costDiff = me.team_cost - top1.team_cost;
        const costDiffStr = costDiff >= 0 ? `+${costDiff}g` : `${costDiff}g`;
        compareHtml = `
          <div class="match-lobby-compare">
            <span class="match-lobby-compare-title">So sánh nhanh: Bạn (#${me.placement}) vs Top 1 (${escapeHtml(top1.game_name)})</span>
            <div class="match-lobby-compare-stats">
              <span>Cấp: <strong>Lv.${me.level}</strong> vs <strong>Lv.${top1.level}</strong></span>
              <span>Giá trị đội: <strong>${me.team_cost}g</strong> vs <strong>${top1.team_cost}g</strong> (${costDiffStr})</span>
              <span>Vòng dừng: <strong>${escapeHtml(me.round_label || "—")}</strong> vs <strong>${escapeHtml(top1.round_label || "—")}</strong></span>
              <span>Vàng dư: <strong>${me.gold_left}g</strong> vs <strong>${top1.gold_left}g</strong></span>
              ${top1.matched_comp_name ? `<span>Bài Top 1: <strong>${escapeHtml(top1.matched_comp_name)}</strong></span>` : ""}
            </div>
          </div>
        `;
      }
    }

    const rowsHtml = parts
      .map((pt, pIdx) => {
        const isMe = pIdx === focusedIdx;
        const rowTone = pt.placement === 1 ? "is-top1" : pt.placement <= 4 ? "is-top4" : "is-bot4";
        const badgeCls = pt.placement === 1 ? "place-1" : pt.placement <= 4 ? "place-top4" : "";
        const rowAv = getProfileAvatarIcons(pt.profile_icon_id, pt.profile_icon_url);

        const goldWarn = pt.placement >= 5 && pt.gold_left >= 20;
        const statChips = [
          `<span class="lobby-stat-chip"><strong>Lv.${escapeHtml(pt.level)}</strong></span>`,
          pt.round_label ? `<span class="lobby-stat-chip">Vòng <strong>${escapeHtml(pt.round_label)}</strong></span>` : "",
          pt.time_label && pt.time_label !== "—" ? `<span class="lobby-stat-chip">${escapeHtml(pt.time_label)}</span>` : "",
          `<span class="lobby-stat-chip">Đội <strong>${escapeHtml(pt.team_cost)}g</strong></span>`,
          `<span class="lobby-stat-chip">${formatNumber(pt.avg_star, 1)}★</span>`,
          `<span class="lobby-stat-chip ${goldWarn ? "is-gold-warn" : ""}" title="Vàng còn thừa khi kết thúc trận">Dư <strong>${escapeHtml(pt.gold_left)}g</strong></span>`,
          pt.damage_dealt > 0 ? `<span class="lobby-stat-chip">DMG <strong>${escapeHtml(pt.damage_dealt)}</strong></span>` : "",
          pt.players_eliminated > 0 ? `<span class="lobby-stat-chip">Loại <strong>${escapeHtml(pt.players_eliminated)}</strong></span>` : "",
        ]
          .filter(Boolean)
          .join("");

        const traitsHtml = (pt.traits || [])
          .slice(0, 7)
          .map((tr) => {
            const trMeta = state.traitById.get(tr.id);
            const tIcons = getEntityIcons(
              {
                id: tr.id,
                icon_url: tr.icon_url || trMeta?.icon_url,
                online_icon_url: tr.online_icon_url || trMeta?.online_icon_url,
              },
              "traits",
              tr.id
            );
            const tierCls = tr.style >= 3 ? "tier-gold" : "";
            return `
              <span class="lobby-trait-pill ${tierCls}" title="${escapeHtml(tr.name)} (${tr.count})">
                ${
                  tIcons.src
                    ? `<img src="${escapeHtml(tIcons.src)}" alt="${escapeHtml(tr.name)}" width="13" height="13" loading="lazy" draggable="false" ${onlineAttrs(tIcons)}>`
                    : ""
                }
                <span>${escapeHtml(tr.count)} ${escapeHtml(tr.name)}</span>
              </span>
            `;
          })
          .join("");

        const unitsHtml = (pt.units || [])
          .map((u) => {
            const chMeta = resolveChamp(u.id) || resolveChamp(u.name);
            const cIcons = getEntityIcons(
              {
                id: u.id || chMeta?.id,
                icon_url: u.icon_url || chMeta?.icon_url,
                online_icon_url: u.online_icon_url || chMeta?.online_icon_url,
              },
              "champions",
              u.id
            );
            const itemsHtml = (u.items || [])
              .slice(0, 3)
              .map((iid, iIdx) => {
                const rawIid = String(iid || "").trim();
                if (!rawIid || rawIid.startsWith("$")) return "";
                const itMeta = resolveItem(rawIid);
                const iName = (u.item_names && u.item_names[iIdx]) || (itMeta ? itemDisplayName(itMeta) : "Trang bị");
                const iIcons = getEntityIcons(
                  {
                    id: rawIid || itMeta?.id,
                    icon_url: (u.item_icons && u.item_icons[iIdx]) || itMeta?.icon_url,
                    online_icon_url: (u.item_online_icons && u.item_online_icons[iIdx]) || itMeta?.online_icon_url,
                  },
                  "items",
                  rawIid
                );
                if (!iIcons.src) return "";
                return `
                  <img
                    src="${escapeHtml(iIcons.src)}"
                    alt="${escapeHtml(iName)}"
                    title="${escapeHtml(iName)}"
                    width="12"
                    height="12"
                    loading="lazy"
                    draggable="false"
                    ${onlineAttrs(iIcons)}
                  >
                `;
              })
              .join("");

            const lobbyModalAttrs = chMeta
              ? ` data-champ-id="${escapeHtml(chMeta.id)}" data-open-champ-modal="${escapeHtml(chMeta.id)}" tabindex="0" role="button" aria-label="Xem chi tiết tướng ${escapeHtml(u.name)} (${u.star} sao)"`
              : "";
            return `
              <div class="lobby-unit-chip"${lobbyModalAttrs} title="${escapeHtml(u.name)} (${u.star}★)">
                <div class="lobby-unit-avatar ${costClass(u.cost)}">
                  <img
                    src="${escapeHtml(cIcons.src)}"
                    alt="${escapeHtml(u.name)}"
                    width="34"
                    height="34"
                    loading="lazy"
                    draggable="false"
                    ${onlineAttrs(cIcons)}
                  >
                  <span class="lobby-unit-star ${u.star >= 3 ? "is-3star" : ""}">${escapeHtml(u.star)}★</span>
                </div>
                ${itemsHtml ? `<div class="lobby-unit-items">${itemsHtml}</div>` : ""}
              </div>
            `;
          })
          .join("");

        const teamCode = pt.team_planner_code || buildTeamPlannerCode(pt.units || []);

        return `
          <div class="lobby-player-row ${rowTone} ${isMe ? "is-me" : ""}">
            <div class="lobby-col-player">
              <span class="lobby-place-badge ${badgeCls}">#${escapeHtml(pt.placement)}</span>
              <img
                class="lobby-avatar"
                src="${escapeHtml(rowAv.src)}"
                alt="${escapeHtml(pt.riot_id)}"
                width="28"
                height="28"
                loading="lazy"
                draggable="false"
                ${onlineAttrs(rowAv)}
              >
              <div class="lobby-identity">
                <div class="lobby-name-line">
                  <button
                    type="button"
                    class="lobby-scout-btn"
                    data-scout-player="${escapeHtml(pt.riot_id)}"
                    data-scout-region="${escapeHtml(pt.region || detail.region || "vn")}"
                    title="Tra cứu hồ sơ ${escapeHtml(pt.riot_id)}"
                    aria-label="Tra cứu hồ sơ người chơi ${escapeHtml(pt.riot_id)}"
                  >
                    ${escapeHtml(pt.riot_id)}
                  </button>
                  ${isMe ? '<span class="lobby-me-tag">BẠN</span>' : ""}
                </div>
                <span class="lobby-rank-line">
                  ${escapeHtml(pt.rank_text || (pt.summoner_level ? `Cấp tài khoản ${pt.summoner_level}` : "Chưa xếp hạng"))}
                </span>
              </div>
            </div>

            <div class="lobby-col-stats">
              <div class="lobby-stat-chips">${statChips}</div>
              ${
                pt.matched_comp_name
                  ? `<span class="lobby-comp-tag">${escapeHtml(pt.matched_comp_name)}${pt.bis_alignment != null ? ` · BIS ${Math.round(pt.bis_alignment)}%` : ""}</span>`
                  : ""
              }
            </div>

            <div class="lobby-col-board">
              ${traitsHtml ? `<div class="lobby-traits-row">${traitsHtml}</div>` : ""}
              <div class="lobby-units-strip">${unitsHtml}</div>
            </div>

            <div class="lobby-col-actions">
              ${
                teamCode
                  ? `<button
                      type="button"
                      class="btn btn-sm btn-team-code"
                      data-copy-team-code-raw="${escapeHtml(teamCode)}"
                      data-copy-team-label="Top #${escapeHtml(pt.placement)} · ${escapeHtml(pt.game_name)}"
                      aria-label="Sao chép mã Team Planner của Top #${escapeHtml(pt.placement)} ${escapeHtml(pt.riot_id)}"
                      title="Sao chép mã Team Planner dán thẳng vào game TFT"
                    >
                      Mã Team
                    </button>`
                  : ""
              }
              <button
                type="button"
                class="btn btn-sm btn-spectate-mini"
                data-spectate-match="${escapeHtml(mid)}"
                data-spectate-pidx="${pIdx}"
                aria-label="Ngắm bàn cờ 4x7 của Top #${escapeHtml(pt.placement)} ${escapeHtml(pt.riot_id)}"
              >
                Xem 4×7
              </button>
              <button
                type="button"
                class="btn btn-sm"
                data-load-lobby-board="${escapeHtml(mid)}"
                data-lobby-pidx="${pIdx}"
                aria-label="Lắp bàn cờ của Top #${escapeHtml(pt.placement)} ${escapeHtml(pt.riot_id)} lên bàn cờ 4x7"
              >
                Lắp bàn cờ
              </button>
            </div>
          </div>
        `;
      })
      .join("");

    const lobbyRank = detail.lobby_avg_rating || matchObj.lobby_avg_rating || "";

    return `
      <div class="match-lobby-drawer" role="region" aria-label="Chi tiết bảng xếp hạng Top 1 đến Top 8 của trận đấu">
        <div class="match-lobby-header">
          <div class="match-lobby-title">
            <span>Bảng Xếp Hạng Trận Đấu (Top 1 – Top ${parts.length})</span>
            ${detail.patch ? `<span class="patch-pill">Patch ${escapeHtml(detail.patch)}</span>` : ""}
          </div>
          <div class="match-lobby-meta-pills">
            <span class="match-lobby-pill">Chế độ: <strong>${escapeHtml(detail.queue_name || matchObj.queue_name)}</strong></span>
            ${lobbyRank ? `<span class="match-lobby-pill">Rank TB phòng: <strong>${escapeHtml(lobbyRank)}</strong></span>` : ""}
            ${detail.duration_label && detail.duration_label !== "—" ? `<span class="match-lobby-pill">Thời lượng: <strong>${escapeHtml(detail.duration_label)}</strong></span>` : ""}
            ${detail.max_round_label ? `<span class="match-lobby-pill">Vòng cuối: <strong>${escapeHtml(detail.max_round_label)}</strong></span>` : ""}
            ${detail.avg_team_cost ? `<span class="match-lobby-pill">Giá trị TB: <strong>${escapeHtml(detail.avg_team_cost)}g</strong></span>` : ""}
          </div>
        </div>
        ${compareHtml}
        <div class="match-lobby-rows">${rowsHtml}</div>
      </div>
    `;
  }

  function loadUnitsSnapshotOntoBoard(snapshot, { defaultLevel = 8, toastMsg = "" } = {}) {
    if (!snapshot) return;

    state.board.fill(null);
    state.boardStars.clear();
    state.builderBoardItems.clear();
    state.selectedHex = null;
    state.previewCompId = null;

    const slots = buildSpectatorBoardSlots(snapshot);
    const bestSlotByChamp = new Map();
    for (let idx = 0; idx < BOARD_SIZE; idx += 1) {
      const u = slots[idx];
      if (!u) continue;
      const champ = resolveChamp(u.id) || resolveChamp(u.name);
      if (!champ) continue;
      const itemCnt = Array.isArray(u.items) ? u.items.filter((x) => x && !String(x).startsWith("$")).length : 0;
      const starVal = Number(u.star || 1);
      const prev = bestSlotByChamp.get(champ.id);
      if (!prev || itemCnt > prev.itemCnt || (itemCnt === prev.itemCnt && starVal > prev.starVal)) {
        bestSlotByChamp.set(champ.id, { idx, unit: u, itemCnt, starVal });
      }
    }

    for (const [cid, entry] of bestSlotByChamp.entries()) {
      state.board[entry.idx] = cid;
      state.boardStars.set(cid, clampStarLevel(entry.starVal, 1));
      const rawItems = Array.isArray(entry.unit.items) ? entry.unit.items.slice(0, 3) : [];
      const cleanItems = [];
      for (const rawIid of rawItems) {
        const s = String(rawIid || "").trim();
        if (!s || s.startsWith("$")) continue;
        const it = resolveItem(s);
        cleanItems.push(it ? it.id : s);
      }
      if (cleanItems.length) {
        state.builderBoardItems.set(cid, cleanItems);
      }
    }

    state.level = Math.min(10, Math.max(3, Number(snapshot.level) || bestSlotByChamp.size || defaultLevel));
    if (dom.levelSelect) dom.levelSelect.value = String(state.level);
    onBoardChanged();

    navigateTo("/builder");
    if (toastMsg) showSyncToast(toastMsg);
    if (window.innerWidth < 768) {
      switchMobileTab("panelBoard");
    }
  }

  function loadLobbyParticipantOntoBoard(matchId, pIdx) {
    const detail = state.matchDetailCache.get(matchId);
    const pt = detail?.participants?.[Number(pIdx)];
    if (!pt) return;
    loadUnitsSnapshotOntoBoard(pt, {
      defaultLevel: 8,
      toastMsg: `Đã lắp đội hình Top #${pt.placement} (${pt.game_name}) & trang bị lên bàn cờ 4×7!`,
    });
  }

  function hideAllPlayerSuggests() {
    if (dom.headerPlayerSuggest) {
      dom.headerPlayerSuggest.hidden = true;
      dom.headerPlayerSuggest.innerHTML = "";
    }
    if (dom.pagePlayerSuggest) {
      dom.pagePlayerSuggest.hidden = true;
      dom.pagePlayerSuggest.innerHTML = "";
    }
  }

  function renderPlayerSuggestBox(boxEl, candidates) {
    if (!boxEl) return;
    const safeCandidates = (candidates || []).filter((c) => c && isSupportedRegionClient(c.region));
    if (!safeCandidates.length) {
      boxEl.hidden = true;
      boxEl.innerHTML = "";
      return;
    }
    boxEl.innerHTML = safeCandidates
      .map((c, idx) => {
        const av = getProfileAvatarIcons(c.profile_icon_id, c.profile_icon_url);
        const rankLabel = c.rating ? localizeRatingTextClient(c.rating) : "";
        const subParts = [];
        if (rankLabel) subParts.push(`<span class="player-suggest-rank">${escapeHtml(rankLabel)}</span>`);
        if (c.games) subParts.push(`<span class="player-suggest-games">${escapeHtml(c.games)} trận</span>`);
        return `
          <button
            type="button"
            role="option"
            class="player-suggest-item ${idx === 0 ? "is-first" : ""}"
            data-suggest-riot="${escapeHtml(c.riot_id)}"
            data-suggest-region="${escapeHtml(c.region)}"
            aria-label="Chọn tài khoản ${escapeHtml(c.riot_id)} máy chủ ${escapeHtml(c.region.toUpperCase())}"
          >
            <img
              class="player-suggest-icon"
              src="${escapeHtml(av.src)}"
              alt="${escapeHtml(c.game_name)}"
              width="28"
              height="28"
              loading="lazy"
              draggable="false"
              ${onlineAttrs(av)}
            >
            <span class="player-suggest-body">
              <span class="player-suggest-top">
                <span class="player-suggest-main">
                  <strong class="player-suggest-name">${escapeHtml(c.game_name)}</strong><span class="player-suggest-tag">#${escapeHtml(c.tag_line)}</span>
                </span>
                <span class="player-suggest-reg">${escapeHtml(c.region.toUpperCase())}</span>
              </span>
              ${subParts.length ? `<span class="player-suggest-meta">${subParts.join("")}</span>` : ""}
            </span>
          </button>
        `;
      })
      .join("");
    boxEl.hidden = false;
  }

  function attachPlayerAutocomplete(inputEl, regionEl, boxEl) {
    if (!inputEl || !boxEl) return;

    inputEl.addEventListener("input", () => {
      const q = inputEl.value.trim();
      if (playerSuggestTimer) clearTimeout(playerSuggestTimer);
      if (q.length < 2) {
        boxEl.hidden = true;
        boxEl.innerHTML = "";
        return;
      }
      const reqId = ++playerSuggestReqSeq;
      playerSuggestTimer = setTimeout(async () => {
        const reg = regionEl ? regionEl.value : "vn";
        const cands = await searchPlayersClient(q, reg, 7);
        if (reqId !== playerSuggestReqSeq) return;
        if (document.activeElement !== inputEl) return;
        renderPlayerSuggestBox(boxEl, cands);
      }, 210);
    });

    inputEl.addEventListener("keydown", (e) => {
      if (boxEl.hidden) return;
      const items = Array.from(boxEl.querySelectorAll(".player-suggest-item"));
      if (!items.length) return;
      const activeIdx = items.findIndex((el) => el.classList.contains("is-focused"));
      if (e.key === "ArrowDown") {
        e.preventDefault();
        const next = (activeIdx + 1) % items.length;
        items.forEach((el, i) => el.classList.toggle("is-focused", i === next));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        const prev = activeIdx <= 0 ? items.length - 1 : activeIdx - 1;
        items.forEach((el, i) => el.classList.toggle("is-focused", i === prev));
      } else if (e.key === "Enter" && activeIdx >= 0) {
        e.preventDefault();
        const picked = items[activeIdx];
        hideAllPlayerSuggests();
        handlePlayerLookup(false, {
          rawId: picked.dataset.suggestRiot,
          region: picked.dataset.suggestRegion || (regionEl ? regionEl.value : "vn"),
        });
      } else if (e.key === "Escape") {
        hideAllPlayerSuggests();
      }
    });

    boxEl.addEventListener("mousedown", (e) => {
      const item = e.target.closest("[data-suggest-riot]");
      if (!item) return;
      e.preventDefault();
      hideAllPlayerSuggests();
      handlePlayerLookup(false, {
        rawId: item.dataset.suggestRiot,
        region: item.dataset.suggestRegion || (regionEl ? regionEl.value : "vn"),
      });
    });
  }

  async function handlePlayerLookup(forceRefresh = false, opts = {}) {
    hideAllPlayerSuggests();
    const rawId = opts.rawId != null ? opts.rawId : dom.riotIdInput ? dom.riotIdInput.value : "";
    const rawRegion = opts.region != null ? opts.region : dom.playerRegion ? dom.playerRegion.value : "vn";
    const normRegion = String(rawRegion || "vn").trim().toLowerCase();
    const region = normRegion === "auto" ? "auto" : normalizeSupportedRegionClient(normRegion) || normRegion || "vn";

    if (dom.riotIdInput) dom.riotIdInput.value = rawId;
    if (dom.playerPageRiotInput) dom.playerPageRiotInput.value = rawId;
    setPlayerRegionSelects(region);

    let parsed;
    try {
      parsed = parseRiotIdClient(rawId);
    } catch (err) {
      playerLookupReqSeq += 1;
      stopLiveWatch({ keepLiveData: false });
      state.playerAnalysis = null;
      state.spectatorMatchId = null;
      state.spectatorPlayerIdx = 0;
      state.lastSearchedRiotId = rawId.trim();
      state.playerError = err.message;
      state.isPlayerLoading = false;
      if (!opts.skipNav && state.activeRoute !== "player") {
        navigateTo("/player", { scrollTop: true });
      } else {
        renderPlayerCoach();
      }
      return;
    }

    const reqSeq = ++playerLookupReqSeq;
    const queryId = parsed.tag ? `${parsed.name}#${parsed.tag}` : parsed.name;
    const isSamePlayer =
      state.playerAnalysis &&
      String(state.playerAnalysis.riot_id || "").toLowerCase() === queryId.toLowerCase() &&
      (region === "auto" || String(state.playerAnalysis.region || "").toLowerCase() === region);
    state.lastSearchedRiotId = queryId;
    state.lastSearchedRegion = region;
    state.isPlayerLoading = true;
    state.playerError = null;
    state.playerQueueFilter = "all";
    state.playerSelectedMostPlayed = null;
    state.playerMatchesVisible = 15;
    state.playerHighlightedMatchId = null;
    state.expandedMatchIds.clear();
    state.matchDetailErrors.clear();
    if (!isSamePlayer) {
      stopLiveWatch({ keepLiveData: false });
      state.playerAnalysis = null;
      state.spectatorMatchId = null;
      state.spectatorPlayerIdx = 0;
    } else {
      state.liveWatchNewMatchAlert = null;
    }
    if (dom.analyzePlayerBtn) dom.analyzePlayerBtn.disabled = true;
    if (dom.playerPageSubmitBtn) dom.playerPageSubmitBtn.disabled = true;
    if (dom.refreshPlayerBtn) dom.refreshPlayerBtn.disabled = true;

    if (!opts.skipNav) {
      const targetRoute = buildPlayerRoute(region, queryId);
      const targetHref = routeHref(targetRoute);
      if (!IS_FILE_PROTOCOL) {
        try {
          window.history.pushState({ route: targetRoute }, "", targetHref);
        } catch {
          // Ignore pushState restrictions
        }
      } else {
        window.location.hash = targetHref;
      }
      state.activeRoute = "player";
      state.routeCompId = null;
      if (dom.mainWorkspace) dom.mainWorkspace.className = "workspace route-player";
      if (dom.panels.panelTierList) dom.panels.panelTierList.hidden = true;
      if (dom.panels.panelEmblems) dom.panels.panelEmblems.hidden = true;
      if (dom.panels.panelUnlocks) dom.panels.panelUnlocks.hidden = true;
      if (dom.panels.panelCompDetail) dom.panels.panelCompDetail.hidden = true;
      if (dom.panels.panelChanges) dom.panels.panelChanges.hidden = true;
      if (dom.panels.panelPlayer) dom.panels.panelPlayer.hidden = false;
      if (dom.builderMobileTabs) dom.builderMobileTabs.hidden = true;
      updateActiveNavLinks("/player");
      updateDocumentTitle();
      window.scrollTo({ top: 0, behavior: "auto" });
    }

    renderPlayerCoach();

    try {
      let result;
      if (state.staticMode) {
        result = await fetchStaticPlayerFromMetaTFT(parsed.name, parsed.tag, region, forceRefresh);
      } else {
        const params = new URLSearchParams({
          riot_id: queryId,
          region,
          refresh: forceRefresh ? "true" : "false",
        });
        try {
          result = await fetchJson(`/api/player?${params.toString()}`);
        } catch (apiErr) {
          if (apiErr && (apiErr.status === 404 || apiErr.status === 422)) {
            throw apiErr;
          }
          result = await fetchStaticPlayerFromMetaTFT(parsed.name, parsed.tag, region, forceRefresh);
        }
      }
      if (reqSeq !== playerLookupReqSeq) return;
      state.playerAnalysis = result;
      state.playerError = null;
      if (result && result.riot_id) {
        state.lastSearchedRiotId = result.riot_id;
        state.lastSearchedRegion = result.region || region;
        if (dom.riotIdInput) dom.riotIdInput.value = result.riot_id;
        if (dom.playerPageRiotInput) dom.playerPageRiotInput.value = result.riot_id;
        if (result.region) setPlayerRegionSelects(result.region);
        // Canonicalize address bar to resolved Name~Tag URL
        const resolvedRoute = buildPlayerRoute(result.region || region, result.riot_id);
        const resolvedHref = routeHref(resolvedRoute);
        if (!IS_FILE_PROTOCOL) {
          try {
            window.history.replaceState({ route: resolvedRoute }, "", resolvedHref);
          } catch {
            // Ignore replaceState restrictions
          }
        }
      }
      // Auto-select lowest-scoring axis so user immediately sees highest-impact AI Coach insight
      if (Array.isArray(result?.radar_axes) && result.radar_axes.length) {
        const lowest = result.radar_axes.slice().sort((a, b) => (a.score || 0) - (b.score || 0))[0];
        state.playerSelectedRadarAxis = lowest ? lowest.key : "flexibility";
      }
    } catch (err) {
      if (reqSeq !== playerLookupReqSeq) return;
      if (!isSamePlayer) {
        stopLiveWatch({ keepLiveData: false });
        state.playerAnalysis = null;
        state.spectatorMatchId = null;
        state.spectatorPlayerIdx = 0;
      }
      state.playerError = err.message || "Không thể tra cứu thông số tài khoản.";
    } finally {
      if (reqSeq !== playerLookupReqSeq) return;
      state.isPlayerLoading = false;
      if (dom.analyzePlayerBtn) dom.analyzePlayerBtn.disabled = false;
      if (dom.playerPageSubmitBtn) dom.playerPageSubmitBtn.disabled = false;
      if (dom.refreshPlayerBtn) dom.refreshPlayerBtn.disabled = false;
      renderPlayerCoach();
      updateDocumentTitle();
      if (state.playerAnalysis && !state.playerError) {
        fetchLiveMatchForCurrentPlayer({ refresh: forceRefresh });
      }
    }
  }

  function loadMatchOntoBoard(matchIdx) {
    const matches = state.playerAnalysis?.matches || [];
    const match = matches[Number(matchIdx)];
    if (!match) return;
    loadUnitsSnapshotOntoBoard(match, {
      defaultLevel: 7,
      toastMsg: `Đã lắp đội hình Top #${match.placement}${match.matched_comp_name ? ` (${match.matched_comp_name})` : ""} kèm cấp sao & trang bị lên bàn cờ 4×7!`,
    });
  }

  // Emblem Advisor Event Bindings
  if (dom.emblemToUnlocksBtn) {
    dom.emblemToUnlocksBtn.addEventListener("click", () => {
      state.unlockEmblems = state.selectedEmblems.slice();
      const qs = state.unlockEmblems.length ? `?e=${encodeURIComponent(state.unlockEmblems.join(","))}` : "";
      navigateTo(`/unlocks${qs}`);
    });
  }
  if (dom.copyEmblemLinkBtn) {
    dom.copyEmblemLinkBtn.addEventListener("click", () => {
      copyCurrentUrlToClipboard("Đã sao chép đường dẫn bộ Ấn tối ưu!");
    });
  }
  if (dom.clearEmblemsBtn) {
    dom.clearEmblemsBtn.addEventListener("click", clearSelectedEmblems);
  }
  if (dom.emblemLevelSelect) {
    dom.emblemLevelSelect.addEventListener("change", () => {
      const nextLvl = Number(dom.emblemLevelSelect.value) || 8;
      state.emblemTargetLevel = Math.min(10, Math.max(7, nextLvl));
      syncEmblemRouteUrl();
      refreshEmblemAdvice();
    });
  }
  for (const btn of dom.emblemFocusModeBtns) {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.emblemMode || "optimal";
      if (state.emblemFocusMode === mode) return;
      state.emblemFocusMode = mode;
      syncEmblemRouteUrl();
      refreshEmblemAdvice();
    });
  }
  for (const btn of dom.emblemPresetBtns) {
    btn.addEventListener("click", () => {
      applyEmblemPreset(btn.dataset.emblemPreset || "");
    });
  }
  for (const btn of dom.emblemCraftBtns) {
    btn.addEventListener("click", () => {
      state.emblemCraftFilter = btn.dataset.emblemCraft || "all";
      renderEmblemAdvisor();
    });
  }
  if (dom.emblemSearch) {
    dom.emblemSearch.addEventListener("input", () => {
      state.emblemSearch = dom.emblemSearch.value;
      renderEmblemAdvisor();
    });
  }
  if (dom.emblemSelectedSlots) {
    dom.emblemSelectedSlots.addEventListener("click", (e) => {
      const rmBtn = e.target.closest("[data-emblem-remove]");
      if (rmBtn) {
        removeSelectedEmblemAt(rmBtn.dataset.emblemRemove);
        return;
      }
      const dupBtn = e.target.closest("[data-emblem-dup]");
      if (dupBtn) {
        addSelectedEmblem(dupBtn.dataset.emblemDup);
        return;
      }
      const focusBtn = e.target.closest("[data-emblem-focus-picker]");
      if (focusBtn && dom.emblemSearch) {
        dom.emblemSearch.focus();
        dom.emblemPickerGrid?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
  }
  if (dom.emblemPickerGrid) {
    dom.emblemPickerGrid.addEventListener("click", (e) => {
      const addBtn = e.target.closest("[data-emblem-add]");
      if (addBtn && !addBtn.disabled) {
        addSelectedEmblem(addBtn.dataset.emblemAdd);
      }
    });
  }
  if (dom.emblemResultsList) {
    dom.emblemResultsList.addEventListener("click", (e) => {
      const hexBtn = e.target.closest("[data-emblem-hex-toggle]");
      if (hexBtn) {
        const rid = hexBtn.dataset.emblemHexToggle;
        if (state.expandedEmblemHexIds.has(rid)) state.expandedEmblemHexIds.delete(rid);
        else state.expandedEmblemHexIds.add(rid);
        renderEmblemAdvisor();
        return;
      }
      const loadBtn = e.target.closest("[data-emblem-load-board]");
      if (loadBtn) {
        loadEmblemRecOntoBoard(loadBtn.dataset.emblemLoadBoard);
        return;
      }
      if (e.target.closest("[data-open-champ-modal]")) {
        return;
      }
      const unitTile = e.target.closest(".emblem-unit-tile[data-champ-id], .static-hex-unit[data-champ-id]");
      if (unitTile) {
        openChampionModal(unitTile.dataset.champId, unitTile);
      }
    });
    dom.emblemResultsList.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const unitTile = e.target.closest(".emblem-unit-tile[data-champ-id], .static-hex-unit[data-champ-id]");
      if (unitTile) {
        e.preventDefault();
        openChampionModal(unitTile.dataset.champId, unitTile);
      }
    });
    dom.emblemResultsList.addEventListener("mouseover", (e) => {
      const unit = e.target.closest("[data-tooltip-champ], .static-hex-unit[data-champ-id]");
      if (unit) {
        const cid = unit.dataset.tooltipChamp || unit.dataset.champId;
        if (cid) showChampionTooltip(cid, unit);
      }
    });
    dom.emblemResultsList.addEventListener("mouseout", (e) => {
      const unit = e.target.closest("[data-tooltip-champ], .static-hex-unit[data-champ-id]");
      if (unit && !unit.contains(e.relatedTarget)) hideChampionTooltip();
    });
  }

  // Unlock & Collab Planner Event Bindings (/unlocks)
  if (dom.copyUnlockLinkBtn) {
    dom.copyUnlockLinkBtn.addEventListener("click", () => {
      copyCurrentUrlToClipboard("Đã sao chép đường dẫn bài Mở Khóa!");
    });
  }
  const onUnlockTargetClick = (e) => {
    const btn = e.target.closest("[data-unlock-target]");
    if (!btn) return;
    const nextTarget = btn.dataset.unlockTarget;
    if (!nextTarget || nextTarget === state.unlockTarget) return;
    state.unlockTarget = nextTarget;
    state.expandedUnlockHexIds.clear();
    syncUnlockRouteUrl();
    refreshUnlockPlans();
  };
  if (dom.unlockTargetsSpecialGrid) dom.unlockTargetsSpecialGrid.addEventListener("click", onUnlockTargetClick);
  if (dom.unlockTargetsClassicGrid) dom.unlockTargetsClassicGrid.addEventListener("click", onUnlockTargetClick);

  if (dom.collabGroupSearch) {
    dom.collabGroupSearch.addEventListener("input", () => {
      state.unlockCollabSearch = dom.collabGroupSearch.value;
      renderUnlockPlanner();
    });
  }
  if (dom.collabGroupsGrid) {
    dom.collabGroupsGrid.addEventListener("click", (e) => {
      const card = e.target.closest("[data-collab-group]");
      if (!card) return;
      const gid = Number(card.dataset.collabGroup);
      if (!Number.isInteger(gid)) return;
      state.unlockCollabGroupId = state.unlockCollabGroupId === gid ? null : gid;
      state.unlockCustomCollabMode = false;
      syncUnlockRouteUrl();
      refreshUnlockPlans();
    });
  }
  if (dom.toggleCustomCollabBtn) {
    dom.toggleCustomCollabBtn.addEventListener("click", () => {
      state.unlockCustomCollabMode = !state.unlockCustomCollabMode;
      renderUnlockPlanner();
      if (state.unlockCustomCollabMode && state.unlockCustomCollabChamps.length >= 3) {
        refreshUnlockPlans();
      } else if (!state.unlockCustomCollabMode) {
        refreshUnlockPlans();
      }
    });
  }
  if (dom.clearCollabSelectionBtn) {
    dom.clearCollabSelectionBtn.addEventListener("click", () => {
      state.unlockCollabGroupId = null;
      state.unlockCustomCollabChamps = [];
      state.unlockCustomCollabMode = false;
      state.unlockCollabSearch = "";
      if (dom.collabGroupSearch) dom.collabGroupSearch.value = "";
      syncUnlockRouteUrl();
      refreshUnlockPlans();
    });
  }
  if (dom.customCollabSearch) {
    dom.customCollabSearch.addEventListener("input", () => {
      state.unlockCustomCollabSearch = dom.customCollabSearch.value;
      renderUnlockPlanner();
    });
  }
  const onCustomCollabToggle = (e) => {
    const btn = e.target.closest("[data-custom-collab-toggle]");
    if (!btn) return;
    const cid = btn.dataset.customCollabToggle;
    if (!cid) return;
    const idx = state.unlockCustomCollabChamps.indexOf(cid);
    if (idx !== -1) {
      state.unlockCustomCollabChamps.splice(idx, 1);
    } else if (state.unlockCustomCollabChamps.length < 6) {
      state.unlockCustomCollabChamps.push(cid);
    } else {
      showSyncToast("Nhóm Collab tối đa 6 tướng — hãy bỏ chọn 1 tướng trước.");
      return;
    }
    if (state.unlockCustomCollabChamps.length >= 3) {
      refreshUnlockPlans();
    } else {
      renderUnlockPlanner();
    }
  };
  if (dom.customCollabChampGrid) dom.customCollabChampGrid.addEventListener("click", onCustomCollabToggle);
  if (dom.customCollabSelectedChips) dom.customCollabSelectedChips.addEventListener("click", onCustomCollabToggle);

  if (dom.unlockLevelSelect) {
    dom.unlockLevelSelect.addEventListener("change", () => {
      state.unlockLevel = Math.min(10, Math.max(8, Number(dom.unlockLevelSelect.value) || 9));
      syncUnlockRouteUrl();
      refreshUnlockPlans();
    });
  }
  if (dom.clearUnlockEmblemsBtn) {
    dom.clearUnlockEmblemsBtn.addEventListener("click", () => {
      state.unlockEmblems = [];
      syncUnlockRouteUrl();
      refreshUnlockPlans();
    });
  }
  if (dom.unlockEmblemChips) {
    dom.unlockEmblemChips.addEventListener("click", (e) => {
      const chip = e.target.closest("[data-unlock-emblem-toggle]");
      if (!chip) return;
      const eid = chip.dataset.unlockEmblemToggle;
      if (!eid) return;
      const idx = state.unlockEmblems.indexOf(eid);
      if (idx !== -1) state.unlockEmblems.splice(idx, 1);
      else state.unlockEmblems.push(eid);
      syncUnlockRouteUrl();
      refreshUnlockPlans();
    });
  }
  if (dom.unlockResultsList) {
    dom.unlockResultsList.addEventListener("click", (e) => {
      const phaseBtn = e.target.closest("[data-unlock-phase-plan]");
      if (phaseBtn) {
        state.unlockPlanBoardView.set(phaseBtn.dataset.unlockPhasePlan, phaseBtn.dataset.unlockPhase || "final");
        renderUnlockPlanner();
        return;
      }
      const hexBtn = e.target.closest("[data-unlock-hex-toggle]");
      if (hexBtn) {
        const pid = hexBtn.dataset.unlockHexToggle;
        if (state.expandedUnlockHexIds.has(pid)) state.expandedUnlockHexIds.delete(pid);
        else state.expandedUnlockHexIds.add(pid);
        renderUnlockPlanner();
        return;
      }
      const loadBtn = e.target.closest("[data-unlock-load-board]");
      if (loadBtn) {
        loadUnlockPlanOntoBoard(loadBtn.dataset.unlockLoadBoard);
        return;
      }
      const unitTile = e.target.closest(".emblem-unit-tile[data-champ-id], .static-hex-unit[data-champ-id]");
      if (unitTile) {
        openChampionModal(unitTile.dataset.champId, unitTile);
      }
    });
    dom.unlockResultsList.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const unitTile = e.target.closest(".emblem-unit-tile[data-champ-id], .static-hex-unit[data-champ-id]");
      if (unitTile) {
        e.preventDefault();
        openChampionModal(unitTile.dataset.champId, unitTile);
      }
    });
    dom.unlockResultsList.addEventListener("mouseover", (e) => {
      const unit = e.target.closest("[data-tooltip-champ], .static-hex-unit[data-champ-id]");
      if (unit) {
        const cid = unit.dataset.tooltipChamp || unit.dataset.champId;
        if (cid) showChampionTooltip(cid, unit);
      }
    });
    dom.unlockResultsList.addEventListener("mouseout", (e) => {
      const unit = e.target.closest("[data-tooltip-champ], .static-hex-unit[data-champ-id]");
      if (unit && !unit.contains(e.relatedTarget)) hideChampionTooltip();
    });
  }

  // Boot & Player Analytics Event Bindings
  attachPlayerAutocomplete(dom.riotIdInput, dom.playerRegion, dom.headerPlayerSuggest);
  attachPlayerAutocomplete(dom.playerPageRiotInput, dom.playerPageRegion, dom.pagePlayerSuggest);
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".player-input-wrap")) hideAllPlayerSuggests();
  });

  if (dom.playerSearchForm) {
    dom.playerSearchForm.addEventListener("submit", (e) => {
      e.preventDefault();
      handlePlayerLookup(false, {
        rawId: dom.riotIdInput ? dom.riotIdInput.value : "",
        region: dom.playerRegion ? dom.playerRegion.value : "vn",
      });
    });
  }
  if (dom.playerPageSearchForm) {
    dom.playerPageSearchForm.addEventListener("submit", (e) => {
      e.preventDefault();
      handlePlayerLookup(false, {
        rawId: dom.playerPageRiotInput ? dom.playerPageRiotInput.value : "",
        region: dom.playerPageRegion ? dom.playerPageRegion.value : "vn",
      });
    });
  }
  if (dom.playerQuickExamples) {
    dom.playerQuickExamples.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-player-sample]");
      if (!btn) return;
      handlePlayerLookup(false, {
        rawId: btn.dataset.playerSample || "",
        region: btn.dataset.playerRegion || "vn",
      });
    });
  }
  if (dom.playerAlternativesBar) {
    dom.playerAlternativesBar.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-switch-player]");
      if (!btn) return;
      handlePlayerLookup(false, {
        rawId: btn.dataset.switchPlayer || "",
        region: btn.dataset.switchRegion || "vn",
      });
    });
  }
  if (dom.playerQueueTabs) {
    dom.playerQueueTabs.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-queue-filter]");
      if (!btn) return;
      state.playerQueueFilter = btn.dataset.queueFilter || "all";
      state.playerMatchesVisible = 15;
      state.playerHighlightedMatchId = null;
      renderPlayerCoach();
    });
  }
  if (dom.playerRecent20Card) {
    dom.playerRecent20Card.addEventListener("click", (e) => {
      const sq = e.target.closest("[data-jump-match]");
      if (!sq) return;
      const mid = sq.dataset.jumpMatch || "";
      state.playerHighlightedMatchId = mid;
      state.playerMatchesVisible = Math.max(state.playerMatchesVisible, 25);
      renderPlayerCoach();
      const targetRow = dom.playerMatchesCard?.querySelector(`[data-match-id="${CSS.escape(mid)}"]`);
      if (targetRow) {
        targetRow.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });
  }
  if (dom.playerLpChartCard) {
    dom.playerLpChartCard.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-lp-window]");
      if (!btn) return;
      state.playerLpWindow = Number(btn.dataset.lpWindow) === 20 ? 20 : 50;
      renderPlayerCoach();
    });
  }
  if (dom.playerMostPlayedCard) {
    dom.playerMostPlayedCard.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-mp-kind]");
      if (!btn) return;
      state.playerSelectedMostPlayed = { kind: btn.dataset.mpKind, id: btn.dataset.mpId };
      if (state.playerAnalysis) renderMostPlayedCard(state.playerAnalysis);
    });
  }
  function selectPlayerRadarAxis(axisKey, shouldScrollPlaybook = false) {
    if (!axisKey || !state.playerAnalysis) return;
    state.playerSelectedRadarAxis = axisKey;
    renderPlayerCoach();
    if (shouldScrollPlaybook && dom.playerAiPlaybookCard) {
      dom.playerAiPlaybookCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }
  if (dom.playerRadarCard) {
    dom.playerRadarCard.addEventListener("click", (e) => {
      const el = e.target.closest("[data-radar-axis]");
      if (el) selectPlayerRadarAxis(el.dataset.radarAxis, true);
    });
    dom.playerRadarCard.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const el = e.target.closest("[data-radar-axis]");
      if (el) {
        e.preventDefault();
        selectPlayerRadarAxis(el.dataset.radarAxis, true);
      }
    });
  }
  if (dom.playerAiPlaybookCard) {
    dom.playerAiPlaybookCard.addEventListener("click", (e) => {
      const toggleKbBtn = e.target.closest("[data-toggle-kb-items]");
      if (toggleKbBtn && state.playerAnalysis) {
        state.kbItemRefExpanded = !state.kbItemRefExpanded;
        renderAiPlaybookCard(state.playerAnalysis, getFilteredPlayerView(state.playerAnalysis));
        return;
      }
      const axBtn = e.target.closest("[data-radar-axis]");
      if (axBtn) {
        selectPlayerRadarAxis(axBtn.dataset.radarAxis, false);
        return;
      }
      const prevBtn = e.target.closest("[data-coach-preview]");
      if (prevBtn) {
        togglePreviewComp(prevBtn.dataset.coachPreview, { jumpToBuilder: true });
      }
    });
  }
  if (dom.watchPlayerBtn) {
    dom.watchPlayerBtn.addEventListener("click", () => {
      toggleLiveWatch();
    });
  }
  if (dom.copyPlayerLinkBtn) {
    dom.copyPlayerLinkBtn.addEventListener("click", () => {
      copyCurrentUrlToClipboard("Đã sao chép đường dẫn hồ sơ người chơi!");
    });
  }
  if (dom.refreshPlayerBtn) {
    dom.refreshPlayerBtn.addEventListener("click", () => {
      handlePlayerLookup(true, {
        rawId: state.lastSearchedRiotId || (dom.riotIdInput ? dom.riotIdInput.value : ""),
        region: state.lastSearchedRegion || (dom.playerRegion ? dom.playerRegion.value : "vn"),
        skipNav: true,
      });
    });
  }
  if (dom.closePlayerBtn) {
    dom.closePlayerBtn.addEventListener("click", () => {
      playerLookupReqSeq += 1;
      stopLiveWatch({ keepLiveData: false });
      state.spectatorMatchId = null;
      state.spectatorPlayerIdx = 0;
      state.playerAnalysis = null;
      state.playerError = null;
      state.isPlayerLoading = false;
      state.lastSearchedRiotId = "";
      navigateTo("/player");
    });
  }
  if (dom.playerLiveMatchCard) {
    dom.playerLiveMatchCard.addEventListener("click", (e) => {
      const openSpec = e.target.closest("[data-open-spectator-match]");
      if (openSpec) {
        openSpectatorMatch(openSpec.dataset.openSpectatorMatch, { scroll: true });
        return;
      }
      const toggleWatch = e.target.closest("[data-toggle-live-watch]");
      if (toggleWatch) {
        toggleLiveWatch();
        return;
      }
      const checkNow = e.target.closest("[data-live-check-now]");
      if (checkNow) {
        pollLiveWatchCycle({ manual: true });
        return;
      }
      const scoutBtn = e.target.closest("[data-scout-player]");
      if (scoutBtn) {
        const rid = scoutBtn.dataset.scoutPlayer || "";
        const reg = scoutBtn.dataset.scoutRegion || state.lastSearchedRegion || "vn";
        if (rid) handlePlayerLookup(false, { rawId: rid, region: reg });
      }
    });
  }
  if (dom.playerSpectatorCard) {
    dom.playerSpectatorCard.addEventListener("click", (e) => {
      const closeBtn = e.target.closest("[data-close-spectator]");
      if (closeBtn) {
        closeSpectatorMatch();
        return;
      }
      const retryBtn = e.target.closest("[data-retry-spectator]");
      if (retryBtn) {
        const mid = retryBtn.dataset.retrySpectator;
        const mObj = (state.playerAnalysis?.matches || []).find((m) => m.id === mid);
        if (mObj) fetchMatchDetail(mObj);
        return;
      }
      const railBtn = e.target.closest("[data-spectator-player-idx]");
      if (railBtn && state.playerAnalysis) {
        state.spectatorPlayerIdx = Number(railBtn.dataset.spectatorPlayerIdx) || 0;
        renderSpectatorTheaterCard(state.playerAnalysis);
        return;
      }
      const loadLobbyBtn = e.target.closest("[data-load-lobby-board]");
      if (loadLobbyBtn) {
        loadLobbyParticipantOntoBoard(loadLobbyBtn.dataset.loadLobbyBoard, loadLobbyBtn.dataset.lobbyPidx);
        return;
      }
      const scoutBtn = e.target.closest("[data-scout-player]");
      if (scoutBtn) {
        const rid = scoutBtn.dataset.scoutPlayer || "";
        const reg = scoutBtn.dataset.scoutRegion || state.lastSearchedRegion || "vn";
        if (rid) handlePlayerLookup(false, { rawId: rid, region: reg });
        return;
      }
      const champHex = e.target.closest(".spectator-hex-cell[data-champ-id], .spectator-hex-unit[data-champ-id]");
      if (champHex && champHex.dataset.champId) {
        hideChampionTooltip();
        openChampionModal(champHex.dataset.champId, champHex);
      }
    });
    dom.playerSpectatorCard.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const champHex = e.target.closest(".spectator-hex-cell[data-champ-id]");
      if (champHex && champHex.dataset.champId) {
        e.preventDefault();
        hideChampionTooltip();
        openChampionModal(champHex.dataset.champId, champHex);
      }
    });
    dom.playerSpectatorCard.addEventListener("mouseover", (e) => {
      const champHex = e.target.closest(".spectator-hex-cell[data-champ-id]");
      if (champHex && champHex.dataset.champId) {
        showChampionTooltip(champHex.dataset.champId, champHex);
      }
    });
    dom.playerSpectatorCard.addEventListener("mouseout", (e) => {
      const champHex = e.target.closest(".spectator-hex-cell[data-champ-id]");
      if (champHex && !champHex.contains(e.relatedTarget)) {
        hideChampionTooltip();
      }
    });
    dom.playerSpectatorCard.addEventListener("change", (e) => {
      const sel = e.target.closest("#spectatorMatchSelect");
      if (sel && sel.value) {
        openSpectatorMatch(sel.value, { scroll: false });
      }
    });
  }
  document.addEventListener("keydown", (e) => {
    if (state.activeRoute !== "player" || !state.spectatorMatchId || !state.playerAnalysis) return;
    if (state.champModal && state.champModal.open) return;
    const tag = e.target && e.target.tagName ? e.target.tagName.toUpperCase() : "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "Escape") {
      closeSpectatorMatch();
      return;
    }
    if (/^[1-8]$/.test(e.key)) {
      const detail = state.matchDetailCache.get(state.spectatorMatchId);
      const idx = Number(e.key) - 1;
      if (detail && Array.isArray(detail.participants) && idx < detail.participants.length) {
        state.spectatorPlayerIdx = idx;
        renderSpectatorTheaterCard(state.playerAnalysis);
      }
    }
  });
  if (dom.playerMatchesCard) {
    dom.playerMatchesCard.addEventListener("click", (e) => {
      const spectateBtn = e.target.closest("[data-spectate-match]");
      if (spectateBtn) {
        const pidxAttr = spectateBtn.dataset.spectatePidx;
        openSpectatorMatch(spectateBtn.dataset.spectateMatch, {
          scroll: true,
          playerIdx: pidxAttr != null && pidxAttr !== "" ? Number(pidxAttr) : null,
        });
        return;
      }
      const toggleBtn = e.target.closest("[data-toggle-match-detail]");
      if (toggleBtn) {
        toggleMatchDetail(toggleBtn.dataset.toggleMatchDetail);
        return;
      }
      const retryBtn = e.target.closest("[data-retry-match-detail]");
      if (retryBtn) {
        const mid = retryBtn.dataset.retryMatchDetail;
        const mObj = (state.playerAnalysis?.matches || []).find((m) => m.id === mid);
        if (mObj) fetchMatchDetail(mObj);
        return;
      }
      const scoutBtn = e.target.closest("[data-scout-player]");
      if (scoutBtn) {
        const rid = scoutBtn.dataset.scoutPlayer || "";
        const reg = scoutBtn.dataset.scoutRegion || state.lastSearchedRegion || "vn";
        if (rid) {
          handlePlayerLookup(false, { rawId: rid, region: reg });
        }
        return;
      }
      const loadLobbyBtn = e.target.closest("[data-load-lobby-board]");
      if (loadLobbyBtn) {
        loadLobbyParticipantOntoBoard(loadLobbyBtn.dataset.loadLobbyBoard, loadLobbyBtn.dataset.lobbyPidx);
        return;
      }
      const loadBtn = e.target.closest("[data-load-match]");
      if (loadBtn) {
        loadMatchOntoBoard(loadBtn.dataset.loadMatch);
        return;
      }
      const moreBtn = e.target.closest("[data-load-more-matches]");
      if (moreBtn) {
        state.playerMatchesVisible = (state.playerMatchesVisible || 15) + 20;
        renderPlayerCoach();
      }
    });
  }

  // Unified TFT Team Planner Code Copy Handlers (Tier List, Comp Detail, Emblems, Builder, Player)
  if (dom.copyBoardTeamCodeBtn) {
    dom.copyBoardTeamCodeBtn.addEventListener("click", () => {
      const boardChamps = getUniqueBoardChampIds();
      if (boardChamps.length) {
        const code = buildTeamPlannerCode(boardChamps);
        copyTeamPlannerCode(code, `Bàn cờ ${boardChamps.length} tướng`, dom.copyBoardTeamCodeBtn);
        return;
      }
      const previewComp = state.previewCompId ? findCompById(state.previewCompId) : null;
      if (previewComp) {
        const code = buildTeamPlannerCode(previewComp.champions || [], previewComp.team_planner_code);
        copyTeamPlannerCode(code, previewComp.name, dom.copyBoardTeamCodeBtn);
      }
    });
  }

  document.addEventListener("click", (e) => {
    const rawBtn = e.target.closest("[data-copy-team-code-raw]");
    if (rawBtn) {
      copyTeamPlannerCode(
        rawBtn.dataset.copyTeamCodeRaw || "",
        rawBtn.dataset.copyTeamLabel || "",
        rawBtn
      );
      return;
    }

    const compBtn = e.target.closest("[data-copy-team-code-comp]");
    if (compBtn) {
      const compId = compBtn.dataset.copyTeamCodeComp || "";
      const comp = findCompById(compId);
      if (comp) {
        const code = buildTeamPlannerCode(comp.champions || [], comp.team_planner_code);
        copyTeamPlannerCode(code, comp.name, compBtn);
      }
      return;
    }

    const embBtn = e.target.closest("[data-copy-team-code-emblem]");
    if (embBtn) {
      const recId = embBtn.dataset.copyTeamCodeEmblem || "";
      const rec = (state.emblemAdvice?.results || []).find((r) => r.id === recId);
      if (rec) {
        const code = buildTeamPlannerCode(rec.champions || [], rec.team_planner_code);
        copyTeamPlannerCode(code, rec.name, embBtn);
      }
      return;
    }

    const matchBtn = e.target.closest("[data-copy-team-code-match]");
    if (matchBtn) {
      const idx = Number(matchBtn.dataset.copyTeamCodeMatch);
      const match = (state.playerAnalysis?.matches || [])[idx];
      if (match) {
        const code = buildTeamPlannerCode(match.units || []);
        const label = match.matched_comp_name || `Trận Top #${match.placement}`;
        copyTeamPlannerCode(code, label, matchBtn);
      }
    }
  });

  window.addEventListener("resize", () => {
    window.requestAnimationFrame(syncNavTabIndicator);
  });

  syncStaticRouteLinks();
  const initialRoute = parseRouteFromPath(extractRelativeRoutePath());
  // Normalize root "/" cleanly to "/tier-list" in address bar without adding an extra history entry
  navigateTo(initialRoute.canonical, { replace: true, scrollTop: false });
  loadInitialData();
  window.setTimeout(syncNavTabIndicator, 80);
})();
