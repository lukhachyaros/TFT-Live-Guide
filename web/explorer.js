(() => {
  "use strict";

  const LIVE_EXPLORER_API_BASE = "https://api-hc.metatft.com/tft-explorer-api";
  const LIVE_CACHE_TTL_MS = 5 * 60 * 1000;
  const SAVED_QUERIES_KEY = "tft_live_explorer_saved_v2";
  const BASELINE_AVG = 4.5;
  const BOARD_ROWS = 4;
  const BOARD_COLS = 7;
  const BOARD_SIZE = BOARD_ROWS * BOARD_COLS;
  const PAGE_SIZE = 50;

  const RANK_OPTIONS = [
    { id: "platinum_plus", label: "Bạch Kim+", short: "BK+", apiParam: "PLATINUM,EMERALD,DIAMOND,MASTER,GRANDMASTER,CHALLENGER" },
    { id: "emerald_plus", label: "Lục Bảo+", short: "LB+", apiParam: "EMERALD,DIAMOND,MASTER,GRANDMASTER,CHALLENGER" },
    { id: "diamond_plus", label: "Kim Cương+", short: "KC+", apiParam: "DIAMOND,MASTER,GRANDMASTER,CHALLENGER" },
    { id: "master_plus", label: "Cao Thủ+", short: "CT+", apiParam: "MASTER,GRANDMASTER,CHALLENGER" },
    { id: "gm_plus", label: "Đại Cao Thủ+", short: "ĐCT+", apiParam: "GRANDMASTER,CHALLENGER" },
    { id: "challenger", label: "Thách Đấu", short: "TĐ", apiParam: "CHALLENGER" },
  ];

  const ALL_RANK_CURVE_PARAM = "PLATINUM,EMERALD,DIAMOND,MASTER,GRANDMASTER,CHALLENGER";
  const RANK_TIER_ORDER = [
    { id: "PLATINUM", label: "Bạch Kim", short: "BK" },
    { id: "EMERALD", label: "Lục Bảo", short: "LB" },
    { id: "DIAMOND", label: "Kim Cương", short: "KC" },
    { id: "MASTER", label: "Cao Thủ", short: "CT" },
    { id: "GRANDMASTER", label: "Đại Cao Thủ", short: "ĐCT" },
    { id: "CHALLENGER", label: "Thách Đấu", short: "TĐ" },
  ];

  const QUEUE_OPTIONS = [
    { id: "1100", label: "Xếp Hạng" },
    { id: "1160", label: "Cặp Đôi" },
  ];

  const DAYS_OPTIONS = [
    { value: 1, label: "24 giờ" },
    { value: 2, label: "2 ngày" },
    { value: 7, label: "7 ngày" },
  ];

  const PLACEMENT_SLICES = [
    { id: "", label: "Tất cả" },
    { id: "1", label: "Chỉ Top 1" },
    { id: "1,2,3,4", label: "Top 4 (#1–4)" },
    { id: "5,6,7,8", label: "Bot 4 (#5–8)" },
  ];

  const MIN_GAMES_OPTIONS = [
    { value: 0, label: "Tất cả" },
    { value: 10, label: "10+" },
    { value: 50, label: "50+" },
    { value: 100, label: "100+" },
    { value: 500, label: "500+" },
  ];

  const LENS_DEFS = [
    { id: "overview", label: "Tổng Quan Khám Phá", icon: "🧭" },
    { id: "stars", label: "Đột Phá Cấp Sao", icon: "★" },
    { id: "wincon", label: "Top 1 vs Bot 4", icon: "🏆" },
    { id: "compare", label: "So Sánh A vs B", icon: "⚖" },
    { id: "table", label: "Bảng Dữ Liệu Sâu", icon: "▤" },
    { id: "boards", label: "Bàn Cờ 4×7", icon: "♟" },
  ];

  const TABLE_MODES = [
    { id: "units", label: "Tướng", defaultSort: "delta", defaultDir: "asc" },
    { id: "unit_tier", label: "Tướng theo Sao ★", defaultSort: "delta", defaultDir: "asc" },
    { id: "items", label: "Trang Bị", defaultSort: "delta", defaultDir: "asc" },
    { id: "traits", label: "Tộc / Hệ", defaultSort: "delta", defaultDir: "asc" },
    { id: "unit_items", label: "Tướng × Đồ", defaultSort: "delta", defaultDir: "asc" },
    { id: "unit_builds", label: "Bộ 3 Đồ (BiS)", defaultSort: "delta", defaultDir: "asc" },
    { id: "level", label: "Cấp Độ", defaultSort: "level", defaultDir: "asc" },
  ];

  const ITEM_CAT_FILTERS = [
    { id: "all", label: "Tất cả" },
    { id: "craftable", label: "Đồ Lớn" },
    { id: "artifact", label: "Tạo Tác" },
    { id: "emblem", label: "Ấn" },
    { id: "radiant", label: "Ánh Sáng" },
    { id: "support", label: "Hỗ Trợ" },
  ];

  const TRAIT_STYLE_CLASS = {
    1: "trait-hex--bronze",
    2: "trait-hex--silver",
    3: "trait-hex--gold",
    4: "trait-hex--prismatic",
    5: "trait-hex--unique",
  };

  // Verified live Patch 19.2 scenarios (high-signal, real statistical contrast)
  const PRESET_SPECS = [
    {
      id: "6-vesi-jax",
      label: "🛡️ 6 Vệ Sĩ Jax",
      desc: "Jax + 6 Vệ Sĩ (Mốc 6)",
      units: [{ id: "DA_Jax19", name: "Jax" }],
      traits: [{ id: "DA_Bodyguard19", name: "Vệ Sĩ", tierIndex: 3 }],
    },
    {
      id: "fast9-zeri-smeech",
      label: "⚡ Fast 9 Zeri + Smeech",
      desc: "Zeri + Smeech + Cấp 9",
      units: [
        { id: "DA_Zeri19", name: "Zeri" },
        { id: "DA_Smeech19", name: "Smeech" },
      ],
      levels: [9],
    },
    {
      id: "5-phi-thuong",
      label: "🔮 5 Phi Thường Flex",
      desc: "Phi Thường mốc 5",
      traits: [{ id: "DA_Prodigy19", name: "Phi Thường", tierIndex: 2 }],
    },
    {
      id: "tank-or-garen-alistar",
      label: "🔀 Garen ∨ Alistar (Lv 8–9)",
      desc: "Hoặc Garen hoặc Alistar ở cấp 8 hoặc 9",
      orUnits: [["DA_Garen19", "DA_Alistar19"]],
      levels: [8, 9],
    },
    {
      id: "top1-cap9",
      label: "🏆 Chỉ xem bài Top 1 (Cấp 9)",
      desc: "Mổ xẻ đội hình vô địch ở cấp 9",
      levels: [9],
      placement: "1",
    },
    {
      id: "khang-meta-no-ksante",
      label: "🧪 Kháng Meta (≠ K'Sante)",
      desc: "Loại K'Sante + Cấp 8",
      excludeUnits: [{ id: "DA_KSante19", name: "K'Sante" }],
      levels: [8],
    },
  ];

  // Quick 1-click A vs B matchups for the Comparator lens
  const COMPARE_MATCHUPS = [
    {
      id: "cmp-vesi-6-vs-4",
      label: "6 Vệ Sĩ Jax vs 4 Vệ Sĩ Jax",
      a: { label: "6 Vệ Sĩ Jax", includeUnits: ["DA_Jax19"], includeTraits: [{ trait_id: "DA_Bodyguard19", tier_index: 3 }] },
      b: { label: "4 Vệ Sĩ Jax", includeUnits: ["DA_Jax19"], includeTraits: [{ trait_id: "DA_Bodyguard19", tier_index: 2 }] },
    },
    {
      id: "cmp-ahri-bb-vs-shojin",
      label: "Ahri: Bùa Xanh vs Shojin",
      a: { label: "Ahri + Bùa Xanh", includeUnitItems: [{ unit_id: "DA_19_Ahri", item_id: "DA_BlueBuff" }] },
      b: { label: "Ahri + Shojin", includeUnitItems: [{ unit_id: "DA_19_Ahri", item_id: "DA_SpearOfShojin" }] },
    },
    {
      id: "cmp-garen-sv-vs-warmog",
      label: "Garen: Giáp Tâm Linh vs Giáp Máu",
      a: { label: "Garen + Giáp Tâm Linh", includeUnitItems: [{ unit_id: "DA_Garen19", item_id: "DA_SpiritVisage" }] },
      b: { label: "Garen + Giáp Máu", includeUnitItems: [{ unit_id: "DA_Garen19", item_id: "DA_WarmogsArmor" }] },
    },
    {
      id: "cmp-zeri-lv8-vs-lv9",
      label: "Zeri: Cấp 8 vs Cấp 9",
      a: { label: "Zeri Cấp 8", includeUnits: ["DA_Zeri19"], levels: [8] },
      b: { label: "Zeri Cấp 9", includeUnits: ["DA_Zeri19"], levels: [9] },
    },
  ];

  function createDefaultQuery() {
    return {
      rank: "diamond_plus",
      days: 2,
      queue: "1100",
      minGames: 50,
      lens: "overview",
      tableMode: "units",
      includeUnits: [],
      excludeUnits: [],
      orUnits: [], // list of unit_id arrays, e.g. [["DA_Garen19", "DA_Alistar19"]]
      includeItems: [],
      excludeItems: [],
      orItems: [],
      includeUnitItems: [], // [{ unit_id, item_id }]
      excludeUnitItems: [],
      includeTraits: [], // [{ trait_id, tier_index }] (0 = any tier)
      excludeTraits: [],
      levels: [], // [8, 9] (OR)
      excludeLevels: [], // [10] (NOT)
      placement: "", // "", "1", "1,2,3,4", "5,6,7,8"
    };
  }

  function cloneQuery(q) {
    return {
      rank: q.rank,
      days: q.days,
      queue: q.queue || "1100",
      minGames: Number(q.minGames ?? 50),
      lens: q.lens || "overview",
      tableMode: q.tableMode || "units",
      includeUnits: [...(q.includeUnits || [])],
      excludeUnits: [...(q.excludeUnits || [])],
      orUnits: (q.orUnits || []).map((g) => [...g]),
      includeItems: [...(q.includeItems || [])],
      excludeItems: [...(q.excludeItems || [])],
      orItems: (q.orItems || []).map((g) => [...g]),
      includeUnitItems: (q.includeUnitItems || []).map((p) => ({ ...p })),
      excludeUnitItems: (q.excludeUnitItems || []).map((p) => ({ ...p })),
      includeTraits: (q.includeTraits || []).map((t) => ({ ...t })),
      excludeTraits: (q.excludeTraits || []).map((t) => ({ ...t })),
      levels: [...(q.levels || [])],
      excludeLevels: [...(q.excludeLevels || [])],
      placement: q.placement || "",
    };
  }

  // Runtime state
  const expState = {
    mounted: false,
    catalogReady: false,
    lastParsedSearch: null,
    activeAbort: null,
    requestSeq: 0,
    loading: false,
    dataset: null,
    datasetPromise: null,
    cohortTotals: new Map(),
    liveCache: new Map(),

    // Active query + multi-lens cached bundle for current query
    query: createDefaultQuery(),
    bundle: {
      summary: null,
      mode: "live",
      patch: "19.2",
      total_games: 0,
      units: [],
      unit_tier: [],
      items: [],
      traits: [],
      unit_items: [],
      unit_builds: [],
      level: [],
      rankCurve: [],
    },

    // Win-Condition Diff state (Top 1 / Top 4 vs Bot 4)
    winconMode: "top4", // "top4" | "top1"
    winconData: null,
    winconLoading: false,
    winconCacheKey: "",

    // Head-to-Head Compare A vs B state
    compareA: null, // { label, query }
    compareB: null, // { label, query }
    compareResA: null,
    compareResB: null,
    compareLoading: false,
    compareEditSlot: null, // null | "A" | "B"

    // Sidebar picker & UI controls
    searchText: "",
    acOpen: false,
    acFocusedIdx: -1,
    acOptions: [],
    pickerTab: "units", // "units" | "traits" | "items" | "unit_item" | "level"
    pickerOp: "include", // "include" | "or" | "exclude"
    pickerCost: 0, // 0 = all, 1..5 (5 = 5+)
    pickerItemCat: "craftable",
    pickerSearch: "",
    composerUnitId: "",
    composerItemId: "",
    composerExclude: false,
    activeChipPopoverUnit: "",
    chipItemSearch: "",
    sidebarCollapsedMobile: true,

    // Discovery card sub-toggles
    overviewUnitMode: "best", // "best" | "traps"
    overviewItemCat: "craftable", // "craftable" | "artifact" | "emblem" | "radiant"

    // Deep table & Star matrix controls
    sortBy: "delta",
    sortDir: "asc",
    useWorstCaseSort: false,
    tabSearch: "",
    itemCategory: "all",
    costFilter: 0,
    tableLimit: PAGE_SIZE,
    starSearch: "",
    starCostFilter: 0,
    starSortBy: "spike32", // "spike32" | "spike21" | "avg3" | "avg2" | "rate3" | "games"

    // Board Lab state
    boardTargetLevel: null,
    synthesizedBoard: null,
    activePresetId: null,
    savedQueries: [],
  };

  // ---------------------------------------------------------------------------
  // Bridge, Formatting & Statistical Rigor Helpers
  // ---------------------------------------------------------------------------
  function getBridge() {
    return window.TFTStatsBridge || null;
  }

  function escapeHtml(val) {
    const bridge = getBridge();
    if (bridge && typeof bridge.escapeHtml === "function") {
      return bridge.escapeHtml(val);
    }
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function foldSearch(val) {
    const bridge = getBridge();
    if (bridge && typeof bridge.foldSearch === "function") {
      return bridge.foldSearch(val);
    }
    return String(val ?? "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/gi, "d")
      .toLowerCase()
      .trim();
  }

  function resolveAssetUrl(path) {
    const raw = String(path || "").trim();
    if (!raw) return "";
    if (/^https?:\/\//i.test(raw)) return raw;
    const bridge = getBridge();
    if (bridge && typeof bridge.resolveAssetUrl === "function") {
      return bridge.resolveAssetUrl(raw);
    }
    const base = bridge && typeof bridge.getAppBase === "function" ? bridge.getAppBase() : "/";
    const cleanBase = base.endsWith("/") ? base : `${base}/`;
    return `${cleanBase}${raw.replace(/^\/+/, "")}`;
  }

  function resolveDataUrl(filename) {
    const bridge = getBridge();
    if (bridge && typeof bridge.resolveDataUrl === "function") {
      return bridge.resolveDataUrl(filename);
    }
    const base = bridge && typeof bridge.getAppBase === "function" ? bridge.getAppBase() : "/";
    const cleanBase = base.endsWith("/") ? base : `${base}/`;
    return `${cleanBase}data/${filename}`;
  }

  let _expCatalogCache = null;

  function getCatalog() {
    const bridge = getBridge();
    const st = bridge && typeof bridge.getState === "function" ? bridge.getState() : null;
    const champions = Array.isArray(st?.champions) ? st.champions : [];
    const traits = Array.isArray(st?.traits) ? st.traits : [];
    const items = Array.isArray(st?.items) ? st.items : [];
    const comps = Array.isArray(st?.comps) ? st.comps : [];
    const patch = st?.patch || "19.2";

    if (
      _expCatalogCache &&
      _expCatalogCache.champions === champions &&
      _expCatalogCache.traits === traits &&
      _expCatalogCache.items === items &&
      _expCatalogCache.comps === comps &&
      _expCatalogCache.patch === patch
    ) {
      return _expCatalogCache;
    }

    const champById = new Map();
    const champByNorm = new Map();
    for (const c of champions) {
      if (!c?.id) continue;
      champById.set(c.id, c);
      champByNorm.set(foldSearch(c.id), c);
      if (c.name) champByNorm.set(foldSearch(c.name), c);
      if (c.name_vi) champByNorm.set(foldSearch(c.name_vi), c);
      if (c.name_en) champByNorm.set(foldSearch(c.name_en), c);
    }

    const traitById = new Map();
    const traitByNorm = new Map();
    for (const t of traits) {
      if (!t?.id) continue;
      traitById.set(t.id, t);
      traitByNorm.set(foldSearch(t.id), t);
      if (t.name) traitByNorm.set(foldSearch(t.name), t);
      if (t.name_vi) traitByNorm.set(foldSearch(t.name_vi), t);
      if (t.name_en) traitByNorm.set(foldSearch(t.name_en), t);
    }

    const itemById = new Map();
    const itemByNorm = new Map();
    for (const it of items) {
      if (!it?.id) continue;
      itemById.set(it.id, it);
      itemByNorm.set(foldSearch(it.id), it);
      if (it.name) itemByNorm.set(foldSearch(it.name), it);
      if (it.name_vi) itemByNorm.set(foldSearch(it.name_vi), it);
      if (it.name_en) itemByNorm.set(foldSearch(it.name_en), it);
    }

    _expCatalogCache = {
      champions,
      traits,
      items,
      comps,
      champById,
      champByNorm,
      traitById,
      traitByNorm,
      itemById,
      itemByNorm,
      patch,
    };
    return _expCatalogCache;
  }

  function findChamp(cat, idOrName) {
    if (!idOrName) return null;
    const raw = String(idOrName).trim();
    return cat.champById.get(raw) || cat.champByNorm.get(foldSearch(raw)) || null;
  }

  function findTrait(cat, idOrName) {
    if (!idOrName) return null;
    const raw = String(idOrName).trim();
    return cat.traitById.get(raw) || cat.traitByNorm.get(foldSearch(raw)) || null;
  }

  function findItem(cat, idOrName) {
    if (!idOrName) return null;
    const raw = String(idOrName).trim();
    return cat.itemById.get(raw) || cat.itemByNorm.get(foldSearch(raw)) || null;
  }

  function costClass(cost) {
    const c = Number(cost) || 1;
    return `cost-${Math.max(1, Math.min(7, c))}`;
  }

  function getChampName(champ, fallbackId = "") {
    return champ?.name_vi || champ?.name || champ?.name_en || fallbackId || "—";
  }

  function getTraitName(trait, fallbackId = "") {
    return trait?.name_vi || trait?.name || trait?.name_en || fallbackId || "—";
  }

  function getItemName(item, fallbackId = "") {
    return item?.name_vi || item?.name || item?.name_en || fallbackId || "—";
  }

  function getChampIcon(champ, idFallback = "") {
    const id = champ?.id || idFallback;
    return resolveAssetUrl(champ?.icon_url || (id ? `/static/assets/champions/${id}.webp` : ""));
  }

  function getItemIcon(item, idFallback = "") {
    const id = item?.id || idFallback;
    return resolveAssetUrl(item?.icon_url || (id ? `/static/assets/items/${id}.webp` : ""));
  }

  function getTraitIcon(trait, idFallback = "") {
    const id = trait?.id || idFallback;
    return resolveAssetUrl(trait?.icon_url || (id ? `/static/assets/traits/${id}.webp` : ""));
  }

  function getTraitTiers(trait) {
    if (!trait) return [];
    const bps = Array.isArray(trait.breakpoints) ? trait.breakpoints : [];
    const styles = Array.isArray(trait.breakpoint_styles) ? trait.breakpoint_styles : [];
    const effects = Array.isArray(trait.effects) ? trait.effects : [];
    const tiers = [];
    const count = Math.max(bps.length, effects.length);
    for (let i = 0; i < count; i++) {
      const eff = effects[i];
      const minU = Number(eff?.min_units ?? bps[i] ?? i + 1);
      const st = Number(eff?.style ?? styles[i] ?? (i === 0 ? 1 : i === 1 ? 2 : i === 2 ? 3 : 4));
      const lbl = eff?.label || `Mốc ${minU}`;
      tiers.push({ tier_index: i + 1, min_units: minU, style: st, label: lbl });
    }
    if (!tiers.length) {
      tiers.push({ tier_index: 1, min_units: 1, style: 5, label: "Mốc 1" });
    }
    return tiers;
  }

  function resolveTraitTierMeta(trait, tierIndex) {
    const tiers = getTraitTiers(trait);
    if (!tiers.length) return { tier_index: tierIndex || 1, min_units: tierIndex || 1, style: 2, label: `Mốc ${tierIndex || 1}` };
    if (!tierIndex || tierIndex <= 0) {
      return { tier_index: 0, min_units: tiers[0].min_units, style: tiers[0].style, label: "Bất kỳ" };
    }
    const exact = tiers.find((t) => t.tier_index === tierIndex);
    if (exact) return exact;
    const clamped = tiers[Math.min(tiers.length - 1, Math.max(0, tierIndex - 1))];
    return clamped || tiers[0];
  }

  function parseTraitKey(rawKey) {
    const s = String(rawKey || "").trim();
    const m = s.match(/^(.+)_(\d+)$/);
    if (m) return { trait_id: m[1], tier_index: Number(m[2]) || 1 };
    return { trait_id: s, tier_index: 1 };
  }

  function getTraitHexClass(style) {
    return TRAIT_STYLE_CLASS[Number(style) || 1] || "trait-hex--bronze";
  }

  function fmtNum(n) {
    const num = Number(n);
    if (!Number.isFinite(num)) return "0";
    return Math.round(num).toLocaleString("vi-VN");
  }

  function fmtPlace(n) {
    const num = Number(n);
    if (!Number.isFinite(num) || num <= 0) return "—";
    return num.toFixed(2);
  }

  function fmtDelta(n) {
    const num = Number(n);
    if (!Number.isFinite(num)) return "—";
    if (Math.abs(num) < 0.005) return "0.00";
    return `${num > 0 ? "+" : ""}${num.toFixed(2)}`;
  }

  function fmtPct(n, digits = 1) {
    const num = Number(n);
    if (!Number.isFinite(num)) return "—";
    return `${num.toFixed(digits)}%`;
  }

  function normalizePct(val) {
    const num = Number(val);
    if (!Number.isFinite(num)) return 0;
    return num > 0 && num <= 1 ? num * 100 : num;
  }

  function computePlacesRigor(places, games, avgPlace) {
    const arr = Array.isArray(places) && places.length === 8 ? places.map((v) => Math.max(0, Number(v) || 0)) : [];
    const total = arr.reduce((a, b) => a + b, 0);
    const n = total > 0 ? total : Math.max(0, Number(games) || 0);
    if (n <= 0) {
      return { std_dev: null, ci95: null, worst_case: avgPlace, top2_rate: null, bot2_rate: null };
    }
    let std = 2.29;
    let top2 = null;
    let bot2 = null;
    if (total > 0) {
      const mean = arr.reduce((acc, c, i) => acc + (i + 1) * c, 0) / total;
      const variance = arr.reduce((acc, c, i) => acc + c * (i + 1 - mean) ** 2, 0) / total;
      std = Math.sqrt(Math.max(variance, 0));
      top2 = ((arr[0] + arr[1]) / total) * 100;
      bot2 = ((arr[6] + arr[7]) / total) * 100;
    }
    const ci95 = Number(((1.96 * std) / Math.sqrt(Math.max(n, 1))).toFixed(2));
    const worst_case = Number(Math.min(8.0, Number(avgPlace || BASELINE_AVG) + ci95).toFixed(2));
    return {
      std_dev: Number(std.toFixed(2)),
      ci95,
      worst_case,
      top2_rate: top2 != null ? Number(top2.toFixed(1)) : null,
      bot2_rate: bot2 != null ? Number(bot2.toFixed(1)) : null,
    };
  }

  function classifyVolatility(stdDev, top2, bot2) {
    if (stdDev == null || !Number.isFinite(stdDev)) {
      return { label: "Chưa đủ mẫu", cls: "exp-vol--mid", note: "Cần thêm dữ liệu phân bố #1–#8" };
    }
    if (stdDev >= 2.42 || (top2 != null && bot2 != null && top2 >= 28 && bot2 >= 24)) {
      return {
        label: "High-Roll (Top 1 / Top 8)",
        cls: "exp-vol--high",
        note: `σ = ${stdDev.toFixed(2)} · Mạo hiểm nhưng trần thắng cao`,
      };
    }
    if (stdDev <= 2.08) {
      return {
        label: "Leo Rank Ổn Định",
        cls: "exp-vol--safe",
        note: `σ = ${stdDev.toFixed(2)} · Rất ít out top, giữ điểm đều`,
      };
    }
    return {
      label: "Cân Bằng",
      cls: "exp-vol--mid",
      note: `σ = ${stdDev.toFixed(2)} · Biến động tiêu chuẩn`,
    };
  }

  function placeColorClass(avg) {
    const v = Number(avg);
    if (!Number.isFinite(v)) return "";
    if (v <= 3.95) return "stat-val--s";
    if (v <= 4.35) return "stat-val--a";
    if (v <= 4.65) return "stat-val--b";
    return "stat-val--c";
  }

  function deltaColorClass(delta) {
    const v = Number(delta);
    if (!Number.isFinite(v) || Math.abs(v) < 0.005) return "stat-val--neutral";
    if (v <= -0.25) return "stat-val--s";
    if (v <= -0.05) return "stat-val--a";
    if (v <= 0.12) return "stat-val--b";
    return "stat-val--c";
  }

  function top4ColorClass(pct) {
    const v = Number(pct);
    if (!Number.isFinite(v)) return "";
    if (v >= 57) return "stat-val--s";
    if (v >= 51) return "stat-val--a";
    if (v >= 45) return "stat-val--b";
    return "stat-val--c";
  }

  function winColorClass(pct) {
    const v = Number(pct);
    if (!Number.isFinite(v)) return "";
    if (v >= 17) return "stat-val--s";
    if (v >= 13) return "stat-val--a";
    if (v >= 9) return "stat-val--b";
    return "stat-val--c";
  }

  function getRankMeta(rankId) {
    return RANK_OPTIONS.find((r) => r.id === rankId) || RANK_OPTIONS[2];
  }

  function getTableModeMeta(modeId) {
    return TABLE_MODES.find((t) => t.id === modeId) || TABLE_MODES[0];
  }

  function countActiveFilters(q = expState.query) {
    return (
      (q.includeUnits?.length || 0) +
      (q.excludeUnits?.length || 0) +
      (q.orUnits?.length || 0) +
      (q.includeItems?.length || 0) +
      (q.excludeItems?.length || 0) +
      (q.orItems?.length || 0) +
      (q.includeUnitItems?.length || 0) +
      (q.excludeUnitItems?.length || 0) +
      (q.includeTraits?.length || 0) +
      (q.excludeTraits?.length || 0) +
      (q.levels?.length ? 1 : 0) +
      (q.excludeLevels?.length || 0) +
      (q.placement ? 1 : 0)
    );
  }

  function isUnfiltered(q = expState.query) {
    return countActiveFilters(q) === 0;
  }

  function describeQueryShort(q, cat) {
    if (isUnfiltered(q)) return "Toàn bộ Meta Mùa 19";
    const parts = [];
    for (const u of q.includeUnits || []) parts.push(getChampName(findChamp(cat, u), u));
    for (const grp of q.orUnits || []) {
      parts.push(grp.map((u) => getChampName(findChamp(cat, u), u)).join(" ∨ "));
    }
    for (const pair of q.includeUnitItems || []) {
      parts.push(`${getChampName(findChamp(cat, pair.unit_id), pair.unit_id)} (${getItemName(findItem(cat, pair.item_id), pair.item_id)})`);
    }
    for (const tf of q.includeTraits || []) {
      const tr = findTrait(cat, tf.trait_id);
      const meta = resolveTraitTierMeta(tr, tf.tier_index);
      parts.push(tf.tier_index > 0 ? `${meta.min_units} ${getTraitName(tr, tf.trait_id)}` : getTraitName(tr, tf.trait_id));
    }
    for (const it of q.includeItems || []) parts.push(getItemName(findItem(cat, it), it));
    for (const grp of q.orItems || []) {
      parts.push(grp.map((i) => getItemName(findItem(cat, i), i)).join(" ∨ "));
    }
    if (q.levels?.length) parts.push(`Lv ${q.levels.join("∨")}`);
    for (const u of q.excludeUnits || []) parts.push(`≠${getChampName(findChamp(cat, u), u)}`);
    if (q.placement === "1") parts.push("Top 1");
    else if (q.placement === "1,2,3,4") parts.push("Top 4");
    else if (q.placement === "5,6,7,8") parts.push("Bot 4");
    return parts.slice(0, 4).join(" + ") + (parts.length > 4 ? ` +${parts.length - 4}` : "");
  }

  function classifyMetaStatus(summary, q, mode) {
    if (isUnfiltered(q)) {
      return {
        label: "Đường cơ sở Meta",
        cls: "exp-meta-badge--meta",
        note: "Toàn máy chủ · Thêm điều kiện bên trái để khoan sâu",
      };
    }
    const games = Number(summary?.games || 0);
    const avg = Number(summary?.avg_place ?? BASELINE_AVG);
    const pick = Number(summary?.pick_rate ?? 0);
    const top4 = Number(summary?.top4_rate ?? 50);

    if (mode === "local_fallback") {
      if (games === 0) {
        return { label: "Off-Meta Độc Lạ", cls: "exp-meta-badge--offmeta", note: "Chưa có khung trùng trong Tier List" };
      }
      if (avg <= 4.15) return { label: "Khung Mạnh (S/A)", cls: "exp-meta-badge--meta", note: "Ước tính từ dữ liệu cục bộ" };
      return { label: "Cục Bộ · Flex", cls: "exp-meta-badge--offmeta", note: "Ước tính từ dữ liệu cục bộ" };
    }

    if (games < 15) {
      return {
        label: "Mẫu Cực Hiếm",
        cls: "exp-meta-badge--offmeta",
        note: `${fmtNum(games)} trận — chưa đủ độ tin cậy thống kê`,
      };
    }
    if (q.placement) {
      const pLbl = PLACEMENT_SLICES.find((p) => p.id === q.placement)?.label || "Lọc hạng";
      return {
        label: `Lát cắt ${pLbl}`,
        cls: "exp-meta-badge--hidden-op",
        note: `${fmtNum(games)} trận thuộc nhóm thứ hạng đã lọc`,
      };
    }
    if (avg <= 4.12 && pick < 3.0 && games >= 40) {
      return {
        label: "Hidden OP · Off-Meta",
        cls: "exp-meta-badge--hidden-op",
        note: "Tỉ lệ chọn thấp nhưng tỉ lệ thắng & hạng cực cao!",
      };
    }
    if (avg <= 4.22 && top4 >= 54) {
      return {
        label: "Meta S+ · Leo Rank",
        cls: "exp-meta-badge--meta",
        note: "Hiệu suất vượt trội và độ tin cậy cao",
      };
    }
    if (avg <= 4.45) {
      return {
        label: "Ổn Định · Chơi Được",
        cls: "exp-meta-badge--meta",
        note: "Vượt chuẩn 4.50, phù hợp xoay bài khi có đồ đẹp",
      };
    }
    if (avg <= 4.75) {
      return {
        label: "Kén Thế Bài",
        cls: "exp-meta-badge--offmeta",
        note: "Cần kiểm tra tab Đột Phá Sao hoặc Top 1 vs Bot 4 để tìm điểm mạnh",
      };
    }
    return {
      label: "Bẫy / Cẩn Trọng",
      cls: "exp-meta-badge--danger",
      note: "Hạng TB thấp — nên đổi mảnh ghép hoặc bỏ điều kiện kéo tụt",
    };
  }

  function getSampleConfidence(games, mode) {
    if (mode === "local_fallback") return { cls: "exp-conf-dot--mid", text: "Ước tính cục bộ" };
    const n = Number(games || 0);
    if (n >= 500) return { cls: "exp-conf-dot--high", text: "Độ tin cậy rất cao" };
    if (n >= 100) return { cls: "exp-conf-dot--high", text: "Độ tin cậy cao" };
    if (n >= 30) return { cls: "exp-conf-dot--mid", text: "Mẫu trung bình" };
    return { cls: "exp-conf-dot--low", text: "Mẫu ít (nhiễu cao)" };
  }

  // Two-sample Z-test between Spot A and Spot B
  function computeSpotZTest(sumA, sumB) {
    const nA = Number(sumA?.games || 0);
    const nB = Number(sumB?.games || 0);
    if (nA < 10 || nB < 10) {
      return { diff: (sumB?.avg_place ?? 4.5) - (sumA?.avg_place ?? 4.5), sig: "low", text: "Mẫu quá nhỏ để kiểm định thống kê" };
    }
    const stdA = Number(sumA?.std_dev || 2.29);
    const stdB = Number(sumB?.std_dev || 2.29);
    const se = Math.sqrt((stdA * stdA) / nA + (stdB * stdB) / nB);
    const diff = Number(sumA.avg_place) - Number(sumB.avg_place); // negative => A is better (lower avg_place)
    const z = se > 0 ? Math.abs(diff) / se : 0;
    if (z >= 2.58) {
      const winner = diff < 0 ? "A" : "B";
      return { diff, z, winner, sig: "high", text: `Phương án ${winner} vượt trội rõ rệt ${Math.abs(diff).toFixed(2)} hạng (tin cậy >99%, p < 0.01)` };
    }
    if (z >= 1.96) {
      const winner = diff < 0 ? "A" : "B";
      return { diff, z, winner, sig: "mid", text: `Phương án ${winner} tốt hơn ${Math.abs(diff).toFixed(2)} hạng (tin cậy >95%, p < 0.05)` };
    }
    return { diff, z, winner: null, sig: "tie", text: `Chênh lệch ${Math.abs(diff).toFixed(2)} hạng chưa có ý nghĩa thống kê — tương đương nhau` };
  }

  // ---------------------------------------------------------------------------
  // URL Serialization & Saved Queries (localStorage)
  // ---------------------------------------------------------------------------
  function splitParamTokens(params, key) {
    const out = [];
    for (const raw of params.getAll(key)) {
      for (const tok of String(raw || "").split(",")) {
        const clean = tok.trim();
        if (clean) out.push(clean);
      }
    }
    return out;
  }

  function parseTraitParamToken(token, cat) {
    const raw = String(token || "").trim();
    if (!raw) return null;
    const colon = raw.lastIndexOf(":");
    let base = raw;
    let tier = 0;
    if (colon > 0) {
      const maybeTier = Number(raw.slice(colon + 1));
      if (Number.isFinite(maybeTier) && maybeTier >= 0) {
        base = raw.slice(0, colon);
        tier = maybeTier;
      }
    } else {
      const m = raw.match(/^(.+)_(\d+)$/);
      if (m && findTrait(cat, m[1])) {
        base = m[1];
        tier = Number(m[2]) || 0;
      }
    }
    const tr = findTrait(cat, base);
    return { trait_id: tr?.id || base, tier_index: tier };
  }

  function parseUnitItemToken(token, cat) {
    const raw = String(token || "").trim();
    const sep = raw.includes("|") ? "|" : raw.includes("&") ? "&" : raw.includes(":") ? ":" : "";
    if (!sep) return null;
    const idx = raw.indexOf(sep);
    const uRaw = raw.slice(0, idx).trim();
    const iRaw = raw.slice(idx + 1).trim();
    if (!uRaw || !iRaw) return null;
    const ch = findChamp(cat, uRaw);
    const it = findItem(cat, iRaw);
    return { unit_id: ch?.id || uRaw, item_id: it?.id || iRaw };
  }

  function parseQueryFromUrl(searchStr) {
    const q = createDefaultQuery();
    const cat = getCatalog();
    const params = new URLSearchParams(searchStr || "");

    const rank = params.get("rank");
    if (rank && RANK_OPTIONS.some((r) => r.id === rank)) q.rank = rank;

    const queue = params.get("q");
    if (queue === "1100" || queue === "1160") q.queue = queue;

    const days = Number(params.get("days"));
    if (days === 1 || days === 2 || days === 7) q.days = days;

    if (params.has("mg")) {
      const mg = Number(params.get("mg"));
      if (Number.isFinite(mg) && mg >= 0) q.minGames = mg;
    }

    const lens = params.get("lens");
    if (lens && LENS_DEFS.some((l) => l.id === lens)) {
      q.lens = lens;
    }
    const tab = params.get("tab");
    if (tab) {
      if (tab === "boards") {
        q.lens = "boards";
      } else if (TABLE_MODES.some((t) => t.id === tab)) {
        q.tableMode = tab;
        if (!lens) q.lens = "table";
      }
    }

    const pushUnique = (arr, val) => {
      if (val && !arr.includes(val)) arr.push(val);
    };

    for (const tok of splitParamTokens(params, "u")) {
      const ch = findChamp(cat, tok);
      pushUnique(q.includeUnits, ch?.id || tok);
    }
    for (const tok of splitParamTokens(params, "eu")) {
      const ch = findChamp(cat, tok);
      pushUnique(q.excludeUnits, ch?.id || tok);
    }
    for (const rawGrp of params.getAll("ou")) {
      const ids = String(rawGrp || "")
        .split("|")
        .map((t) => {
          const ch = findChamp(cat, t.trim());
          return ch?.id || t.trim();
        })
        .filter(Boolean);
      if (ids.length >= 2) q.orUnits.push([...new Set(ids)]);
    }

    for (const tok of splitParamTokens(params, "i")) {
      const it = findItem(cat, tok);
      pushUnique(q.includeItems, it?.id || tok);
    }
    for (const tok of splitParamTokens(params, "ei")) {
      const it = findItem(cat, tok);
      pushUnique(q.excludeItems, it?.id || tok);
    }
    for (const rawGrp of params.getAll("oi")) {
      const ids = String(rawGrp || "")
        .split("|")
        .map((t) => {
          const it = findItem(cat, t.trim());
          return it?.id || t.trim();
        })
        .filter(Boolean);
      if (ids.length >= 2) q.orItems.push([...new Set(ids)]);
    }

    for (const tok of splitParamTokens(params, "ui")) {
      const pair = parseUnitItemToken(tok, cat);
      if (pair && !q.includeUnitItems.some((x) => x.unit_id === pair.unit_id && x.item_id === pair.item_id)) {
        q.includeUnitItems.push(pair);
      }
    }
    for (const tok of splitParamTokens(params, "eui")) {
      const pair = parseUnitItemToken(tok, cat);
      if (pair && !q.excludeUnitItems.some((x) => x.unit_id === pair.unit_id && x.item_id === pair.item_id)) {
        q.excludeUnitItems.push(pair);
      }
    }

    for (const tok of splitParamTokens(params, "t")) {
      const tf = parseTraitParamToken(tok, cat);
      if (tf && !q.includeTraits.some((x) => x.trait_id === tf.trait_id)) {
        q.includeTraits.push(tf);
      }
    }
    for (const tok of splitParamTokens(params, "et")) {
      const tf = parseTraitParamToken(tok, cat);
      if (tf && !q.excludeTraits.some((x) => x.trait_id === tf.trait_id)) {
        q.excludeTraits.push(tf);
      }
    }

    for (const tok of splitParamTokens(params, "lv")) {
      const n = Number(tok);
      if (Number.isInteger(n) && n >= 4 && n <= 11 && !q.levels.includes(n)) q.levels.push(n);
    }
    for (const tok of splitParamTokens(params, "elv")) {
      const n = Number(tok);
      if (Number.isInteger(n) && n >= 4 && n <= 11 && !q.excludeLevels.includes(n)) q.excludeLevels.push(n);
    }

    const pl = params.get("pl");
    if (pl && PLACEMENT_SLICES.some((s) => s.id === pl)) q.placement = pl;

    return q;
  }

  function serializeQueryToSearch(q = expState.query) {
    const params = new URLSearchParams();
    if (q.rank && q.rank !== "diamond_plus") params.set("rank", q.rank);
    if (q.queue && q.queue !== "1100") params.set("q", q.queue);
    if (q.days && q.days !== 2) params.set("days", String(q.days));
    if (q.minGames !== 50) params.set("mg", String(q.minGames));
    if (q.lens && q.lens !== "overview") params.set("lens", q.lens);
    if (q.lens === "table" && q.tableMode && q.tableMode !== "units") params.set("tab", q.tableMode);
    if (q.includeUnits.length) params.set("u", q.includeUnits.join(","));
    if (q.excludeUnits.length) params.set("eu", q.excludeUnits.join(","));
    for (const grp of q.orUnits) {
      if (grp.length >= 2) params.append("ou", grp.join("|"));
    }
    if (q.includeItems.length) params.set("i", q.includeItems.join(","));
    if (q.excludeItems.length) params.set("ei", q.excludeItems.join(","));
    for (const grp of q.orItems) {
      if (grp.length >= 2) params.append("oi", grp.join("|"));
    }
    if (q.includeUnitItems.length) params.set("ui", q.includeUnitItems.map((x) => `${x.unit_id}|${x.item_id}`).join(","));
    if (q.excludeUnitItems.length) params.set("eui", q.excludeUnitItems.map((x) => `${x.unit_id}|${x.item_id}`).join(","));
    if (q.includeTraits.length) {
      params.set("t", q.includeTraits.map((x) => (x.tier_index > 0 ? `${x.trait_id}:${x.tier_index}` : x.trait_id)).join(","));
    }
    if (q.excludeTraits.length) {
      params.set("et", q.excludeTraits.map((x) => (x.tier_index > 0 ? `${x.trait_id}:${x.tier_index}` : x.trait_id)).join(","));
    }
    if (q.levels.length) params.set("lv", q.levels.join(","));
    if (q.excludeLevels.length) params.set("elv", q.excludeLevels.join(","));
    if (q.placement) params.set("pl", q.placement);

    const str = params.toString();
    return str ? `?${str}` : "";
  }

  function syncUrlFromQuery() {
    const search = serializeQueryToSearch(expState.query);
    expState.lastParsedSearch = search;
    const bridge = getBridge();
    const activeRoute = bridge && typeof bridge.getActiveRoute === "function" ? bridge.getActiveRoute() : "";
    if (activeRoute !== "explorer") return;
    const targetUrl = `${window.location.pathname}${search}`;
    if (window.location.pathname + window.location.search !== targetUrl) {
      try {
        window.history.replaceState({ route: "explorer", search }, "", targetUrl);
      } catch (_err) {
        // Non-fatal
      }
    }
  }

  function loadSavedQueries() {
    try {
      const raw = localStorage.getItem(SAVED_QUERIES_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      expState.savedQueries = Array.isArray(parsed) ? parsed.slice(0, 12) : [];
    } catch (_err) {
      expState.savedQueries = [];
    }
  }

  function persistSavedQueries() {
    try {
      localStorage.setItem(SAVED_QUERIES_KEY, JSON.stringify(expState.savedQueries.slice(0, 12)));
    } catch (_err) {
      // Non-fatal
    }
  }

  function saveCurrentQueryBookmark() {
    const cat = getCatalog();
    const label = describeQueryShort(expState.query, cat);
    const search = serializeQueryToSearch(expState.query);
    const id = `sq_${Date.now().toString(36)}`;
    const avg = expState.bundle.summary?.avg_place ?? null;
    expState.savedQueries = [
      { id, label, search, avg: avg != null ? Number(avg).toFixed(2) : null, savedAt: Date.now() },
      ...expState.savedQueries.filter((s) => s.search !== search),
    ].slice(0, 10);
    persistSavedQueries();
    renderSidebarSaved();
    const bridge = getBridge();
    if (bridge?.showToast) bridge.showToast(`Đã lưu truy vấn "${label}"`);
  }

  // ---------------------------------------------------------------------------
  // Data Engine: Precomputed Baseline + Live Multi-Endpoint Parallel Fetch
  // ---------------------------------------------------------------------------
  function ensureDatasetLoaded() {
    if (expState.dataset) return Promise.resolve(expState.dataset);
    if (expState.datasetPromise) return expState.datasetPromise;
    expState.datasetPromise = fetch(resolveDataUrl("explorer_dataset.json"))
      .then((res) => (res.ok ? res.json() : null))
      .then((json) => {
        if (json && typeof json === "object") expState.dataset = json;
        return expState.dataset;
      })
      .catch(() => null);
    return expState.datasetPromise;
  }

  function isStaticExplorerMode() {
    const bridge = getBridge();
    if (!bridge) return false;
    if (typeof bridge.isStaticMode === "function" && bridge.isStaticMode()) return true;
    const appBase = typeof bridge.getAppBase === "function" ? String(bridge.getAppBase() || "/") : "/";
    return appBase !== "/" && appBase !== "";
  }

  function buildCanonicalCacheKey(q, apiTab) {
    return JSON.stringify({
      rank: q.rank,
      queue: q.queue || "1100",
      days: q.days,
      tab: apiTab,
      iu: [...q.includeUnits].sort(),
      eu: [...q.excludeUnits].sort(),
      ou: q.orUnits.map((g) => [...g].sort().join("|")).sort(),
      ii: [...q.includeItems].sort(),
      ei: [...q.excludeItems].sort(),
      oi: q.orItems.map((g) => [...g].sort().join("|")).sort(),
      iui: q.includeUnitItems.map((x) => `${x.unit_id}&${x.item_id}`).sort(),
      eui: q.excludeUnitItems.map((x) => `${x.unit_id}&${x.item_id}`).sort(),
      it: q.includeTraits.map((x) => `${x.trait_id}:${x.tier_index}`).sort(),
      et: q.excludeTraits.map((x) => `${x.trait_id}:${x.tier_index}`).sort(),
      lv: [...q.levels].sort(),
      elv: [...q.excludeLevels].sort(),
      pl: q.placement || "",
    });
  }

  function buildLiveExplorerParams(q, cat, overrideRankParam = null) {
    const params = new URLSearchParams();
    const rankMeta = getRankMeta(q.rank);
    params.append("queue", q.queue === "1160" ? "1160" : "1100");
    params.append("patch", "current");
    params.append("days", String(q.days || 2));
    params.append("rank", overrideRankParam || rankMeta.apiParam);
    params.append("permit_filter_adjustment", "true");

    for (const uid of q.includeUnits) params.append("unit", uid);
    for (const uid of q.excludeUnits) params.append("unit", `!${uid}`);
    for (const grp of q.orUnits) {
      if (grp.length) params.append("unit", grp.join(","));
    }
    for (const iid of q.includeItems) params.append("item", iid);
    for (const iid of q.excludeItems) params.append("item", `!${iid}`);
    for (const grp of q.orItems) {
      if (grp.length) params.append("item", grp.join(","));
    }
    for (const pair of q.includeUnitItems) params.append("unit_item", `${pair.unit_id}&${pair.item_id}`);
    for (const pair of q.excludeUnitItems) params.append("unit_item", `!${pair.unit_id}&${pair.item_id}`);

    for (const trFilter of q.includeTraits) {
      const tr = findTrait(cat, trFilter.trait_id);
      if (trFilter.tier_index > 0) {
        params.append("trait", `${trFilter.trait_id}_${trFilter.tier_index}`);
      } else {
        const tiers = getTraitTiers(tr);
        const orExpr = tiers.map((t) => `${trFilter.trait_id}_${t.tier_index}`).join(",");
        if (orExpr) params.append("trait", orExpr);
      }
    }
    for (const trFilter of q.excludeTraits) {
      const tr = findTrait(cat, trFilter.trait_id);
      if (trFilter.tier_index > 0) {
        params.append("trait", `!${trFilter.trait_id}_${trFilter.tier_index}`);
      } else {
        const tiers = getTraitTiers(tr);
        for (const t of tiers) params.append("trait", `!${trFilter.trait_id}_${t.tier_index}`);
      }
    }

    if (q.levels.length) params.append("level", q.levels.join(","));
    for (const elv of q.excludeLevels) params.append("level", `!${elv}`);
    if (q.placement) params.append("placement", q.placement);

    return params;
  }

  function enrichRow(row, apiTab, summary, cat) {
    const games = Number(row.games ?? row.total_games ?? 0);
    if (games <= 0 && apiTab !== "level" && apiTab !== "rank") return null;
    const avgPlace = Number(row.avg_place ?? row.avg_placement ?? BASELINE_AVG);
    const baseAvg = Number(summary?.avg_place ?? BASELINE_AVG);
    const delta =
      apiTab === "rank"
        ? avgPlace - BASELINE_AVG
        : row.delta != null
          ? Number(row.delta)
          : avgPlace - baseAvg;
    const top4 = normalizePct(row.top4_rate ?? row.top4_percentage ?? 50);
    const win = normalizePct(row.win_rate ?? row.win_percentage ?? 12.5);
    const places = Array.isArray(row.places)
      ? row.places
      : Array.isArray(row.placement_count)
        ? row.placement_count
        : [];
    const totalCohort = Number(summary?.games || 0);
    const pickRate =
      row.pick_rate != null
        ? Number(row.pick_rate)
        : totalCohort > 0
          ? (games / totalCohort) * 100
          : 0;
    const rigor = computePlacesRigor(places, games, avgPlace);
    const ci95 = row.ci95 != null ? Number(row.ci95) : rigor.ci95;
    const worst_case = row.worst_case != null ? Number(row.worst_case) : rigor.worst_case;

    if (apiTab === "units") {
      const rawId = row.id ?? row.units;
      if (!rawId) return null;
      const ch = findChamp(cat, rawId);
      if (!ch) return null;
      const trNames = (ch.traits || []).map((tid) => getTraitName(findTrait(cat, tid), tid)).filter(Boolean);
      return {
        id: ch.id,
        name: getChampName(ch, rawId),
        sub_label: trNames.slice(0, 2).join(" · "),
        cost: Number(ch.cost || row.cost || 1),
        icon_url: getChampIcon(ch, ch.id),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        ci95,
        worst_case,
        places,
      };
    }

    if (apiTab === "unit_tier") {
      let ch = null;
      let star = Number(row.star || 0);
      let rawKey = String(row.secondary_id || row.unit_tier || "");
      if (row.id && star >= 1 && star <= 4) {
        ch = findChamp(cat, row.id);
      } else if (rawKey && rawKey.includes("_")) {
        const idx = rawKey.lastIndexOf("_");
        const uPart = rawKey.slice(0, idx);
        const sPart = Number(rawKey.slice(idx + 1));
        if (sPart >= 1 && sPart <= 4) {
          ch = findChamp(cat, uPart);
          star = sPart;
        }
      }
      if (!ch || star < 1 || star > 4) return null;
      return {
        id: ch.id,
        secondary_id: rawKey || `${ch.id}_${star}`,
        star,
        name: getChampName(ch, ch.id),
        sub_label: "★".repeat(star),
        cost: Number(ch.cost || 1),
        icon_url: getChampIcon(ch, ch.id),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        ci95,
        worst_case,
        places,
      };
    }

    if (apiTab === "items") {
      const rawId = row.id ?? row.items;
      if (!rawId) return null;
      const it = findItem(cat, rawId);
      if (!it) return null;
      return {
        id: it.id,
        name: getItemName(it, rawId),
        category: String(it.category || row.category || "craftable").toLowerCase(),
        icon_url: getItemIcon(it, it.id),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        ci95,
        worst_case,
        places,
      };
    }

    if (apiTab === "traits") {
      const rawKey = row.id ?? row.traits;
      if (!rawKey) return null;
      const parsed = row.secondary_id
        ? { trait_id: row.secondary_id, tier_index: Number(row.tier_index || 1) }
        : parseTraitKey(rawKey);
      const tr = findTrait(cat, parsed.trait_id);
      if (!tr) return null;
      const meta = resolveTraitTierMeta(tr, parsed.tier_index);
      return {
        id: `${tr.id}_${meta.tier_index}`,
        trait_id: tr.id,
        tier_index: meta.tier_index,
        min_units: Number(row.min_units ?? meta.min_units),
        style: Number(row.style ?? meta.style),
        name: getTraitName(tr, tr.id),
        sub_label: meta.label,
        icon_url: getTraitIcon(tr, tr.id),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        ci95,
        worst_case,
        places,
      };
    }

    if (apiTab === "unit_items") {
      let uid = row.id;
      let iid = row.secondary_id;
      if (!iid && typeof row.unit_items === "string" && row.unit_items.includes("&")) {
        [uid, iid] = row.unit_items.split("&");
      }
      const ch = findChamp(cat, uid);
      const it = findItem(cat, iid);
      if (!ch || !it) return null;
      return {
        id: ch.id,
        secondary_id: it.id,
        name: getChampName(ch, uid),
        secondary_name: getItemName(it, iid),
        sub_label: getItemName(it, iid),
        cost: Number(ch.cost || 1),
        category: String(it.category || "craftable").toLowerCase(),
        icon_url: getChampIcon(ch, ch.id),
        secondary_icon_url: getItemIcon(it, it.id),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        ci95,
        worst_case,
        places,
      };
    }

    if (apiTab === "unit_builds") {
      let uid = row.id;
      let bItems = Array.isArray(row.build_items) ? row.build_items : [];
      if (!bItems.length && typeof row.unit_builds === "string" && row.unit_builds.includes("&")) {
        const [uPart, itemsPart] = row.unit_builds.split("&");
        uid = uPart;
        bItems = String(itemsPart || "").split("|").filter(Boolean);
      }
      const ch = findChamp(cat, uid);
      if (!ch || !bItems.length) return null;
      const itemObjs = bItems.slice(0, 3).map((rawI) => {
        const it = findItem(cat, rawI);
        return {
          id: it?.id || rawI,
          name: getItemName(it, rawI),
          icon_url: getItemIcon(it, it?.id || rawI),
        };
      });
      return {
        id: ch.id,
        name: getChampName(ch, uid),
        cost: Number(ch.cost || 1),
        icon_url: getChampIcon(ch, ch.id),
        build_items: itemObjs.map((x) => x.id),
        build_item_objs: itemObjs,
        sub_label: itemObjs.map((x) => x.name).join(" + "),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        ci95,
        worst_case,
        places,
      };
    }

    if (apiTab === "level") {
      const lv = Number(row.level ?? row.id);
      if (!Number.isInteger(lv) || lv < 1 || lv > 12) return null;
      return {
        id: String(lv),
        level: lv,
        name: `Cấp ${lv}`,
        sub_label: `Level ${lv}`,
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        ci95,
        worst_case,
        places,
      };
    }

    if (apiTab === "rank") {
      const rkRaw = String(row.id || row.rank || "").trim().toUpperCase();
      const metaIdx = RANK_TIER_ORDER.findIndex((r) => r.id === rkRaw);
      if (metaIdx < 0) return null;
      const meta = RANK_TIER_ORDER[metaIdx];
      return {
        id: meta.id,
        order: metaIdx,
        name: meta.label,
        short: meta.short,
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta: avgPlace - BASELINE_AVG,
        top4_rate: top4,
        win_rate: win,
        ci95,
        worst_case,
        places,
      };
    }

    return null;
  }

  async function fetchLiveEndpoint(endpoint, params, signal) {
    const res = await fetch(`${LIVE_EXPLORER_API_BASE}/${endpoint}?${params.toString()}`, { signal });
    if (!res.ok) return null;
    return res.json();
  }

  async function fetchFastApiTab(q, apiTab, signal) {
    const bridge = getBridge();
    const apiBase = bridge && typeof bridge.getApiBase === "function" ? String(bridge.getApiBase() || "") : "";
    if (isStaticExplorerMode() && !apiBase) return null;
    const endpoint = `${apiBase.replace(/\/+$/, "")}/api/explorer/query`;
    const body = {
      rank: q.rank,
      days: q.days,
      queue: q.queue || "1100",
      include_units: q.includeUnits,
      exclude_units: q.excludeUnits,
      or_units: q.orUnits,
      include_items: q.includeItems,
      exclude_items: q.excludeItems,
      or_items: q.orItems,
      include_unit_items: q.includeUnitItems,
      exclude_unit_items: q.excludeUnitItems,
      include_traits: q.includeTraits.map((t) => ({
        trait_id: t.trait_id,
        tier_index: t.tier_index > 0 ? t.tier_index : null,
      })),
      exclude_traits: q.excludeTraits.map((t) => ({
        trait_id: t.trait_id,
        tier_index: t.tier_index > 0 ? t.tier_index : null,
      })),
      levels: q.levels,
      exclude_levels: q.excludeLevels,
      placement: q.placement || null,
      min_games: 0,
      tab: apiTab,
    };
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
    if (!res.ok) return null;
    return res.json();
  }

  async function querySingleTab(q, apiTab, signal) {
    const cacheKey = buildCanonicalCacheKey(q, apiTab);
    const cached = expState.liveCache.get(cacheKey);
    if (cached && Date.now() - cached.ts < LIVE_CACHE_TTL_MS) {
      return cached.payload;
    }

    const cat = getCatalog();

    // Instant 0ms baseline from precomputed explorer_dataset.json when unfiltered Diamond+ 2d Ranked
    if (
      isUnfiltered(q) &&
      q.rank === "diamond_plus" &&
      q.days === 2 &&
      (q.queue || "1100") === "1100" &&
      apiTab !== "rank"
    ) {
      const ds = await ensureDatasetLoaded();
      const rawArr = ds?.[apiTab];
      if (Array.isArray(rawArr) && rawArr.length) {
        const s = ds.summary || {};
        const places = Array.isArray(s.places) ? s.places : [];
        const rigor = computePlacesRigor(places, s.games, s.avg_place ?? BASELINE_AVG);
        const summary = {
          games: Number(s.games || ds.total_games || 0),
          pick_rate: 100,
          avg_place: Number(s.avg_place ?? BASELINE_AVG),
          delta: 0,
          top4_rate: normalizePct(s.top4_rate ?? 50),
          win_rate: normalizePct(s.win_rate ?? 12.5),
          places,
          avg_level: s.avg_level ?? null,
          ...rigor,
        };
        const rows = rawArr.map((r) => enrichRow(r, apiTab, summary, cat)).filter(Boolean);
        const payload = {
          mode: "live",
          patch: ds.patch || cat.patch || "19.2",
          total_games: Number(ds.total_games || summary.games),
          summary,
          rows,
        };
        expState.liveCache.set(cacheKey, { ts: Date.now(), payload });
        return payload;
      }
    }

    // Try Direct Live Explorer API first on static hosts (150ms, CORS=*), FastAPI fallback
    const runDirect = async () => {
      const params = buildLiveExplorerParams(q, cat);
      const tabParams = apiTab === "rank" ? buildLiveExplorerParams(q, cat, ALL_RANK_CURVE_PARAM) : params;
      const cohortKey = `${q.rank}|${q.queue || "1100"}|${q.days}`;
      const reqs = [
        fetchLiveEndpoint("total", params, signal),
        fetchLiveEndpoint(apiTab, tabParams, signal),
      ];
      const needCohortTotal = !isUnfiltered(q) && !expState.cohortTotals.has(cohortKey);
      if (needCohortTotal) {
        const baseParams = new URLSearchParams({
          queue: q.queue === "1160" ? "1160" : "1100",
          patch: "current",
          days: String(q.days || 2),
          rank: getRankMeta(q.rank).apiParam,
        });
        reqs.push(fetchLiveEndpoint("total", baseParams, signal));
      }
      const [totJson, tabJson, baseTotJson] = await Promise.all(reqs);
      if (!totJson || !tabJson) return null;

      if (needCohortTotal && baseTotJson) {
        const bGames = Number(Array.isArray(baseTotJson) ? baseTotJson[0]?.total_games : baseTotJson?.total_games);
        if (bGames > 0) expState.cohortTotals.set(cohortKey, bGames);
      }

      const totRow = Array.isArray(totJson) ? totJson[0] || {} : totJson || {};
      const games = Number(totRow.total_games || 0);
      if (isUnfiltered(q) && games > 0) expState.cohortTotals.set(cohortKey, games);
      const cohortTotal = expState.cohortTotals.get(cohortKey) || games;
      const avgPlace = games > 0 ? Number(totRow.avg_placement ?? BASELINE_AVG) : BASELINE_AVG;
      const top4Rate = games > 0 ? Number(totRow.top4_percentage ?? 50) : 0;
      const winRate = games > 0 ? Number(totRow.win_percentage ?? 12.5) : 0;
      const places = Array.isArray(totRow.placement_count) ? totRow.placement_count : Array(8).fill(0);
      const pickRate = cohortTotal > 0 ? (games / cohortTotal) * 100 : isUnfiltered(q) ? 100 : 0;
      const rigor = computePlacesRigor(places, games, avgPlace);

      const summary = {
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta: games > 0 ? avgPlace - BASELINE_AVG : 0,
        top4_rate: top4Rate,
        win_rate: winRate,
        places,
        avg_level: null,
        ...rigor,
      };
      const rawList = Array.isArray(tabJson) ? tabJson : [];
      const rows = rawList.map((r) => enrichRow(r, apiTab, summary, cat)).filter(Boolean);
      if (apiTab === "rank") rows.sort((a, b) => a.order - b.order);
      if (apiTab === "level" && rows.length && games > 0) {
        const w = rows.reduce((acc, r) => acc + r.level * r.games, 0);
        const totL = rows.reduce((acc, r) => acc + r.games, 0);
        if (totL > 0) summary.avg_level = w / totL;
      }
      return {
        mode: "live",
        patch: cat.patch || "19.2",
        total_games: cohortTotal,
        summary,
        rows,
      };
    };

    const runBackend = async () => {
      const data = await fetchFastApiTab(q, apiTab, signal);
      if (!data || !data.summary || !Array.isArray(data.rows)) return null;
      const places = Array.isArray(data.summary.places) ? data.summary.places : [];
      const rigor = computePlacesRigor(places, data.summary.games, data.summary.avg_place);
      const summary = {
        games: Number(data.summary.games || 0),
        pick_rate: Number(data.summary.pick_rate || 0),
        avg_place: Number(data.summary.avg_place ?? BASELINE_AVG),
        delta: Number(data.summary.delta ?? 0),
        top4_rate: normalizePct(data.summary.top4_rate ?? 50),
        win_rate: normalizePct(data.summary.win_rate ?? 12.5),
        places,
        avg_level: data.summary.avg_level ?? null,
        std_dev: data.summary.std_dev ?? rigor.std_dev,
        ci95: data.summary.ci95 ?? rigor.ci95,
        worst_case: rigor.worst_case,
        top2_rate: data.summary.top2_rate ?? rigor.top2_rate,
        bot2_rate: data.summary.bot2_rate ?? rigor.bot2_rate,
      };
      const rows = data.rows.map((r) => enrichRow(r, apiTab, summary, cat)).filter(Boolean);
      return {
        mode: data.mode || "live",
        patch: data.patch || cat.patch || "19.2",
        total_games: Number(data.total_games || summary.games),
        summary,
        rows,
      };
    };

    let result = null;
    try {
      if (isStaticExplorerMode()) {
        result = await runDirect();
        if (!result && !signal?.aborted) result = await runBackend();
      } else {
        result = await runBackend();
        if (!result && !signal?.aborted) result = await runDirect();
      }
    } catch (_err) {
      result = null;
    }

    if (result) {
      expState.liveCache.set(cacheKey, { ts: Date.now(), payload: result });
      return result;
    }

    return computeLocalFallbackTab(q, apiTab);
  }

  function computeLocalFallbackTab(q, apiTab) {
    const cat = getCatalog();
    const ds = expState.dataset;
    const comps = cat.comps.length ? cat.comps : Array.isArray(ds?.comps) ? ds.comps : [];

    const incU = new Set(q.includeUnits);
    const exU = new Set(q.excludeUnits);
    const incI = new Set(q.includeItems);
    const exI = new Set(q.excludeItems);
    for (const pair of q.includeUnitItems) {
      incU.add(pair.unit_id);
      incI.add(pair.item_id);
    }

    const matched = comps.filter((comp) => {
      const cU = new Set(comp.champions || []);
      for (const u of incU) if (!cU.has(u)) return false;
      for (const u of exU) if (cU.has(u)) return false;
      for (const grp of q.orUnits) {
        if (grp.length && !grp.some((u) => cU.has(u))) return false;
      }
      const cItems = new Set();
      for (const lst of Object.values(comp.core_items || {})) {
        for (const it of lst || []) cItems.add(it);
      }
      for (const i of incI) if (!cItems.has(i)) return false;
      for (const i of exI) if (cItems.has(i)) return false;
      for (const grp of q.orItems) {
        if (grp.length && !grp.some((i) => cItems.has(i))) return false;
      }
      return true;
    });

    const wSum = matched.reduce((a, c) => a + Math.max(Number(c.pick_rate || 0.5), 0.2), 0);
    const estAvg = matched.length
      ? matched.reduce((a, c) => a + Number(c.avg_placement || 4.5) * Math.max(Number(c.pick_rate || 0.5), 0.2), 0) / wSum
      : BASELINE_AVG;
    const estTop4 = matched.length
      ? matched.reduce((a, c) => a + Number(c.top4_rate ?? 50) * Math.max(Number(c.pick_rate || 0.5), 0.2), 0) / wSum
      : 50;
    const estWin = matched.length
      ? matched.reduce((a, c) => a + Number(c.win_rate ?? 12.5) * Math.max(Number(c.pick_rate || 0.5), 0.2), 0) / wSum
      : 12.5;

    const summary = {
      games: matched.length,
      pick_rate: comps.length ? (matched.length / comps.length) * 100 : 0,
      avg_place: Number(estAvg.toFixed(2)),
      delta: Number((estAvg - BASELINE_AVG).toFixed(2)),
      top4_rate: Number(estTop4.toFixed(1)),
      win_rate: Number(estWin.toFixed(1)),
      places: [],
      avg_level: q.levels.length ? q.levels[0] : 8.5,
      std_dev: null,
      ci95: null,
      top2_rate: null,
      bot2_rate: null,
    };

    const rows = [];
    if (apiTab === "units") {
      const map = new Map();
      for (const c of matched) {
        for (const cid of c.champions || []) {
          const cur = map.get(cid) || { cnt: 0, avg: 0, t4: 0, win: 0 };
          cur.cnt++;
          cur.avg += Number(c.avg_placement || 4.5);
          cur.t4 += Number(c.top4_rate ?? 50);
          cur.win += Number(c.win_rate ?? 12.5);
          map.set(cid, cur);
        }
      }
      for (const [cid, st] of map.entries()) {
        const r = enrichRow(
          { id: cid, games: st.cnt, avg_place: st.avg / st.cnt, top4_rate: st.t4 / st.cnt, win_rate: st.win / st.cnt },
          "units",
          summary,
          cat
        );
        if (r) rows.push(r);
      }
    } else if (apiTab === "items") {
      const map = new Map();
      for (const c of matched) {
        const seen = new Set();
        for (const lst of Object.values(c.core_items || {})) {
          for (const iid of lst || []) seen.add(iid);
        }
        for (const iid of seen) {
          const cur = map.get(iid) || { cnt: 0, avg: 0, t4: 0, win: 0 };
          cur.cnt++;
          cur.avg += Number(c.avg_placement || 4.5);
          cur.t4 += Number(c.top4_rate ?? 50);
          cur.win += Number(c.win_rate ?? 12.5);
          map.set(iid, cur);
        }
      }
      for (const [iid, st] of map.entries()) {
        const r = enrichRow(
          { id: iid, games: st.cnt, avg_place: st.avg / st.cnt, top4_rate: st.t4 / st.cnt, win_rate: st.win / st.cnt },
          "items",
          summary,
          cat
        );
        if (r) rows.push(r);
      }
    } else if (apiTab === "unit_tier" && Array.isArray(ds?.unit_tier)) {
      for (const raw of ds.unit_tier) {
        const r = enrichRow(raw, "unit_tier", summary, cat);
        if (r) rows.push(r);
      }
    } else if (apiTab === "level" && Array.isArray(ds?.level)) {
      for (const raw of ds.level) {
        const r = enrichRow(raw, "level", summary, cat);
        if (r) rows.push(r);
      }
    }

    return {
      mode: "local_fallback",
      patch: cat.patch || "19.2",
      total_games: 0,
      summary,
      rows,
    };
  }

  // Parallel multi-lens query runner!
  async function executeExplorerQuery() {
    const q = expState.query;
    const seq = ++expState.requestSeq;
    if (expState.activeAbort) {
      expState.activeAbort.abort();
      expState.activeAbort = null;
    }

    const controller = new AbortController();
    expState.activeAbort = controller;
    expState.loading = true;
    renderHeaderAndTelemetry();
    renderLensContent();

    // Determine which tabs to fetch in parallel for the active lens!
    const lens = q.lens || "overview";
    let tabsToFetch = [];
    if (lens === "overview") {
      tabsToFetch = ["units", "unit_tier", "items", "traits", "unit_items", "level", "rank"];
    } else if (lens === "stars") {
      tabsToFetch = ["unit_tier", "units", "rank"];
    } else if (lens === "table") {
      tabsToFetch = [q.tableMode || "units", "rank"];
      if (q.tableMode !== "units") tabsToFetch.push("units");
    } else if (lens === "boards") {
      tabsToFetch = ["units", "unit_items", "unit_tier", "level", "rank"];
    } else {
      tabsToFetch = ["units", "level", "rank"];
    }

    const uniqueTabs = [...new Set(tabsToFetch)];
    const timer = setTimeout(() => controller.abort(), 11000);

    try {
      const results = await Promise.all(
        uniqueTabs.map((t) => querySingleTab(q, t, controller.signal).catch(() => null))
      );
      if (seq !== expState.requestSeq) return;

      let primary = null;
      const nextBundle = { ...expState.bundle };
      uniqueTabs.forEach((tabId, idx) => {
        const res = results[idx];
        if (!res) return;
        if (!primary && tabId !== "rank") primary = res;
        if (tabId === "rank") nextBundle.rankCurve = res.rows || [];
        else nextBundle[tabId] = res.rows || [];
      });
      if (!primary) primary = results.find(Boolean);

      if (primary) {
        nextBundle.summary = primary.summary;
        nextBundle.mode = primary.mode;
        nextBundle.patch = primary.patch;
        nextBundle.total_games = primary.total_games;
        if (nextBundle.level?.length && nextBundle.summary && nextBundle.summary.avg_level == null) {
          const w = nextBundle.level.reduce((a, r) => a + r.level * r.games, 0);
          const tot = nextBundle.level.reduce((a, r) => a + r.games, 0);
          if (tot > 0) nextBundle.summary.avg_level = w / tot;
        }
      }
      expState.bundle = nextBundle;
      if (lens === "boards") {
        expState.synthesizedBoard = synthesizeSmartBoard();
      }
    } finally {
      clearTimeout(timer);
      if (expState.activeAbort === controller) expState.activeAbort = null;
    }

    if (seq !== expState.requestSeq) return;
    expState.loading = false;
    renderHeaderAndTelemetry();
    renderLensContent();

    // Auto-run Win-Condition diff or Compare A vs B when on those lenses
    if (lens === "wincon") {
      runWinconDiff();
    } else if (lens === "compare" && expState.compareA && expState.compareB && (!expState.compareResA || !expState.compareResB)) {
      runCompareQueries();
    }
  }

  // ---------------------------------------------------------------------------
  // Win-Condition Diff Engine (Top 1 / Top 4 vs Bot 4)
  // ---------------------------------------------------------------------------
  async function runWinconDiff() {
    const baseQ = cloneQuery(expState.query);
    const key = `${buildCanonicalCacheKey(baseQ, "wincon")}|${expState.winconMode}`;
    if (expState.winconCacheKey === key && expState.winconData) {
      renderLensContent();
      return;
    }
    expState.winconLoading = true;
    renderLensContent();

    const winQ = cloneQuery(baseQ);
    winQ.placement = expState.winconMode === "top1" ? "1" : "1,2,3,4";
    const botQ = cloneQuery(baseQ);
    botQ.placement = "5,6,7,8";

    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 11000);
    try {
      const [wUnits, bUnits, wItems, bItems, wTraits, bTraits, wLvl, bLvl] = await Promise.all([
        querySingleTab(winQ, "units", ctrl.signal),
        querySingleTab(botQ, "units", ctrl.signal),
        querySingleTab(winQ, "items", ctrl.signal),
        querySingleTab(botQ, "items", ctrl.signal),
        querySingleTab(winQ, "traits", ctrl.signal),
        querySingleTab(botQ, "traits", ctrl.signal),
        querySingleTab(winQ, "level", ctrl.signal),
        querySingleTab(botQ, "level", ctrl.signal),
      ]);

      const computeLift = (winRows, botRows, keyFn) => {
        const bMap = new Map();
        for (const r of botRows || []) bMap.set(keyFn(r), r);
        const out = [];
        for (const wr of winRows || []) {
          const k = keyFn(wr);
          const br = bMap.get(k);
          const wPct = Number(wr.pick_rate || 0);
          const bPct = Number(br?.pick_rate || 0);
          const lift = wPct - bPct;
          const totalG = Number(wr.games || 0) + Number(br?.games || 0);
          if (totalG < Math.max(10, Math.min(expState.query.minGames || 0, 50))) continue;
          out.push({
            ...wr,
            win_pct: wPct,
            bot_pct: bPct,
            lift,
            win_games: wr.games,
            bot_games: br?.games || 0,
          });
        }
        return out.sort((a, b) => b.lift - a.lift);
      };

      const avgLvlOf = (rows) => {
        const tot = (rows || []).reduce((a, r) => a + r.games, 0);
        if (!tot) return null;
        return (rows || []).reduce((a, r) => a + r.level * r.games, 0) / tot;
      };

      expState.winconData = {
        mode: expState.winconMode,
        winSummary: wUnits?.summary || null,
        botSummary: bUnits?.summary || null,
        unitsLift: computeLift(wUnits?.rows, bUnits?.rows, (r) => r.id),
        itemsLift: computeLift(wItems?.rows, bItems?.rows, (r) => r.id),
        traitsLift: computeLift(wTraits?.rows, bTraits?.rows, (r) => r.id),
        winAvgLvl: avgLvlOf(wLvl?.rows),
        botAvgLvl: avgLvlOf(bLvl?.rows),
      };
      expState.winconCacheKey = key;
    } finally {
      clearTimeout(timer);
      expState.winconLoading = false;
      renderLensContent();
    }
  }

  // ---------------------------------------------------------------------------
  // Head-to-Head Compare A vs B Engine
  // ---------------------------------------------------------------------------
  async function runCompareQueries() {
    if (!expState.compareA || !expState.compareB) return;
    expState.compareLoading = true;
    renderLensContent();

    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 11000);
    try {
      const qA = { ...expState.compareA.query, rank: expState.query.rank, days: expState.query.days, queue: expState.query.queue };
      const qB = { ...expState.compareB.query, rank: expState.query.rank, days: expState.query.days, queue: expState.query.queue };

      const [aUnits, aItems, aRank, bUnits, bItems, bRank] = await Promise.all([
        querySingleTab(qA, "units", ctrl.signal),
        querySingleTab(qA, "items", ctrl.signal),
        querySingleTab(qA, "rank", ctrl.signal),
        querySingleTab(qB, "units", ctrl.signal),
        querySingleTab(qB, "items", ctrl.signal),
        querySingleTab(qB, "rank", ctrl.signal),
      ]);

      expState.compareResA = {
        summary: aUnits?.summary || null,
        units: aUnits?.rows || [],
        items: aItems?.rows || [],
        rankCurve: aRank?.rows || [],
      };
      expState.compareResB = {
        summary: bUnits?.summary || null,
        units: bUnits?.rows || [],
        items: bItems?.rows || [],
        rankCurve: bRank?.rows || [],
      };
    } finally {
      clearTimeout(timer);
      expState.compareLoading = false;
      renderLensContent();
    }
  }

  function applyCompareMatchup(matchupId) {
    const spec = COMPARE_MATCHUPS.find((m) => m.id === matchupId);
    if (!spec) return;
    const makeQ = (part) => ({
      ...createDefaultQuery(),
      rank: expState.query.rank,
      days: expState.query.days,
      queue: expState.query.queue,
      includeUnits: [...(part.includeUnits || [])],
      includeItems: [...(part.includeItems || [])],
      includeUnitItems: (part.includeUnitItems || []).map((x) => ({ ...x })),
      includeTraits: (part.includeTraits || []).map((x) => ({ ...x })),
      levels: [...(part.levels || [])],
    });
    expState.compareA = { label: spec.a.label, query: makeQ(spec.a) };
    expState.compareB = { label: spec.b.label, query: makeQ(spec.b) };
    expState.compareResA = null;
    expState.compareResB = null;
    expState.query.lens = "compare";
    syncUrlFromQuery();
    renderLensTabs();
    runCompareQueries();
  }

  function pinCurrentQueryAsCompareSlot(slot) {
    const cat = getCatalog();
    const snap = {
      label: describeQueryShort(expState.query, cat),
      query: cloneQuery(expState.query),
    };
    if (slot === "A") {
      expState.compareA = snap;
      expState.compareResA = null;
    } else {
      expState.compareB = snap;
      expState.compareResB = null;
    }
    const bridge = getBridge();
    if (bridge?.showToast) {
      bridge.showToast(`Đã ghim "${snap.label}" vào Phương án ${slot}!`);
    }
    if (expState.compareA && expState.compareB) {
      expState.query.lens = "compare";
      syncUrlFromQuery();
      renderLensTabs();
      runCompareQueries();
    } else {
      renderHeaderAndTelemetry();
      if (expState.query.lens === "compare") renderLensContent();
    }
  }

  // ---------------------------------------------------------------------------
  // Smart Role-Balanced 4x7 Board Lab Synthesizer (Fixes all-tank row bug!)
  // ---------------------------------------------------------------------------
  function classifyUnitRoleBucket(champ) {
    if (!champ) return "backline";
    const role = String(champ.role || champ.role_vi || "").toLowerCase();
    const rng = Number(champ.range ?? champ.stats?.range ?? 1);
    if (role.includes("tank") || role.includes("đỡ đòn")) return "tank";
    if (role.includes("assassin") || role.includes("sát thủ")) return "mid";
    if (rng <= 1 || role.includes("fighter") || role.includes("đấu sĩ")) return "fighter";
    return "backline";
  }

  function computeBoardTraits(champIds, itemMap, cat) {
    const counts = new Map();
    for (const cid of champIds) {
      const ch = findChamp(cat, cid);
      if (!ch) continue;
      for (const tid of ch.traits || []) {
        counts.set(tid, (counts.get(tid) || 0) + 1);
      }
    }
    for (const items of itemMap.values()) {
      for (const iid of items) {
        const it = findItem(cat, iid);
        if (!it) continue;
        const assoc = Array.isArray(it.associated_traits) ? it.associated_traits : [];
        for (const tid of assoc) {
          counts.set(tid, (counts.get(tid) || 0) + 1);
        }
      }
    }

    const out = [];
    for (const [tid, cnt] of counts.entries()) {
      const tr = findTrait(cat, tid);
      if (!tr) continue;
      const tiers = getTraitTiers(tr);
      let activeTier = null;
      for (const t of tiers) {
        if (cnt >= t.min_units) activeTier = t;
      }
      out.push({
        id: tr.id,
        name: getTraitName(tr, tid),
        icon_url: getTraitIcon(tr, tid),
        count: cnt,
        active_bp: activeTier ? activeTier.min_units : 0,
        next_bp: tiers.find((t) => t.min_units > cnt)?.min_units || null,
        style: activeTier ? activeTier.style : 0,
        is_active: Boolean(activeTier),
      });
    }
    out.sort((a, b) => {
      if (a.is_active !== b.is_active) return a.is_active ? -1 : 1;
      if (a.style !== b.style) return b.style - a.style;
      if (a.count !== b.count) return b.count - a.count;
      return a.name.localeCompare(b.name, "vi");
    });
    return out;
  }

  function synthesizeSmartBoard() {
    const cat = getCatalog();
    const q = expState.query;
    const targetLevel = Math.max(
      6,
      Math.min(10, Number(expState.boardTargetLevel || q.levels[0] || Math.round(expState.bundle.summary?.avg_level || 8) || 8))
    );

    const exSet = new Set(q.excludeUnits);
    const chosen = [];
    const chosenSet = new Set();
    const addUnit = (uid) => {
      if (!uid || chosenSet.has(uid) || exSet.has(uid) || chosen.length >= targetLevel) return false;
      if (!findChamp(cat, uid)) return false;
      chosenSet.add(uid);
      chosen.push(uid);
      return true;
    };

    // 1. Mandatory included units & unit-item hosts + first option of each OR group
    for (const u of q.includeUnits) addUnit(u);
    for (const p of q.includeUnitItems) addUnit(p.unit_id);
    for (const grp of q.orUnits) {
      if (grp.length) addUnit(grp[0]);
    }

    // 2. Build live synergy ranking map from conditional /units
    const unitRankMap = new Map();
    for (const row of expState.bundle.units || []) {
      unitRankMap.set(row.id, row);
    }

    // 3. Satisfy included trait breakpoints using best live synergy units
    for (const tf of q.includeTraits) {
      const tr = findTrait(cat, tf.trait_id);
      if (!tr) continue;
      const meta = resolveTraitTierMeta(tr, tf.tier_index);
      const needed = meta.min_units;
      let curCount = chosen.filter((cid) => (findChamp(cat, cid)?.traits || []).includes(tr.id)).length;
      if (curCount >= needed) continue;
      const cands = cat.champions
        .filter((c) => !chosenSet.has(c.id) && !exSet.has(c.id) && (c.traits || []).includes(tr.id))
        .sort((a, b) => {
          const ra = unitRankMap.get(a.id);
          const rb = unitRankMap.get(b.id);
          const sa = (ra ? ra.pick_rate * 1.4 - ra.delta * 25 : 0) + (a.cost || 1) * 2;
          const sb = (rb ? rb.pick_rate * 1.4 - rb.delta * 25 : 0) + (b.cost || 1) * 2;
          return sb - sa;
        });
      for (const c of cands) {
        if (curCount >= needed || chosen.length >= targetLevel) break;
        if (addUnit(c.id)) curCount++;
      }
    }

    // 4. Role-balanced fill from live conditional /units (guarantee at least 2 backline carries AND 3 frontline!)
    const remainingCandidates = (expState.bundle.units || [])
      .filter((r) => !chosenSet.has(r.id) && !exSet.has(r.id) && r.games >= 5)
      .sort((a, b) => {
        const scoreA = a.pick_rate * 1.6 - a.delta * 18;
        const scoreB = b.pick_rate * 1.6 - b.delta * 18;
        return scoreB - scoreA;
      });

    const countRoles = () => {
      let front = 0;
      let back = 0;
      for (const cid of chosen) {
        const b = classifyUnitRoleBucket(findChamp(cat, cid));
        if (b === "tank" || b === "fighter") front++;
        else back++;
      }
      return { front, back };
    };

    const maxFront = Math.max(4, Math.ceil(targetLevel * 0.56));
    const minBack = targetLevel >= 7 ? 2 : 1;

    // First ensure minimum backline carries/utility so we NEVER build 8 tanks!
    let { back } = countRoles();
    if (back < minBack) {
      for (const cand of remainingCandidates) {
        if (chosen.length >= targetLevel || back >= minBack) break;
        const ch = findChamp(cat, cand.id);
        if (classifyUnitRoleBucket(ch) === "backline") {
          if (addUnit(cand.id)) back++;
        }
      }
    }

    // Then fill remaining slots respecting maxFront cap
    for (const cand of remainingCandidates) {
      if (chosen.length >= targetLevel) break;
      const ch = findChamp(cat, cand.id);
      const bucket = classifyUnitRoleBucket(ch);
      const counts = countRoles();
      if ((bucket === "tank" || bucket === "fighter") && counts.front >= maxFront) continue;
      addUnit(cand.id);
    }

    // Safety top-up if still short
    for (const cand of remainingCandidates) {
      if (chosen.length >= targetLevel) break;
      addUnit(cand.id);
    }

    // 5. Assign authentic items (mandatory unit_items first, then live conditional unit_items / BiS)
    const itemMap = new Map();
    const addItemTo = (uid, iid) => {
      if (!uid || !iid || !chosenSet.has(uid)) return;
      const list = itemMap.get(uid) || [];
      if (list.length >= 3 || list.includes(iid)) return;
      list.push(iid);
      itemMap.set(uid, list);
    };
    for (const pair of q.includeUnitItems) addItemTo(pair.unit_id, pair.item_id);

    const uiByUnit = new Map();
    for (const r of expState.bundle.unit_items || []) {
      if (!chosenSet.has(r.id)) continue;
      if (!uiByUnit.has(r.id)) uiByUnit.set(r.id, []);
      uiByUnit.get(r.id).push(r);
    }

    // Identify primary carry & primary tank for itemization
    const sortedByCarry = chosen
      .map((cid) => ({ cid, ch: findChamp(cat, cid), bucket: classifyUnitRoleBucket(findChamp(cat, cid)) }))
      .filter((x) => x.ch);
    const carries = sortedByCarry
      .filter((x) => x.bucket === "backline" || x.bucket === "mid" || q.includeUnits.includes(x.cid))
      .sort((a, b) => (q.includeUnits.includes(b.cid) ? 10 : 0) + (b.ch.cost || 1) - ((q.includeUnits.includes(a.cid) ? 10 : 0) + (a.ch.cost || 1)));
    const tanks = sortedByCarry
      .filter((x) => x.bucket === "tank" || x.bucket === "fighter")
      .sort((a, b) => (b.ch.cost || 1) - (a.ch.cost || 1));

    const itemizeTargets = [...new Set([carries[0]?.cid, tanks[0]?.cid, carries[1]?.cid].filter(Boolean))].slice(0, 3);
    for (const uid of itemizeTargets) {
      const liveItems = (uiByUnit.get(uid) || [])
        .filter((r) => !q.excludeItems.includes(r.secondary_id))
        .sort((a, b) => a.delta - b.delta);
      for (const lr of liveItems) {
        addItemTo(uid, lr.secondary_id);
        if ((itemMap.get(uid)?.length || 0) >= 3) break;
      }
      if ((itemMap.get(uid)?.length || 0) < 3) {
        const ch = findChamp(cat, uid);
        for (const rec of ch?.recommended_items || []) {
          addItemTo(uid, rec);
          if ((itemMap.get(uid)?.length || 0) >= 3) break;
        }
      }
    }

    // 6. Infer star levels using live /unit_tier 3-star share!
    const starLevels = {};
    const starTargets = [];
    const tierByUnit = new Map();
    for (const r of expState.bundle.unit_tier || []) {
      if (!tierByUnit.has(r.id)) tierByUnit.set(r.id, {});
      tierByUnit.get(r.id)[r.star] = r;
    }
    for (const cid of chosen) {
      const ch = findChamp(cat, cid);
      const tMap = tierByUnit.get(cid);
      const totG = tMap ? Object.values(tMap).reduce((a, x) => a + x.games, 0) : 0;
      const g3 = tMap?.[3]?.games || 0;
      if (ch && ch.cost <= 3 && totG >= 20 && g3 / totG >= 0.35) {
        starLevels[cid] = 3;
        starTargets.push(cid);
      } else {
        starLevels[cid] = 2;
      }
    }

    // 7. Clean non-overlapping 4x7 hex positioning!
    // Row 0 (frontline): cols 1,2,3,4,5,0,6 (spread evenly!)
    // Row 1 (mid/fighter): cols 1,5,2,4
    // Row 3 (backline carries): cols 0,6,1,5,2,4,3 (protected corners first!)
    const slots = Array(BOARD_SIZE).fill(null);
    const placeIn = (cid, preferredSlots) => {
      for (const s of preferredSlots) {
        if (s >= 0 && s < BOARD_SIZE && !slots[s]) {
          slots[s] = cid;
          return true;
        }
      }
      for (let i = 0; i < BOARD_SIZE; i++) {
        if (!slots[i]) {
          slots[i] = cid;
          return true;
        }
      }
      return false;
    };

    const frontSlots = [3, 2, 4, 1, 5, 0, 6];
    const midSlots = [8, 12, 9, 11, 7, 13, 10];
    const backSlots = [21, 27, 22, 26, 23, 25, 24, 14, 20];

    for (const cid of chosen) {
      const bucket = classifyUnitRoleBucket(findChamp(cat, cid));
      if (bucket === "tank") placeIn(cid, frontSlots);
      else if (bucket === "fighter" || bucket === "mid") {
        // Put high-item fighters on row 0 outer flank, overflow to row 1
        placeIn(cid, [...frontSlots.slice(0, 5), ...midSlots]);
      } else {
        placeIn(cid, backSlots);
      }
    }

    const activeTraits = computeBoardTraits(chosen, itemMap, cat);
    const matchingComps = (cat.comps || [])
      .map((c) => {
        const cSet = new Set(c.champions || []);
        const overlap = chosen.filter((u) => cSet.has(u)).length;
        return { comp: c, overlap };
      })
      .filter((x) => x.overlap >= Math.min(3, chosen.length))
      .sort((a, b) => b.overlap - a.overlap || Number(a.comp.avg_placement || 4.5) - Number(b.comp.avg_placement || 4.5))
      .slice(0, 4)
      .map((x) => x.comp);

    const builderUnits = [];
    for (let idx = 0; idx < BOARD_SIZE; idx++) {
      const cid = slots[idx];
      if (!cid) continue;
      builderUnits.push({
        slot: idx,
        champId: cid,
        star: starLevels[cid] || 2,
        items: itemMap.get(cid) || [],
      });
    }

    return {
      compName: `Explorer · ${describeQueryShort(q, cat)}`,
      level: targetLevel,
      champIds: chosen,
      slots,
      itemMap,
      starLevels,
      starTargets,
      activeTraits,
      matchingComps,
      builderUnits,
    };
  }

  // ---------------------------------------------------------------------------
  // Filter Mutation Actions (AND / OR / NOT)
  // ---------------------------------------------------------------------------
  function resetPresetFlag() {
    expState.activePresetId = null;
  }

  function addUnitFilter(unitId, mode = "include") {
    if (!unitId) return;
    resetPresetFlag();
    const q = expState.query;
    if (mode === "or") {
      // Add to existing last OR group or start a new OR group pairing with last included unit if present
      q.excludeUnits = q.excludeUnits.filter((x) => x !== unitId);
      if (q.orUnits.length) {
        const last = q.orUnits[q.orUnits.length - 1];
        if (!last.includes(unitId)) last.push(unitId);
      } else if (q.includeUnits.length) {
        const prev = q.includeUnits.pop();
        if (prev && prev !== unitId) q.orUnits.push([prev, unitId]);
        else if (!q.includeUnits.includes(unitId)) q.includeUnits.push(unitId);
      } else {
        q.orUnits.push([unitId]);
      }
      commitQueryChange();
      return;
    }
    const isExclude = mode === true || mode === "exclude";
    q.includeUnits = q.includeUnits.filter((x) => x !== unitId);
    q.excludeUnits = q.excludeUnits.filter((x) => x !== unitId);
    if (isExclude) q.excludeUnits.push(unitId);
    else q.includeUnits.push(unitId);
    commitQueryChange();
  }

  function removeUnitFilter(unitId) {
    resetPresetFlag();
    expState.query.includeUnits = expState.query.includeUnits.filter((x) => x !== unitId);
    expState.query.excludeUnits = expState.query.excludeUnits.filter((x) => x !== unitId);
    commitQueryChange();
  }

  function toggleUnitFilterMode(unitId) {
    const isEx = expState.query.excludeUnits.includes(unitId);
    addUnitFilter(unitId, isEx ? "include" : "exclude");
  }

  function removeOrUnitGroup(idx) {
    resetPresetFlag();
    expState.query.orUnits.splice(idx, 1);
    commitQueryChange();
  }

  function removeUnitFromOrGroup(grpIdx, uid) {
    resetPresetFlag();
    const grp = expState.query.orUnits[grpIdx];
    if (!grp) return;
    const next = grp.filter((u) => u !== uid);
    if (next.length === 0) expState.query.orUnits.splice(grpIdx, 1);
    else if (next.length === 1) {
      expState.query.orUnits.splice(grpIdx, 1);
      if (!expState.query.includeUnits.includes(next[0])) expState.query.includeUnits.push(next[0]);
    } else {
      expState.query.orUnits[grpIdx] = next;
    }
    commitQueryChange();
  }

  function addItemFilter(itemId, mode = "include") {
    if (!itemId) return;
    resetPresetFlag();
    const q = expState.query;
    if (mode === "or") {
      q.excludeItems = q.excludeItems.filter((x) => x !== itemId);
      if (q.orItems.length) {
        const last = q.orItems[q.orItems.length - 1];
        if (!last.includes(itemId)) last.push(itemId);
      } else if (q.includeItems.length) {
        const prev = q.includeItems.pop();
        if (prev && prev !== itemId) q.orItems.push([prev, itemId]);
        else if (!q.includeItems.includes(itemId)) q.includeItems.push(itemId);
      } else {
        q.orItems.push([itemId]);
      }
      commitQueryChange();
      return;
    }
    const isExclude = mode === true || mode === "exclude";
    q.includeItems = q.includeItems.filter((x) => x !== itemId);
    q.excludeItems = q.excludeItems.filter((x) => x !== itemId);
    if (isExclude) q.excludeItems.push(itemId);
    else q.includeItems.push(itemId);
    commitQueryChange();
  }

  function removeItemFilter(itemId) {
    resetPresetFlag();
    expState.query.includeItems = expState.query.includeItems.filter((x) => x !== itemId);
    expState.query.excludeItems = expState.query.excludeItems.filter((x) => x !== itemId);
    commitQueryChange();
  }

  function toggleItemFilterMode(itemId) {
    const isEx = expState.query.excludeItems.includes(itemId);
    addItemFilter(itemId, isEx ? "include" : "exclude");
  }

  function removeOrItemGroup(idx) {
    resetPresetFlag();
    expState.query.orItems.splice(idx, 1);
    commitQueryChange();
  }

  function addUnitItemFilter(unitId, itemId, isExclude = false) {
    if (!unitId || !itemId) return;
    resetPresetFlag();
    const q = expState.query;
    q.includeUnitItems = q.includeUnitItems.filter((x) => !(x.unit_id === unitId && x.item_id === itemId));
    q.excludeUnitItems = q.excludeUnitItems.filter((x) => !(x.unit_id === unitId && x.item_id === itemId));
    if (isExclude) q.excludeUnitItems.push({ unit_id: unitId, item_id: itemId });
    else q.includeUnitItems.push({ unit_id: unitId, item_id: itemId });
    commitQueryChange();
  }

  function removeUnitItemFilter(unitId, itemId) {
    resetPresetFlag();
    expState.query.includeUnitItems = expState.query.includeUnitItems.filter((x) => !(x.unit_id === unitId && x.item_id === itemId));
    expState.query.excludeUnitItems = expState.query.excludeUnitItems.filter((x) => !(x.unit_id === unitId && x.item_id === itemId));
    commitQueryChange();
  }

  function toggleUnitItemFilterMode(unitId, itemId) {
    const isEx = expState.query.excludeUnitItems.some((x) => x.unit_id === unitId && x.item_id === itemId);
    addUnitItemFilter(unitId, itemId, !isEx);
  }

  function addTraitFilter(traitId, tierIndex = 0, isExclude = false) {
    if (!traitId) return;
    resetPresetFlag();
    const q = expState.query;
    q.includeTraits = q.includeTraits.filter((x) => x.trait_id !== traitId);
    q.excludeTraits = q.excludeTraits.filter((x) => x.trait_id !== traitId);
    const entry = { trait_id: traitId, tier_index: Number(tierIndex) || 0 };
    if (isExclude) q.excludeTraits.push(entry);
    else q.includeTraits.push(entry);
    commitQueryChange();
  }

  function removeTraitFilter(traitId) {
    resetPresetFlag();
    expState.query.includeTraits = expState.query.includeTraits.filter((x) => x.trait_id !== traitId);
    expState.query.excludeTraits = expState.query.excludeTraits.filter((x) => x.trait_id !== traitId);
    commitQueryChange();
  }

  function updateTraitTier(traitId, nextTierIdx, isExclude) {
    addTraitFilter(traitId, nextTierIdx, isExclude);
  }

  function toggleTraitFilterMode(traitId) {
    const inInc = expState.query.includeTraits.find((x) => x.trait_id === traitId);
    if (inInc) addTraitFilter(traitId, inInc.tier_index, true);
    else {
      const inEx = expState.query.excludeTraits.find((x) => x.trait_id === traitId);
      if (inEx) addTraitFilter(traitId, inEx.tier_index, false);
    }
  }

  function toggleLevelFilter(levelNum, isExclude = false) {
    resetPresetFlag();
    const lv = Number(levelNum);
    if (!Number.isInteger(lv) || lv < 4 || lv > 11) return;
    const q = expState.query;
    if (isExclude) {
      q.levels = q.levels.filter((x) => x !== lv);
      if (q.excludeLevels.includes(lv)) q.excludeLevels = q.excludeLevels.filter((x) => x !== lv);
      else q.excludeLevels.push(lv);
    } else {
      q.excludeLevels = q.excludeLevels.filter((x) => x !== lv);
      if (q.levels.includes(lv)) q.levels = q.levels.filter((x) => x !== lv);
      else q.levels.push(lv);
    }
    q.levels.sort((a, b) => a - b);
    q.excludeLevels.sort((a, b) => a - b);
    expState.boardTargetLevel = q.levels[0] || null;
    commitQueryChange();
  }

  function clearAllFilters() {
    const { rank, days, queue, minGames, lens, tableMode } = expState.query;
    expState.query = { ...createDefaultQuery(), rank, days, queue, minGames, lens, tableMode };
    expState.activePresetId = null;
    expState.activeChipPopoverUnit = "";
    expState.boardTargetLevel = null;
    commitQueryChange();
  }

  function applyPreset(presetId) {
    const spec = PRESET_SPECS.find((p) => p.id === presetId);
    if (!spec) return;
    const cat = getCatalog();
    const q = {
      ...createDefaultQuery(),
      rank: expState.query.rank,
      days: expState.query.days,
      queue: expState.query.queue,
      minGames: expState.query.minGames,
      lens: expState.query.lens === "compare" ? "overview" : expState.query.lens,
      tableMode: expState.query.tableMode,
    };

    for (const u of spec.units || []) {
      const ch = findChamp(cat, u.id) || findChamp(cat, u.name);
      if (ch) q.includeUnits.push(ch.id);
    }
    for (const u of spec.excludeUnits || []) {
      const ch = findChamp(cat, u.id) || findChamp(cat, u.name);
      if (ch) q.excludeUnits.push(ch.id);
    }
    for (const grp of spec.orUnits || []) {
      const ids = grp.map((id) => findChamp(cat, id)?.id || id).filter(Boolean);
      if (ids.length >= 2) q.orUnits.push(ids);
    }
    for (const t of spec.traits || []) {
      const tr = findTrait(cat, t.id) || findTrait(cat, t.name);
      if (tr) q.includeTraits.push({ trait_id: tr.id, tier_index: t.tierIndex || 0 });
    }
    for (const it of spec.items || []) {
      const itemObj = findItem(cat, it.id) || findItem(cat, it.name);
      if (itemObj) q.includeItems.push(itemObj.id);
    }
    if (Array.isArray(spec.levels)) q.levels = [...spec.levels];
    if (spec.placement) q.placement = spec.placement;

    expState.query = q;
    expState.activePresetId = presetId;
    expState.boardTargetLevel = q.levels[0] || null;
    commitQueryChange();
  }

  function setLens(lensId) {
    if (!LENS_DEFS.some((l) => l.id === lensId)) return;
    expState.query.lens = lensId;
    syncUrlFromQuery();
    renderLensTabs();
    if (lensId === "boards") {
      expState.synthesizedBoard = synthesizeSmartBoard();
    }
    executeExplorerQuery();
  }

  function setTableMode(modeId) {
    const meta = getTableModeMeta(modeId);
    expState.query.tableMode = meta.id;
    expState.sortBy = expState.useWorstCaseSort ? "worst_case" : meta.defaultSort;
    expState.sortDir = meta.defaultDir;
    expState.tableLimit = PAGE_SIZE;
    expState.tabSearch = "";
    syncUrlFromQuery();
    executeExplorerQuery();
  }

  function commitQueryChange() {
    expState.tableLimit = PAGE_SIZE;
    expState.winconCacheKey = "";
    syncUrlFromQuery();
    renderSidebarAll();
    renderLensTabs();
    executeExplorerQuery();
  }

  // ---------------------------------------------------------------------------
  // Autocomplete Builder
  // ---------------------------------------------------------------------------
  function buildAutocompleteOptions(searchText) {
    const cat = getCatalog();
    const fold = foldSearch(searchText);
    const out = [];

    const uMatches = cat.champions
      .filter((c) => !fold || foldSearch(`${getChampName(c)} ${c.name_en || ""} ${c.id}`).includes(fold))
      .sort((a, b) => (b.cost || 1) - (a.cost || 1) || getChampName(a).localeCompare(getChampName(b), "vi"))
      .slice(0, 7);
    for (const c of uMatches) {
      out.push({
        kind: "unit",
        group: "Tướng Mùa 19",
        id: c.id,
        label: getChampName(c),
        meta: `${c.cost || 1}v`,
        cost: c.cost || 1,
        icon_url: getChampIcon(c),
      });
    }

    const tMatches = cat.traits
      .filter((t) => !fold || foldSearch(`${getTraitName(t)} ${t.name_en || ""} ${t.id}`).includes(fold))
      .sort((a, b) => getTraitName(a).localeCompare(getTraitName(b), "vi"))
      .slice(0, 6);
    for (const t of tMatches) {
      const tiers = getTraitTiers(t);
      out.push({
        kind: "trait",
        group: "Tộc / Hệ",
        id: t.id,
        label: getTraitName(t),
        meta: tiers.map((x) => x.min_units).join("/"),
        style: tiers[0]?.style || 2,
        icon_url: getTraitIcon(t),
      });
    }

    const iMatches = cat.items
      .filter((it) => {
        const rawCat = String(it.category || "").toLowerCase();
        if (rawCat === "consumable" || rawCat === "component") return false;
        return !fold || foldSearch(`${getItemName(it)} ${it.name_en || ""} ${it.id}`).includes(fold);
      })
      .sort((a, b) => getItemName(a).localeCompare(getItemName(b), "vi"))
      .slice(0, 7);
    for (const it of iMatches) {
      const catLbl = ITEM_CAT_FILTERS.find((x) => x.id === String(it.category || "").toLowerCase())?.label || "Trang bị";
      out.push({
        kind: "item",
        group: "Trang Bị",
        id: it.id,
        label: getItemName(it),
        meta: catLbl,
        icon_url: getItemIcon(it),
      });
    }

    return out;
  }

  function applyAutocompleteOption(opt, mode = "include") {
    if (!opt) return;
    expState.acOpen = false;
    expState.searchText = "";
    const inp = document.getElementById("expSearchInput");
    if (inp) inp.value = "";
    renderAutocompleteMenu();
    if (opt.kind === "unit") addUnitFilter(opt.id, mode);
    else if (opt.kind === "trait") addTraitFilter(opt.id, 0, mode === "exclude" || mode === true);
    else if (opt.kind === "item") addItemFilter(opt.id, mode);
  }

  // ---------------------------------------------------------------------------
  // Shell Mounting (2-Column Pro Workbench)
  // ---------------------------------------------------------------------------
  function mountExplorerShell() {
    const panel = document.getElementById("panelExplorer");
    if (!panel) return false;

    panel.innerHTML = `
      <div class="ex2-shell">
        <header class="ex2-topbar">
          <div class="ex2-topbar-left">
            <div class="ex2-title-row">
              <h2 class="ex2-title">TFT Explorer</h2>
              <span class="ex2-badge-pro">Data Lab</span>
              <div class="ex2-meta-pills" id="expHeaderMeta"></div>
            </div>
            <p class="ex2-subtitle">Khoan sâu tổ hợp AND / OR / NOT · Phân tách cấp sao 1★–3★ · So sánh A vs B · Giải mã Top 1 vs Bot 4</p>
          </div>
          <div class="ex2-topbar-actions" id="expTopActions"></div>
        </header>

        <div class="ex2-mobile-bar">
          <button type="button" class="ex2-mobile-toggle" id="expMobileFilterToggle" data-exp-toggle-sidebar="1" aria-expanded="false" aria-label="Mở bộ lọc truy vấn Explorer">
            ⚙ Bộ lọc truy vấn (<span id="expMobileFilterCount">0</span>)
          </button>
        </div>

        <div class="ex2-workbench">
          <aside class="ex2-sidebar" id="expSidebar" aria-label="Bảng điều khiển truy vấn Explorer">
            <section class="ex2-side-card" aria-label="Tìm kiếm và thêm điều kiện lọc">
              <div class="ex2-side-head">
                <span class="ex2-side-title">Trình Tạo Truy Vấn</span>
                <button type="button" class="ex2-link-btn" data-exp-clear="1" id="expClearAllBtn" aria-label="Xóa tất cả điều kiện lọc">Xóa hết</button>
              </div>
              <div class="exp-autocomplete-wrap">
                <input
                  id="expSearchInput"
                  type="search"
                  class="ex2-search-input"
                  placeholder="Tìm Tướng, Tộc/Hệ, Trang Bị… (Enter = Có, Shift+Enter = Loại)"
                  aria-label="Tìm kiếm và thêm điều kiện lọc Tướng, Tộc/Hệ hoặc Trang Bị"
                  aria-autocomplete="list"
                  aria-controls="expAutocompleteMenu"
                  aria-expanded="false"
                  autocomplete="off"
                />
                <div id="expAutocompleteMenu" class="exp-autocomplete-menu" role="listbox" aria-label="Gợi ý điều kiện lọc" hidden></div>
              </div>
              <div class="ex2-active-chips" id="expChipsSlot" aria-label="Điều kiện lọc đang kích hoạt"></div>
            </section>

            <section class="ex2-side-card" aria-label="Bộ chọn trực quan theo icon">
              <div id="expPickerSlot"></div>
            </section>

            <section class="ex2-side-card" aria-label="Bộ lọc bậc xếp hạng, chế độ và độ tin cậy">
              <div id="expCohortSlot"></div>
            </section>

            <section class="ex2-side-card" aria-label="Kịch bản mẫu và truy vấn đã lưu">
              <div id="expSavedSlot"></div>
            </section>
          </aside>

          <div class="ex2-canvas">
            <section id="expTelemetrySlot" class="ex2-telemetry-region" aria-label="Chỉ số tổng quan, phân bố hạng và đường cong bậc Rank"></section>
            <section id="expLensTabsSlot" class="ex2-lens-tabs-wrap" aria-label="Chọn góc phân tích Explorer"></section>
            <section id="expLensBodySlot" class="ex2-lens-body" aria-label="Nội dung phân tích Explorer"></section>
          </div>
        </div>
      </div>
    `;

    bindExplorerEvents(panel);
    expState.mounted = true;
    return true;
  }

  // ---------------------------------------------------------------------------
  // Sidebar Rendering (Active Chips + Visual Icon Picker + Cohort + Presets)
  // ---------------------------------------------------------------------------
  function renderTopActions() {
    const el = document.getElementById("expTopActions");
    if (!el) return;
    const hasA = Boolean(expState.compareA);
    const hasB = Boolean(expState.compareB);
    el.innerHTML = `
      <button type="button" class="ex2-tool-btn${hasA ? " is-pinned" : ""}" data-exp-pin-compare="A" title="Ghim truy vấn hiện tại làm Phương án A để so sánh" aria-label="Ghim làm Phương án A">
        ⚖ ${hasA ? "Đã ghim A" : "Ghim làm A"}
      </button>
      <button type="button" class="ex2-tool-btn${hasB ? " is-pinned" : ""}" data-exp-pin-compare="B" title="Ghim truy vấn hiện tại làm Phương án B để so sánh" aria-label="Ghim làm Phương án B">
        ⚖ ${hasB ? "So với B" : "Ghim làm B"}
      </button>
      <button type="button" class="ex2-tool-btn" data-exp-save-query="1" title="Lưu truy vấn này vào danh sách cá nhân" aria-label="Lưu truy vấn hiện tại">
        🔖 Lưu
      </button>
      <button type="button" class="ex2-tool-btn" data-exp-copy-link="1" title="Sao chép đường dẫn chia sẻ bộ lọc này" aria-label="Sao chép đường dẫn Explorer">
        🔗 Link
      </button>
    `;
  }

  function renderInlineChipItemPopover(unitId, cName, cat) {
    const qFold = foldSearch(expState.chipItemSearch);
    const matchedItems = cat.items
      .filter((it) => {
        const rawCat = String(it.category || "").toLowerCase();
        if (rawCat === "consumable" || rawCat === "component") return false;
        if (!qFold) return rawCat === "craftable" || rawCat === "artifact" || rawCat === "emblem";
        return foldSearch(`${getItemName(it)} ${it.name_en || ""}`).includes(qFold);
      })
      .slice(0, 14);

    const rows = matchedItems
      .map((it) => {
        const iName = getItemName(it);
        const iSrc = getItemIcon(it, it.id);
        return `
          <button
            type="button"
            class="exp-autocomplete-item"
            data-exp-pair-unit="${escapeHtml(unitId)}"
            data-exp-pair-item="${escapeHtml(it.id)}"
            data-item-id="${escapeHtml(it.id)}"
            aria-label="Gắn ${escapeHtml(iName)} lên ${escapeHtml(cName)}"
          >
            <span class="exp-autocomplete-item-left">
              <img class="exp-chip-icon" src="${escapeHtml(iSrc)}" alt="${escapeHtml(iName)}" width="20" height="20" loading="lazy" decoding="async" />
              <span>${escapeHtml(iName)}</span>
            </span>
          </button>
        `;
      })
      .join("");

    return `
      <div class="exp-chip-popover" role="region" aria-label="Gắn trang bị lên ${escapeHtml(cName)}">
        <div class="exp-tab-toolbar">
          <span class="exp-kpi-label">Gắn đồ · ${escapeHtml(cName)}</span>
          <button type="button" class="exp-chip-remove" data-exp-close-chip-pop="1" aria-label="Đóng">×</button>
        </div>
        <input
          id="expChipItemSearch"
          type="search"
          class="ex2-search-input ex2-search-input--sm"
          value="${escapeHtml(expState.chipItemSearch)}"
          placeholder="Tìm trang bị…"
          aria-label="Tìm trang bị gắn lên ${escapeHtml(cName)}"
        />
        ${rows || '<div class="exp-chips-empty">Không thấy trang bị phù hợp</div>'}
      </div>
    `;
  }

  function renderChipsBar() {
    const slot = document.getElementById("expChipsSlot");
    if (!slot) return;
    const cat = getCatalog();
    const q = expState.query;
    const chips = [];

    const renderUnitChip = (uid, isEx) => {
      const ch = findChamp(cat, uid);
      const name = getChampName(ch, uid);
      const src = getChampIcon(ch, uid);
      const cCls = costClass(ch?.cost || 1);
      const showPop = !isEx && expState.activeChipPopoverUnit === uid;
      return `
        <div class="exp-chip${isEx ? " exp-chip--exclude" : ""}">
          <img class="exp-chip-icon ${cCls}" src="${escapeHtml(src)}" alt="${escapeHtml(name)}" width="22" height="22" loading="lazy" decoding="async" />
          <span class="exp-chip-name">${escapeHtml(name)}</span>
          <button type="button" class="exp-chip-toggle" data-exp-toggle-unit="${escapeHtml(uid)}" title="Đổi giữa Có (=) và Loại (≠)" aria-label="Đổi chế độ lọc ${escapeHtml(name)}">${isEx ? "≠" : "="}</button>
          ${!isEx ? `<button type="button" class="exp-chip-add-item" data-exp-open-chip-item="${escapeHtml(uid)}" aria-label="Gắn đồ lên ${escapeHtml(name)}">+Đồ</button>` : ""}
          <button type="button" class="exp-chip-remove" data-exp-remove-unit="${escapeHtml(uid)}" aria-label="Bỏ ${escapeHtml(name)}">×</button>
          ${showPop ? renderInlineChipItemPopover(uid, name, cat) : ""}
        </div>
      `;
    };
    for (const uid of q.includeUnits) chips.push(renderUnitChip(uid, false));
    for (const uid of q.excludeUnits) chips.push(renderUnitChip(uid, true));

    // OR Unit Groups
    q.orUnits.forEach((grp, idx) => {
      const members = grp
        .map((uid) => {
          const ch = findChamp(cat, uid);
          const name = getChampName(ch, uid);
          return `
            <span class="ex2-or-member">
              <img class="exp-chip-icon ${costClass(ch?.cost || 1)}" src="${escapeHtml(getChampIcon(ch, uid))}" alt="${escapeHtml(name)}" width="18" height="18" loading="lazy" decoding="async" />
              <span>${escapeHtml(name)}</span>
              <button type="button" class="ex2-or-subrm" data-exp-rm-or-u="${idx}|${escapeHtml(uid)}" aria-label="Bỏ ${escapeHtml(name)} khỏi nhóm Hoặc">×</button>
            </span>
          `;
        })
        .join('<span class="ex2-or-sep">∨</span>');
      chips.push(`
        <div class="exp-chip ex2-chip--or">
          <span class="ex2-or-tag">HOẶC</span>
          ${members}
          <button type="button" class="exp-chip-remove" data-exp-rm-or-ugrp="${idx}" aria-label="Xóa nhóm Hoặc tướng">×</button>
        </div>
      `);
    });

    // Unit + Item chips
    const renderUiChip = (pair, isEx) => {
      const ch = findChamp(cat, pair.unit_id);
      const it = findItem(cat, pair.item_id);
      const uName = getChampName(ch, pair.unit_id);
      const iName = getItemName(it, pair.item_id);
      const key = `${pair.unit_id}|${pair.item_id}`;
      return `
        <div class="exp-chip${isEx ? " exp-chip--exclude" : ""}">
          <img class="exp-chip-icon ${costClass(ch?.cost || 1)}" src="${escapeHtml(getChampIcon(ch, pair.unit_id))}" alt="${escapeHtml(uName)}" width="20" height="20" loading="lazy" decoding="async" />
          <span aria-hidden="true">+</span>
          <img class="exp-chip-icon" src="${escapeHtml(getItemIcon(it, pair.item_id))}" alt="${escapeHtml(iName)}" data-item-id="${escapeHtml(pair.item_id)}" width="20" height="20" loading="lazy" decoding="async" />
          <span class="exp-chip-name">${escapeHtml(uName)} · ${escapeHtml(iName)}</span>
          <button type="button" class="exp-chip-toggle" data-exp-toggle-ui="${escapeHtml(key)}" aria-label="Đổi Có/Loại ${escapeHtml(uName)} cầm ${escapeHtml(iName)}">${isEx ? "≠" : "="}</button>
          <button type="button" class="exp-chip-remove" data-exp-remove-ui="${escapeHtml(key)}" aria-label="Bỏ ${escapeHtml(uName)} cầm ${escapeHtml(iName)}">×</button>
        </div>
      `;
    };
    for (const pair of q.includeUnitItems) chips.push(renderUiChip(pair, false));
    for (const pair of q.excludeUnitItems) chips.push(renderUiChip(pair, true));

    // Trait chips
    const renderTraitChip = (tf, isEx) => {
      const tr = findTrait(cat, tf.trait_id);
      const name = getTraitName(tr, tf.trait_id);
      const tiers = getTraitTiers(tr);
      const activeMeta = resolveTraitTierMeta(tr, tf.tier_index);
      const optsHtml = [
        `<option value="0"${tf.tier_index === 0 ? " selected" : ""}>Bất kỳ</option>`,
        ...tiers.map((t) => `<option value="${t.tier_index}"${tf.tier_index === t.tier_index ? " selected" : ""}>${escapeHtml(t.label)}</option>`),
      ].join("");
      return `
        <div class="exp-chip${isEx ? " exp-chip--exclude" : ""}">
          <span class="trait-hex trait-hex--sm ${getTraitHexClass(activeMeta.style)}" data-trait-id="${escapeHtml(tf.trait_id)}" data-trait-count="${activeMeta.min_units}" data-trait-bp="${activeMeta.min_units}">
            <img src="${escapeHtml(getTraitIcon(tr, tf.trait_id))}" alt="${escapeHtml(name)}" width="14" height="14" loading="lazy" decoding="async" />
          </span>
          <span class="exp-chip-name">${escapeHtml(name)}</span>
          <select class="exp-chip-select" data-exp-trait-tier="${escapeHtml(tf.trait_id)}" data-exp-trait-exclude="${isEx ? "1" : "0"}" aria-label="Chọn mốc ${escapeHtml(name)}">${optsHtml}</select>
          <button type="button" class="exp-chip-toggle" data-exp-toggle-trait="${escapeHtml(tf.trait_id)}" aria-label="Đổi Có/Loại ${escapeHtml(name)}">${isEx ? "≠" : "="}</button>
          <button type="button" class="exp-chip-remove" data-exp-remove-trait="${escapeHtml(tf.trait_id)}" aria-label="Bỏ ${escapeHtml(name)}">×</button>
        </div>
      `;
    };
    for (const tf of q.includeTraits) chips.push(renderTraitChip(tf, false));
    for (const tf of q.excludeTraits) chips.push(renderTraitChip(tf, true));

    // Item chips
    const renderItemChip = (iid, isEx) => {
      const it = findItem(cat, iid);
      const name = getItemName(it, iid);
      return `
        <div class="exp-chip${isEx ? " exp-chip--exclude" : ""}">
          <img class="exp-chip-icon" src="${escapeHtml(getItemIcon(it, iid))}" alt="${escapeHtml(name)}" data-item-id="${escapeHtml(iid)}" width="20" height="20" loading="lazy" decoding="async" />
          <span class="exp-chip-name">${escapeHtml(name)}</span>
          <button type="button" class="exp-chip-toggle" data-exp-toggle-item="${escapeHtml(iid)}" aria-label="Đổi Có/Loại ${escapeHtml(name)}">${isEx ? "≠" : "="}</button>
          <button type="button" class="exp-chip-remove" data-exp-remove-item="${escapeHtml(iid)}" aria-label="Bỏ ${escapeHtml(name)}">×</button>
        </div>
      `;
    };
    for (const iid of q.includeItems) chips.push(renderItemChip(iid, false));
    for (const iid of q.excludeItems) chips.push(renderItemChip(iid, true));

    // OR Item Groups
    q.orItems.forEach((grp, idx) => {
      const members = grp
        .map((iid) => {
          const it = findItem(cat, iid);
          const name = getItemName(it, iid);
          return `<span class="ex2-or-member"><img class="exp-chip-icon" src="${escapeHtml(getItemIcon(it, iid))}" alt="${escapeHtml(name)}" width="18" height="18" loading="lazy" decoding="async" /><span>${escapeHtml(name)}</span></span>`;
        })
        .join('<span class="ex2-or-sep">∨</span>');
      chips.push(`
        <div class="exp-chip ex2-chip--or">
          <span class="ex2-or-tag">HOẶC</span>
          ${members}
          <button type="button" class="exp-chip-remove" data-exp-rm-or-igrp="${idx}" aria-label="Xóa nhóm Hoặc trang bị">×</button>
        </div>
      `);
    });

    // Level chips
    if (q.levels.length) {
      chips.push(`
        <div class="exp-chip${q.levels.length > 1 ? " ex2-chip--or" : ""}">
          <span class="exp-chip-name">Cấp ${q.levels.join(" ∨ ")}</span>
          <button type="button" class="exp-chip-remove" data-exp-clear-levels="1" aria-label="Bỏ lọc cấp độ">×</button>
        </div>
      `);
    }
    for (const elv of q.excludeLevels) {
      chips.push(`
        <div class="exp-chip exp-chip--exclude">
          <span class="exp-chip-name">≠ Cấp ${elv}</span>
          <button type="button" class="exp-chip-remove" data-exp-toggle-ex-lv="${elv}" aria-label="Bỏ loại trừ cấp ${elv}">×</button>
        </div>
      `);
    }

    // Placement slice chip
    if (q.placement) {
      const plMeta = PLACEMENT_SLICES.find((p) => p.id === q.placement);
      chips.push(`
        <div class="exp-chip ex2-chip--slice">
          <span class="exp-chip-name">🏆 ${escapeHtml(plMeta?.label || q.placement)}</span>
          <button type="button" class="exp-chip-remove" data-exp-set-placement="" aria-label="Bỏ lát cắt hạng">×</button>
        </div>
      `);
    }

    slot.innerHTML = chips.length
      ? chips.join("")
      : `<div class="ex2-empty-hint">Chưa có bộ lọc — bấm bất kỳ icon Tướng / Tộc / Đồ bên dưới để khoan dữ liệu ngay.</div>`;

    const clearBtn = document.getElementById("expClearAllBtn");
    if (clearBtn) clearBtn.disabled = chips.length === 0;
    const mobCnt = document.getElementById("expMobileFilterCount");
    if (mobCnt) mobCnt.textContent = String(countActiveFilters(q));
  }

  function renderVisualPicker() {
    const slot = document.getElementById("expPickerSlot");
    if (!slot) return;
    const cat = getCatalog();
    const q = expState.query;
    const op = expState.pickerOp;
    const tab = expState.pickerTab;

    const pTabs = [
      { id: "units", label: "Tướng" },
      { id: "traits", label: "Tộc/Hệ" },
      { id: "items", label: "Đồ" },
      { id: "unit_item", label: "Cầm đồ" },
      { id: "level", label: "Cấp" },
    ];

    const opBarHtml =
      tab !== "unit_item"
        ? `
          <div class="ex2-op-bar" role="group" aria-label="Chọn toán tử khi bấm icon">
            <span class="ex2-op-label">Khi bấm:</span>
            <button type="button" class="ex2-op-btn ex2-op-btn--inc${op === "include" ? " is-active" : ""}" data-exp-picker-op="include" aria-pressed="${op === "include"}">= Có</button>
            ${tab === "units" || tab === "items" ? `<button type="button" class="ex2-op-btn ex2-op-btn--or${op === "or" ? " is-active" : ""}" data-exp-picker-op="or" aria-pressed="${op === "or"}">∨ Hoặc</button>` : ""}
            <button type="button" class="ex2-op-btn ex2-op-btn--ex${op === "exclude" ? " is-active" : ""}" data-exp-picker-op="exclude" aria-pressed="${op === "exclude"}">≠ Loại</button>
          </div>
        `
        : "";

    let bodyHtml = "";
    const fold = foldSearch(expState.pickerSearch);

    if (tab === "units") {
      const costPills = [
        { v: 0, lbl: "Tất" },
        { v: 1, lbl: "1v" },
        { v: 2, lbl: "2v" },
        { v: 3, lbl: "3v" },
        { v: 4, lbl: "4v" },
        { v: 5, lbl: "5+" },
      ]
        .map(
          (c) =>
            `<button type="button" class="ex2-mini-pill${expState.pickerCost === c.v ? " is-active" : ""}" data-exp-picker-cost="${c.v}" aria-pressed="${expState.pickerCost === c.v}">${c.lbl}</button>`
        )
        .join("");

      const filtered = cat.champions
        .filter((c) => {
          const cost = Number(c.cost || 1);
          if (expState.pickerCost > 0) {
            if (expState.pickerCost === 5 ? cost < 5 : cost !== expState.pickerCost) return false;
          }
          if (fold && !foldSearch(`${getChampName(c)} ${c.name_en || ""}`).includes(fold)) return false;
          return true;
        })
        .sort((a, b) => (a.cost || 1) - (b.cost || 1) || getChampName(a).localeCompare(getChampName(b), "vi"));

      const orFlat = new Set(q.orUnits.flat());
      const tiles = filtered
        .map((c) => {
          const name = getChampName(c);
          const isInc = q.includeUnits.includes(c.id);
          const isEx = q.excludeUnits.includes(c.id);
          const isOr = orFlat.has(c.id);
          const stateCls = isInc ? " is-inc" : isEx ? " is-ex" : isOr ? " is-or" : "";
          return `
            <button
              type="button"
              class="ex2-icon-tile ${costClass(c.cost)}${stateCls}"
              data-exp-pick-unit="${escapeHtml(c.id)}"
              title="${escapeHtml(name)} (${c.cost || 1}v) — bấm để thêm theo chế độ đang chọn"
              aria-label="${escapeHtml(name)}, ${c.cost || 1} vàng"
            >
              <img src="${escapeHtml(getChampIcon(c))}" alt="${escapeHtml(name)}" width="34" height="34" loading="lazy" decoding="async" />
              <span class="ex2-tile-name">${escapeHtml(name)}</span>
            </button>
          `;
        })
        .join("");

      bodyHtml = `
        <div class="ex2-picker-controls">
          <div class="ex2-mini-pills" role="group" aria-label="Lọc theo giá tướng">${costPills}</div>
          <input id="expPickerSearch" type="search" class="ex2-search-input ex2-search-input--sm" value="${escapeHtml(expState.pickerSearch)}" placeholder="Lọc tướng nhanh…" aria-label="Lọc danh sách tướng" />
        </div>
        <div class="ex2-icon-grid">${tiles || '<div class="ex2-empty-hint">Không thấy tướng</div>'}</div>
      `;
    } else if (tab === "traits") {
      const filtered = cat.traits
        .filter((t) => !fold || foldSearch(`${getTraitName(t)} ${t.name_en || ""}`).includes(fold))
        .sort((a, b) => getTraitName(a).localeCompare(getTraitName(b), "vi"));
      const tiles = filtered
        .map((t) => {
          const name = getTraitName(t);
          const isInc = q.includeTraits.some((x) => x.trait_id === t.id);
          const isEx = q.excludeTraits.some((x) => x.trait_id === t.id);
          const stateCls = isInc ? " is-inc" : isEx ? " is-ex" : "";
          return `
            <button
              type="button"
              class="ex2-trait-pick-btn${stateCls}"
              data-exp-pick-trait="${escapeHtml(t.id)}"
              data-trait-id="${escapeHtml(t.id)}"
              aria-label="Lọc tộc hệ ${escapeHtml(name)}"
            >
              <img src="${escapeHtml(getTraitIcon(t))}" alt="${escapeHtml(name)}" width="16" height="16" loading="lazy" decoding="async" />
              <span>${escapeHtml(name)}</span>
            </button>
          `;
        })
        .join("");
      bodyHtml = `
        <div class="ex2-picker-controls">
          <input id="expPickerSearch" type="search" class="ex2-search-input ex2-search-input--sm" value="${escapeHtml(expState.pickerSearch)}" placeholder="Lọc tộc/hệ…" aria-label="Lọc danh sách tộc hệ" />
        </div>
        <div class="ex2-trait-grid">${tiles || '<div class="ex2-empty-hint">Không thấy tộc/hệ</div>'}</div>
      `;
    } else if (tab === "items") {
      const cats = ITEM_CAT_FILTERS.filter((c) => c.id !== "all");
      const catPills = cats
        .map(
          (c) =>
            `<button type="button" class="ex2-mini-pill${expState.pickerItemCat === c.id ? " is-active" : ""}" data-exp-picker-icat="${c.id}" aria-pressed="${expState.pickerItemCat === c.id}">${escapeHtml(c.label)}</button>`
        )
        .join("");
      const filtered = cat.items
        .filter((it) => {
          const rawCat = String(it.category || "").toLowerCase();
          if (rawCat === "consumable" || rawCat === "component") return false;
          if (!fold && expState.pickerItemCat !== "all" && rawCat !== expState.pickerItemCat) return false;
          if (fold && !foldSearch(`${getItemName(it)} ${it.name_en || ""}`).includes(fold)) return false;
          return true;
        })
        .sort((a, b) => getItemName(a).localeCompare(getItemName(b), "vi"));
      const orFlat = new Set(q.orItems.flat());
      const tiles = filtered
        .map((it) => {
          const name = getItemName(it);
          const isInc = q.includeItems.includes(it.id);
          const isEx = q.excludeItems.includes(it.id);
          const isOr = orFlat.has(it.id);
          const stateCls = isInc ? " is-inc" : isEx ? " is-ex" : isOr ? " is-or" : "";
          return `
            <button
              type="button"
              class="ex2-icon-tile ex2-icon-tile--item${stateCls}"
              data-exp-pick-item="${escapeHtml(it.id)}"
              data-item-id="${escapeHtml(it.id)}"
              title="${escapeHtml(name)}"
              aria-label="Lọc trang bị ${escapeHtml(name)}"
            >
              <img src="${escapeHtml(getItemIcon(it))}" alt="${escapeHtml(name)}" width="30" height="30" loading="lazy" decoding="async" />
              <span class="ex2-tile-name">${escapeHtml(name)}</span>
            </button>
          `;
        })
        .join("");
      bodyHtml = `
        <div class="ex2-picker-controls">
          <div class="ex2-mini-pills" role="group" aria-label="Nhóm trang bị">${catPills}</div>
          <input id="expPickerSearch" type="search" class="ex2-search-input ex2-search-input--sm" value="${escapeHtml(expState.pickerSearch)}" placeholder="Tìm trang bị…" aria-label="Tìm trang bị" />
        </div>
        <div class="ex2-icon-grid ex2-icon-grid--items">${tiles || '<div class="ex2-empty-hint">Không thấy trang bị</div>'}</div>
      `;
    } else if (tab === "unit_item") {
      const unitOpts = cat.champions
        .slice()
        .sort((a, b) => getChampName(a).localeCompare(getChampName(b), "vi"))
        .map((c) => `<option value="${escapeHtml(c.id)}"${expState.composerUnitId === c.id ? " selected" : ""}>${escapeHtml(getChampName(c))} (${c.cost}v)</option>`)
        .join("");
      const itemOpts = cat.items
        .filter((it) => !["consumable", "component"].includes(String(it.category || "").toLowerCase()))
        .sort((a, b) => getItemName(a).localeCompare(getItemName(b), "vi"))
        .map((it) => `<option value="${escapeHtml(it.id)}"${expState.composerItemId === it.id ? " selected" : ""}>${escapeHtml(getItemName(it))}</option>`)
        .join("");
      bodyHtml = `
        <div class="ex2-pair-composer">
          <select id="expCompUnitSelect" class="stats-select" aria-label="Chọn tướng cầm trang bị">
            <option value="">— Chọn Tướng —</option>
            ${unitOpts}
          </select>
          <select id="expCompItemSelect" class="stats-select" aria-label="Chọn trang bị gắn lên tướng">
            <option value="">— Chọn Trang Bị —</option>
            ${itemOpts}
          </select>
          <div class="ex2-pair-actions">
            <button type="button" class="ex2-op-btn${expState.composerExclude ? " ex2-op-btn--ex is-active" : " ex2-op-btn--inc is-active"}" data-exp-comp-toggle-mode="1" aria-label="Đổi giữa Có và Loại">
              ${expState.composerExclude ? "≠ Loại cặp" : "= Phải cầm"}
            </button>
            <button type="button" class="exp-action-btn" data-exp-comp-submit="1" aria-label="Thêm điều kiện tướng cầm đồ">+ Thêm lọc</button>
          </div>
        </div>
      `;
    } else {
      const lvls = [5, 6, 7, 8, 9, 10]
        .map((n) => {
          const isInc = q.levels.includes(n);
          const isEx = q.excludeLevels.includes(n);
          return `
            <button
              type="button"
              class="ex2-lvl-btn${isInc ? " is-inc" : isEx ? " is-ex" : ""}"
              data-exp-pick-level="${n}"
              aria-pressed="${isInc || isEx}"
            >
              ${isEx ? `≠ Lv ${n}` : `Lv ${n}`}
            </button>
          `;
        })
        .join("");
      bodyHtml = `
        <div class="ex2-lvl-grid" role="group" aria-label="Chọn cấp độ (có thể chọn nhiều cấp Hoặc, hoặc Loại trừ)">${lvls}</div>
        <div class="ex2-empty-hint">Chọn nhiều cấp (vd: Lv 8 + Lv 9) sẽ lọc tự động <strong>Lv 8 ∨ Lv 9</strong>. Chuyển sang <strong>≠ Loại</strong> để loại trừ cấp 10.</div>
      `;
    }

    slot.innerHTML = `
      <div class="ex2-picker-tabs" role="tablist" aria-label="Chọn loại bộ lọc trực quan">
        ${pTabs
          .map(
            (t) =>
              `<button type="button" role="tab" class="ex2-picker-tab${tab === t.id ? " is-active" : ""}" data-exp-picker-tab="${t.id}" aria-selected="${tab === t.id}">${escapeHtml(t.label)}</button>`
          )
          .join("")}
      </div>
      ${opBarHtml}
      ${bodyHtml}
    `;
  }

  function renderCohortSidebar() {
    const slot = document.getElementById("expCohortSlot");
    if (!slot) return;
    const q = expState.query;
    slot.innerHTML = `
      <div class="ex2-side-head"><span class="ex2-side-title">Phạm Vi &amp; Độ Tin Cậy</span></div>

      <div class="ex2-ctrl-block">
        <span class="ex2-ctrl-label">Bậc Rank</span>
        <div class="ex2-pill-wrap" role="group" aria-label="Chọn bậc xếp hạng">
          ${RANK_OPTIONS.map(
            (r) =>
              `<button type="button" class="ex2-mini-pill${q.rank === r.id ? " is-active" : ""}" data-exp-rank="${r.id}" aria-pressed="${q.rank === r.id}">${escapeHtml(r.label)}</button>`
          ).join("")}
        </div>
      </div>

      <div class="ex2-ctrl-row">
        <div class="ex2-ctrl-block">
          <span class="ex2-ctrl-label">Chế độ</span>
          <div class="ex2-pill-wrap" role="group" aria-label="Chọn chế độ chơi">
            ${QUEUE_OPTIONS.map(
              (m) =>
                `<button type="button" class="ex2-mini-pill${(q.queue || "1100") === m.id ? " is-active" : ""}" data-exp-queue="${m.id}" aria-pressed="${(q.queue || "1100") === m.id}">${escapeHtml(m.label)}</button>`
            ).join("")}
          </div>
        </div>
        <div class="ex2-ctrl-block">
          <span class="ex2-ctrl-label">Thời gian</span>
          <div class="ex2-pill-wrap" role="group" aria-label="Chọn khung thời gian">
            ${DAYS_OPTIONS.map(
              (d) =>
                `<button type="button" class="ex2-mini-pill${q.days === d.value ? " is-active" : ""}" data-exp-days="${d.value}" aria-pressed="${q.days === d.value}">${escapeHtml(d.label)}</button>`
            ).join("")}
          </div>
        </div>
      </div>

      <div class="ex2-ctrl-block">
        <span class="ex2-ctrl-label">Lát cắt Thứ Hạng (Placement)</span>
        <div class="ex2-pill-wrap" role="group" aria-label="Lọc theo kết quả trận đấu">
          ${PLACEMENT_SLICES.map(
            (p) =>
              `<button type="button" class="ex2-mini-pill${(q.placement || "") === p.id ? " is-active" : ""}" data-exp-set-placement="${escapeHtml(p.id)}" aria-pressed="${(q.placement || "") === p.id}">${escapeHtml(p.label)}</button>`
          ).join("")}
        </div>
      </div>

      <div class="ex2-ctrl-block">
        <span class="ex2-ctrl-label">Mẫu tối thiểu (chống nhiễu)</span>
        <div class="ex2-pill-wrap" role="group" aria-label="Chọn số mẫu tối thiểu">
          ${MIN_GAMES_OPTIONS.map(
            (m) =>
              `<button type="button" class="ex2-mini-pill${q.minGames === m.value ? " is-active" : ""}" data-exp-mingames="${m.value}" aria-pressed="${q.minGames === m.value}">${escapeHtml(m.label)}</button>`
          ).join("")}
        </div>
      </div>

      <label class="ex2-ci-toggle">
        <input type="checkbox" id="expWorstCaseToggle"${expState.useWorstCaseSort ? " checked" : ""} aria-label="Ưu tiên xếp hạng theo Ngưỡng tệ nhất 95% CI" />
        <span>Xếp hạng theo <strong>Tệ nhất 95% CI</strong> (chống bẫy mẫu ít)</span>
      </label>
    `;
  }

  function renderSidebarSaved() {
    const slot = document.getElementById("expSavedSlot");
    if (!slot) return;
    const savedHtml = expState.savedQueries.length
      ? `
        <div class="ex2-saved-list">
          ${expState.savedQueries
            .map(
              (sq) => `
                <div class="ex2-saved-item">
                  <button type="button" class="ex2-saved-load" data-exp-load-saved="${escapeHtml(sq.search)}" aria-label="Mở truy vấn ${escapeHtml(sq.label)}">
                    <span class="ex2-saved-name">${escapeHtml(sq.label)}</span>
                    ${sq.avg ? `<span class="num-tabular ${placeColorClass(Number(sq.avg))}">${escapeHtml(sq.avg)}</span>` : ""}
                  </button>
                  <button type="button" class="exp-chip-remove" data-exp-del-saved="${escapeHtml(sq.id)}" aria-label="Xóa truy vấn ${escapeHtml(sq.label)}">×</button>
                </div>
              `
            )
            .join("")}
        </div>
      `
      : `<div class="ex2-empty-hint">Nhấn <strong>🔖 Lưu</strong> trên thanh công cụ để lưu các truy vấn hay dùng.</div>`;

    const presetsHtml = PRESET_SPECS.map(
      (p) =>
        `<button type="button" class="ex2-preset-btn${expState.activePresetId === p.id ? " is-active" : ""}" data-exp-preset="${escapeHtml(p.id)}" title="${escapeHtml(p.desc)}" aria-pressed="${expState.activePresetId === p.id}">${escapeHtml(p.label)}</button>`
    ).join("");

    slot.innerHTML = `
      <div class="ex2-side-head"><span class="ex2-side-title">Kịch Bản Thực Chiến Mùa 19</span></div>
      <div class="ex2-preset-list">${presetsHtml}</div>
      <div class="ex2-side-head ex2-side-head--spaced"><span class="ex2-side-title">Truy Vấn Đã Lưu (${expState.savedQueries.length})</span></div>
      ${savedHtml}
    `;
  }

  function renderSidebarAll() {
    renderTopActions();
    renderChipsBar();
    renderVisualPicker();
    renderCohortSidebar();
    renderSidebarSaved();
  }

  function renderAutocompleteMenu() {
    const menu = document.getElementById("expAutocompleteMenu");
    const input = document.getElementById("expSearchInput");
    if (!menu || !input) return;

    if (!expState.acOpen) {
      menu.hidden = true;
      menu.innerHTML = "";
      input.setAttribute("aria-expanded", "false");
      return;
    }

    const opts = buildAutocompleteOptions(expState.searchText);
    expState.acOptions = opts;
    if (expState.acFocusedIdx >= opts.length) expState.acFocusedIdx = opts.length - 1;

    if (!opts.length) {
      menu.innerHTML = `<div class="exp-autocomplete-group">Không tìm thấy Tướng, Tộc/Hệ hoặc Trang Bị phù hợp</div>`;
      menu.hidden = false;
      input.setAttribute("aria-expanded", "true");
      return;
    }

    let lastGroup = "";
    const parts = [];
    opts.forEach((opt, idx) => {
      if (opt.group !== lastGroup) {
        lastGroup = opt.group;
        parts.push(`<div class="exp-autocomplete-group">${escapeHtml(opt.group)}</div>`);
      }
      const focused = idx === expState.acFocusedIdx;
      const iconHtml =
        opt.kind === "unit"
          ? `<img class="exp-chip-icon ${costClass(opt.cost)}" src="${escapeHtml(opt.icon_url)}" alt="${escapeHtml(opt.label)}" width="22" height="22" loading="lazy" decoding="async" />`
          : opt.kind === "trait"
            ? `<span class="trait-hex trait-hex--sm ${getTraitHexClass(opt.style)}"><img src="${escapeHtml(opt.icon_url)}" alt="${escapeHtml(opt.label)}" width="14" height="14" loading="lazy" decoding="async" /></span>`
            : `<img class="exp-chip-icon" src="${escapeHtml(opt.icon_url)}" alt="${escapeHtml(opt.label)}" width="22" height="22" loading="lazy" decoding="async" />`;

      parts.push(`
        <div class="exp-autocomplete-item${focused ? " is-focused" : ""}" role="option" aria-selected="${focused}" data-exp-ac-idx="${idx}">
          <span class="exp-autocomplete-item-left">
            ${iconHtml}
            <span>${escapeHtml(opt.label)}</span>
            <span class="exp-autocomplete-item-meta">${escapeHtml(opt.meta)}</span>
          </span>
          <span class="exp-action-group">
            <button type="button" class="exp-action-btn" data-exp-ac-pick="${idx}" data-exp-ac-mode="include" aria-label="Thêm lọc ${escapeHtml(opt.label)}">= Có</button>
            ${opt.kind !== "trait" ? `<button type="button" class="exp-action-btn ex2-btn--or" data-exp-ac-pick="${idx}" data-exp-ac-mode="or" aria-label="Hoặc ${escapeHtml(opt.label)}">∨</button>` : ""}
            <button type="button" class="exp-action-btn exp-action-btn--exclude" data-exp-ac-pick="${idx}" data-exp-ac-mode="exclude" aria-label="Loại trừ ${escapeHtml(opt.label)}">≠</button>
          </span>
        </div>
      `);
    });

    menu.innerHTML = parts.join("");
    menu.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  // ---------------------------------------------------------------------------
  // Top Telemetry Deck (5 KPIs + #1-#8 Histogram + ELO Skill Curve)
  // ---------------------------------------------------------------------------
  function renderMiniSparkbar(places) {
    if (!Array.isArray(places) || places.length < 8) return "";
    const tot = places.reduce((a, b) => a + Number(b || 0), 0);
    if (tot <= 0) return "";
    const maxV = Math.max(...places.map((v) => Number(v || 0)), 1);
    return `
      <span class="ex2-spark" aria-hidden="true" title="${places.map((c, i) => `#${i + 1}: ${((c / tot) * 100).toFixed(1)}%`).join(" · ")}">
        ${places
          .map((c, i) => {
            const h = Math.max(12, Math.round((Number(c || 0) / maxV) * 100));
            const cls = i < 4 ? `ex2-spark-b--p${i + 1}` : "ex2-spark-b--bot";
            return `<span class="ex2-spark-b ${cls}" style="height:${h}%"></span>`;
          })
          .join("")}
      </span>
    `;
  }

  function renderHeaderAndTelemetry() {
    renderTopActions();
    const metaEl = document.getElementById("expHeaderMeta");
    const slot = document.getElementById("expTelemetrySlot");
    if (!slot) return;

    const q = expState.query;
    const b = expState.bundle;
    const s = b.summary;

    if (metaEl) {
      const rk = getRankMeta(q.rank).label;
      const modeLbl = q.queue === "1160" ? "Cặp Đôi" : "Xếp Hạng";
      metaEl.innerHTML = `
        <span class="stats-meta-pill stats-meta-pill--accent">Patch ${escapeHtml(b.patch || "19.2")} · ${escapeHtml(modeLbl)}</span>
        <span class="stats-meta-pill">${escapeHtml(rk)} · ${q.days === 1 ? "24h" : `${q.days} ngày`}</span>
        ${b.total_games > 0 ? `<span class="stats-meta-pill stats-meta-pill--ok">${fmtNum(b.total_games)} trận nền</span>` : ""}
      `;
    }

    if (!s) {
      slot.innerHTML = `<div class="stats-loading" role="status"><span class="stats-spinner" aria-hidden="true"></span><span>Đang tải dữ liệu Explorer Mùa 19…</span></div>`;
      return;
    }

    const isFb = b.mode === "local_fallback";
    const conf = getSampleConfidence(s.games, b.mode);
    const badge = classifyMetaStatus(s, q, b.mode);
    const vol = classifyVolatility(s.std_dev, s.top2_rate, s.bot2_rate);

    const deltaSub =
      Math.abs(Number(s.delta || 0)) < 0.005
        ? "Đường cơ sở máy chủ (4.50)"
        : Number(s.delta) < 0
          ? `Vượt chuẩn ${Math.abs(Number(s.delta)).toFixed(2)} hạng`
          : `Thấp hơn chuẩn ${Number(s.delta).toFixed(2)} hạng`;

    // Chart 1: #1-#8 Placement Distribution
    const places = Array.isArray(s.places) && s.places.length === 8 ? s.places : [];
    const totalPlaces = places.reduce((a, v) => a + Number(v || 0), 0);
    const maxPct = totalPlaces > 0 ? Math.max(...places.map((v) => (Number(v || 0) / totalPlaces) * 100), 14) : 14;
    const histHtml =
      totalPlaces > 0
        ? `
          <div class="ex2-chart-card">
            <div class="ex2-chart-head">
              <span class="ex2-chart-title">Phân Bố Thứ Hạng #1 – #8</span>
              <span class="ex2-chart-meta">${s.top2_rate != null ? `Top 2: ${fmtPct(s.top2_rate, 1)} · Bot 2: ${fmtPct(s.bot2_rate, 1)}` : "Chuẩn đều 12.5%"}</span>
            </div>
            <div class="ex2-hist-bars">
              ${places
                .map((cnt, idx) => {
                  const pct = (Number(cnt || 0) / totalPlaces) * 100;
                  const h = Math.max(4, Math.round((pct / maxPct) * 100));
                  const rNum = idx + 1;
                  const barCls = rNum <= 4 ? `place-hist-bar--p${rNum}` : "place-hist-bar--bot";
                  return `
                    <div class="ex2-hist-col" title="Hạng #${rNum}: ${pct.toFixed(1)}% (${fmtNum(cnt)} trận)">
                      <span class="ex2-hist-pct num-tabular">${pct.toFixed(1)}%</span>
                      <div class="ex2-hist-track"><div class="ex2-hist-fill ${barCls}" style="height:${h}%"></div></div>
                      <span class="ex2-hist-lbl">#${rNum}</span>
                    </div>
                  `;
                })
                .join("")}
            </div>
          </div>
        `
        : "";

    // Chart 2: ELO Skill Curve (Platinum -> Challenger) from /rank!
    const rkRows = Array.isArray(b.rankCurve) ? b.rankCurve : [];
    let eloCurveHtml = "";
    if (rkRows.length >= 2) {
      const firstR = rkRows[0];
      const lastR = rkRows[rkRows.length - 1];
      const skillDelta = Number(lastR.avg_place) - Number(firstR.avg_place);
      const skillBadge =
        isUnfiltered(q)
          ? { lbl: "Chuẩn từng bậc Rank", cls: "ex2-elo-tag--flat" }
          : skillDelta <= -0.15
            ? { lbl: `Tăng sức mạnh ở Rank cao (${skillDelta.toFixed(2)})`, cls: "ex2-elo-tag--up" }
            : skillDelta >= 0.15
              ? { lbl: `Mạnh ở Rank thấp (+${skillDelta.toFixed(2)})`, cls: "ex2-elo-tag--down" }
              : { lbl: "Ổn định mọi bậc Rank", cls: "ex2-elo-tag--flat" };

      eloCurveHtml = `
        <div class="ex2-chart-card">
          <div class="ex2-chart-head">
            <span class="ex2-chart-title">Đường Cong Bậc Rank (Bạch Kim → Thách Đấu)</span>
            <span class="ex2-elo-tag ${skillBadge.cls}">${escapeHtml(skillBadge.lbl)}</span>
          </div>
          <div class="ex2-elo-grid">
            ${rkRows
              .map((r) => {
                // Visual bar height: lower avg_place = taller bar (scale 6.0 -> 2.8)
                const norm = Math.max(10, Math.min(100, Math.round(((6.0 - r.avg_place) / 3.2) * 100)));
                return `
                  <div class="ex2-elo-col" title="${escapeHtml(r.name)}: Hạng TB ${fmtPlace(r.avg_place)} · Top 4 ${fmtPct(r.top4_rate, 1)} (${fmtNum(r.games)} trận)">
                    <span class="ex2-elo-avg num-tabular ${placeColorClass(r.avg_place)}">${fmtPlace(r.avg_place)}</span>
                    <div class="ex2-elo-track"><div class="ex2-elo-bar ${r.avg_place <= 4.35 ? "is-good" : r.avg_place >= 4.65 ? "is-bad" : ""}" style="height:${norm}%"></div></div>
                    <span class="ex2-elo-lbl">${escapeHtml(r.short)}</span>
                    <span class="ex2-elo-n num-tabular">${r.games >= 1000 ? `${(r.games / 1000).toFixed(1)}k` : r.games}</span>
                  </div>
                `;
              })
              .join("")}
          </div>
        </div>
      `;
    }

    const statusBar = isFb
      ? `<div class="exp-mode-note" role="status">Chế độ cục bộ — ước tính từ các khung đội hình hiện có.</div>`
      : expState.loading
        ? `<div class="exp-loading-bar" role="status" aria-label="Đang truy vấn dữ liệu trực tiếp"></div>`
        : "";

    slot.innerHTML = `
      ${statusBar}
      <div class="ex2-kpi-deck">
        <div class="ex2-kpi">
          <div class="ex2-kpi-lbl">Số trận khớp</div>
          <div class="ex2-kpi-val num-tabular">${isFb ? `${fmtNum(s.games)} bài` : fmtNum(s.games)}</div>
          <div class="ex2-kpi-sub"><span class="exp-conf-dot ${conf.cls}" aria-hidden="true"></span>${!isUnfiltered(q) && !isFb ? `${fmtPct(s.pick_rate, 2)} · ` : ""}${escapeHtml(conf.text)}</div>
        </div>
        <div class="ex2-kpi">
          <div class="ex2-kpi-lbl">Hạng TB · 95% CI</div>
          <div class="ex2-kpi-val num-tabular ${placeColorClass(s.avg_place)}">${fmtPlace(s.avg_place)}${s.ci95 != null ? `<span class="ex2-ci-inline">±${s.ci95.toFixed(2)}</span>` : ""}</div>
          <div class="ex2-kpi-sub ${deltaColorClass(s.delta)}">Δ ${fmtDelta(s.delta)} · ${escapeHtml(deltaSub)}</div>
        </div>
        <div class="ex2-kpi">
          <div class="ex2-kpi-lbl">Top 4% / Top 1%</div>
          <div class="ex2-kpi-val num-tabular"><span class="${top4ColorClass(s.top4_rate)}">${fmtPct(s.top4_rate, 1)}</span> <span class="ex2-kpi-slash">/</span> <span class="${winColorClass(s.win_rate)}">${fmtPct(s.win_rate, 1)}</span></div>
          <div class="ex2-kpi-sub">${s.avg_level != null ? `Cấp kết thúc TB: Lv ${Number(s.avg_level).toFixed(2)}` : "Tỉ lệ vào Top 4 & Vô địch"}</div>
        </div>
        <div class="ex2-kpi">
          <div class="ex2-kpi-lbl">Độ Ổn Định (Volatility)</div>
          <div class="ex2-kpi-badge-row"><span class="ex2-vol-pill ${vol.cls}">${escapeHtml(vol.label)}</span></div>
          <div class="ex2-kpi-sub">${escapeHtml(vol.note)}</div>
        </div>
        <div class="ex2-kpi">
          <div class="ex2-kpi-lbl">Đánh Giá Chiến Thuật</div>
          <div class="ex2-kpi-badge-row"><span class="exp-meta-badge ${badge.cls}">${escapeHtml(badge.label)}</span></div>
          <div class="ex2-kpi-sub">${escapeHtml(badge.note)}</div>
        </div>
      </div>
      ${histHtml || eloCurveHtml ? `<div class="ex2-charts-row">${histHtml}${eloCurveHtml}</div>` : ""}
    `;
  }

  function renderLensTabs() {
    const slot = document.getElementById("expLensTabsSlot");
    if (!slot) return;
    const active = expState.query.lens || "overview";
    slot.innerHTML = `
      <div class="ex2-lens-tabs" role="tablist" aria-label="Các góc phân tích Explorer">
        ${LENS_DEFS.map((l) => {
          const isAct = l.id === active;
          const badge =
            l.id === "compare" && (expState.compareA || expState.compareB)
              ? `<span class="ex2-tab-dot">${expState.compareA && expState.compareB ? "A·B" : expState.compareA ? "A" : "B"}</span>`
              : "";
          return `
            <button
              type="button"
              role="tab"
              class="ex2-lens-tab${isAct ? " is-active" : ""}"
              data-exp-lens="${l.id}"
              aria-selected="${isAct}"
            >
              <span aria-hidden="true">${l.icon}</span>
              <span>${escapeHtml(l.label)}</span>
              ${badge}
            </button>
          `;
        }).join("")}
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Lens 1: Discovery Overview (Multi-Card Intelligence Dashboard!)
  // ---------------------------------------------------------------------------
  function getEffectiveMinGames() {
    if (expState.bundle.mode === "local_fallback") return 0;
    const summaryGames = Number(expState.bundle.summary?.games || 0);
    const reqMin = Number(expState.query.minGames || 0);
    // Auto-relax if cohort itself is smaller than minGames so cards never go blank unnecessarily
    if (summaryGames > 0 && summaryGames < reqMin * 2) {
      return Math.min(reqMin, Math.max(5, Math.floor(summaryGames * 0.08)));
    }
    return reqMin;
  }

  function sortDiscoveryList(rows, ascending = true) {
    const useWorst = expState.useWorstCaseSort;
    return rows.slice().sort((a, b) => {
      const ka = useWorst ? Number(a.worst_case ?? a.avg_place) : Number(a.delta ?? 0);
      const kb = useWorst ? Number(b.worst_case ?? b.avg_place) : Number(b.delta ?? 0);
      return ascending ? ka - kb : kb - ka;
    });
  }

  function buildStarSpikeSummaries(unitTierRows, minG) {
    const byUnit = new Map();
    for (const r of unitTierRows || []) {
      if (!byUnit.has(r.id)) {
        byUnit.set(r.id, {
          id: r.id,
          name: r.name,
          cost: r.cost,
          icon_url: r.icon_url,
          stars: {},
          totalGames: 0,
        });
      }
      const entry = byUnit.get(r.id);
      entry.stars[r.star] = r;
      entry.totalGames += r.games;
    }

    const out = [];
    for (const e of byUnit.values()) {
      if (e.totalGames < Math.max(10, minG)) continue;
      const s1 = e.stars[1] || null;
      const s2 = e.stars[2] || null;
      const s3 = e.stars[3] || null;
      const spike21 = s1 && s2 && s1.games >= 10 && s2.games >= 10 ? s2.avg_place - s1.avg_place : null;
      const spike32 = s2 && s3 && s2.games >= 10 && s3.games >= 10 ? s3.avg_place - s2.avg_place : null;
      const rate3 = s3 ? (s3.games / e.totalGames) * 100 : 0;

      let tag = { lbl: "2★ Ổn định", cls: "ex2-stag--mid" };
      if (s3 && s3.games >= 15 && s3.win_rate >= 70) {
        tag = { lbl: "Exodia 3★ (Auto Top 1)", cls: "ex2-stag--exodia" };
      } else if (e.cost <= 3 && rate3 >= 35 && spike32 != null && spike32 <= -0.55) {
        tag = { lbl: "Bắt buộc 3★ (Reroll)", cls: "ex2-stag--reroll" };
      } else if (spike21 != null && spike21 <= -1.0) {
        tag = { lbl: "Đột phá mạnh 2★", cls: "ex2-stag--spike2" };
      } else if (s1 && s1.avg_place <= 4.35 && (spike21 == null || spike21 > -0.45)) {
        tag = { lbl: "Kích hệ 1★ đủ dùng", cls: "ex2-stag--splash" };
      }
      out.push({ ...e, s1, s2, s3, spike21, spike32, rate3, tag });
    }
    return out;
  }

  function renderOverviewLens() {
    const b = expState.bundle;
    const q = expState.query;
    const minG = getEffectiveMinGames();
    const alreadyUnits = new Set([...q.includeUnits, ...q.excludeUnits]);
    const alreadyItems = new Set([...q.includeItems, ...q.excludeItems]);
    const alreadyTraits = new Set([...q.includeTraits.map((t) => `${t.trait_id}_${t.tier_index}`), ...q.excludeTraits.map((t) => `${t.trait_id}_${t.tier_index}`)]);

    // 1. Best Units to Add / Traps to Avoid
    const candUnits = (b.units || []).filter((r) => !alreadyUnits.has(r.id) && r.games >= minG);
    const bestUnits = sortDiscoveryList(candUnits, expState.overviewUnitMode !== "traps").slice(0, 7);

    const unitsCardRows = bestUnits
      .map(
        (r) => `
          <div class="ex2-disc-row">
            <div class="ex2-disc-left">
              <button type="button" class="exp-unit-avatar ${costClass(r.cost)}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem kỹ năng ${escapeHtml(r.name)}">
                <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="30" height="30" loading="lazy" decoding="async" />
              </button>
              <div class="ex2-disc-meta">
                <strong>${escapeHtml(r.name)}</strong>
                <span>${r.cost}v · ${fmtPct(r.pick_rate, 1)} (${fmtNum(r.games)})</span>
              </div>
            </div>
            <div class="ex2-disc-right">
              <div class="ex2-disc-stat num-tabular">
                <span class="${deltaColorClass(r.delta)}">${fmtDelta(r.delta)}</span>
                <small class="${placeColorClass(r.avg_place)}">${fmtPlace(r.avg_place)}${r.ci95 != null ? ` ±${r.ci95.toFixed(2)}` : ""}</small>
              </div>
              <div class="ex2-disc-acts">
                <button type="button" class="ex2-act-mini" data-exp-row-add-unit="${escapeHtml(r.id)}" title="Thêm vào bộ lọc" aria-label="Thêm lọc ${escapeHtml(r.name)}">+</button>
                <button type="button" class="ex2-act-mini ex2-act-mini--ex" data-exp-row-ex-unit="${escapeHtml(r.id)}" title="Loại trừ" aria-label="Loại trừ ${escapeHtml(r.name)}">≠</button>
              </div>
            </div>
          </div>
        `
      )
      .join("");

    // 2. Star-Level Power Spikes (prioritize filtered units first, then highest 2★->3★ or 1★->2★ spikes!)
    const starSummaries = buildStarSpikeSummaries(b.unit_tier || [], minG);
    const focusSet = new Set([...q.includeUnits, ...q.includeUnitItems.map((x) => x.unit_id), ...q.orUnits.flat()]);
    const topSpikes = starSummaries
      .slice()
      .sort((a, b2) => {
        const fa = focusSet.has(a.id) ? 1 : 0;
        const fb = focusSet.has(b2.id) ? 1 : 0;
        if (fa !== fb) return fb - fa;
        const sa = Math.min(a.spike32 ?? 0, a.spike21 ?? 0);
        const sb = Math.min(b2.spike32 ?? 0, b2.spike21 ?? 0);
        return sa - sb;
      })
      .slice(0, 6);

    const starCardRows = topSpikes
      .map(
        (u) => `
          <div class="ex2-spike-row">
            <div class="ex2-disc-left">
              <button type="button" class="exp-unit-avatar ${costClass(u.cost)}" data-open-champ-modal="${escapeHtml(u.id)}" aria-label="Xem tướng ${escapeHtml(u.name)}">
                <img src="${escapeHtml(u.icon_url)}" alt="${escapeHtml(u.name)}" width="30" height="30" loading="lazy" decoding="async" />
              </button>
              <div class="ex2-disc-meta">
                <strong>${escapeHtml(u.name)}</strong>
                <span class="ex2-stag ${u.tag.cls}">${escapeHtml(u.tag.lbl)}</span>
              </div>
            </div>
            <div class="ex2-star-pills num-tabular">
              ${[1, 2, 3]
                .map((st) => {
                  const row = u.stars[st];
                  if (!row || row.games < 5) return `<span class="ex2-sp ex2-sp--na">${st}★ —</span>`;
                  return `<span class="ex2-sp ${placeColorClass(row.avg_place)}" title="${st}★: ${fmtPlace(row.avg_place)} · ${fmtNum(row.games)} trận"><em>${st}★</em> ${fmtPlace(row.avg_place)}</span>`;
                })
                .join("")}
            </div>
          </div>
        `
      )
      .join("");

    // 3. Best Items by Category (Craftable / Artifact / Emblem / Radiant)
    const itemCat = expState.overviewItemCat;
    const candItems = (b.items || []).filter(
      (r) => !alreadyItems.has(r.id) && r.games >= minG && (itemCat === "all" || r.category === itemCat)
    );
    const bestItems = sortDiscoveryList(candItems, true).slice(0, 7);
    const itemCardRows = bestItems
      .map(
        (r) => `
          <div class="ex2-disc-row">
            <div class="ex2-disc-left" data-item-id="${escapeHtml(r.id)}">
              <img class="exp-item-icon" src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" data-item-id="${escapeHtml(r.id)}" width="28" height="28" loading="lazy" decoding="async" />
              <div class="ex2-disc-meta">
                <strong>${escapeHtml(r.name)}</strong>
                <span>${fmtPct(r.pick_rate, 1)} · ${fmtNum(r.games)} trận</span>
              </div>
            </div>
            <div class="ex2-disc-right">
              <div class="ex2-disc-stat num-tabular">
                <span class="${deltaColorClass(r.delta)}">${fmtDelta(r.delta)}</span>
                <small class="${placeColorClass(r.avg_place)}">${fmtPlace(r.avg_place)}</small>
              </div>
              <div class="ex2-disc-acts">
                <button type="button" class="ex2-act-mini" data-exp-row-add-item="${escapeHtml(r.id)}" aria-label="Thêm lọc ${escapeHtml(r.name)}">+</button>
                <button type="button" class="ex2-act-mini ex2-act-mini--ex" data-exp-row-ex-item="${escapeHtml(r.id)}" aria-label="Loại trừ ${escapeHtml(r.name)}">≠</button>
              </div>
            </div>
          </div>
        `
      )
      .join("");

    // 4. Best Trait Breakpoints
    const candTraits = (b.traits || []).filter((r) => !alreadyTraits.has(r.id) && r.games >= minG);
    const bestTraits = sortDiscoveryList(candTraits, true).slice(0, 7);
    const traitCardRows = bestTraits
      .map((r) => {
        const tKey = `${r.trait_id}|${r.tier_index}`;
        return `
          <div class="ex2-disc-row">
            <div class="ex2-disc-left" data-trait-id="${escapeHtml(r.trait_id)}" data-trait-count="${r.min_units}" data-trait-bp="${r.min_units}">
              <span class="trait-hex trait-hex--sm ${getTraitHexClass(r.style)}">
                <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="14" height="14" loading="lazy" decoding="async" />
              </span>
              <div class="ex2-disc-meta">
                <strong>${r.min_units} ${escapeHtml(r.name)}</strong>
                <span>${fmtPct(r.pick_rate, 1)} · ${fmtNum(r.games)} trận</span>
              </div>
            </div>
            <div class="ex2-disc-right">
              <div class="ex2-disc-stat num-tabular">
                <span class="${deltaColorClass(r.delta)}">${fmtDelta(r.delta)}</span>
                <small class="${placeColorClass(r.avg_place)}">${fmtPlace(r.avg_place)}</small>
              </div>
              <div class="ex2-disc-acts">
                <button type="button" class="ex2-act-mini" data-exp-row-add-trait="${escapeHtml(tKey)}" aria-label="Thêm lọc ${r.min_units} ${escapeHtml(r.name)}">+</button>
                <button type="button" class="ex2-act-mini ex2-act-mini--ex" data-exp-row-ex-trait="${escapeHtml(tKey)}" aria-label="Loại trừ ${r.min_units} ${escapeHtml(r.name)}">≠</button>
              </div>
            </div>
          </div>
        `;
      })
      .join("");

    // 5. Level Curve Timing Card
    const lvRows = (b.level || []).filter((r) => r.level >= 5 && r.level <= 10);
    const peakLv = lvRows.length ? lvRows.slice().sort((a, b2) => b2.games - a.games)[0] : null;
    const tempoTag = !peakLv
      ? "Chưa xác định"
      : peakLv.level <= 7
        ? `Reroll Cấp ${peakLv.level} (${fmtPct(peakLv.pick_rate, 0)} trận)`
        : peakLv.level === 8
          ? `Fast 8 Chủ Đạo (${fmtPct(peakLv.pick_rate, 0)} trận)`
          : `Fast ${peakLv.level} Cap Cao (${fmtPct(peakLv.pick_rate, 0)} trận)`;

    const lvCardRows = lvRows
      .map((r) => {
        const w = Math.max(4, Math.min(100, Math.round(r.pick_rate)));
        const isAct = q.levels.includes(r.level);
        return `
          <button type="button" class="ex2-lvl-bar-row${isAct ? " is-active" : ""}" data-exp-pick-level="${r.level}" aria-label="Lọc cấp ${r.level}: Hạng TB ${fmtPlace(r.avg_place)}">
            <span class="ex2-lvl-bar-lbl">Lv ${r.level}</span>
            <span class="ex2-lvl-bar-track"><span class="ex2-lvl-bar-fill" style="width:${w}%"></span></span>
            <span class="ex2-lvl-bar-pct num-tabular">${fmtPct(r.pick_rate, 1)}</span>
            <span class="ex2-lvl-bar-avg num-tabular ${placeColorClass(r.avg_place)}">${fmtPlace(r.avg_place)}</span>
          </button>
        `;
      })
      .join("");

    // 6. Top Unit × Item Synergies
    const bestPairs = sortDiscoveryList(
      (b.unit_items || []).filter((r) => r.games >= minG),
      true
    ).slice(0, 7);
    const pairCardRows = bestPairs
      .map((r) => {
        const uiKey = `${r.id}|${r.secondary_id}`;
        return `
          <div class="ex2-disc-row">
            <div class="ex2-disc-left">
              <button type="button" class="exp-unit-avatar ${costClass(r.cost)}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem tướng ${escapeHtml(r.name)}">
                <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="28" height="28" loading="lazy" decoding="async" />
              </button>
              <img class="exp-item-icon" src="${escapeHtml(r.secondary_icon_url)}" alt="${escapeHtml(r.secondary_name)}" data-item-id="${escapeHtml(r.secondary_id)}" width="24" height="24" loading="lazy" decoding="async" />
              <div class="ex2-disc-meta">
                <strong>${escapeHtml(r.name)}</strong>
                <span>${escapeHtml(r.secondary_name)} · ${fmtNum(r.games)}</span>
              </div>
            </div>
            <div class="ex2-disc-right">
              <div class="ex2-disc-stat num-tabular">
                <span class="${deltaColorClass(r.delta)}">${fmtDelta(r.delta)}</span>
                <small class="${placeColorClass(r.avg_place)}">${fmtPlace(r.avg_place)}</small>
              </div>
              <div class="ex2-disc-acts">
                <button type="button" class="ex2-act-mini" data-exp-row-add-ui="${escapeHtml(uiKey)}" aria-label="Thêm lọc ${escapeHtml(r.name)} cầm ${escapeHtml(r.secondary_name)}">+</button>
                <button type="button" class="ex2-act-mini ex2-act-mini--ex" data-exp-row-ex-ui="${escapeHtml(uiKey)}" aria-label="Loại trừ ${escapeHtml(r.name)} cầm ${escapeHtml(r.secondary_name)}">≠</button>
              </div>
            </div>
          </div>
        `;
      })
      .join("");

    return `
      <div class="ex2-disc-grid">
        <article class="ex2-disc-card">
          <header class="ex2-disc-head">
            <div>
              <h3>${expState.overviewUnitMode === "traps" ? "⚠️ Mảnh Bẫy Kéo Tụt Hạng" : "⚡ Mảnh Ghép Cộng Hưởng Mạnh Nhất"}</h3>
              <p>Tướng giúp cải thiện hạng mạnh nhất khi thêm vào khung đang lọc</p>
            </div>
            <div class="ex2-mini-pills">
              <button type="button" class="ex2-mini-pill${expState.overviewUnitMode === "best" ? " is-active" : ""}" data-exp-ov-umode="best" aria-pressed="${expState.overviewUnitMode === "best"}">Tốt nhất</button>
              <button type="button" class="ex2-mini-pill${expState.overviewUnitMode === "traps" ? " is-active" : ""}" data-exp-ov-umode="traps" aria-pressed="${expState.overviewUnitMode === "traps"}">Cần tránh</button>
            </div>
          </header>
          <div class="ex2-disc-list">${unitsCardRows || '<div class="ex2-empty-hint">Chưa đủ mẫu — thử hạ Mẫu tối thiểu.</div>'}</div>
          <footer class="ex2-disc-foot">
            <button type="button" class="ex2-link-btn" data-exp-jump-table="units">Xem toàn bộ bảng Tướng →</button>
          </footer>
        </article>

        <article class="ex2-disc-card">
          <header class="ex2-disc-head">
            <div>
              <h3>★ Ngưỡng Đột Phá Cấp Sao (1★ → 2★ → 3★)</h3>
              <p>Xác định tướng nào cần Reroll 3★ và tướng nào 2★ là đủ mạnh</p>
            </div>
            <button type="button" class="ex2-link-btn" data-exp-lens="stars">Ma trận đầy đủ →</button>
          </header>
          <div class="ex2-disc-list">${starCardRows || '<div class="ex2-empty-hint">Đang nạp dữ liệu cấp sao…</div>'}</div>
          <footer class="ex2-disc-foot">
            <span class="ex2-foot-note">Phân tách thực tế từ 1★, 2★, 3★ của từng tướng</span>
          </footer>
        </article>

        <article class="ex2-disc-card">
          <header class="ex2-disc-head">
            <div>
              <h3>⚔️ Trang Bị · Tạo Tác · Ấn Đột Biến</h3>
              <p>Đồ có Delta âm tốt nhất trong thế bài này</p>
            </div>
            <div class="ex2-mini-pills">
              ${[
                { id: "craftable", l: "Đồ Lớn" },
                { id: "artifact", l: "Tạo Tác" },
                { id: "emblem", l: "Ấn" },
                { id: "radiant", l: "Ánh Sáng" },
              ]
                .map(
                  (c) =>
                    `<button type="button" class="ex2-mini-pill${itemCat === c.id ? " is-active" : ""}" data-exp-ov-icat="${c.id}" aria-pressed="${itemCat === c.id}">${c.l}</button>`
                )
                .join("")}
            </div>
          </header>
          <div class="ex2-disc-list">${itemCardRows || '<div class="ex2-empty-hint">Chưa đủ mẫu cho nhóm đồ này.</div>'}</div>
          <footer class="ex2-disc-foot">
            <button type="button" class="ex2-link-btn" data-exp-jump-table="items">Xem toàn bộ bảng Trang Bị →</button>
          </footer>
        </article>

        <article class="ex2-disc-card">
          <header class="ex2-disc-head">
            <div>
              <h3>⬡ Mốc Tộc / Hệ Nên Kích</h3>
              <p>Các mốc kích hoạt mang lại bước nhảy hạng tốt nhất</p>
            </div>
            <button type="button" class="ex2-link-btn" data-exp-jump-table="traits">Bảng Tộc/Hệ →</button>
          </header>
          <div class="ex2-disc-list">${traitCardRows || '<div class="ex2-empty-hint">Chưa đủ mẫu mốc tộc/hệ.</div>'}</div>
          <footer class="ex2-disc-foot">
            <span class="ex2-foot-note">Bấm + để ghim thẳng mốc kích hoạt vào bộ lọc</span>
          </footer>
        </article>

        <article class="ex2-disc-card">
          <header class="ex2-disc-head">
            <div>
              <h3>📈 Nhịp Độ Cấp Độ Tối Ưu</h3>
              <p>Phân bố cấp độ kết thúc &amp; hạng trung bình từng cấp</p>
            </div>
            <span class="ex2-tempo-pill">${escapeHtml(tempoTag)}</span>
          </header>
          <div class="ex2-lvl-bars">${lvCardRows || '<div class="ex2-empty-hint">Chưa có dữ liệu cấp độ.</div>'}</div>
          <footer class="ex2-disc-foot">
            <span class="ex2-foot-note">Bấm vào bất kỳ cấp nào để lọc lát cắt cấp độ đó</span>
            <button type="button" class="ex2-link-btn" data-exp-lens="wincon">Xem Top 1 vs Bot 4 →</button>
          </footer>
        </article>

        <article class="ex2-disc-card">
          <header class="ex2-disc-head">
            <div>
              <h3>🔥 Cặp Tướng × Trang Bị Đỉnh Nhất</h3>
              <p>Đồ nào gắn lên chủ lực nào tạo chênh lệch thắng lớn nhất</p>
            </div>
            <button type="button" class="ex2-link-btn" data-exp-jump-table="unit_items">Bảng Tướng × Đồ →</button>
          </header>
          <div class="ex2-disc-list">${pairCardRows || '<div class="ex2-empty-hint">Chưa đủ mẫu Tướng × Trang Bị.</div>'}</div>
          <footer class="ex2-disc-foot">
            <button type="button" class="ex2-link-btn" data-exp-jump-table="unit_builds">Xem Bộ 3 Trang Bị (BiS) →</button>
          </footer>
        </article>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Lens 2: Star-Level Spike Matrix (1★ | 2★ | 3★ Side-by-Side)
  // ---------------------------------------------------------------------------
  function renderStarsLens() {
    const minG = getEffectiveMinGames();
    let list = buildStarSpikeSummaries(expState.bundle.unit_tier || [], Math.min(minG, 20));
    const qFold = foldSearch(expState.starSearch);
    if (qFold) list = list.filter((u) => foldSearch(u.name).includes(qFold));
    if (expState.starCostFilter > 0) {
      list = list.filter((u) => (expState.starCostFilter === 5 ? u.cost >= 5 : u.cost === expState.starCostFilter));
    }

    const sb = expState.starSortBy;
    list.sort((a, b) => {
      if (sb === "spike32") return (a.spike32 ?? 9) - (b.spike32 ?? 9);
      if (sb === "spike21") return (a.spike21 ?? 9) - (b.spike21 ?? 9);
      if (sb === "avg3") return (a.s3?.avg_place ?? 9) - (b.s3?.avg_place ?? 9);
      if (sb === "avg2") return (a.s2?.avg_place ?? 9) - (b.s2?.avg_place ?? 9);
      if (sb === "rate3") return b.rate3 - a.rate3;
      return b.totalGames - a.totalGames;
    });

    const renderStarCell = (row) => {
      if (!row || row.games < 3) return `<td class="num-tabular ex2-muted">—</td>`;
      return `
        <td class="num-tabular">
          <div class="${placeColorClass(row.avg_place)}"><strong>${fmtPlace(row.avg_place)}</strong></div>
          <div class="ex2-cell-sub">${fmtNum(row.games)} · W ${fmtPct(row.win_rate, 0)}</div>
        </td>
      `;
    };

    const rowsHtml = list
      .slice(0, 80)
      .map(
        (u) => `
          <tr class="stats-row">
            <td class="stats-col-left stats-col-sticky">
              <div class="exp-entity-cell">
                <button type="button" class="exp-unit-avatar ${costClass(u.cost)}" data-open-champ-modal="${escapeHtml(u.id)}" aria-label="Xem kỹ năng ${escapeHtml(u.name)}">
                  <img src="${escapeHtml(u.icon_url)}" alt="${escapeHtml(u.name)}" width="30" height="30" loading="lazy" decoding="async" />
                </button>
                <div>
                  <strong>${escapeHtml(u.name)}</strong>
                  <div class="ex2-cell-sub">${u.cost}v · ${fmtNum(u.totalGames)} trận</div>
                </div>
              </div>
            </td>
            ${renderStarCell(u.s1)}
            ${renderStarCell(u.s2)}
            ${renderStarCell(u.s3)}
            <td class="num-tabular ${u.spike21 != null ? deltaColorClass(u.spike21) : "ex2-muted"}">${u.spike21 != null ? fmtDelta(u.spike21) : "—"}</td>
            <td class="num-tabular ${u.spike32 != null ? deltaColorClass(u.spike32) : "ex2-muted"}">${u.spike32 != null ? fmtDelta(u.spike32) : "—"}</td>
            <td class="num-tabular">${fmtPct(u.rate3, 1)}</td>
            <td><span class="ex2-stag ${u.tag.cls}">${escapeHtml(u.tag.lbl)}</span></td>
            <td>
              <button type="button" class="ex2-act-mini" data-exp-row-add-unit="${escapeHtml(u.id)}" aria-label="Thêm lọc ${escapeHtml(u.name)}">+</button>
            </td>
          </tr>
        `
      )
      .join("");

    return `
      <div class="ex2-lens-toolbar">
        <input id="expStarSearch" type="search" class="stats-search-input" value="${escapeHtml(expState.starSearch)}" placeholder="Tìm tướng trong ma trận cấp sao…" aria-label="Tìm tướng trong ma trận cấp sao" />
        <div class="ex2-mini-pills" role="group" aria-label="Lọc theo giá tướng">
          ${[
            { v: 0, l: "Tất cả" },
            { v: 1, l: "1v" },
            { v: 2, l: "2v" },
            { v: 3, l: "3v" },
            { v: 4, l: "4v" },
            { v: 5, l: "5+v" },
          ]
            .map((c) => `<button type="button" class="ex2-mini-pill${expState.starCostFilter === c.v ? " is-active" : ""}" data-exp-star-cost="${c.v}" aria-pressed="${expState.starCostFilter === c.v}">${c.l}</button>`)
            .join("")}
        </div>
        <div class="ex2-mini-pills" role="group" aria-label="Sắp xếp ma trận sao">
          ${[
            { k: "spike32", l: "Đột phá 2★→3★" },
            { k: "spike21", l: "Đột phá 1★→2★" },
            { k: "rate3", l: "Tỉ lệ 3★ cao" },
            { k: "avg2", l: "2★ mạnh nhất" },
            { k: "games", l: "Phổ biến" },
          ]
            .map((s) => `<button type="button" class="ex2-mini-pill${sb === s.k ? " is-active" : ""}" data-exp-star-sort="${s.k}" aria-pressed="${sb === s.k}">${s.l}</button>`)
            .join("")}
        </div>
      </div>
      <div class="ex2-table-scroll">
        <table class="stats-table ex2-sticky-table" aria-label="Ma trận đột phá cấp sao 1 sao đến 3 sao">
          <thead>
            <tr>
              <th scope="col" class="stats-col-left stats-col-sticky">Tướng</th>
              <th scope="col">1★ (TB / Trận)</th>
              <th scope="col">2★ (TB / Trận)</th>
              <th scope="col">3★ (TB / Trận)</th>
              <th scope="col">Δ 1★→2★</th>
              <th scope="col">Δ 2★→3★</th>
              <th scope="col">Tỉ lệ 3★</th>
              <th scope="col">Kết luận Reroll</th>
              <th scope="col">Lọc</th>
            </tr>
          </thead>
          <tbody>${rowsHtml || '<tr><td colspan="9" class="ex2-empty-cell">Chưa đủ dữ liệu cấp sao cho bộ lọc hiện tại.</td></tr>'}</tbody>
        </table>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Lens 3: Win-Condition Diff (Top 1 / Top 4 vs Bot 4)
  // ---------------------------------------------------------------------------
  function renderWinconLens() {
    const mode = expState.winconMode;
    const d = expState.winconData;
    const winLabel = mode === "top1" ? "Top 1 (#1)" : "Top 4 (#1–#4)";

    const headerHtml = `
      <div class="ex2-wincon-banner">
        <div>
          <h3>🏆 Giải Mã Điều Kiện Thắng: ${winLabel} vs Bot 4 (#5–#8)</h3>
          <p>So sánh trực tiếp những mảnh ghép, trang bị và cấp độ xuất hiện nhiều hơn hẳn ở các ván thắng so với các ván out top trong cùng bộ lọc hiện tại.</p>
        </div>
        <div class="ex2-mini-pills" role="group" aria-label="Chọn mốc so sánh chiến thắng">
          <button type="button" class="ex2-mini-pill${mode === "top4" ? " is-active" : ""}" data-exp-wincon-mode="top4" aria-pressed="${mode === "top4"}">Top 4 vs Bot 4</button>
          <button type="button" class="ex2-mini-pill${mode === "top1" ? " is-active" : ""}" data-exp-wincon-mode="top1" aria-pressed="${mode === "top1"}">Top 1 vs Bot 4</button>
        </div>
      </div>
    `;

    if (expState.winconLoading || !d) {
      return `${headerHtml}<div class="stats-loading" role="status"><span class="stats-spinner" aria-hidden="true"></span><span>Đang đối chiếu dữ liệu ${winLabel} và Bot 4…</span></div>`;
    }

    const lvlDiffHtml =
      d.winAvgLvl != null && d.botAvgLvl != null
        ? `
          <div class="ex2-wincon-lvl-strip">
            <div class="ex2-wl-box"><span>Số trận ${winLabel}</span><strong class="num-tabular">${fmtNum(d.winSummary?.games || 0)}</strong></div>
            <div class="ex2-wl-box"><span>Số trận Bot 4</span><strong class="num-tabular">${fmtNum(d.botSummary?.games || 0)}</strong></div>
            <div class="ex2-wl-box"><span>Cấp kết thúc TB (${winLabel})</span><strong class="num-tabular stat-val--s">Lv ${d.winAvgLvl.toFixed(2)}</strong></div>
            <div class="ex2-wl-box"><span>Cấp kết thúc TB (Bot 4)</span><strong class="num-tabular stat-val--c">Lv ${d.botAvgLvl.toFixed(2)}</strong></div>
            <div class="ex2-wl-box"><span>Chênh lệch Cấp Độ</span><strong class="num-tabular ${d.winAvgLvl - d.botAvgLvl >= 0.4 ? "stat-val--s" : ""}">+${(d.winAvgLvl - d.botAvgLvl).toFixed(2)} Lv</strong></div>
          </div>
        `
        : "";

    const renderLiftRows = (items, kind) => {
      const top = items.slice(0, 8);
      if (!top.length) return `<div class="ex2-empty-hint">Chưa đủ mẫu để đối chiếu.</div>`;
      return top
        .map((r) => {
          const liftCls = r.lift >= 4 ? "stat-val--s" : r.lift > 0 ? "stat-val--a" : "stat-val--c";
          const iconHtml =
            kind === "unit"
              ? `<button type="button" class="exp-unit-avatar ${costClass(r.cost)}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem ${escapeHtml(r.name)}"><img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="28" height="28" loading="lazy" decoding="async" /></button>`
              : kind === "item"
                ? `<img class="exp-item-icon" src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" data-item-id="${escapeHtml(r.id)}" width="26" height="26" loading="lazy" decoding="async" />`
                : `<span class="trait-hex trait-hex--sm ${getTraitHexClass(r.style)}"><img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="14" height="14" loading="lazy" decoding="async" /></span>`;
          const addAttr =
            kind === "unit"
              ? `data-exp-row-add-unit="${escapeHtml(r.id)}"`
              : kind === "item"
                ? `data-exp-row-add-item="${escapeHtml(r.id)}"`
                : `data-exp-row-add-trait="${escapeHtml(`${r.trait_id}|${r.tier_index}`)}"`;
          const title = kind === "trait" ? `${r.min_units} ${r.name}` : r.name;
          return `
            <div class="ex2-disc-row">
              <div class="ex2-disc-left">
                ${iconHtml}
                <div class="ex2-disc-meta">
                  <strong>${escapeHtml(title)}</strong>
                  <span class="num-tabular">${winLabel}: ${fmtPct(r.win_pct, 1)} vs Bot 4: ${fmtPct(r.bot_pct, 1)}</span>
                </div>
              </div>
              <div class="ex2-disc-right">
                <div class="ex2-disc-stat num-tabular">
                  <span class="${liftCls}">${r.lift >= 0 ? "+" : ""}${r.lift.toFixed(1)}%</span>
                  <small>Chênh lệch tỉ lệ</small>
                </div>
                <button type="button" class="ex2-act-mini" ${addAttr} aria-label="Thêm lọc ${escapeHtml(title)}">+</button>
              </div>
            </div>
          `;
        })
        .join("");
    };

    return `
      ${headerHtml}
      ${lvlDiffHtml}
      <div class="ex2-disc-grid ex2-disc-grid--3">
        <article class="ex2-disc-card">
          <header class="ex2-disc-head"><div><h3>⚡ Tướng Đóng Góp Thắng Lớn Nhất</h3><p>Xuất hiện vượt trội ở ${winLabel} so với Bot 4</p></div></header>
          <div class="ex2-disc-list">${renderLiftRows(d.unitsLift, "unit")}</div>
        </article>
        <article class="ex2-disc-card">
          <header class="ex2-disc-head"><div><h3>⚔️ Trang Bị Định Đoạt Ván Đấu</h3><p>Trang bị tách biệt rõ nhất giữa ${winLabel} và Bot 4</p></div></header>
          <div class="ex2-disc-list">${renderLiftRows(d.itemsLift, "item")}</div>
        </article>
        <article class="ex2-disc-card">
          <header class="ex2-disc-head"><div><h3>⬡ Mốc Tộc/Hệ Chốt Top</h3><p>Mốc kích hoạt quyết định khả năng vào ${winLabel}</p></div></header>
          <div class="ex2-disc-list">${renderLiftRows(d.traitsLift, "trait")}</div>
        </article>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Lens 4: Head-to-Head Spot Comparator (A vs B with Z-Test!)
  // ---------------------------------------------------------------------------
  function renderCompareLens() {
    const hasA = Boolean(expState.compareA);
    const hasB = Boolean(expState.compareB);

    const matchupsHtml = COMPARE_MATCHUPS.map(
      (m) => `<button type="button" class="ex2-mini-pill" data-exp-cmp-matchup="${escapeHtml(m.id)}">${escapeHtml(m.label)}</button>`
    ).join("");

    const slotBarHtml = `
      <div class="ex2-cmp-header">
        <div class="ex2-cmp-slot ex2-cmp-slot--a">
          <span class="ex2-cmp-tag ex2-cmp-tag--a">PHƯƠNG ÁN A</span>
          <strong>${hasA ? escapeHtml(expState.compareA.label) : "Chưa ghim Phương án A"}</strong>
          <div class="ex2-cmp-slot-acts">
            <button type="button" class="ex2-mini-pill" data-exp-pin-compare="A">Ghim truy vấn hiện tại làm A</button>
            ${hasA ? `<button type="button" class="ex2-mini-pill" data-exp-load-compare="A">Nạp A vào bộ lọc</button>` : ""}
          </div>
        </div>
        <div class="ex2-cmp-vs" aria-hidden="true">VS</div>
        <div class="ex2-cmp-slot ex2-cmp-slot--b">
          <span class="ex2-cmp-tag ex2-cmp-tag--b">PHƯƠNG ÁN B</span>
          <strong>${hasB ? escapeHtml(expState.compareB.label) : "Chưa ghim Phương án B"}</strong>
          <div class="ex2-cmp-slot-acts">
            <button type="button" class="ex2-mini-pill" data-exp-pin-compare="B">Ghim truy vấn hiện tại làm B</button>
            ${hasB ? `<button type="button" class="ex2-mini-pill" data-exp-load-compare="B">Nạp B vào bộ lọc</button>` : ""}
          </div>
        </div>
      </div>
      <div class="ex2-cmp-matchups">
        <span class="ex2-ctrl-label">Kèo so sánh nhanh Mùa 19:</span>
        <div class="ex2-mini-pills">${matchupsHtml}</div>
      </div>
    `;

    if (!hasA || !hasB) {
      return `
        ${slotBarHtml}
        <div class="ex2-cmp-empty">
          <p><strong>Cách dùng So Sánh A vs B:</strong> Chọn 1 kèo nhanh bên trên, HOẶC thiết lập bộ lọc bên trái → nhấn <strong>Ghim làm A</strong> → đổi 1 tướng/trang bị/mốc tộc → nhấn <strong>Ghim làm B</strong> để kiểm định thống kê trực tiếp!</p>
        </div>
      `;
    }

    if (expState.compareLoading || !expState.compareResA || !expState.compareResB) {
      return `${slotBarHtml}<div class="stats-loading" role="status"><span class="stats-spinner" aria-hidden="true"></span><span>Đang so sánh Phương án A vs Phương án B…</span></div>`;
    }

    const rA = expState.compareResA;
    const rB = expState.compareResB;
    const sA = rA.summary || {};
    const sB = rB.summary || {};
    const zRes = computeSpotZTest(sA, sB);

    const kpiRows = [
      { lbl: "Số trận khớp", a: fmtNum(sA.games), b: fmtNum(sB.games), win: null },
      {
        lbl: "Hạng Trung Bình (thấp hơn tốt hơn)",
        a: `${fmtPlace(sA.avg_place)}${sA.ci95 != null ? ` ±${sA.ci95.toFixed(2)}` : ""}`,
        b: `${fmtPlace(sB.avg_place)}${sB.ci95 != null ? ` ±${sB.ci95.toFixed(2)}` : ""}`,
        win: sA.avg_place < sB.avg_place - 0.02 ? "A" : sB.avg_place < sA.avg_place - 0.02 ? "B" : null,
      },
      {
        lbl: "Tỉ lệ Top 4%",
        a: fmtPct(sA.top4_rate, 1),
        b: fmtPct(sB.top4_rate, 1),
        win: sA.top4_rate > sB.top4_rate + 0.5 ? "A" : sB.top4_rate > sA.top4_rate + 0.5 ? "B" : null,
      },
      {
        lbl: "Tỉ lệ Top 1%",
        a: fmtPct(sA.win_rate, 1),
        b: fmtPct(sB.win_rate, 1),
        win: sA.win_rate > sB.win_rate + 0.5 ? "A" : sB.win_rate > sA.win_rate + 0.5 ? "B" : null,
      },
      {
        lbl: "Độ biến động σ (thấp hơn ổn định hơn)",
        a: sA.std_dev != null ? sA.std_dev.toFixed(2) : "—",
        b: sB.std_dev != null ? sB.std_dev.toFixed(2) : "—",
        win: sA.std_dev != null && sB.std_dev != null ? (sA.std_dev < sB.std_dev - 0.05 ? "A" : sB.std_dev < sA.std_dev - 0.05 ? "B" : null) : null,
      },
    ];

    // Overlaid #1-#8 Placement Bars (A Teal vs B Gold)
    const pA = Array.isArray(sA.places) && sA.places.length === 8 ? sA.places : Array(8).fill(0);
    const pB = Array.isArray(sB.places) && sB.places.length === 8 ? sB.places : Array(8).fill(0);
    const tA = pA.reduce((x, y) => x + y, 0) || 1;
    const tB = pB.reduce((x, y) => x + y, 0) || 1;
    const maxP = Math.max(
      ...pA.map((v) => (v / tA) * 100),
      ...pB.map((v) => (v / tB) * 100),
      15
    );
    const dualHistHtml = `
      <div class="ex2-chart-card">
        <div class="ex2-chart-head">
          <span class="ex2-chart-title">Đối Chiếu Phân Bố Hạng #1 – #8</span>
          <span class="ex2-cmp-legend"><i class="ex2-leg-a"></i> A · <i class="ex2-leg-b"></i> B</span>
        </div>
        <div class="ex2-dual-hist">
          ${Array.from({ length: 8 }, (_, idx) => {
            const pctA = (pA[idx] / tA) * 100;
            const pctB = (pB[idx] / tB) * 100;
            const hA = Math.max(4, Math.round((pctA / maxP) * 100));
            const hB = Math.max(4, Math.round((pctB / maxP) * 100));
            return `
              <div class="ex2-dual-col" title="Hạng #${idx + 1} — A: ${pctA.toFixed(1)}% vs B: ${pctB.toFixed(1)}%">
                <div class="ex2-dual-bars">
                  <div class="ex2-dual-bar ex2-dual-bar--a" style="height:${hA}%"></div>
                  <div class="ex2-dual-bar ex2-dual-bar--b" style="height:${hB}%"></div>
                </div>
                <span class="ex2-hist-lbl">#${idx + 1}</span>
              </div>
            `;
          }).join("")}
        </div>
      </div>
    `;

    // Overlaid ELO Curve table
    const rkMapA = new Map((rA.rankCurve || []).map((r) => [r.id, r]));
    const rkMapB = new Map((rB.rankCurve || []).map((r) => [r.id, r]));
    const eloCompareHtml = `
      <div class="ex2-chart-card">
        <div class="ex2-chart-head">
          <span class="ex2-chart-title">So Sánh Theo Bậc Rank</span>
          <span class="ex2-chart-meta">Ai mạnh hơn ở Thách Đấu?</span>
        </div>
        <div class="ex2-elo-cmp-list">
          ${RANK_TIER_ORDER.map((rk) => {
            const ra = rkMapA.get(rk.id);
            const rb = rkMapB.get(rk.id);
            if (!ra && !rb) return "";
            const winA = ra && rb && ra.avg_place < rb.avg_place - 0.03;
            const winB = ra && rb && rb.avg_place < ra.avg_place - 0.03;
            return `
              <div class="ex2-elo-cmp-row num-tabular">
                <span class="ex2-elo-cmp-rk">${escapeHtml(rk.label)}</span>
                <span class="ex2-elo-cmp-v${winA ? " is-win-a" : ""}">${ra ? fmtPlace(ra.avg_place) : "—"}</span>
                <span class="ex2-elo-cmp-v${winB ? " is-win-b" : ""}">${rb ? fmtPlace(rb.avg_place) : "—"}</span>
              </div>
            `;
          }).join("")}
        </div>
      </div>
    `;

    return `
      ${slotBarHtml}
      <div class="ex2-verdict-banner ex2-verdict--${zRes.sig}">
        <strong>Kết luận kiểm định Z-Test:</strong> ${escapeHtml(zRes.text)}
      </div>
      <div class="ex2-cmp-table-wrap">
        <table class="stats-table" aria-label="Bảng so sánh chỉ số Phương án A và B">
          <thead>
            <tr>
              <th scope="col" class="stats-col-left">Chỉ số</th>
              <th scope="col">Phương án A · ${escapeHtml(expState.compareA.label)}</th>
              <th scope="col">Phương án B · ${escapeHtml(expState.compareB.label)}</th>
            </tr>
          </thead>
          <tbody>
            ${kpiRows
              .map(
                (kr) => `
                  <tr class="stats-row">
                    <td class="stats-col-left"><strong>${escapeHtml(kr.lbl)}</strong></td>
                    <td class="num-tabular${kr.win === "A" ? " ex2-cmp-win-a" : ""}">${escapeHtml(kr.a)}${kr.win === "A" ? " ✓" : ""}</td>
                    <td class="num-tabular${kr.win === "B" ? " ex2-cmp-win-b" : ""}">${escapeHtml(kr.b)}${kr.win === "B" ? " ✓" : ""}</td>
                  </tr>
                `
              )
              .join("")}
          </tbody>
        </table>
      </div>
      <div class="ex2-charts-row">${dualHistHtml}${eloCompareHtml}</div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Lens 5: Deep Data Table (Sticky Header + Pagination + 95% CI + Sparkbar!)
  // ---------------------------------------------------------------------------
  function getFilteredSortedTableRows() {
    const mode = expState.query.tableMode || "units";
    const raw = expState.bundle[mode] || [];
    const minG = expState.bundle.mode === "local_fallback" ? 0 : Number(expState.query.minGames || 0);
    const searchFold = foldSearch(expState.tabSearch);

    let list = raw.filter((r) => {
      if (minG > 0 && Number(r.games || 0) < minG) return false;
      if ((mode === "items" || mode === "unit_items") && expState.itemCategory !== "all" && r.category !== expState.itemCategory) {
        return false;
      }
      if ((mode === "units" || mode === "unit_tier") && expState.costFilter > 0) {
        if (expState.costFilter === 5 ? (r.cost || 1) < 5 : (r.cost || 1) !== expState.costFilter) return false;
      }
      if (searchFold) {
        const hay = foldSearch(`${r.name || ""} ${r.secondary_name || ""} ${r.sub_label || ""} ${r.id || ""}`);
        if (!hay.includes(searchFold)) return false;
      }
      return true;
    });

    const sortBy = expState.sortBy;
    const dir = expState.sortDir === "desc" ? -1 : 1;
    list = list.slice().sort((a, b) => {
      if (sortBy === "name") return String(a.name || "").localeCompare(String(b.name || ""), "vi") * dir;
      const va = Number(a[sortBy] ?? (sortBy === "worst_case" ? a.avg_place : 0));
      const vb = Number(b[sortBy] ?? (sortBy === "worst_case" ? b.avg_place : 0));
      if (va !== vb) return (va - vb) * dir;
      return Number(b.games || 0) - Number(a.games || 0);
    });
    return list;
  }

  function renderSortableTh(colKey, label, extraCls = "") {
    const isAct = expState.sortBy === colKey;
    const ariaSort = isAct ? (expState.sortDir === "asc" ? "ascending" : "descending") : "none";
    const arrow = isAct ? (expState.sortDir === "asc" ? "▲" : "▼") : "⇅";
    return `
      <th scope="col" class="stats-th-sortable${extraCls ? ` ${extraCls}` : ""}" data-exp-sort="${colKey}" aria-sort="${ariaSort}" tabindex="0" aria-label="Sắp xếp theo ${escapeHtml(label)}">
        ${escapeHtml(label)}<span class="stats-sort-arrow" aria-hidden="true">${arrow}</span>
      </th>
    `;
  }

  function renderTableLens() {
    const mode = expState.query.tableMode || "units";
    const q = expState.query;
    const rows = getFilteredSortedTableRows();
    const isFb = expState.bundle.mode === "local_fallback";
    const shown = rows.slice(0, expState.tableLimit);

    const modePills = TABLE_MODES.map(
      (m) =>
        `<button type="button" class="ex2-subtab-btn${mode === m.id ? " is-active" : ""}" data-exp-tmode="${m.id}" aria-pressed="${mode === m.id}">${escapeHtml(m.label)}</button>`
    ).join("");

    const extraFilterHtml =
      mode === "items" || mode === "unit_items"
        ? `<div class="ex2-mini-pills" role="group" aria-label="Lọc nhóm trang bị">${ITEM_CAT_FILTERS.map((c) => `<button type="button" class="ex2-mini-pill${expState.itemCategory === c.id ? " is-active" : ""}" data-exp-item-cat="${c.id}" aria-pressed="${expState.itemCategory === c.id}">${escapeHtml(c.label)}</button>`).join("")}</div>`
        : mode === "units" || mode === "unit_tier"
          ? `<div class="ex2-mini-pills" role="group" aria-label="Lọc giá tướng">${[
              { v: 0, l: "Tất cả" },
              { v: 1, l: "1v" },
              { v: 2, l: "2v" },
              { v: 3, l: "3v" },
              { v: 4, l: "4v" },
              { v: 5, l: "5+v" },
            ]
              .map((c) => `<button type="button" class="ex2-mini-pill${expState.costFilter === c.v ? " is-active" : ""}" data-exp-tcost="${c.v}" aria-pressed="${expState.costFilter === c.v}">${c.l}</button>`)
              .join("")}</div>`
          : "";

    const headCols = [];
    if (mode === "units") {
      headCols.push(renderSortableTh("name", "Tướng", "stats-col-left stats-col-sticky"), renderSortableTh("cost", "Giá", "stats-col-center"));
    } else if (mode === "unit_tier") {
      headCols.push(renderSortableTh("name", "Tướng · Cấp Sao", "stats-col-left stats-col-sticky"), renderSortableTh("star", "Sao", "stats-col-center"));
    } else if (mode === "items") {
      headCols.push(renderSortableTh("name", "Trang Bị", "stats-col-left stats-col-sticky"));
    } else if (mode === "traits") {
      headCols.push(renderSortableTh("name", "Tộc / Hệ", "stats-col-left stats-col-sticky"), renderSortableTh("min_units", "Mốc", "stats-col-center"));
    } else if (mode === "unit_items") {
      headCols.push(renderSortableTh("name", "Tướng × Trang Bị", "stats-col-left stats-col-sticky"));
    } else if (mode === "unit_builds") {
      headCols.push(renderSortableTh("name", "Tướng & Bộ 3 Đồ (BiS)", "stats-col-left stats-col-sticky"));
    } else {
      headCols.push(renderSortableTh("level", "Cấp Độ", "stats-col-left stats-col-sticky"));
    }

    headCols.push(
      renderSortableTh("avg_place", "Hạng TB"),
      renderSortableTh("worst_case", "Tệ nhất 95%"),
      renderSortableTh("delta", "Delta Δ"),
      renderSortableTh("top4_rate", "Top 4%"),
      renderSortableTh("win_rate", "Top 1%"),
      `<th scope="col">Phân bố</th>`,
      renderSortableTh("games", isFb ? "Số bài" : "Số trận"),
      `<th scope="col">Thao tác</th>`
    );

    const bodyHtml = shown
      .map((r) => {
        const metricsHtml = `
          <td class="num-tabular ${placeColorClass(r.avg_place)}"><strong>${fmtPlace(r.avg_place)}</strong>${r.ci95 != null ? `<div class="ex2-cell-sub">±${r.ci95.toFixed(2)}</div>` : ""}</td>
          <td class="num-tabular ${placeColorClass(r.worst_case)}">${fmtPlace(r.worst_case)}</td>
          <td class="num-tabular ${deltaColorClass(r.delta)}">${fmtDelta(r.delta)}</td>
          <td class="num-tabular ${top4ColorClass(r.top4_rate)}">${fmtPct(r.top4_rate, 1)}</td>
          <td class="num-tabular ${winColorClass(r.win_rate)}">${fmtPct(r.win_rate, 1)}</td>
          <td>${renderMiniSparkbar(r.places)}</td>
          <td class="num-tabular"><div class="stat-pick-cell"><span class="stat-pick-main">${fmtNum(r.games)}</span><span class="stat-pick-sub">${fmtPct(r.pick_rate, 1)}</span></div></td>
        `;

        if (mode === "units" || mode === "unit_tier") {
          const isInc = q.includeUnits.includes(r.id);
          const isEx = q.excludeUnits.includes(r.id);
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell">
                  <button type="button" class="exp-unit-avatar ${costClass(r.cost)}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem kỹ năng ${escapeHtml(r.name)}">
                    <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="30" height="30" loading="lazy" decoding="async" />
                  </button>
                  <div>
                    <strong>${escapeHtml(r.name)}</strong>
                    <div class="ex2-cell-sub">${escapeHtml(r.sub_label || "")}</div>
                  </div>
                </div>
              </td>
              <td class="stats-col-center num-tabular">${mode === "unit_tier" ? `<span class="ex2-star-badge ex2-star-badge--s${r.star}">${"★".repeat(r.star)}</span>` : `${r.cost}v`}</td>
              ${metricsHtml}
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn${isInc ? " is-active" : ""}" data-exp-row-add-unit="${escapeHtml(r.id)}" aria-label="Thêm lọc ${escapeHtml(r.name)}">${isInc ? "✓" : "+"}</button>
                  <button type="button" class="exp-action-btn ex2-btn--or" data-exp-row-or-unit="${escapeHtml(r.id)}" title="Thêm vào nhóm Hoặc (OR)" aria-label="Hoặc ${escapeHtml(r.name)}">∨</button>
                  <button type="button" class="exp-action-btn exp-action-btn--exclude${isEx ? " is-active" : ""}" data-exp-row-ex-unit="${escapeHtml(r.id)}" aria-label="Loại trừ ${escapeHtml(r.name)}">≠</button>
                </div>
              </td>
            </tr>
          `;
        }

        if (mode === "items") {
          const isInc = q.includeItems.includes(r.id);
          const isEx = q.excludeItems.includes(r.id);
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell" data-item-id="${escapeHtml(r.id)}">
                  <img class="exp-item-icon" src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" data-item-id="${escapeHtml(r.id)}" width="28" height="28" loading="lazy" decoding="async" />
                  <strong>${escapeHtml(r.name)}</strong>
                </div>
              </td>
              ${metricsHtml}
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn${isInc ? " is-active" : ""}" data-exp-row-add-item="${escapeHtml(r.id)}" aria-label="Thêm lọc ${escapeHtml(r.name)}">${isInc ? "✓" : "+"}</button>
                  <button type="button" class="exp-action-btn ex2-btn--or" data-exp-row-or-item="${escapeHtml(r.id)}" title="Thêm vào nhóm Hoặc (OR)" aria-label="Hoặc ${escapeHtml(r.name)}">∨</button>
                  <button type="button" class="exp-action-btn exp-action-btn--exclude${isEx ? " is-active" : ""}" data-exp-row-ex-item="${escapeHtml(r.id)}" aria-label="Loại trừ ${escapeHtml(r.name)}">≠</button>
                </div>
              </td>
            </tr>
          `;
        }

        if (mode === "traits") {
          const isInc = q.includeTraits.some((t) => t.trait_id === r.trait_id && t.tier_index === r.tier_index);
          const isEx = q.excludeTraits.some((t) => t.trait_id === r.trait_id && t.tier_index === r.tier_index);
          const tKey = `${r.trait_id}|${r.tier_index}`;
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell" data-trait-id="${escapeHtml(r.trait_id)}" data-trait-count="${r.min_units}" data-trait-bp="${r.min_units}">
                  <span class="trait-hex trait-hex--sm ${getTraitHexClass(r.style)}">
                    <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="14" height="14" loading="lazy" decoding="async" />
                  </span>
                  <strong>${escapeHtml(r.name)}</strong>
                </div>
              </td>
              <td class="stats-col-center num-tabular"><span class="trait-bp-num trait-bp-num--style-${Math.max(1, Math.min(5, Number(r.style) || 2))}">${r.min_units}</span></td>
              ${metricsHtml}
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn${isInc ? " is-active" : ""}" data-exp-row-add-trait="${escapeHtml(tKey)}" aria-label="Thêm lọc ${r.min_units} ${escapeHtml(r.name)}">${isInc ? "✓" : "+"}</button>
                  <button type="button" class="exp-action-btn exp-action-btn--exclude${isEx ? " is-active" : ""}" data-exp-row-ex-trait="${escapeHtml(tKey)}" aria-label="Loại trừ ${r.min_units} ${escapeHtml(r.name)}">≠</button>
                </div>
              </td>
            </tr>
          `;
        }

        if (mode === "unit_items") {
          const isInc = q.includeUnitItems.some((x) => x.unit_id === r.id && x.item_id === r.secondary_id);
          const isEx = q.excludeUnitItems.some((x) => x.unit_id === r.id && x.item_id === r.secondary_id);
          const uiKey = `${r.id}|${r.secondary_id}`;
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell">
                  <button type="button" class="exp-unit-avatar ${costClass(r.cost)}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem tướng ${escapeHtml(r.name)}">
                    <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="30" height="30" loading="lazy" decoding="async" />
                  </button>
                  <img class="exp-item-icon" src="${escapeHtml(r.secondary_icon_url)}" alt="${escapeHtml(r.secondary_name)}" data-item-id="${escapeHtml(r.secondary_id)}" width="26" height="26" loading="lazy" decoding="async" />
                  <div>
                    <strong>${escapeHtml(r.name)}</strong>
                    <div class="ex2-cell-sub" data-item-id="${escapeHtml(r.secondary_id)}">${escapeHtml(r.secondary_name)}</div>
                  </div>
                </div>
              </td>
              ${metricsHtml}
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn${isInc ? " is-active" : ""}" data-exp-row-add-ui="${escapeHtml(uiKey)}" aria-label="Thêm lọc ${escapeHtml(r.name)} cầm ${escapeHtml(r.secondary_name)}">${isInc ? "✓" : "+"}</button>
                  <button type="button" class="exp-action-btn exp-action-btn--exclude${isEx ? " is-active" : ""}" data-exp-row-ex-ui="${escapeHtml(uiKey)}" aria-label="Loại trừ ${escapeHtml(r.name)} cầm ${escapeHtml(r.secondary_name)}">≠</button>
                </div>
              </td>
            </tr>
          `;
        }

        if (mode === "unit_builds") {
          const iconsHtml = (r.build_item_objs || [])
            .map((bi) => `<img class="exp-item-icon" src="${escapeHtml(bi.icon_url)}" alt="${escapeHtml(bi.name)}" data-item-id="${escapeHtml(bi.id)}" width="24" height="24" loading="lazy" decoding="async" />`)
            .join("");
          const bKey = `${r.id}|${(r.build_items || []).join(",")}`;
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell">
                  <button type="button" class="exp-unit-avatar ${costClass(r.cost)}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem tướng ${escapeHtml(r.name)}">
                    <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="30" height="30" loading="lazy" decoding="async" />
                  </button>
                  <div>
                    <strong>${escapeHtml(r.name)}</strong>
                    <div class="exp-build-icons">${iconsHtml}</div>
                  </div>
                </div>
              </td>
              ${metricsHtml}
              <td>
                <button type="button" class="exp-action-btn" data-exp-row-add-build="${escapeHtml(bKey)}" aria-label="Áp dụng bộ 3 đồ cho ${escapeHtml(r.name)}">+ Bộ 3</button>
              </td>
            </tr>
          `;
        }

        const isActLv = q.levels.includes(r.level);
        return `
          <tr class="stats-row${isActLv ? " is-expanded" : ""}">
            <td class="stats-col-left stats-col-sticky"><strong>Cấp ${r.level}</strong></td>
            ${metricsHtml}
            <td>
              <button type="button" class="exp-action-btn${isActLv ? " is-active" : ""}" data-exp-pick-level="${r.level}" aria-label="Lọc cấp ${r.level}">${isActLv ? "✓ Đang lọc" : `+ Lv ${r.level}`}</button>
            </td>
          </tr>
        `;
      })
      .join("");

    const moreBtnHtml =
      rows.length > shown.length
        ? `<div class="ex2-load-more"><button type="button" class="ex2-tool-btn" data-exp-more-rows="1" aria-label="Tải thêm 50 dòng kết quả">Xem thêm (${shown.length} / ${rows.length} kết quả)</button></div>`
        : "";

    return `
      <div class="ex2-subtabs-bar" role="group" aria-label="Chọn bảng dữ liệu chi tiết">${modePills}</div>
      <div class="ex2-lens-toolbar">
        <input id="expTabSearchInput" type="search" class="stats-search-input" value="${escapeHtml(expState.tabSearch)}" placeholder="Tìm nhanh trong bảng…" aria-label="Tìm nhanh trong bảng dữ liệu" />
        ${extraFilterHtml}
        <span class="stats-results-count"><strong>${fmtNum(rows.length)}</strong> kết quả</span>
      </div>
      <div class="ex2-table-scroll">
        <table class="stats-table ex2-sticky-table" aria-label="Bảng dữ liệu Explorer theo ${escapeHtml(getTableModeMeta(mode).label)}">
          <thead><tr>${headCols.join("")}</tr></thead>
          <tbody>${bodyHtml || '<tr><td colspan="10" class="ex2-empty-cell">Không có dữ liệu phù hợp — thử hạ Mẫu tối thiểu về 10+ hoặc Tất cả.</td></tr>'}</tbody>
        </table>
      </div>
      ${moreBtnHtml}
    `;
  }

  // ---------------------------------------------------------------------------
  // Lens 6: Smart Role-Balanced 4x7 Board Lab (with Team Planner Code!)
  // ---------------------------------------------------------------------------
  function renderBoardsLens() {
    const board = expState.synthesizedBoard || synthesizeSmartBoard();
    expState.synthesizedBoard = board;
    const bridge = getBridge();

    const compLike = {
      name: board.compName,
      champions: board.champIds,
      star_targets: board.starTargets,
      star_levels: board.starLevels,
      core_items: Object.fromEntries(board.itemMap.entries()),
    };

    const hexBoardHtml =
      bridge && typeof bridge.renderStaticHexBoardHtml === "function"
        ? bridge.renderStaticHexBoardHtml(compLike, {
            stageData: { slots: board.slots, itemMap: board.itemMap },
            starLevels: board.starLevels,
            wrapClass: "exp-hex-wrap ex2-hex-board",
          })
        : `<div class="stats-loading" role="status"><span class="stats-spinner" aria-hidden="true"></span><span>Đang dựng bàn cờ 4×7…</span></div>`;

    const lvlPills = [6, 7, 8, 9, 10]
      .map(
        (n) =>
          `<button type="button" class="ex2-mini-pill${board.level === n ? " is-active" : ""}" data-exp-board-lvl="${n}" aria-pressed="${board.level === n}">Lv ${n}</button>`
      )
      .join("");

    const activeOnly = board.activeTraits.filter((t) => t.is_active);
    const inactiveOnly = board.activeTraits.filter((t) => !t.is_active).slice(0, 4);
    const traitsHtml = [
      ...activeOnly.map(
        (t) => `
          <div class="exp-chip ex2-trait-active" data-trait-id="${escapeHtml(t.id)}" data-trait-count="${t.count}" data-trait-bp="${t.active_bp}">
            <span class="trait-hex trait-hex--sm ${getTraitHexClass(t.style)}">
              <img src="${escapeHtml(t.icon_url)}" alt="${escapeHtml(t.name)}" width="14" height="14" loading="lazy" decoding="async" />
            </span>
            <span class="exp-chip-name"><strong>${t.count}</strong> ${escapeHtml(t.name)}</span>
          </div>
        `
      ),
      ...inactiveOnly.map(
        (t) => `
          <div class="exp-chip ex2-trait-inactive" data-trait-id="${escapeHtml(t.id)}" data-trait-count="${t.count}" data-trait-bp="0">
            <span class="trait-hex trait-hex--sm trait-hex--inactive">
              <img src="${escapeHtml(t.icon_url)}" alt="${escapeHtml(t.name)}" width="14" height="14" loading="lazy" decoding="async" />
            </span>
            <span class="exp-chip-name">${t.count}${t.next_bp ? `/${t.next_bp}` : ""} ${escapeHtml(t.name)}</span>
          </div>
        `
      ),
    ].join("");

    const compsHtml = board.matchingComps.length
      ? board.matchingComps
          .map((c) => {
            const compHref =
              bridge && typeof bridge.routeHref === "function"
                ? bridge.routeHref(`/comp/${c.id}`)
                : `/comp/${c.id}`;
            return `
              <a class="exp-comp-card" data-route="comp" href="${escapeHtml(compHref)}">
                <div>
                  <strong>${escapeHtml(c.name)}</strong>
                  <div class="exp-kpi-sub num-tabular">Top 4: ${fmtPct(c.top4_rate, 1)} · Top 1: ${fmtPct(c.win_rate, 1)}</div>
                </div>
                <span class="num-tabular ${placeColorClass(c.avg_placement)}">${fmtPlace(c.avg_placement)}</span>
              </a>
            `;
          })
          .join("")
      : `<div class="ex2-empty-hint">Tổ hợp Off-Meta hoàn toàn mới — chưa trùng bài mẫu trong Tier List. Nhấn <strong>Mở trong Builder</strong> để tinh chỉnh!</div>`;

    return `
      <div class="exp-board-grid">
        <div class="exp-board-main">
          <div class="exp-board-header">
            <div>
              <strong>${escapeHtml(board.compName)}</strong>
              <div class="exp-kpi-sub">Cân bằng tự động tuyến trước (hàng 1–2) &amp; chủ lực tuyến sau (hàng 4) theo dữ liệu cộng hưởng + cấp sao 3★</div>
            </div>
            <div class="ex2-board-actions">
              <div class="ex2-mini-pills" role="group" aria-label="Chọn cấp độ bàn cờ">${lvlPills}</div>
              <button type="button" class="ex2-tool-btn" data-exp-copy-teamcode="1" aria-label="Sao chép mã Team Planner ĐTCL">📋 Mã Team Planner</button>
              <button type="button" class="exp-board-cta" data-exp-open-builder="1" aria-label="Mở bàn cờ này trong Builder">Mở trong Builder →</button>
            </div>
          </div>
          ${hexBoardHtml}
        </div>
        <aside class="exp-board-side" aria-label="Tộc hệ kích hoạt và bài đấu liên quan">
          <div>
            <h3 class="exp-kpi-label">Tộc / Hệ Kích Hoạt (${activeOnly.length})</h3>
            <div class="exp-board-traits">${traitsHtml || '<span class="ex2-empty-hint">Chưa kích hoạt tộc/hệ</span>'}</div>
          </div>
          <div class="exp-board-comps">
            <h3 class="exp-kpi-label">Bài Đấu Tương Đồng Trong Tier List</h3>
            ${compsHtml}
          </div>
        </aside>
      </div>
    `;
  }

  function renderLensContent() {
    const slot = document.getElementById("expLensBodySlot");
    if (!slot) return;
    if (!expState.bundle.summary && expState.loading) {
      slot.innerHTML = `<div class="stats-loading" role="status"><span class="stats-spinner" aria-hidden="true"></span><span>Đang tổng hợp dữ liệu Explorer…</span></div>`;
      return;
    }
    const lens = expState.query.lens || "overview";
    if (lens === "overview") slot.innerHTML = renderOverviewLens();
    else if (lens === "stars") slot.innerHTML = renderStarsLens();
    else if (lens === "wincon") slot.innerHTML = renderWinconLens();
    else if (lens === "compare") slot.innerHTML = renderCompareLens();
    else if (lens === "table") slot.innerHTML = renderTableLens();
    else slot.innerHTML = renderBoardsLens();
  }

  // ---------------------------------------------------------------------------
  // Event Delegation & Keyboard Navigation
  // ---------------------------------------------------------------------------
  function handleSortToggle(key) {
    if (!key) return;
    if (expState.sortBy === key) {
      expState.sortDir = expState.sortDir === "asc" ? "desc" : "asc";
    } else {
      expState.sortBy = key;
      expState.sortDir = ["avg_place", "worst_case", "delta", "name", "level"].includes(key) ? "asc" : "desc";
    }
    renderLensContent();
  }

  function bindExplorerEvents(panel) {
    panel.addEventListener("input", (e) => {
      const target = e.target;
      if (target.id === "expSearchInput") {
        expState.searchText = target.value || "";
        expState.acOpen = true;
        expState.acFocusedIdx = 0;
        renderAutocompleteMenu();
        return;
      }
      if (target.id === "expPickerSearch") {
        expState.pickerSearch = target.value || "";
        const pos = target.selectionStart;
        renderVisualPicker();
        const fresh = document.getElementById("expPickerSearch");
        if (fresh) {
          fresh.focus();
          if (typeof pos === "number") fresh.setSelectionRange(pos, pos);
        }
        return;
      }
      if (target.id === "expChipItemSearch") {
        expState.chipItemSearch = target.value || "";
        const pos = target.selectionStart;
        renderChipsBar();
        const fresh = document.getElementById("expChipItemSearch");
        if (fresh) {
          fresh.focus();
          if (typeof pos === "number") fresh.setSelectionRange(pos, pos);
        }
        return;
      }
      if (target.id === "expTabSearchInput") {
        expState.tabSearch = target.value || "";
        expState.tableLimit = PAGE_SIZE;
        const pos = target.selectionStart;
        renderLensContent();
        const fresh = document.getElementById("expTabSearchInput");
        if (fresh) {
          fresh.focus();
          if (typeof pos === "number") fresh.setSelectionRange(pos, pos);
        }
        return;
      }
      if (target.id === "expStarSearch") {
        expState.starSearch = target.value || "";
        const pos = target.selectionStart;
        renderLensContent();
        const fresh = document.getElementById("expStarSearch");
        if (fresh) {
          fresh.focus();
          if (typeof pos === "number") fresh.setSelectionRange(pos, pos);
        }
      }
    });

    panel.addEventListener("focusin", (e) => {
      if (e.target.id === "expSearchInput") {
        expState.acOpen = true;
        renderAutocompleteMenu();
      }
    });

    panel.addEventListener("keydown", (e) => {
      const target = e.target;
      if (target.id === "expSearchInput") {
        if (e.key === "Escape") {
          expState.acOpen = false;
          renderAutocompleteMenu();
          return;
        }
        if (e.key === "ArrowDown") {
          e.preventDefault();
          if (!expState.acOpen) {
            expState.acOpen = true;
            renderAutocompleteMenu();
          }
          if (expState.acOptions.length) {
            expState.acFocusedIdx = (expState.acFocusedIdx + 1) % expState.acOptions.length;
            renderAutocompleteMenu();
          }
          return;
        }
        if (e.key === "ArrowUp") {
          e.preventDefault();
          if (expState.acOptions.length) {
            expState.acFocusedIdx = expState.acFocusedIdx <= 0 ? expState.acOptions.length - 1 : expState.acFocusedIdx - 1;
            renderAutocompleteMenu();
          }
          return;
        }
        if (e.key === "Enter" && expState.acOpen && expState.acOptions.length) {
          e.preventDefault();
          const idx = expState.acFocusedIdx >= 0 ? expState.acFocusedIdx : 0;
          applyAutocompleteOption(expState.acOptions[idx], e.shiftKey ? "exclude" : "include");
          return;
        }
      }

      const sortTh = target.closest?.("th[data-exp-sort]");
      if (sortTh && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault();
        handleSortToggle(sortTh.dataset.expSort);
        return;
      }

      const lensBtn = target.closest?.("[data-exp-lens]");
      if (lensBtn && (e.key === "ArrowRight" || e.key === "ArrowLeft")) {
        e.preventDefault();
        const cur = LENS_DEFS.findIndex((l) => l.id === lensBtn.dataset.expLens);
        if (cur >= 0) {
          const next = (cur + (e.key === "ArrowRight" ? 1 : -1) + LENS_DEFS.length) % LENS_DEFS.length;
          setLens(LENS_DEFS[next].id);
          const nextEl = panel.querySelector(`[data-exp-lens="${LENS_DEFS[next].id}"]`);
          if (nextEl) nextEl.focus();
        }
        return;
      }

      if (e.key === "Escape" && expState.activeChipPopoverUnit) {
        expState.activeChipPopoverUnit = "";
        renderChipsBar();
      }
    });

    panel.addEventListener("change", (e) => {
      const target = e.target;
      if (target.id === "expWorstCaseToggle") {
        expState.useWorstCaseSort = Boolean(target.checked);
        expState.sortBy = expState.useWorstCaseSort ? "worst_case" : "delta";
        expState.sortDir = "asc";
        renderLensContent();
        return;
      }
      if (target.matches("[data-exp-trait-tier]")) {
        updateTraitTier(target.dataset.expTraitTier, Number(target.value) || 0, target.dataset.expTraitExclude === "1");
        return;
      }
      if (target.id === "expCompUnitSelect") {
        expState.composerUnitId = target.value;
        return;
      }
      if (target.id === "expCompItemSelect") {
        expState.composerItemId = target.value;
      }
    });

    panel.addEventListener("click", (e) => {
      const target = e.target;

      // SPA route link
      const routeLink = target.closest("a[data-route]");
      if (routeLink && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey && e.button === 0) {
        const bridge = getBridge();
        if (bridge && typeof bridge.navigate === "function") {
          e.preventDefault();
          const urlObj = new URL(routeLink.href, window.location.origin);
          bridge.navigate(urlObj.pathname + urlObj.search);
          return;
        }
      }

      // Let global champion modal handler work
      if (target.closest("[data-open-champ-modal]")) return;

      // Mobile sidebar toggle
      if (target.closest("[data-exp-toggle-sidebar]")) {
        expState.sidebarCollapsedMobile = !expState.sidebarCollapsedMobile;
        const sb = document.getElementById("expSidebar");
        const btn = document.getElementById("expMobileFilterToggle");
        if (sb) sb.classList.toggle("is-mobile-open", !expState.sidebarCollapsedMobile);
        if (btn) btn.setAttribute("aria-expanded", String(!expState.sidebarCollapsedMobile));
        return;
      }

      // Top toolbar actions
      const pinCmp = target.closest("[data-exp-pin-compare]");
      if (pinCmp) {
        pinCurrentQueryAsCompareSlot(pinCmp.dataset.expPinCompare);
        return;
      }
      const loadCmp = target.closest("[data-exp-load-compare]");
      if (loadCmp) {
        const snap = loadCmp.dataset.expLoadCompare === "A" ? expState.compareA : expState.compareB;
        if (snap?.query) {
          expState.query = cloneQuery(snap.query);
          commitQueryChange();
        }
        return;
      }
      if (target.closest("[data-exp-save-query]")) {
        saveCurrentQueryBookmark();
        return;
      }
      if (target.closest("[data-exp-copy-link]")) {
        syncUrlFromQuery();
        const url = window.location.href;
        if (navigator.clipboard?.writeText) {
          navigator.clipboard.writeText(url).catch(() => {});
        }
        const bridge = getBridge();
        if (bridge?.showToast) bridge.showToast("Đã sao chép liên kết truy vấn Explorer!");
        return;
      }

      // Saved queries
      const loadSaved = target.closest("[data-exp-load-saved]");
      if (loadSaved) {
        expState.query = parseQueryFromUrl(loadSaved.dataset.expLoadSaved);
        commitQueryChange();
        return;
      }
      const delSaved = target.closest("[data-exp-del-saved]");
      if (delSaved) {
        expState.savedQueries = expState.savedQueries.filter((s) => s.id !== delSaved.dataset.expDelSaved);
        persistSavedQueries();
        renderSidebarSaved();
        return;
      }

      // Autocomplete picks
      const acPick = target.closest("[data-exp-ac-pick]");
      if (acPick) {
        e.preventDefault();
        e.stopPropagation();
        applyAutocompleteOption(expState.acOptions[Number(acPick.dataset.expAcPick)], acPick.dataset.expAcMode);
        return;
      }
      const acRow = target.closest("[data-exp-ac-idx]");
      if (acRow) {
        applyAutocompleteOption(expState.acOptions[Number(acRow.dataset.expAcIdx)], "include");
        return;
      }

      // Clear all
      if (target.closest("[data-exp-clear]")) {
        clearAllFilters();
        return;
      }

      // Sidebar Visual Picker controls
      const pTab = target.closest("[data-exp-picker-tab]");
      if (pTab) {
        expState.pickerTab = pTab.dataset.expPickerTab;
        expState.pickerSearch = "";
        if (expState.pickerTab === "traits" && expState.pickerOp === "or") expState.pickerOp = "include";
        renderVisualPicker();
        return;
      }
      const pOp = target.closest("[data-exp-picker-op]");
      if (pOp) {
        expState.pickerOp = pOp.dataset.expPickerOp;
        renderVisualPicker();
        return;
      }
      const pCost = target.closest("[data-exp-picker-cost]");
      if (pCost) {
        expState.pickerCost = Number(pCost.dataset.expPickerCost) || 0;
        renderVisualPicker();
        return;
      }
      const pIcat = target.closest("[data-exp-picker-icat]");
      if (pIcat) {
        expState.pickerItemCat = pIcat.dataset.expPickerIcat;
        renderVisualPicker();
        return;
      }
      const pickUnit = target.closest("[data-exp-pick-unit]");
      if (pickUnit) {
        const uid = pickUnit.dataset.expPickUnit;
        if (expState.pickerOp === "include" && expState.query.includeUnits.includes(uid)) removeUnitFilter(uid);
        else if (expState.pickerOp === "exclude" && expState.query.excludeUnits.includes(uid)) removeUnitFilter(uid);
        else addUnitFilter(uid, expState.pickerOp);
        return;
      }
      const pickTrait = target.closest("[data-exp-pick-trait]");
      if (pickTrait) {
        e.stopPropagation();
        const tid = pickTrait.dataset.expPickTrait;
        const isEx = expState.pickerOp === "exclude";
        if (!isEx && expState.query.includeTraits.some((t) => t.trait_id === tid)) removeTraitFilter(tid);
        else if (isEx && expState.query.excludeTraits.some((t) => t.trait_id === tid)) removeTraitFilter(tid);
        else addTraitFilter(tid, 0, isEx);
        return;
      }
      const pickItem = target.closest("[data-exp-pick-item]");
      if (pickItem) {
        const iid = pickItem.dataset.expPickItem;
        if (expState.pickerOp === "include" && expState.query.includeItems.includes(iid)) removeItemFilter(iid);
        else if (expState.pickerOp === "exclude" && expState.query.excludeItems.includes(iid)) removeItemFilter(iid);
        else addItemFilter(iid, expState.pickerOp);
        return;
      }
      const pickLvl = target.closest("[data-exp-pick-level]");
      if (pickLvl) {
        toggleLevelFilter(Number(pickLvl.dataset.expPickLevel), expState.pickerOp === "exclude");
        return;
      }
      const toggleExLv = target.closest("[data-exp-toggle-ex-lv]");
      if (toggleExLv) {
        toggleLevelFilter(Number(toggleExLv.dataset.expToggleExLv), true);
        return;
      }
      if (target.closest("[data-exp-clear-levels]")) {
        resetPresetFlag();
        expState.query.levels = [];
        commitQueryChange();
        return;
      }

      // Pair composer inside sidebar
      if (target.closest("[data-exp-comp-toggle-mode]")) {
        expState.composerExclude = !expState.composerExclude;
        renderVisualPicker();
        return;
      }
      if (target.closest("[data-exp-comp-submit]")) {
        if (expState.composerUnitId && expState.composerItemId) {
          addUnitItemFilter(expState.composerUnitId, expState.composerItemId, expState.composerExclude);
        } else {
          const bridge = getBridge();
          if (bridge?.showToast) bridge.showToast("Vui lòng chọn cả Tướng và Trang Bị.");
        }
        return;
      }

      // Cohort controls
      const rkBtn = target.closest("[data-exp-rank]");
      if (rkBtn) {
        expState.query.rank = rkBtn.dataset.expRank;
        expState.compareResA = null;
        expState.compareResB = null;
        commitQueryChange();
        return;
      }
      const qBtn = target.closest("[data-exp-queue]");
      if (qBtn) {
        expState.query.queue = qBtn.dataset.expQueue;
        expState.compareResA = null;
        expState.compareResB = null;
        commitQueryChange();
        return;
      }
      const dBtn = target.closest("[data-exp-days]");
      if (dBtn) {
        expState.query.days = Number(dBtn.dataset.expDays) || 2;
        expState.compareResA = null;
        expState.compareResB = null;
        commitQueryChange();
        return;
      }
      const plBtn = target.closest("[data-exp-set-placement]");
      if (plBtn) {
        expState.query.placement = plBtn.dataset.expSetPlacement || "";
        commitQueryChange();
        return;
      }
      const mgBtn = target.closest("[data-exp-mingames]");
      if (mgBtn) {
        expState.query.minGames = Number(mgBtn.dataset.expMingames) || 0;
        syncUrlFromQuery();
        renderCohortSidebar();
        renderLensContent();
        return;
      }

      // Presets
      const presetBtn = target.closest("[data-exp-preset]");
      if (presetBtn) {
        applyPreset(presetBtn.dataset.expPreset);
        return;
      }

      // Chip actions
      const tU = target.closest("[data-exp-toggle-unit]");
      if (tU) { toggleUnitFilterMode(tU.dataset.expToggleUnit); return; }
      const rU = target.closest("[data-exp-remove-unit]");
      if (rU) { removeUnitFilter(rU.dataset.expRemoveUnit); return; }
      const rmOrU = target.closest("[data-exp-rm-or-u]");
      if (rmOrU) {
        const [gi, uid] = rmOrU.dataset.expRmOrU.split("|");
        removeUnitFromOrGroup(Number(gi), uid);
        return;
      }
      const rmOrUG = target.closest("[data-exp-rm-or-ugrp]");
      if (rmOrUG) { removeOrUnitGroup(Number(rmOrUG.dataset.expRmOrUgrp)); return; }
      const rmOrIG = target.closest("[data-exp-rm-or-igrp]");
      if (rmOrIG) { removeOrItemGroup(Number(rmOrIG.dataset.expRmOrIgrp)); return; }

      const openChipIt = target.closest("[data-exp-open-chip-item]");
      if (openChipIt) {
        const uid = openChipIt.dataset.expOpenChipItem;
        expState.activeChipPopoverUnit = expState.activeChipPopoverUnit === uid ? "" : uid;
        expState.chipItemSearch = "";
        renderChipsBar();
        const inp = document.getElementById("expChipItemSearch");
        if (inp) inp.focus();
        return;
      }
      if (target.closest("[data-exp-close-chip-pop]")) {
        expState.activeChipPopoverUnit = "";
        renderChipsBar();
        return;
      }
      const pairPick = target.closest("[data-exp-pair-unit]");
      if (pairPick) {
        expState.activeChipPopoverUnit = "";
        addUnitItemFilter(pairPick.dataset.expPairUnit, pairPick.dataset.expPairItem, false);
        return;
      }

      const tI = target.closest("[data-exp-toggle-item]");
      if (tI) { toggleItemFilterMode(tI.dataset.expToggleItem); return; }
      const rI = target.closest("[data-exp-remove-item]");
      if (rI) { removeItemFilter(rI.dataset.expRemoveItem); return; }

      const tUI = target.closest("[data-exp-toggle-ui]");
      if (tUI) {
        const [u, i] = tUI.dataset.expToggleUi.split("|");
        toggleUnitItemFilterMode(u, i);
        return;
      }
      const rUI = target.closest("[data-exp-remove-ui]");
      if (rUI) {
        const [u, i] = rUI.dataset.expRemoveUi.split("|");
        removeUnitItemFilter(u, i);
        return;
      }

      const tTr = target.closest("[data-exp-toggle-trait]");
      if (tTr) { toggleTraitFilterMode(tTr.dataset.expToggleTrait); return; }
      const rTr = target.closest("[data-exp-remove-trait]");
      if (rTr) { removeTraitFilter(rTr.dataset.expRemoveTrait); return; }

      // Lens switching & Deep table controls
      const lensBtn = target.closest("[data-exp-lens]");
      if (lensBtn) {
        setLens(lensBtn.dataset.expLens);
        return;
      }
      const jumpTable = target.closest("[data-exp-jump-table]");
      if (jumpTable) {
        expState.query.lens = "table";
        setTableMode(jumpTable.dataset.expJumpTable);
        renderLensTabs();
        return;
      }
      const tMode = target.closest("[data-exp-tmode]");
      if (tMode) {
        setTableMode(tMode.dataset.expTmode);
        return;
      }
      const sortBtn = target.closest("[data-exp-sort]");
      if (sortBtn) {
        handleSortToggle(sortBtn.dataset.expSort);
        return;
      }
      const iCatBtn = target.closest("[data-exp-item-cat]");
      if (iCatBtn) {
        expState.itemCategory = iCatBtn.dataset.expItemCat;
        expState.tableLimit = PAGE_SIZE;
        renderLensContent();
        return;
      }
      const tCostBtn = target.closest("[data-exp-tcost]");
      if (tCostBtn) {
        expState.costFilter = Number(tCostBtn.dataset.expTcost) || 0;
        expState.tableLimit = PAGE_SIZE;
        renderLensContent();
        return;
      }
      if (target.closest("[data-exp-more-rows]")) {
        expState.tableLimit += PAGE_SIZE;
        renderLensContent();
        return;
      }

      // Overview sub-toggles
      const ovU = target.closest("[data-exp-ov-umode]");
      if (ovU) {
        expState.overviewUnitMode = ovU.dataset.expOvUmode;
        renderLensContent();
        return;
      }
      const ovI = target.closest("[data-exp-ov-icat]");
      if (ovI) {
        expState.overviewItemCat = ovI.dataset.expOvIcat;
        renderLensContent();
        return;
      }

      // Star Matrix controls
      const stCost = target.closest("[data-exp-star-cost]");
      if (stCost) {
        expState.starCostFilter = Number(stCost.dataset.expStarCost) || 0;
        renderLensContent();
        return;
      }
      const stSort = target.closest("[data-exp-star-sort]");
      if (stSort) {
        expState.starSortBy = stSort.dataset.expStarSort;
        renderLensContent();
        return;
      }

      // Win-Condition mode switch
      const wcMode = target.closest("[data-exp-wincon-mode]");
      if (wcMode) {
        expState.winconMode = wcMode.dataset.expWinconMode;
        expState.winconCacheKey = "";
        runWinconDiff();
        return;
      }

      // Compare matchup preset
      const cmpM = target.closest("[data-exp-cmp-matchup]");
      if (cmpM) {
        applyCompareMatchup(cmpM.dataset.expCmpMatchup);
        return;
      }

      // Row drill-down buttons
      const rAddU = target.closest("[data-exp-row-add-unit]");
      if (rAddU) { addUnitFilter(rAddU.dataset.expRowAddUnit, "include"); return; }
      const rOrU = target.closest("[data-exp-row-or-unit]");
      if (rOrU) { addUnitFilter(rOrU.dataset.expRowOrUnit, "or"); return; }
      const rExU = target.closest("[data-exp-row-ex-unit]");
      if (rExU) { addUnitFilter(rExU.dataset.expRowExUnit, "exclude"); return; }

      const rAddI = target.closest("[data-exp-row-add-item]");
      if (rAddI) { addItemFilter(rAddI.dataset.expRowAddItem, "include"); return; }
      const rOrI = target.closest("[data-exp-row-or-item]");
      if (rOrI) { addItemFilter(rOrI.dataset.expRowOrItem, "or"); return; }
      const rExI = target.closest("[data-exp-row-ex-item]");
      if (rExI) { addItemFilter(rExI.dataset.expRowExItem, "exclude"); return; }

      const rAddT = target.closest("[data-exp-row-add-trait]");
      if (rAddT) {
        const [tid, tIdx] = rAddT.dataset.expRowAddTrait.split("|");
        addTraitFilter(tid, Number(tIdx) || 0, false);
        return;
      }
      const rExT = target.closest("[data-exp-row-ex-trait]");
      if (rExT) {
        const [tid, tIdx] = rExT.dataset.expRowExTrait.split("|");
        addTraitFilter(tid, Number(tIdx) || 0, true);
        return;
      }

      const rAddUI = target.closest("[data-exp-row-add-ui]");
      if (rAddUI) {
        const [u, i] = rAddUI.dataset.expRowAddUi.split("|");
        addUnitItemFilter(u, i, false);
        return;
      }
      const rExUI = target.closest("[data-exp-row-ex-ui]");
      if (rExUI) {
        const [u, i] = rExUI.dataset.expRowExUi.split("|");
        addUnitItemFilter(u, i, true);
        return;
      }

      const rAddB = target.closest("[data-exp-row-add-build]");
      if (rAddB) {
        const [u, itemsCsv] = rAddB.dataset.expRowAddBuild.split("|");
        const items = String(itemsCsv || "").split(",").filter(Boolean);
        resetPresetFlag();
        for (const iid of items) {
          if (!expState.query.includeUnitItems.some((x) => x.unit_id === u && x.item_id === iid)) {
            expState.query.includeUnitItems.push({ unit_id: u, item_id: iid });
          }
        }
        commitQueryChange();
        return;
      }

      // Board Lab controls
      const bLvl = target.closest("[data-exp-board-lvl]");
      if (bLvl) {
        expState.boardTargetLevel = Number(bLvl.dataset.expBoardLvl) || 8;
        expState.synthesizedBoard = synthesizeSmartBoard();
        renderLensContent();
        return;
      }

      const cpBtn = target.closest("[data-exp-copy-teamcode]");
      if (cpBtn) {
        const bridge = getBridge();
        const board = expState.synthesizedBoard || synthesizeSmartBoard();
        if (bridge && typeof bridge.buildTeamPlannerCode === "function" && typeof bridge.copyTeamPlannerCode === "function") {
          const code = bridge.buildTeamPlannerCode(board.champIds);
          bridge.copyTeamPlannerCode(code, board.compName, cpBtn);
        }
        return;
      }

      if (target.closest("[data-exp-open-builder]")) {
        const bridge = getBridge();
        const board = expState.synthesizedBoard || synthesizeSmartBoard();
        if (bridge && typeof bridge.openBoardInBuilder === "function") {
          const cat = getCatalog();
          const emblems = expState.query.includeItems.filter((iid) => {
            const it = findItem(cat, iid);
            return it && (it.category === "emblem" || /_Emblem$/i.test(it.id));
          });
          bridge.openBoardInBuilder({
            units: board.builderUnits,
            compName: board.compName,
            level: board.level,
            emblems,
          });
        }
        return;
      }

      if (target.closest("[data-trait-id]")) {
        e.stopPropagation();
      }
    });

    document.addEventListener("click", (e) => {
      if (expState.acOpen && !e.target.closest?.(".exp-autocomplete-wrap")) {
        expState.acOpen = false;
        renderAutocompleteMenu();
      }
      if (
        expState.activeChipPopoverUnit &&
        !e.target.closest?.(".exp-chip-popover") &&
        !e.target.closest?.("[data-exp-open-chip-item]")
      ) {
        expState.activeChipPopoverUnit = "";
        renderChipsBar();
      }
    });
  }

  // ---------------------------------------------------------------------------
  // Lifecycle Hooks
  // ---------------------------------------------------------------------------
  function activateExplorer(searchStr) {
    const incomingSearch = typeof searchStr === "string" ? searchStr : window.location.search || "";
    if (
      expState.mounted &&
      expState.lastParsedSearch === incomingSearch &&
      expState.lastResult &&
      !expState.errorMsg &&
      expState.renderedCatalogReady === expState.catalogReady
    ) {
      return;
    }

    if (!expState.mounted) {
      loadSavedQueries();
      if (!mountExplorerShell()) return;
    }
    if (expState.lastParsedSearch !== incomingSearch) {
      expState.query = parseQueryFromUrl(incomingSearch);
      expState.lastParsedSearch = incomingSearch;
      const tMeta = getTableModeMeta(expState.query.tableMode);
      expState.sortBy = expState.useWorstCaseSort ? "worst_case" : tMeta.defaultSort;
      expState.sortDir = tMeta.defaultDir;
      expState.boardTargetLevel = expState.query.levels[0] || null;
    }

    expState.renderedCatalogReady = expState.catalogReady;
    renderSidebarAll();
    renderLensTabs();
    executeExplorerQuery();
  }

  function checkAndActivate(detail = null) {
    const bridge = getBridge();
    const activeRoute = detail?.route || (bridge && typeof bridge.getActiveRoute === "function" ? bridge.getActiveRoute() : "");
    if (activeRoute !== "explorer") return;
    activateExplorer(typeof detail?.search === "string" ? detail.search : window.location.search);
  }

  window.addEventListener("tft:catalog-ready", () => {
    expState.catalogReady = true;
    const bridge = getBridge();
    if (bridge && typeof bridge.getActiveRoute === "function" && bridge.getActiveRoute() === "explorer") {
      expState.lastParsedSearch = null;
      activateExplorer(window.location.search || "");
    }
  });

  window.addEventListener("tft:route-change", (ev) => {
    checkAndActivate(ev?.detail || null);
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => checkAndActivate());
  } else {
    checkAndActivate();
  }
})();
