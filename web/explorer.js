(() => {
  "use strict";

  const LIVE_EXPLORER_API_BASE = "https://api-hc.metatft.com/tft-explorer-api";
  const LIVE_CACHE_TTL_MS = 5 * 60 * 1000;
  const BASELINE_AVG = 4.5;
  const BOARD_ROWS = 4;
  const BOARD_COLS = 7;
  const BOARD_SIZE = BOARD_ROWS * BOARD_COLS;

  const RANK_OPTIONS = [
    {
      id: "diamond_plus",
      label: "Kim Cương+",
      apiParam: "DIAMOND,MASTER,GRANDMASTER,CHALLENGER",
    },
    {
      id: "emerald_plus",
      label: "Lục Bảo+",
      apiParam: "EMERALD,DIAMOND,MASTER,GRANDMASTER,CHALLENGER",
    },
    {
      id: "gm_plus",
      label: "Đại Cao Thủ+",
      apiParam: "GRANDMASTER,CHALLENGER",
    },
  ];

  const DAYS_OPTIONS = [
    { value: 2, label: "2 ngày" },
    { value: 7, label: "7 ngày" },
  ];

  const MIN_GAMES_OPTIONS = [
    { value: 0, label: "Tất cả" },
    { value: 10, label: "10+" },
    { value: 50, label: "50+" },
    { value: 100, label: "100+" },
  ];

  const TAB_DEFS = [
    { id: "units", label: "Tướng", defaultSort: "delta", defaultDir: "asc" },
    { id: "items", label: "Trang Bị", defaultSort: "delta", defaultDir: "asc" },
    { id: "traits", label: "Tộc / Hệ", defaultSort: "delta", defaultDir: "asc" },
    { id: "unit_items", label: "Tướng + Đồ", defaultSort: "delta", defaultDir: "asc" },
    { id: "unit_builds", label: "Bộ 3 Trang Bị", defaultSort: "delta", defaultDir: "asc" },
    { id: "level", label: "Cấp Độ", defaultSort: "level", defaultDir: "asc" },
    { id: "boards", label: "Đội hình & Xếp bài", defaultSort: "delta", defaultDir: "asc" },
  ];

  const ITEM_CAT_FILTERS = [
    { id: "all", label: "Tất cả" },
    { id: "craftable", label: "Trang Bị Lớn" },
    { id: "artifact", label: "Tạo Tác" },
    { id: "emblem", label: "Ấn Tộc/Hệ" },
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

  const TRAIT_STYLE_LABEL = {
    1: "Đồng",
    2: "Bạc",
    3: "Vàng",
    4: "Kim Cương",
    5: "Độc Nhất",
  };

  // Curated Set 19 Off-Meta Preset definitions (IDs resolved dynamically from live catalog)
  const PRESET_SPECS = [
    {
      id: "reroll-vesi-jax",
      label: "🔥 Reroll Vệ Sĩ Jax",
      desc: "Jax + Vệ Sĩ mốc 4",
      units: [{ id: "DA_Jax19", name: "Jax" }],
      traits: [{ id: "DA_Bodyguard19", name: "Vệ Sĩ", minUnits: 4, tierIndex: 2 }],
    },
    {
      id: "an-ngoai-dao-pyke",
      label: "⚡ Ấn Ngoại Đạo + Pyke",
      desc: "Ấn Ngoại Đạo + Pyke",
      units: [{ id: "DA_Pyke19", name: "Pyke" }],
      items: [{ id: "DA_Renegade19_Emblem", name: "Ấn Ngoại Đạo" }],
    },
    {
      id: "fast9-tf",
      label: "💎 Fast 9 Twisted Fate",
      desc: "Cấp 9 + Twisted Fate",
      units: [{ id: "DA_TwistedFate19", name: "Twisted Fate" }],
      level: 9,
    },
    {
      id: "offmeta-draven-ahri",
      label: "🧪 Off-Meta Draven + Ahri",
      desc: "Draven + Ahri",
      units: [
        { id: "DA_Draven19", name: "Draven" },
        { id: "DA_19_Ahri", name: "Ahri" },
      ],
    },
    {
      id: "exodia-7-vang",
      label: "🎸 Exodia 7 Vàng",
      desc: "Sona + Rakan",
      units: [
        { id: "DA_Sona19", name: "Sona" },
        { id: "DA_Rakan19", name: "Rakan" },
      ],
    },
    {
      id: "khang-meta-no-ksante",
      label: "🛡️ Kháng Meta (≠ K'Sante)",
      desc: "Loại K'Sante + Cấp 8",
      excludeUnits: [{ id: "DA_KSante19", name: "K'Sante" }],
      level: 8,
    },
  ];

  // Runtime state
  const expState = {
    mounted: false,
    catalogReady: false,
    lastParsedSearch: null,
    activeAbort: null,
    requestSeq: 0,
    loading: false,
    errorMsg: "",
    dataset: null,
    datasetPromise: null,
    cohortTotals: new Map(), // key: `${rank}|${days}` -> total_games
    liveCache: new Map(), // key -> { ts, payload }
    lastResult: null,
    lastUnitsRows: [], // Cached conditional units rows for Board Synthesizer
    lastUnitItemsRows: [], // Cached conditional unit_items rows for Board Synthesizer

    // Query filters
    query: createDefaultQuery(),

    // UI sub-state
    searchText: "",
    searchKind: "all", // "all" | "unit" | "trait" | "item"
    acOpen: false,
    acFocusedIdx: -1,
    acOptions: [],
    composerMode: null, // null | "unit_item" | "level" | { type: "chip_item", unitId }
    composerUnitId: "",
    composerItemId: "",
    composerExclude: false,
    composerSearch: "",
    tabSearch: "",
    itemCategory: "all",
    sortBy: "delta",
    sortDir: "asc",
    boardTargetLevel: null,
    activePresetId: null,
    synthesizedBoard: null,
  };

  function createDefaultQuery() {
    return {
      rank: "diamond_plus",
      days: 2,
      minGames: 0,
      tab: "units",
      includeUnits: [],
      excludeUnits: [],
      includeItems: [],
      excludeItems: [],
      includeUnitItems: [], // [{ unit_id, item_id }]
      excludeUnitItems: [], // [{ unit_id, item_id }]
      includeTraits: [], // [{ trait_id, tier_index }] (0 = any tier)
      excludeTraits: [], // [{ trait_id, tier_index }]
      level: null,
    };
  }

  // ---------------------------------------------------------------------------
  // Bridge & Catalog Helpers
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
      .replace(/[đĐ]/g, "d")
      .toLowerCase()
      .trim();
  }

  function resolveAssetUrl(path) {
    const raw = String(path || "").trim();
    if (!raw) return "";
    const bridge = getBridge();
    if (bridge && typeof bridge.resolveAssetUrl === "function") {
      return bridge.resolveAssetUrl(raw);
    }
    const base = bridge && typeof bridge.getAppBase === "function" ? bridge.getAppBase() : "/";
    if (raw.startsWith("http://") || raw.startsWith("https://")) return raw;
    const clean = raw.replace(/^\/+/, "");
    return `${base}${clean}`;
  }

  function resolveDataUrl(filename) {
    const bridge = getBridge();
    if (bridge && typeof bridge.resolveDataUrl === "function") {
      return bridge.resolveDataUrl(filename);
    }
    const base = bridge && typeof bridge.getAppBase === "function" ? bridge.getAppBase() : "/";
    return `${base}data/${filename}`;
  }

  function getCatalog() {
    const bridge = getBridge();
    const st = bridge && typeof bridge.getState === "function" ? bridge.getState() : null;
    const champions = Array.isArray(st?.champions) ? st.champions : [];
    const traits = Array.isArray(st?.traits) ? st.traits : [];
    const items = Array.isArray(st?.items) ? st.items : [];
    const comps = Array.isArray(st?.comps) ? st.comps : [];
    const augments = Array.isArray(st?.augments) ? st.augments : [];

    const champById = new Map();
    const champByFold = new Map();
    for (const c of champions) {
      if (!c || !c.id) continue;
      champById.set(c.id, c);
      champById.set(c.id.toLowerCase(), c);
      for (const nm of [c.name_vi, c.name, c.name_en]) {
        if (nm) champByFold.set(foldSearch(nm), c);
      }
    }

    const traitById = new Map();
    const traitByFold = new Map();
    for (const t of traits) {
      if (!t || !t.id) continue;
      traitById.set(t.id, t);
      traitById.set(t.id.toLowerCase(), t);
      for (const nm of [t.name_vi, t.name, t.name_en]) {
        if (nm) traitByFold.set(foldSearch(nm), t);
      }
    }

    const itemById = new Map();
    const itemByFold = new Map();
    for (const it of items) {
      if (!it || !it.id) continue;
      itemById.set(it.id, it);
      itemById.set(it.id.toLowerCase(), it);
      for (const nm of [it.name_vi, it.name, it.name_en]) {
        if (nm) itemByFold.set(foldSearch(nm), it);
      }
    }

    return {
      champions,
      traits,
      items,
      comps,
      augments,
      champById,
      champByFold,
      traitById,
      traitByFold,
      itemById,
      itemByFold,
      patch: st?.patch || "19.2",
    };
  }

  function findChamp(cat, idOrName) {
    if (!idOrName) return null;
    const raw = String(idOrName).trim();
    return cat.champById.get(raw) || cat.champById.get(raw.toLowerCase()) || cat.champByFold.get(foldSearch(raw)) || null;
  }

  function findTrait(cat, idOrName) {
    if (!idOrName) return null;
    const raw = String(idOrName).trim();
    return cat.traitById.get(raw) || cat.traitById.get(raw.toLowerCase()) || cat.traitByFold.get(foldSearch(raw)) || null;
  }

  function findItem(cat, idOrName) {
    if (!idOrName) return null;
    const raw = String(idOrName).trim();
    return cat.itemById.get(raw) || cat.itemById.get(raw.toLowerCase()) || cat.itemByFold.get(foldSearch(raw)) || null;
  }

  function costClass(cost) {
    const n = Number(cost) || 1;
    const clamped = Math.max(1, Math.min(7, Math.round(n)));
    return `cost-${clamped}`;
  }

  function getChampName(champ, fallbackId = "") {
    if (!champ) return fallbackId;
    return champ.name_vi || champ.name || champ.name_en || champ.id || fallbackId;
  }

  function getTraitName(trait, fallbackId = "") {
    if (!trait) return fallbackId;
    return trait.name_vi || trait.name || trait.name_en || trait.id || fallbackId;
  }

  function getItemName(item, fallbackId = "") {
    if (!item) return fallbackId;
    return item.name_vi || item.name || item.name_en || item.id || fallbackId;
  }

  function getChampIcon(champ, idFallback = "") {
    const raw = champ?.icon_url || (idFallback ? `/static/assets/champions/${idFallback}.webp` : "");
    return resolveAssetUrl(raw);
  }

  function getItemIcon(item, idFallback = "") {
    const raw = item?.icon_url || (idFallback ? `/static/assets/items/${idFallback}.webp` : "");
    return resolveAssetUrl(raw);
  }

  function getTraitIcon(trait, idFallback = "") {
    const raw = trait?.icon_url || (idFallback ? `/static/assets/traits/${idFallback}.webp` : "");
    return resolveAssetUrl(raw);
  }

  function getTraitTiers(trait) {
    if (!trait) return [];
    const effects = Array.isArray(trait.effects) ? trait.effects : [];
    const bps = Array.isArray(trait.breakpoints) ? trait.breakpoints : [];
    const styles = trait.breakpoint_styles || {};
    const tiers = [];

    if (effects.length >= bps.length && effects.length > 0) {
      effects.forEach((ef, idx) => {
        const tierIndex = idx + 1;
        const minUnits = Number(ef?.min_units || bps[idx] || tierIndex);
        const style = Number(ef?.style || styles[String(minUnits)] || (trait.is_unique ? 5 : Math.min(4, tierIndex)));
        const duplicateCount = effects.slice(0, idx).filter((prev) => Number(prev?.min_units) === minUnits).length;
        const label =
          duplicateCount > 0
            ? `Mốc ${minUnits} (${TRAIT_STYLE_LABEL[style] || `Bậc ${tierIndex}`})`
            : `Mốc ${minUnits}`;
        tiers.push({ tier_index: tierIndex, min_units: minUnits, style, label });
      });
    } else if (bps.length > 0) {
      bps.forEach((bp, idx) => {
        const tierIndex = idx + 1;
        const minUnits = Number(bp);
        const style = Number(styles[String(minUnits)] || (trait.is_unique ? 5 : Math.min(4, tierIndex)));
        tiers.push({ tier_index: tierIndex, min_units: minUnits, style, label: `Mốc ${minUnits}` });
      });
    } else {
      tiers.push({
        tier_index: 1,
        min_units: 1,
        style: trait.is_unique ? 5 : 1,
        label: "Mốc 1",
      });
    }
    return tiers;
  }

  function resolveTraitTierMeta(trait, tierIndex) {
    const tiers = getTraitTiers(trait);
    const tIdx = Number(tierIndex) || 0;
    if (tIdx <= 0) {
      return {
        tier_index: 0,
        min_units: tiers[0]?.min_units || 1,
        style: trait?.is_unique ? 5 : 2,
        label: "Bất kỳ",
      };
    }
    const found = tiers.find((t) => t.tier_index === tIdx);
    if (found) return found;
    const last = tiers[tiers.length - 1];
    const extraStyle = tIdx >= 4 ? 4 : 3;
    return {
      tier_index: tIdx,
      min_units: last ? last.min_units : tIdx,
      style: trait?.is_unique ? 5 : extraStyle,
      label: last ? `Mốc ${last.min_units}+ (Bậc ${tIdx})` : `Bậc ${tIdx}`,
    };
  }

  function parseTraitKey(rawKey) {
    const s = String(rawKey || "").trim();
    const m = s.match(/^(.+)_(\d+)$/);
    if (m) {
      return { trait_id: m[1], tier_index: Number(m[2]) || 1 };
    }
    return { trait_id: s, tier_index: 1 };
  }

  function getTraitHexClass(style) {
    return TRAIT_STYLE_CLASS[Number(style)] || "trait-hex--silver";
  }

  // ---------------------------------------------------------------------------
  // Formatting & WCAG Metric Scales (matching #82 & #84)
  // ---------------------------------------------------------------------------
  function fmtNum(n) {
    const v = Number(n);
    if (!Number.isFinite(v)) return "—";
    return Math.round(v).toLocaleString("vi-VN");
  }

  function fmtPlace(n) {
    const v = Number(n);
    if (!Number.isFinite(v)) return "—";
    return v.toFixed(2);
  }

  function fmtDelta(n) {
    const v = Number(n);
    if (!Number.isFinite(v)) return "—";
    const sign = v > 0.004 ? "+" : "";
    return `${sign}${v.toFixed(2)}`;
  }

  function fmtPct(n, digits = 1) {
    const v = Number(n);
    if (!Number.isFinite(v)) return "—";
    return `${v.toFixed(digits)}%`;
  }

  function normalizePct(val) {
    const v = Number(val);
    if (!Number.isFinite(v)) return 0;
    return v;
  }

  function placeColorClass(avg) {
    const v = Number(avg);
    if (!Number.isFinite(v)) return "stat-place--b";
    if (v <= 3.8) return "stat-place--s";
    if (v <= 4.25) return "stat-place--a";
    if (v <= 4.6) return "stat-place--b";
    if (v <= 4.95) return "stat-place--c";
    return "stat-place--d";
  }

  function deltaColorClass(delta) {
    const v = Number(delta);
    if (!Number.isFinite(v)) return "stat-delta--flat";
    if (v <= -0.4) return "stat-delta--great";
    if (v <= -0.1) return "stat-delta--good";
    if (v < 0.1) return "stat-delta--flat";
    if (v < 0.35) return "stat-delta--warn";
    return "stat-delta--bad";
  }

  function top4ColorClass(pct) {
    const v = Number(pct);
    if (!Number.isFinite(v)) return "stat-top4--mid";
    if (v >= 58) return "stat-top4--high";
    if (v >= 46) return "stat-top4--mid";
    return "stat-top4--low";
  }

  function winColorClass(pct) {
    const v = Number(pct);
    if (!Number.isFinite(v)) return "";
    if (v >= 18) return "stat-win--high";
    if (v >= 13) return "stat-win--mid";
    return "";
  }

  function getRankMeta(rankId) {
    return RANK_OPTIONS.find((r) => r.id === rankId) || RANK_OPTIONS[0];
  }

  function getTabMeta(tabId) {
    return TAB_DEFS.find((t) => t.id === tabId) || TAB_DEFS[0];
  }

  function countActiveFilters(q = expState.query) {
    return (
      q.includeUnits.length +
      q.excludeUnits.length +
      q.includeItems.length +
      q.excludeItems.length +
      q.includeUnitItems.length +
      q.excludeUnitItems.length +
      q.includeTraits.length +
      q.excludeTraits.length +
      (q.level ? 1 : 0)
    );
  }

  function isUnfiltered(q = expState.query) {
    return countActiveFilters(q) === 0;
  }

  function classifyMetaStatus(summary, q, mode) {
    if (isUnfiltered(q)) {
      return {
        label: "Toàn bộ Meta",
        cls: "exp-meta-badge--meta",
        note: "Dữ liệu chuẩn toàn máy chủ",
      };
    }
    const games = Number(summary?.games || 0);
    const avg = Number(summary?.avg_place || BASELINE_AVG);
    const pickPct = Number(summary?.pick_rate || 0);
    if (mode === "local_fallback") {
      if (avg <= 4.35) {
        return {
          label: "Off-Meta Triển Vọng",
          cls: "exp-meta-badge--hidden-op",
          note: "Ước tính từ dữ liệu nội bộ",
        };
      }
      return {
        label: "Off-Meta Thử Nghiệm",
        cls: "exp-meta-badge--offmeta",
        note: "Ước tính từ dữ liệu nội bộ",
      };
    }
    if (games === 0) {
      return {
        label: "Cẩn Trọng · Chưa có mẫu",
        cls: "exp-meta-badge--caution",
        note: "Tổ hợp quá hiếm ở khung lọc hiện tại",
      };
    }
    if (games >= 15 && avg <= 4.3 && pickPct < 2.5) {
      return {
        label: "Hidden OP · Off-Meta Mạnh",
        cls: "exp-meta-badge--hidden-op",
        note: "Tỉ lệ chọn thấp nhưng thứ hạng vượt trội",
      };
    }
    if (pickPct >= 2.5 && avg <= 4.48) {
      return {
        label: "Meta Chủ Lực",
        cls: "exp-meta-badge--meta",
        note: "Phổ biến và ổn định trong xếp hạng",
      };
    }
    if (avg >= 4.75) {
      return {
        label: "Cẩn Trọng",
        cls: "exp-meta-badge--caution",
        note: "Hạng trung bình thấp — nên đổi mảnh/khung",
      };
    }
    return {
      label: "Off-Meta Thử Nghiệm",
      cls: "exp-meta-badge--offmeta",
      note: "Tổ hợp linh hoạt theo thế trận",
    };
  }

  function getSampleConfidence(games, mode) {
    if (mode === "local_fallback") {
      return { cls: "exp-confidence-dot--mid", text: "Ước tính cục bộ" };
    }
    const g = Number(games || 0);
    if (g >= 200) return { cls: "exp-confidence-dot--high", text: "Độ tin cậy cao" };
    if (g >= 20) return { cls: "exp-confidence-dot--mid", text: "Mẫu trung bình" };
    return { cls: "exp-confidence-dot--low", text: "Mẫu ít (<20)" };
  }

  // ---------------------------------------------------------------------------
  // URL Query Serialization & Parsing
  // ---------------------------------------------------------------------------
  function splitParamTokens(params, key) {
    const out = [];
    for (const raw of params.getAll(key)) {
      for (const part of String(raw || "").split(",")) {
        const clean = part.trim();
        if (clean) out.push(clean);
      }
    }
    return out;
  }

  function parseTraitParamToken(token, cat) {
    const parts = String(token || "").split(":");
    const rawId = parts[0]?.trim();
    if (!rawId) return null;
    const trait = findTrait(cat, rawId);
    const traitId = trait ? trait.id : rawId;
    if (parts.length < 2 || !parts[1]) {
      return { trait_id: traitId, tier_index: 0 };
    }
    const num = Number(parts[1]);
    if (!Number.isFinite(num) || num <= 0) {
      return { trait_id: traitId, tier_index: 0 };
    }
    const tiers = getTraitTiers(trait);
    if (num >= 1 && num <= Math.max(tiers.length, 6)) {
      // Direct tier_index (standard contract from /traits & Explorer URL)
      if (num <= tiers.length) {
        return { trait_id: traitId, tier_index: Math.round(num) };
      }
      const byBp = tiers.find((t) => t.min_units === Math.round(num));
      if (byBp) return { trait_id: traitId, tier_index: byBp.tier_index };
      return { trait_id: traitId, tier_index: Math.round(num) };
    }
    const byBp = tiers.find((t) => t.min_units === Math.round(num));
    return { trait_id: traitId, tier_index: byBp ? byBp.tier_index : 0 };
  }

  function parseUnitItemToken(token, cat) {
    const raw = String(token || "").trim();
    if (!raw) return null;
    let uRaw = "";
    let iRaw = "";
    if (raw.includes(":")) {
      const idx = raw.indexOf(":");
      uRaw = raw.slice(0, idx);
      iRaw = raw.slice(idx + 1);
    } else if (raw.includes("~")) {
      const idx = raw.indexOf("~");
      uRaw = raw.slice(0, idx);
      iRaw = raw.slice(idx + 1);
    } else if (raw.includes("&")) {
      const idx = raw.indexOf("&");
      uRaw = raw.slice(0, idx);
      iRaw = raw.slice(idx + 1);
    }
    if (!uRaw || !iRaw) return null;
    const ch = findChamp(cat, uRaw);
    const it = findItem(cat, iRaw);
    return {
      unit_id: ch ? ch.id : uRaw.trim(),
      item_id: it ? it.id : iRaw.trim(),
    };
  }

  function parseQueryFromUrl(searchStr) {
    const cat = getCatalog();
    const params = new URLSearchParams(searchStr || "");
    const next = createDefaultQuery();

    const rank = params.get("rank");
    if (rank && RANK_OPTIONS.some((r) => r.id === rank)) next.rank = rank;

    const days = Number(params.get("days"));
    if (days === 2 || days === 7) next.days = days;

    const mg = Number(params.get("mg"));
    if ([0, 10, 50, 100].includes(mg)) next.minGames = mg;

    const tab = params.get("tab");
    if (tab && TAB_DEFS.some((t) => t.id === tab)) next.tab = tab;

    const lvl = Number(params.get("lvl"));
    if (Number.isInteger(lvl) && lvl >= 4 && lvl <= 10) next.level = lvl;

    const seenU = new Set();
    for (const tok of splitParamTokens(params, "u")) {
      const baseId = tok.split(":")[0];
      const ch = findChamp(cat, baseId);
      const id = ch ? ch.id : baseId;
      if (id && !seenU.has(id)) {
        seenU.add(id);
        next.includeUnits.push(id);
      }
    }

    const seenExU = new Set();
    for (const tok of splitParamTokens(params, "exu")) {
      const baseId = tok.split(":")[0];
      const ch = findChamp(cat, baseId);
      const id = ch ? ch.id : baseId;
      if (id && !seenExU.has(id) && !seenU.has(id)) {
        seenExU.add(id);
        next.excludeUnits.push(id);
      }
    }

    const seenI = new Set();
    for (const tok of splitParamTokens(params, "i")) {
      const it = findItem(cat, tok);
      const id = it ? it.id : tok;
      if (id && !seenI.has(id)) {
        seenI.add(id);
        next.includeItems.push(id);
      }
    }

    const seenExI = new Set();
    for (const tok of splitParamTokens(params, "exi")) {
      const it = findItem(cat, tok);
      const id = it ? it.id : tok;
      if (id && !seenExI.has(id) && !seenI.has(id)) {
        seenExI.add(id);
        next.excludeItems.push(id);
      }
    }

    const seenT = new Set();
    for (const tok of splitParamTokens(params, "t")) {
      const parsed = parseTraitParamToken(tok, cat);
      if (parsed && !seenT.has(parsed.trait_id)) {
        seenT.add(parsed.trait_id);
        next.includeTraits.push(parsed);
      }
    }

    const seenExT = new Set();
    for (const tok of splitParamTokens(params, "ext")) {
      const parsed = parseTraitParamToken(tok, cat);
      if (parsed && !seenExT.has(parsed.trait_id)) {
        seenExT.add(parsed.trait_id);
        next.excludeTraits.push(parsed);
      }
    }

    const seenUI = new Set();
    for (const tok of splitParamTokens(params, "ui")) {
      const parsed = parseUnitItemToken(tok, cat);
      if (parsed) {
        const key = `${parsed.unit_id}:${parsed.item_id}`;
        if (!seenUI.has(key)) {
          seenUI.add(key);
          next.includeUnitItems.push(parsed);
        }
      }
    }

    const seenExUI = new Set();
    for (const tok of splitParamTokens(params, "exui")) {
      const parsed = parseUnitItemToken(tok, cat);
      if (parsed) {
        const key = `${parsed.unit_id}:${parsed.item_id}`;
        if (!seenExUI.has(key) && !seenUI.has(key)) {
          seenExUI.add(key);
          next.excludeUnitItems.push(parsed);
        }
      }
    }

    return next;
  }

  function serializeQueryToSearch(q = expState.query) {
    const params = new URLSearchParams();
    if (q.includeUnits.length) params.set("u", q.includeUnits.join(","));
    if (q.excludeUnits.length) params.set("exu", q.excludeUnits.join(","));
    if (q.includeTraits.length) {
      params.set(
        "t",
        q.includeTraits.map((t) => (t.tier_index > 0 ? `${t.trait_id}:${t.tier_index}` : t.trait_id)).join(",")
      );
    }
    if (q.excludeTraits.length) {
      params.set(
        "ext",
        q.excludeTraits.map((t) => (t.tier_index > 0 ? `${t.trait_id}:${t.tier_index}` : t.trait_id)).join(",")
      );
    }
    if (q.includeItems.length) params.set("i", q.includeItems.join(","));
    if (q.excludeItems.length) params.set("exi", q.excludeItems.join(","));
    if (q.includeUnitItems.length) {
      params.set("ui", q.includeUnitItems.map((x) => `${x.unit_id}:${x.item_id}`).join(","));
    }
    if (q.excludeUnitItems.length) {
      params.set("exui", q.excludeUnitItems.map((x) => `${x.unit_id}:${x.item_id}`).join(","));
    }
    if (q.level) params.set("lvl", String(q.level));
    if (q.rank && q.rank !== "diamond_plus") params.set("rank", q.rank);
    if (q.days && q.days !== 2) params.set("days", String(q.days));
    if (q.minGames && q.minGames > 0) params.set("mg", String(q.minGames));
    if (q.tab && q.tab !== "units") params.set("tab", q.tab);

    const qs = params.toString();
    return qs ? `?${qs}` : "";
  }

  function syncUrlFromQuery() {
    const bridge = getBridge();
    if (!bridge || bridge.getActiveRoute() !== "explorer") return;
    const nextSearch = serializeQueryToSearch(expState.query);
    expState.lastParsedSearch = nextSearch;
    if (window.location.search !== nextSearch) {
      const nextUrl = `${window.location.pathname}${nextSearch}${window.location.hash || ""}`;
      try {
        window.history.replaceState(window.history.state, "", nextUrl);
      } catch (_err) {
        // Ignore history restrictions in sandboxed iframes
      }
    }
  }

  // ---------------------------------------------------------------------------
  // Baseline Dataset & Dual-Mode Query Engine
  // ---------------------------------------------------------------------------
  function ensureDatasetLoaded() {
    if (expState.dataset) return Promise.resolve(expState.dataset);
    if (expState.datasetPromise) return expState.datasetPromise;

    const url = resolveDataUrl("explorer_dataset.json");
    expState.datasetPromise = fetch(url, { cache: "default" })
      .then((res) => (res.ok ? res.json() : null))
      .then((json) => {
        if (json && typeof json === "object") {
          expState.dataset = json;
          const tg = Number(json.total_games || json.summary?.games || 0);
          if (tg > 0) {
            expState.cohortTotals.set(`${json.rank || "diamond_plus"}|${json.days || 2}`, tg);
          }
        }
        return expState.dataset;
      })
      .catch(() => null);

    return expState.datasetPromise;
  }

  function buildCanonicalCacheKey(q, apiTab) {
    const payload = {
      rank: q.rank,
      days: q.days,
      tab: apiTab,
      iu: [...q.includeUnits].sort(),
      eu: [...q.excludeUnits].sort(),
      ii: [...q.includeItems].sort(),
      ei: [...q.excludeItems].sort(),
      iui: q.includeUnitItems.map((x) => `${x.unit_id}&${x.item_id}`).sort(),
      eui: q.excludeUnitItems.map((x) => `${x.unit_id}&${x.item_id}`).sort(),
      it: q.includeTraits.map((x) => `${x.trait_id}_${x.tier_index}`).sort(),
      et: q.excludeTraits.map((x) => `${x.trait_id}_${x.tier_index}`).sort(),
      lvl: q.level || null,
    };
    return JSON.stringify(payload);
  }

  function extractBaselineTabResult(dataset, apiTab) {
    if (!dataset) return null;
    const rawRows =
      (dataset.tabs && Array.isArray(dataset.tabs[apiTab]) && dataset.tabs[apiTab]) ||
      (Array.isArray(dataset[apiTab]) && dataset[apiTab]) ||
      null;
    if (!rawRows) return null;

    const cat = getCatalog();
    const totalGames = Number(dataset.total_games || dataset.summary?.games || 0);
    const baselineAvg = Number(dataset.baseline_avg || dataset.summary?.avg_place || BASELINE_AVG);
    const places = Array.isArray(dataset.summary?.places)
      ? dataset.summary.places
      : Array.isArray(dataset.places)
        ? dataset.places
        : Array(8).fill(Math.round(totalGames / 8));
    const summary = {
      games: Number(dataset.summary?.games || totalGames),
      pick_rate: 100,
      avg_place: Number(dataset.summary?.avg_place || baselineAvg),
      delta: 0,
      top4_rate: Number(dataset.summary?.top4_rate ?? 50),
      win_rate: Number(dataset.summary?.win_rate ?? 12.5),
      places,
      avg_level: dataset.summary?.avg_level ?? null,
    };

    const rows = rawRows
      .map((row) => enrichBackendRow(row, apiTab, summary, cat))
      .filter(Boolean);

    return {
      mode: dataset.mode || "live",
      patch: dataset.patch || cat.patch || "19.2",
      rank: dataset.rank || "diamond_plus",
      rank_label: dataset.rank_label || getRankMeta(dataset.rank || "diamond_plus").label,
      days: Number(dataset.days || 2),
      total_games: totalGames,
      baseline_avg: baselineAvg,
      summary,
      tab: apiTab,
      rows,
    };
  }

  function enrichBackendRow(row, apiTab, summary, cat) {
    if (!row || typeof row !== "object") return null;
    const games = Number(row.games ?? row.total_games ?? 0);
    const avgPlace = Number(row.avg_place ?? row.avg_placement ?? BASELINE_AVG);
    const sumAvg = Number(summary?.avg_place ?? BASELINE_AVG);
    const delta = Number.isFinite(Number(row.delta)) ? Number(row.delta) : avgPlace - sumAvg;
    const top4 = normalizePct(row.top4_rate ?? row.top4_percentage ?? 50);
    const win = normalizePct(row.win_rate ?? row.win_percentage ?? 12.5);
    let pickRate = Number(row.pick_rate);
    if (!Number.isFinite(pickRate)) {
      const denom = Number(summary?.games || 0);
      pickRate = denom > 0 ? (games / denom) * 100 : 0;
    }
    const places = Array.isArray(row.places)
      ? row.places
      : Array.isArray(row.placement_count)
        ? row.placement_count
        : [];

    if (apiTab === "units") {
      const id = row.id || row.unit_id || row.units || "";
      if (!id) return null;
      const ch = findChamp(cat, id);
      const canonId = ch ? ch.id : id;
      return {
        id: canonId,
        name: getChampName(ch, row.name || canonId),
        cost: Number(ch?.cost ?? row.cost ?? 1),
        traits: Array.isArray(ch?.traits) ? ch.traits : [],
        trait_names: Array.isArray(ch?.trait_names) ? ch.trait_names : [],
        sub_label: row.sub_label || (Array.isArray(ch?.trait_names) ? ch.trait_names.join(" · ") : ""),
        icon_url: getChampIcon(ch, canonId) || resolveAssetUrl(row.icon_url),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        places,
      };
    }

    if (apiTab === "items") {
      const id = row.id || row.item_id || row.items || "";
      if (!id) return null;
      const it = findItem(cat, id);
      const canonId = it ? it.id : id;
      return {
        id: canonId,
        name: getItemName(it, row.name || canonId),
        category: String(it?.category || row.category || "craftable").toLowerCase(),
        sub_label: row.sub_label || "",
        icon_url: getItemIcon(it, canonId) || resolveAssetUrl(row.icon_url),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        places,
      };
    }

    if (apiTab === "traits") {
      const rawId = row.trait_id || row.secondary_id || row.id || row.traits || "";
      if (!rawId) return null;
      let traitId = row.trait_id || row.secondary_id || rawId;
      let tierIndex = Number(row.tier_index || 0);
      if (!row.trait_id && !row.secondary_id && /_\d+$/.test(rawId)) {
        const parsed = parseTraitKey(rawId);
        traitId = parsed.trait_id;
        if (!tierIndex) tierIndex = parsed.tier_index;
      }
      const tr = findTrait(cat, traitId);
      const canonId = tr ? tr.id : traitId;
      const tierMeta = resolveTraitTierMeta(tr, tierIndex || 1);
      return {
        id: canonId,
        key: `${canonId}_${tierMeta.tier_index}`,
        trait_id: canonId,
        tier_index: tierMeta.tier_index,
        min_units: Number(row.min_units || tierMeta.min_units),
        style: Number(row.style || tierMeta.style),
        name: getTraitName(tr, row.name || canonId),
        sub_label: tierMeta.label,
        icon_url: getTraitIcon(tr, canonId) || resolveAssetUrl(row.icon_url),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        places,
      };
    }

    if (apiTab === "unit_items") {
      let unitId = row.id || row.unit_id || "";
      let itemId = row.secondary_id || row.item_id || "";
      if ((!unitId || !itemId) && typeof row.unit_items === "string" && row.unit_items.includes("&")) {
        const parts = row.unit_items.split("&");
        unitId = parts[0];
        itemId = parts[1];
      }
      if (!unitId || !itemId) return null;
      const ch = findChamp(cat, unitId);
      const it = findItem(cat, itemId);
      const cId = ch ? ch.id : unitId;
      const iId = it ? it.id : itemId;
      return {
        id: cId,
        secondary_id: iId,
        name: getChampName(ch, row.name || cId),
        secondary_name: getItemName(it, row.sub_label || iId),
        sub_label: getItemName(it, row.sub_label || iId),
        cost: Number(ch?.cost ?? row.cost ?? 1),
        icon_url: getChampIcon(ch, cId) || resolveAssetUrl(row.icon_url),
        secondary_icon_url: getItemIcon(it, iId) || resolveAssetUrl(row.secondary_icon_url),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        places,
      };
    }

    if (apiTab === "unit_builds") {
      let unitId = row.id || row.unit_id || "";
      let buildItems = Array.isArray(row.build_items) ? row.build_items : [];
      if ((!unitId || !buildItems.length) && typeof row.unit_builds === "string" && row.unit_builds.includes("&")) {
        const [uPart, itemsPart] = row.unit_builds.split("&");
        unitId = uPart;
        buildItems = String(itemsPart || "")
          .split("|")
          .map((x) => x.trim())
          .filter(Boolean);
      }
      if (!unitId || !buildItems.length) return null;
      const ch = findChamp(cat, unitId);
      const cId = ch ? ch.id : unitId;
      const normItems = buildItems.map((iid) => {
        const it = findItem(cat, iid);
        const canonI = it ? it.id : iid;
        return {
          id: canonI,
          name: getItemName(it, canonI),
          icon_url: getItemIcon(it, canonI),
        };
      });
      return {
        id: cId,
        name: getChampName(ch, row.name || cId),
        cost: Number(ch?.cost ?? row.cost ?? 1),
        icon_url: getChampIcon(ch, cId) || resolveAssetUrl(row.icon_url),
        build_items: normItems.map((x) => x.id),
        build_item_objs: normItems,
        sub_label: normItems.map((x) => x.name).join(" + "),
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        places,
      };
    }

    if (apiTab === "level") {
      const lvlNum = Number(row.id ?? row.level ?? 0);
      if (!Number.isFinite(lvlNum) || lvlNum <= 0) return null;
      return {
        id: String(lvlNum),
        level: lvlNum,
        name: `Cấp ${lvlNum}`,
        sub_label: row.sub_label || "",
        games,
        pick_rate: pickRate,
        avg_place: avgPlace,
        delta,
        top4_rate: top4,
        win_rate: win,
        places,
      };
    }

    return null;
  }

  async function queryFastApiExplorer(q, apiTab, signal) {
    const bridge = getBridge();
    const apiBase = bridge && typeof bridge.getApiBase === "function" ? String(bridge.getApiBase() || "") : "";
    const staticMode = bridge && typeof bridge.isStaticMode === "function" ? Boolean(bridge.isStaticMode()) : false;
    if (staticMode && !apiBase) return null;

    const endpoint = `${apiBase.replace(/\/+$/, "")}/api/explorer/query`;
    const body = {
      rank: q.rank,
      days: q.days,
      include_units: q.includeUnits,
      exclude_units: q.excludeUnits,
      include_items: q.includeItems,
      exclude_items: q.excludeItems,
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
      level: q.level,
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
    const data = await res.json();
    if (!data || !data.summary || !Array.isArray(data.rows)) return null;

    const cat = getCatalog();
    const summary = {
      games: Number(data.summary.games || 0),
      pick_rate: Number(data.summary.pick_rate ?? 0),
      avg_place: Number(data.summary.avg_place ?? BASELINE_AVG),
      delta: Number(data.summary.delta ?? (Number(data.summary.avg_place ?? BASELINE_AVG) - BASELINE_AVG)),
      top4_rate: normalizePct(data.summary.top4_rate ?? 50),
      win_rate: normalizePct(data.summary.win_rate ?? 12.5),
      places: Array.isArray(data.summary.places) ? data.summary.places : [],
      avg_level: data.summary.avg_level ?? null,
    };

    const rows = data.rows
      .map((r) => enrichBackendRow(r, apiTab, summary, cat))
      .filter(Boolean);

    return {
      mode: data.mode || "live",
      patch: data.patch || cat.patch || "19.2",
      rank: data.rank || q.rank,
      rank_label: data.rank_label || getRankMeta(q.rank).label,
      days: Number(data.days || q.days),
      total_games: Number(data.total_games || summary.games),
      baseline_avg: Number(data.baseline_avg || BASELINE_AVG),
      summary,
      tab: apiTab,
      rows,
    };
  }

  function buildLiveExplorerParams(q, cat) {
    const params = new URLSearchParams();
    const rankMeta = getRankMeta(q.rank);
    params.append("queue", "1100");
    params.append("patch", "current");
    params.append("days", String(q.days));
    params.append("rank", rankMeta.apiParam);

    for (const uid of q.includeUnits) params.append("unit", uid);
    for (const uid of q.excludeUnits) params.append("unit", `!${uid}`);
    for (const iid of q.includeItems) params.append("item", iid);
    for (const iid of q.excludeItems) params.append("item", `!${iid}`);
    for (const pair of q.includeUnitItems) {
      params.append("unit_item", `${pair.unit_id}&${pair.item_id}`);
    }
    for (const pair of q.excludeUnitItems) {
      params.append("unit_item", `!${pair.unit_id}&${pair.item_id}`);
    }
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
        for (const t of tiers) {
          params.append("trait", `!${trFilter.trait_id}_${t.tier_index}`);
        }
      }
    }
    if (q.level) {
      params.append("level", String(q.level));
    }
    return params;
  }

  async function queryLiveExplorerDirect(q, apiTab, signal) {
    const cat = getCatalog();
    const rankMeta = getRankMeta(q.rank);
    const params = buildLiveExplorerParams(q, cat);
    const qs = params.toString();

    const cohortKey = `${q.rank}|${q.days}`;
    const fetches = [
      fetch(`${LIVE_EXPLORER_API_BASE}/total?${qs}`, { signal }),
      fetch(`${LIVE_EXPLORER_API_BASE}/${apiTab}?${qs}`, { signal }),
    ];

    const needCohortTotal = !isUnfiltered(q) && !expState.cohortTotals.has(cohortKey);
    if (needCohortTotal) {
      const baseQs = new URLSearchParams({
        queue: "1100",
        patch: "current",
        days: String(q.days),
        rank: rankMeta.apiParam,
      }).toString();
      fetches.push(fetch(`${LIVE_EXPLORER_API_BASE}/total?${baseQs}`, { signal }));
    }

    const responses = await Promise.all(fetches);
    if (!responses[0].ok || !responses[1].ok) return null;

    const totalJson = await responses[0].json();
    const tabJson = await responses[1].json();
    if (needCohortTotal && responses[2]?.ok) {
      try {
        const baseTot = await responses[2].json();
        const bGames = Number(Array.isArray(baseTot) ? baseTot[0]?.total_games : baseTot?.total_games);
        if (bGames > 0) expState.cohortTotals.set(cohortKey, bGames);
      } catch (_err) {
        // Non-fatal
      }
    }

    const totRow = Array.isArray(totalJson) ? totalJson[0] || {} : totalJson || {};
    const games = Number(totRow.total_games || 0);
    if (isUnfiltered(q) && games > 0) {
      expState.cohortTotals.set(cohortKey, games);
    }

    const cohortTotalGames = expState.cohortTotals.get(cohortKey) || games;
    const avgPlace = games > 0 ? Number(totRow.avg_placement ?? BASELINE_AVG) : BASELINE_AVG;
    const top4Rate = games > 0 ? Number(totRow.top4_percentage ?? 50) : 0;
    const winRate = games > 0 ? Number(totRow.win_percentage ?? 12.5) : 0;
    const places = Array.isArray(totRow.placement_count) ? totRow.placement_count : Array(8).fill(0);
    const pickRate = cohortTotalGames > 0 ? (games / cohortTotalGames) * 100 : isUnfiltered(q) ? 100 : 0;

    const summary = {
      games,
      pick_rate: pickRate,
      avg_place: avgPlace,
      delta: games > 0 ? avgPlace - BASELINE_AVG : 0,
      top4_rate: top4Rate,
      win_rate: winRate,
      places,
      avg_level: null,
    };

    const rawList = Array.isArray(tabJson) ? tabJson : [];
    const rows = rawList
      .filter((r) => r && r[apiTab] != null && String(r[apiTab]).trim() !== "")
      .map((r) => enrichBackendRow(r, apiTab, summary, cat))
      .filter(Boolean);

    if (apiTab === "level" && rows.length && games > 0) {
      const weighted = rows.reduce((acc, r) => acc + Number(r.level || 0) * Number(r.games || 0), 0);
      const totLvlGames = rows.reduce((acc, r) => acc + Number(r.games || 0), 0);
      if (totLvlGames > 0) summary.avg_level = weighted / totLvlGames;
    }

    return {
      mode: "live",
      patch: cat.patch || "19.2",
      rank: q.rank,
      rank_label: rankMeta.label,
      days: q.days,
      total_games: cohortTotalGames,
      baseline_avg: BASELINE_AVG,
      summary,
      tab: apiTab,
      rows,
    };
  }

  // Honest deterministic local fallback when offline/unreachable (never fabricates raw match counts!)
  function computeLocalFallbackExplorer(q, apiTab) {
    const cat = getCatalog();
    const dataset = expState.dataset;
    const comps = cat.comps.length ? cat.comps : Array.isArray(dataset?.comps) ? dataset.comps : [];

    const incUnits = new Set(q.includeUnits);
    const exUnits = new Set(q.excludeUnits);
    const incItems = new Set(q.includeItems);
    const exItems = new Set(q.excludeItems);

    for (const pair of q.includeUnitItems) {
      incUnits.add(pair.unit_id);
      incItems.add(pair.item_id);
    }

    const scoredComps = [];
    for (const comp of comps) {
      const compChamps = new Set(comp.champions || []);
      let blocked = false;
      for (const eu of exUnits) {
        if (compChamps.has(eu)) {
          blocked = true;
          break;
        }
      }
      if (blocked) continue;

      const compItems = new Set();
      const coreMap = comp.core_items || {};
      for (const list of Object.values(coreMap)) {
        if (Array.isArray(list)) {
          for (const iid of list) compItems.add(iid);
        }
      }
      for (const ei of exItems) {
        if (compItems.has(ei)) {
          blocked = true;
          break;
        }
      }
      if (blocked) continue;

      const compTraits = new Map();
      for (const tr of comp.traits || []) {
        const tid = tr?.id || tr?.trait_id;
        if (tid) compTraits.set(tid, Number(tr.active_breakpoint || tr.count || 0));
      }

      let matched = 0;
      let totalCond = 0;
      for (const u of incUnits) {
        totalCond += 1;
        if (compChamps.has(u)) matched += 1;
      }
      for (const it of incItems) {
        totalCond += 1;
        if (compItems.has(it)) matched += 1;
      }
      for (const tf of q.includeTraits) {
        totalCond += 1;
        const bp = compTraits.get(tf.trait_id) || 0;
        const tr = findTrait(cat, tf.trait_id);
        const reqMin = tf.tier_index > 0 ? resolveTraitTierMeta(tr, tf.tier_index).min_units : 1;
        if (bp >= reqMin) matched += 1;
      }

      if (totalCond === 0 || matched > 0) {
        scoredComps.push({ comp, matched, totalCond, ratio: totalCond > 0 ? matched / totalCond : 1 });
      }
    }

    const exactMatches = scoredComps.filter((x) => x.totalCond === 0 || x.matched === x.totalCond);
    const pool = exactMatches.length ? exactMatches : scoredComps.sort((a, b) => b.ratio - a.ratio).slice(0, 12);
    const compList = pool.map((x) => x.comp);

    // Estimate avg/top4/win honestly from matching comps + dataset component averages
    const baselineUnits = extractBaselineTabResult(dataset, "units")?.rows || [];
    const unitStatById = new Map(baselineUnits.map((r) => [r.id, r]));

    let estAvg = BASELINE_AVG;
    let estTop4 = 50;
    let estWin = 12.5;
    if (compList.length) {
      estAvg = compList.reduce((s, c) => s + Number(c.avg_placement || 4.4), 0) / compList.length;
      estTop4 = compList.reduce((s, c) => s + Number(c.top4_rate || 52), 0) / compList.length;
      estWin = compList.reduce((s, c) => s + Number(c.win_rate || 13), 0) / compList.length;
    } else if (incUnits.size) {
      const found = Array.from(incUnits)
        .map((u) => unitStatById.get(u))
        .filter(Boolean);
      if (found.length) {
        estAvg = found.reduce((s, r) => s + r.avg_place, 0) / found.length;
        estTop4 = found.reduce((s, r) => s + r.top4_rate, 0) / found.length;
        estWin = found.reduce((s, r) => s + r.win_rate, 0) / found.length;
      }
    }

    const summary = {
      games: 0, // Transparent: never fabricate raw match counts in local fallback
      matched_comps: compList.length,
      pick_rate: comps.length ? (compList.length / comps.length) * 100 : 0,
      avg_place: estAvg,
      delta: estAvg - BASELINE_AVG,
      top4_rate: estTop4,
      win_rate: estWin,
      places: [],
      avg_level: q.level || 8,
    };

    const rows = [];
    if (apiTab === "units") {
      const counts = new Map();
      const sums = new Map();
      for (const comp of compList) {
        for (const cid of comp.champions || []) {
          if (exUnits.has(cid)) continue;
          counts.set(cid, (counts.get(cid) || 0) + 1);
          const acc = sums.get(cid) || { avg: 0, top4: 0, win: 0 };
          acc.avg += Number(comp.avg_placement || 4.4);
          acc.top4 += Number(comp.top4_rate || 52);
          acc.win += Number(comp.win_rate || 13);
          sums.set(cid, acc);
        }
      }
      for (const [cid, cnt] of counts.entries()) {
        const ch = findChamp(cat, cid);
        const acc = sums.get(cid);
        const avg = acc.avg / cnt;
        rows.push(
          enrichBackendRow(
            {
              id: ch ? ch.id : cid,
              games: cnt,
              pick_rate: compList.length ? (cnt / compList.length) * 100 : 0,
              avg_place: avg,
              delta: avg - estAvg,
              top4_rate: acc.top4 / cnt,
              win_rate: acc.win / cnt,
            },
            "units",
            summary,
            cat
          )
        );
      }
    } else if (apiTab === "items") {
      const counts = new Map();
      const sums = new Map();
      for (const comp of compList) {
        const seen = new Set();
        for (const list of Object.values(comp.core_items || {})) {
          if (!Array.isArray(list)) continue;
          for (const iid of list) {
            if (exItems.has(iid) || seen.has(iid)) continue;
            seen.add(iid);
            counts.set(iid, (counts.get(iid) || 0) + 1);
            const acc = sums.get(iid) || { avg: 0, top4: 0, win: 0 };
            acc.avg += Number(comp.avg_placement || 4.4);
            acc.top4 += Number(comp.top4_rate || 52);
            acc.win += Number(comp.win_rate || 13);
            sums.set(iid, acc);
          }
        }
      }
      for (const [iid, cnt] of counts.entries()) {
        const acc = sums.get(iid);
        const avg = acc.avg / cnt;
        rows.push(
          enrichBackendRow(
            {
              id: iid,
              games: cnt,
              pick_rate: compList.length ? (cnt / compList.length) * 100 : 0,
              avg_place: avg,
              delta: avg - estAvg,
              top4_rate: acc.top4 / cnt,
              win_rate: acc.win / cnt,
            },
            "items",
            summary,
            cat
          )
        );
      }
    } else if (apiTab === "traits") {
      const counts = new Map();
      const sums = new Map();
      for (const comp of compList) {
        for (const tr of comp.traits || []) {
          const tid = tr?.id || tr?.trait_id;
          const bpVal = Number(tr?.active_breakpoint || tr?.count || 0);
          if (!tid || (!bpVal && !tr?.tier_index)) continue;
          const trObj = findTrait(cat, tid);
          const tiers = getTraitTiers(trObj);
          const matchedTier =
            (tr?.tier_index ? tiers.find((t) => t.tier_index === Number(tr.tier_index)) : null) ||
            tiers.find((t) => t.min_units === bpVal) ||
            tiers[0];
          const tIdx = matchedTier ? matchedTier.tier_index : Number(tr?.tier_index || 1);
          const key = `${tid}_${tIdx}`;
          counts.set(key, (counts.get(key) || 0) + 1);
          const acc = sums.get(key) || { avg: 0, top4: 0, win: 0, trait_id: tid, tier_index: tIdx };
          acc.avg += Number(comp.avg_placement || 4.4);
          acc.top4 += Number(comp.top4_rate || 52);
          acc.win += Number(comp.win_rate || 13);
          sums.set(key, acc);
        }
      }
      for (const [key, cnt] of counts.entries()) {
        const acc = sums.get(key);
        const avg = acc.avg / cnt;
        rows.push(
          enrichBackendRow(
            {
              trait_id: acc.trait_id,
              tier_index: acc.tier_index,
              games: cnt,
              pick_rate: compList.length ? (cnt / compList.length) * 100 : 0,
              avg_place: avg,
              delta: avg - estAvg,
              top4_rate: acc.top4 / cnt,
              win_rate: acc.win / cnt,
            },
            "traits",
            summary,
            cat
          )
        );
      }
    } else if (apiTab === "unit_items") {
      const counts = new Map();
      const sums = new Map();
      for (const comp of compList) {
        for (const [cid, list] of Object.entries(comp.core_items || {})) {
          if (exUnits.has(cid) || !Array.isArray(list)) continue;
          for (const iid of list) {
            if (exItems.has(iid)) continue;
            const key = `${cid}&${iid}`;
            counts.set(key, (counts.get(key) || 0) + 1);
            const acc = sums.get(key) || { avg: 0, top4: 0, win: 0, cid, iid };
            acc.avg += Number(comp.avg_placement || 4.4);
            acc.top4 += Number(comp.top4_rate || 52);
            acc.win += Number(comp.win_rate || 13);
            sums.set(key, acc);
          }
        }
      }
      for (const [key, cnt] of counts.entries()) {
        const acc = sums.get(key);
        const avg = acc.avg / cnt;
        rows.push(
          enrichBackendRow(
            {
              id: acc.cid,
              secondary_id: acc.iid,
              games: cnt,
              pick_rate: compList.length ? (cnt / compList.length) * 100 : 0,
              avg_place: avg,
              delta: avg - estAvg,
              top4_rate: acc.top4 / cnt,
              win_rate: acc.win / cnt,
            },
            "unit_items",
            summary,
            cat
          )
        );
      }
    } else if (apiTab === "unit_builds") {
      const counts = new Map();
      const sums = new Map();
      for (const comp of compList) {
        for (const [cid, list] of Object.entries(comp.core_items || {})) {
          if (exUnits.has(cid) || !Array.isArray(list) || list.length < 2) continue;
          const bItems = list.slice(0, 3);
          const key = `${cid}&${bItems.join("|")}`;
          counts.set(key, (counts.get(key) || 0) + 1);
          const acc = sums.get(key) || { avg: 0, top4: 0, win: 0, cid, bItems };
          acc.avg += Number(comp.avg_placement || 4.4);
          acc.top4 += Number(comp.top4_rate || 52);
          acc.win += Number(comp.win_rate || 13);
          sums.set(key, acc);
        }
      }
      for (const [key, cnt] of counts.entries()) {
        const acc = sums.get(key);
        const avg = acc.avg / cnt;
        rows.push(
          enrichBackendRow(
            {
              id: acc.cid,
              build_items: acc.bItems,
              games: cnt,
              pick_rate: compList.length ? (cnt / compList.length) * 100 : 0,
              avg_place: avg,
              delta: avg - estAvg,
              top4_rate: acc.top4 / cnt,
              win_rate: acc.win / cnt,
            },
            "unit_builds",
            summary,
            cat
          )
        );
      }
    } else if (apiTab === "level") {
      const baseLvl = extractBaselineTabResult(dataset, "level");
      if (baseLvl && baseLvl.rows.length) {
        rows.push(...baseLvl.rows);
      }
    }

    return {
      mode: "local_fallback",
      patch: cat.patch || "19.2",
      rank: q.rank,
      rank_label: getRankMeta(q.rank).label,
      days: q.days,
      total_games: 0,
      baseline_avg: BASELINE_AVG,
      summary,
      tab: apiTab,
      rows: rows.filter(Boolean),
    };
  }

  function isStaticExplorerMode() {
    const bridge = getBridge();
    if (!bridge) return false;
    if (typeof bridge.isStaticMode === "function" && bridge.isStaticMode()) return true;
    const appBase = typeof bridge.getAppBase === "function" ? String(bridge.getAppBase() || "/") : "/";
    return appBase !== "/" && appBase !== "";
  }

  async function runStageWithTimeout(masterController, timeoutMs, stageFn) {
    if (masterController.signal.aborted) return null;
    const stageController = new AbortController();
    const onMasterAbort = () => stageController.abort();
    masterController.signal.addEventListener("abort", onMasterAbort, { once: true });
    const timer = setTimeout(() => stageController.abort(), timeoutMs);
    try {
      return await stageFn(stageController.signal);
    } catch (_err) {
      return null;
    } finally {
      clearTimeout(timer);
      masterController.signal.removeEventListener("abort", onMasterAbort);
    }
  }

  async function executeExplorerQuery() {
    const q = expState.query;
    const apiTab = q.tab === "boards" ? "units" : q.tab;
    const seq = ++expState.requestSeq;

    if (expState.activeAbort) {
      expState.activeAbort.abort();
      expState.activeAbort = null;
    }

    // 1. Check 5-minute in-memory cache first
    const cacheKey = buildCanonicalCacheKey(q, apiTab);
    const cached = expState.liveCache.get(cacheKey);
    if (cached && Date.now() - cached.ts < LIVE_CACHE_TTL_MS) {
      expState.loading = false;
      expState.errorMsg = "";
      applyQueryResult(cached.payload, apiTab);
      return;
    }

    // 2. Instant 0ms unfiltered load from precomputed web/data/explorer_dataset.json
    if (isUnfiltered(q) && q.rank === "diamond_plus" && q.days === 2) {
      const ds = await ensureDatasetLoaded();
      if (seq !== expState.requestSeq) return;
      const baseRes = extractBaselineTabResult(ds, apiTab);
      if (baseRes && baseRes.rows.length) {
        expState.liveCache.set(cacheKey, { ts: Date.now(), payload: baseRes });
        expState.loading = false;
        expState.errorMsg = "";
        applyQueryResult(baseRes, apiTab);
        return;
      }
    }

    // 3. Live dual-mode fetch with isolated per-stage timeout controllers:
    //    - Static/GitHub Pages mode: Direct Live Explorer first (~200ms, 0 console 404/405) -> FastAPI fallback -> Honest Local Fallback
    //    - FastAPI backend mode: FastAPI first -> Direct Live Explorer fallback -> Honest Local Fallback
    expState.loading = true;
    expState.errorMsg = "";
    renderDynamicSlots();

    const masterController = new AbortController();
    expState.activeAbort = masterController;

    const stages = isStaticExplorerMode()
      ? [
          { timeoutMs: 9000, run: (sig) => queryLiveExplorerDirect(q, apiTab, sig) },
          { timeoutMs: 7000, run: (sig) => queryFastApiExplorer(q, apiTab, sig) },
        ]
      : [
          { timeoutMs: 7000, run: (sig) => queryFastApiExplorer(q, apiTab, sig) },
          { timeoutMs: 9000, run: (sig) => queryLiveExplorerDirect(q, apiTab, sig) },
        ];

    let result = null;
    try {
      for (const stage of stages) {
        if (seq !== expState.requestSeq || masterController.signal.aborted) return;
        result = await runStageWithTimeout(masterController, stage.timeoutMs, stage.run);
        if (result) break;
      }
    } finally {
      if (expState.activeAbort === masterController) {
        expState.activeAbort = null;
      }
    }

    if (seq !== expState.requestSeq) return;

    if (!result) {
      await ensureDatasetLoaded();
      if (seq !== expState.requestSeq) return;
      result = computeLocalFallbackExplorer(q, apiTab);
    } else {
      expState.liveCache.set(cacheKey, { ts: Date.now(), payload: result });
    }

    expState.loading = false;
    applyQueryResult(result, apiTab);
  }

  function applyQueryResult(result, apiTab) {
    expState.lastResult = result;
    if (apiTab === "units" && Array.isArray(result?.rows)) {
      expState.lastUnitsRows = result.rows;
    }
    if (apiTab === "unit_items" && Array.isArray(result?.rows)) {
      expState.lastUnitItemsRows = result.rows;
    }
    if (expState.query.tab === "boards") {
      expState.synthesizedBoard = synthesizeOffMetaBoard();
    }
    renderDynamicSlots();
  }

  // ---------------------------------------------------------------------------
  // Off-Meta 4x7 Board Synthesizer (Tab 7: "Đội hình & Xếp bài")
  // ---------------------------------------------------------------------------
  function isFrontlineChamp(champ) {
    if (!champ) return true;
    const rng = Number(champ.range || 1);
    const role = String(champ.role || "").toLowerCase();
    if (rng <= 1) return true;
    if (role.includes("tank")) return true;
    if (rng === 2 && role.includes("fighter")) return true;
    return false;
  }

  function isAssassinOrMid(champ) {
    if (!champ) return false;
    const rng = Number(champ.range || 1);
    const role = String(champ.role || "").toLowerCase();
    return rng === 2 || role.includes("assassin");
  }

  function computeBoardTraits(champIds, itemMap, cat) {
    const counts = new Map();
    const uniqueChamps = Array.from(new Set(champIds));
    for (const cid of uniqueChamps) {
      const ch = findChamp(cat, cid);
      if (!ch) continue;
      for (const tid of ch.traits || []) {
        counts.set(tid, (counts.get(tid) || 0) + 1);
      }
      const equipped = itemMap.get(ch.id) || [];
      for (const iid of equipped) {
        const it = findItem(cat, iid);
        if (!it || !Array.isArray(it.associated_traits)) continue;
        for (const embTid of it.associated_traits) {
          if (embTid && !(ch.traits || []).includes(embTid)) {
            counts.set(embTid, (counts.get(embTid) || 0) + 1);
          }
        }
      }
    }

    const active = [];
    for (const [tid, cnt] of counts.entries()) {
      const tr = findTrait(cat, tid);
      if (!tr) continue;
      const tiers = getTraitTiers(tr);
      let activeTier = null;
      for (const t of tiers) {
        if (cnt >= t.min_units) activeTier = t;
      }
      const nextBp = tiers.find((t) => t.min_units > cnt)?.min_units || null;
      active.push({
        id: tr.id,
        name: getTraitName(tr, tr.id),
        icon_url: getTraitIcon(tr, tr.id),
        count: cnt,
        active_bp: activeTier ? activeTier.min_units : 0,
        next_bp: nextBp,
        style: activeTier ? activeTier.style : 0,
        is_active: Boolean(activeTier),
      });
    }

    active.sort((a, b) => {
      if (a.is_active !== b.is_active) return a.is_active ? -1 : 1;
      if (b.style !== a.style) return b.style - a.style;
      if (b.count !== a.count) return b.count - a.count;
      return a.name.localeCompare(b.name, "vi");
    });
    return active;
  }

  function pickBiSItemsForUnit(champ, excludedItems, usedGlobalCounts, cat) {
    const picked = [];
    // 1. Check live unit_items rows first
    const sourceUI = expState.lastUnitItemsRows.length
      ? expState.lastUnitItemsRows
      : extractBaselineTabResult(expState.dataset, "unit_items")?.rows || [];
    const uiCandidates = sourceUI
      .filter((r) => r.id === champ.id && r.secondary_id && !excludedItems.has(r.secondary_id))
      .sort((a, b) => a.delta - b.delta);

    for (const cand of uiCandidates) {
      if (picked.length >= 3) break;
      const it = findItem(cat, cand.secondary_id);
      if (!it || it.category === "emblem" || it.category === "consumable" || it.category === "component") continue;
      if (!picked.includes(it.id)) picked.push(it.id);
    }

    // 2. Fallback to matching comps core_items
    if (picked.length < 3) {
      for (const comp of cat.comps || []) {
        const list = comp.core_items?.[champ.id];
        if (!Array.isArray(list)) continue;
        for (const iid of list) {
          if (picked.length >= 3) break;
          if (!excludedItems.has(iid) && !picked.includes(iid)) {
            picked.push(iid);
          }
        }
        if (picked.length >= 3) break;
      }
    }
    return picked.slice(0, 3);
  }

  function synthesizeOffMetaBoard() {
    const cat = getCatalog();
    const q = expState.query;
    const exUnits = new Set(q.excludeUnits);
    const exItems = new Set(q.excludeItems);

    const coreUnits = [];
    const addUnit = (uid) => {
      const ch = findChamp(cat, uid);
      const id = ch ? ch.id : uid;
      if (id && !exUnits.has(id) && !coreUnits.includes(id)) {
        coreUnits.push(id);
      }
    };

    for (const uid of q.includeUnits) addUnit(uid);
    for (const pair of q.includeUnitItems) addUnit(pair.unit_id);

    const desiredLevel = Math.max(
      coreUnits.length,
      Math.min(10, Math.max(4, Number(expState.boardTargetLevel || q.level || 8)))
    );

    // Candidate pool from conditional Explorer units rows (lowest delta + strong pick rate!)
    const unitRows = (expState.lastUnitsRows || []).filter((r) => r.id && !exUnits.has(r.id));
    const scoredCandidates = unitRows
      .filter((r) => !coreUnits.includes(r.id))
      .map((r) => {
        const ch = findChamp(cat, r.id);
        let traitBonus = 0;
        if (ch && Array.isArray(ch.traits)) {
          for (const tf of q.includeTraits) {
            if (ch.traits.includes(tf.trait_id)) traitBonus += 3.2;
          }
          // Synergy bonus with already included units
          for (const cu of coreUnits) {
            const cObj = findChamp(cat, cu);
            if (!cObj) continue;
            for (const tid of cObj.traits || []) {
              if (ch.traits.includes(tid)) traitBonus += 0.45;
            }
          }
        }
        const pickFactor = Math.min(2.5, Math.log10(1 + Math.max(0, Number(r.pick_rate || 0))) * 1.6);
        const deltaFactor = -Math.max(-1.5, Math.min(1.5, Number(r.delta || 0))) * 1.4;
        const samplePenalty = Number(r.games || 0) < 5 ? -1.5 : 0;
        return {
          id: r.id,
          champ: ch,
          score: traitBonus + pickFactor + deltaFactor + samplePenalty,
        };
      })
      .sort((a, b) => b.score - a.score);

    // First ensure requested includeTraits reach their target min_units if possible
    const selected = [...coreUnits];
    for (const tf of q.includeTraits) {
      const tr = findTrait(cat, tf.trait_id);
      if (!tr) continue;
      const reqMin = tf.tier_index > 0 ? resolveTraitTierMeta(tr, tf.tier_index).min_units : tr.breakpoints?.[0] || 2;
      let curCount = selected.filter((cid) => (findChamp(cat, cid)?.traits || []).includes(tr.id)).length;
      // Add emblem contribution if included
      for (const iid of q.includeItems) {
        const it = findItem(cat, iid);
        if (it && Array.isArray(it.associated_traits) && it.associated_traits.includes(tr.id)) {
          curCount += 1;
        }
      }
      if (curCount < reqMin) {
        const traitCands = scoredCandidates.filter(
          (c) => !selected.includes(c.id) && (c.champ?.traits || []).includes(tr.id)
        );
        for (const tc of traitCands) {
          if (selected.length >= desiredLevel || curCount >= reqMin) break;
          selected.push(tc.id);
          curCount += 1;
        }
        // If live rows didn't have enough trait units, pull directly from catalog
        if (curCount < reqMin && selected.length < desiredLevel) {
          const fallbackCands = cat.champions
            .filter((c) => !exUnits.has(c.id) && !selected.includes(c.id) && (c.traits || []).includes(tr.id))
            .sort((a, b) => Number(b.cost || 1) - Number(a.cost || 1));
          for (const fc of fallbackCands) {
            if (selected.length >= desiredLevel || curCount >= reqMin) break;
            selected.push(fc.id);
            curCount += 1;
          }
        }
      }
    }

    // Fill remaining slots with top negative-delta synergy fillers
    for (const cand of scoredCandidates) {
      if (selected.length >= desiredLevel) break;
      if (!selected.includes(cand.id)) {
        selected.push(cand.id);
      }
    }

    // Final safety fill from catalog if dataset was sparse
    if (selected.length < desiredLevel) {
      for (const ch of cat.champions) {
        if (selected.length >= desiredLevel) break;
        if (!exUnits.has(ch.id) && !selected.includes(ch.id)) {
          selected.push(ch.id);
        }
      }
    }

    // Build item map: explicit unit_items -> explicit items -> top BiS for carry & main tank
    const itemMap = new Map();
    const pushItem = (cid, iid) => {
      const arr = itemMap.get(cid) || [];
      if (arr.length < 3 && !arr.includes(iid)) {
        arr.push(iid);
        itemMap.set(cid, arr);
        return true;
      }
      return false;
    };

    for (const pair of q.includeUnitItems) {
      if (selected.includes(pair.unit_id)) {
        pushItem(pair.unit_id, pair.item_id);
      }
    }

    const selectedChamps = selected.map((cid) => findChamp(cat, cid)).filter(Boolean);
    for (const iid of q.includeItems) {
      const it = findItem(cat, iid);
      if (!it) continue;
      // Already equipped via unit_item?
      let already = false;
      for (const list of itemMap.values()) {
        if (list.includes(it.id)) already = true;
      }
      if (already) continue;

      let target = null;
      if (it.category === "emblem" && Array.isArray(it.associated_traits) && it.associated_traits.length) {
        const embTrait = it.associated_traits[0];
        target =
          selectedChamps.find((c) => !(c.traits || []).includes(embTrait) && (itemMap.get(c.id)?.length || 0) < 3) ||
          selectedChamps[0];
      } else {
        // Match highest-cost carry/tank with open item slot
        const sortedTargets = [...selectedChamps].sort((a, b) => {
          const aCore = q.includeUnits.includes(a.id) ? 10 : 0;
          const bCore = q.includeUnits.includes(b.id) ? 10 : 0;
          return bCore + Number(b.cost || 1) - (aCore + Number(a.cost || 1));
        });
        target = sortedTargets.find((c) => (itemMap.get(c.id)?.length || 0) < 3) || selectedChamps[0];
      }
      if (target) pushItem(target.id, it.id);
    }

    // Equip BiS on primary carry & primary tank
    const sortedByImportance = [...selectedChamps].sort((a, b) => {
      const aCore = q.includeUnits.includes(a.id) ? 20 : 0;
      const bCore = q.includeUnits.includes(b.id) ? 20 : 0;
      return bCore + Number(b.cost || 1) * 2 - (aCore + Number(a.cost || 1) * 2);
    });
    const carryUnit = sortedByImportance.find((c) => !isFrontlineChamp(c)) || sortedByImportance[0];
    const tankUnit = sortedByImportance.find((c) => isFrontlineChamp(c) && c.id !== carryUnit?.id);

    for (const holder of [carryUnit, tankUnit].filter(Boolean)) {
      const cur = itemMap.get(holder.id) || [];
      if (cur.length < 3) {
        const bis = pickBiSItemsForUnit(holder, exItems, null, cat);
        for (const iid of bis) {
          if ((itemMap.get(holder.id)?.length || 0) >= 3) break;
          pushItem(holder.id, iid);
        }
      }
    }

    // Place on 4x7 hex board: Tanks rows 0-1, Mid/Assassins rows 1-2, Ranged/Carries rows 2-3
    const slots = Array(BOARD_SIZE).fill(null);
    const frontSlots = [3, 2, 4, 1, 5, 0, 6, 10, 9, 11, 8, 12, 7, 13];
    const midSlots = [10, 11, 9, 12, 17, 16, 18, 15, 19, 14, 20];
    const backSlots = [21, 27, 22, 26, 23, 25, 24, 14, 20, 15, 19, 16, 18, 17];

    const frontChamps = [];
    const midChamps = [];
    const backChamps = [];
    for (const ch of selectedChamps) {
      if (isFrontlineChamp(ch)) frontChamps.push(ch);
      else if (isAssassinOrMid(ch)) midChamps.push(ch);
      else backChamps.push(ch);
    }

    // Sort tanks so main tank (most items / highest cost) takes center front (hex 3)
    frontChamps.sort(
      (a, b) =>
        (itemMap.get(b.id)?.length || 0) * 10 + Number(b.cost || 1) -
        ((itemMap.get(a.id)?.length || 0) * 10 + Number(a.cost || 1))
    );
    // Sort carries so primary carry takes safe corner (hex 21 or 27)
    backChamps.sort(
      (a, b) =>
        (itemMap.get(b.id)?.length || 0) * 10 + Number(b.cost || 1) -
        ((itemMap.get(a.id)?.length || 0) * 10 + Number(a.cost || 1))
    );

    const placeGroup = (group, order) => {
      for (const ch of group) {
        let placed = false;
        for (const idx of order) {
          if (!slots[idx]) {
            slots[idx] = ch.id;
            placed = true;
            break;
          }
        }
        if (!placed) {
          const emptyIdx = slots.findIndex((x) => !x);
          if (emptyIdx >= 0) slots[emptyIdx] = ch.id;
        }
      }
    };

    placeGroup(frontChamps, frontSlots);
    placeGroup(backChamps, backSlots);
    placeGroup(midChamps, midSlots);

    // Star targets: 3★ for 1-2 cost included carries with items, else 2★
    const starLevels = {};
    const starTargets = [];
    for (const ch of selectedChamps) {
      const hasGear = (itemMap.get(ch.id)?.length || 0) >= 2;
      const isRerollCore = q.includeUnits.includes(ch.id) && Number(ch.cost || 1) <= 3 && (hasGear || Number(ch.cost) <= 2);
      starLevels[ch.id] = isRerollCore ? 3 : 2;
      if (isRerollCore) starTargets.push(ch.id);
    }

    const activeTraits = computeBoardTraits(selected, itemMap, cat);

    // Find closest matching meta comps (excluding excluded units) + KB recommended augments
    const matchingComps = [];
    for (const comp of cat.comps || []) {
      const compChamps = new Set(comp.champions || []);
      let hasExcluded = false;
      for (const eu of exUnits) {
        if (compChamps.has(eu)) {
          hasExcluded = true;
          break;
        }
      }
      if (hasExcluded) continue;

      let overlap = 0;
      let filterHits = 0;
      for (const cid of selected) {
        if (compChamps.has(cid)) overlap += 1;
      }
      for (const cid of coreUnits) {
        if (compChamps.has(cid)) filterHits += 1;
      }
      const compTraits = new Set((comp.traits || []).map((t) => t.id));
      for (const tf of q.includeTraits) {
        if (compTraits.has(tf.trait_id)) filterHits += 1;
      }

      const score = filterHits * 3 + overlap;
      if (score >= 2) {
        matchingComps.push({ comp, score, overlap });
      }
    }
    matchingComps.sort((a, b) => b.score - a.score || Number(a.comp.avg_placement || 5) - Number(b.comp.avg_placement || 5));

    const boardTitleParts = [];
    for (const uid of q.includeUnits.slice(0, 2)) {
      boardTitleParts.push(getChampName(findChamp(cat, uid), uid));
    }
    for (const tf of q.includeTraits.slice(0, 2)) {
      const tr = findTrait(cat, tf.trait_id);
      const tMeta = resolveTraitTierMeta(tr, tf.tier_index);
      boardTitleParts.push(
        tf.tier_index > 0 ? `${tMeta.min_units} ${getTraitName(tr, tf.trait_id)}` : getTraitName(tr, tf.trait_id)
      );
    }
    const compName = boardTitleParts.length
      ? `Explorer · ${boardTitleParts.join(" + ")}`
      : `Explorer · Đội hình tối ưu Cấp ${desiredLevel}`;

    const builderUnits = [];
    slots.forEach((cid, hexIdx) => {
      if (!cid) return;
      builderUnits.push({
        champion_id: cid,
        hex_index: hexIdx,
        star: starLevels[cid] || 2,
        items: itemMap.get(cid) || [],
      });
    });

    return {
      compName,
      level: desiredLevel,
      slots,
      itemMap,
      starLevels,
      starTargets,
      champIds: selected,
      activeTraits,
      matchingComps: matchingComps.slice(0, 3).map((x) => x.comp),
      builderUnits,
    };
  }

  // ---------------------------------------------------------------------------
  // Filter Mutation Helpers
  // ---------------------------------------------------------------------------
  function resetPresetFlag() {
    expState.activePresetId = null;
  }

  function addUnitFilter(unitId, isExclude = false) {
    if (!unitId) return;
    resetPresetFlag();
    const q = expState.query;
    q.includeUnits = q.includeUnits.filter((id) => id !== unitId);
    q.excludeUnits = q.excludeUnits.filter((id) => id !== unitId);
    if (isExclude) q.excludeUnits.push(unitId);
    else q.includeUnits.push(unitId);
    commitQueryChange();
  }

  function removeUnitFilter(unitId) {
    resetPresetFlag();
    const q = expState.query;
    q.includeUnits = q.includeUnits.filter((id) => id !== unitId);
    q.excludeUnits = q.excludeUnits.filter((id) => id !== unitId);
    commitQueryChange();
  }

  function toggleUnitFilterMode(unitId) {
    const q = expState.query;
    const isCurrentlyEx = q.excludeUnits.includes(unitId);
    addUnitFilter(unitId, !isCurrentlyEx);
  }

  function addItemFilter(itemId, isExclude = false) {
    if (!itemId) return;
    resetPresetFlag();
    const q = expState.query;
    q.includeItems = q.includeItems.filter((id) => id !== itemId);
    q.excludeItems = q.excludeItems.filter((id) => id !== itemId);
    if (isExclude) q.excludeItems.push(itemId);
    else q.includeItems.push(itemId);
    commitQueryChange();
  }

  function removeItemFilter(itemId) {
    resetPresetFlag();
    const q = expState.query;
    q.includeItems = q.includeItems.filter((id) => id !== itemId);
    q.excludeItems = q.excludeItems.filter((id) => id !== itemId);
    commitQueryChange();
  }

  function toggleItemFilterMode(itemId) {
    const q = expState.query;
    const isCurrentlyEx = q.excludeItems.includes(itemId);
    addItemFilter(itemId, !isCurrentlyEx);
  }

  function addUnitItemFilter(unitId, itemId, isExclude = false) {
    if (!unitId || !itemId) return;
    resetPresetFlag();
    const q = expState.query;
    const match = (x) => x.unit_id === unitId && x.item_id === itemId;
    q.includeUnitItems = q.includeUnitItems.filter((x) => !match(x));
    q.excludeUnitItems = q.excludeUnitItems.filter((x) => !match(x));
    if (isExclude) q.excludeUnitItems.push({ unit_id: unitId, item_id: itemId });
    else q.includeUnitItems.push({ unit_id: unitId, item_id: itemId });
    commitQueryChange();
  }

  function removeUnitItemFilter(unitId, itemId) {
    resetPresetFlag();
    const q = expState.query;
    const match = (x) => x.unit_id === unitId && x.item_id === itemId;
    q.includeUnitItems = q.includeUnitItems.filter((x) => !match(x));
    q.excludeUnitItems = q.excludeUnitItems.filter((x) => !match(x));
    commitQueryChange();
  }

  function toggleUnitItemFilterMode(unitId, itemId) {
    const q = expState.query;
    const isCurrentlyEx = q.excludeUnitItems.some((x) => x.unit_id === unitId && x.item_id === itemId);
    addUnitItemFilter(unitId, itemId, !isCurrentlyEx);
  }

  function addTraitFilter(traitId, tierIndex = 0, isExclude = false) {
    if (!traitId) return;
    resetPresetFlag();
    const q = expState.query;
    const tIdx = Math.max(0, Number(tierIndex) || 0);
    q.includeTraits = q.includeTraits.filter((t) => t.trait_id !== traitId);
    q.excludeTraits = q.excludeTraits.filter((t) => t.trait_id !== traitId);
    if (isExclude) q.excludeTraits.push({ trait_id: traitId, tier_index: tIdx });
    else q.includeTraits.push({ trait_id: traitId, tier_index: tIdx });
    commitQueryChange();
  }

  function removeTraitFilter(traitId) {
    resetPresetFlag();
    const q = expState.query;
    q.includeTraits = q.includeTraits.filter((t) => t.trait_id !== traitId);
    q.excludeTraits = q.excludeTraits.filter((t) => t.trait_id !== traitId);
    commitQueryChange();
  }

  function updateTraitTier(traitId, nextTierIdx, isExclude) {
    addTraitFilter(traitId, Number(nextTierIdx) || 0, isExclude);
  }

  function toggleTraitFilterMode(traitId) {
    const q = expState.query;
    const ex = q.excludeTraits.find((t) => t.trait_id === traitId);
    if (ex) {
      addTraitFilter(traitId, ex.tier_index, false);
      return;
    }
    const inc = q.includeTraits.find((t) => t.trait_id === traitId);
    if (inc) {
      addTraitFilter(traitId, inc.tier_index, true);
    }
  }

  function setLevelFilter(levelNum) {
    resetPresetFlag();
    const lvl = Number(levelNum);
    expState.query.level = Number.isInteger(lvl) && lvl >= 4 && lvl <= 10 ? lvl : null;
    expState.boardTargetLevel = expState.query.level;
    expState.composerMode = null;
    commitQueryChange();
  }

  function clearAllFilters() {
    resetPresetFlag();
    const { rank, days, minGames, tab } = expState.query;
    expState.query = {
      ...createDefaultQuery(),
      rank,
      days,
      minGames,
      tab,
    };
    expState.composerMode = null;
    expState.boardTargetLevel = null;
    commitQueryChange();
  }

  function applyPreset(presetId) {
    const spec = PRESET_SPECS.find((p) => p.id === presetId);
    if (!spec) return;
    const cat = getCatalog();
    const { rank, days, minGames, tab } = expState.query;
    const next = {
      ...createDefaultQuery(),
      rank,
      days,
      minGames,
      tab,
    };

    for (const u of spec.units || []) {
      const ch = findChamp(cat, u.id) || findChamp(cat, u.name);
      if (ch && !next.includeUnits.includes(ch.id)) next.includeUnits.push(ch.id);
    }
    for (const u of spec.excludeUnits || []) {
      const ch = findChamp(cat, u.id) || findChamp(cat, u.name);
      if (ch && !next.excludeUnits.includes(ch.id)) next.excludeUnits.push(ch.id);
    }
    for (const itSpec of spec.items || []) {
      const it = findItem(cat, itSpec.id) || findItem(cat, itSpec.name);
      if (it && !next.includeItems.includes(it.id)) next.includeItems.push(it.id);
    }
    for (const tSpec of spec.traits || []) {
      const tr = findTrait(cat, tSpec.id) || findTrait(cat, tSpec.name);
      if (tr) {
        const tiers = getTraitTiers(tr);
        const byUnits = tSpec.minUnits ? tiers.find((t) => t.min_units === tSpec.minUnits) : null;
        const tIdx = byUnits ? byUnits.tier_index : tSpec.tierIndex || 0;
        next.includeTraits.push({ trait_id: tr.id, tier_index: tIdx });
      }
    }
    if (spec.level) next.level = spec.level;

    expState.query = next;
    expState.activePresetId = presetId;
    expState.composerMode = null;
    expState.boardTargetLevel = spec.level || null;
    commitQueryChange();
  }

  function setTab(tabId) {
    if (!TAB_DEFS.some((t) => t.id === tabId)) return;
    expState.query.tab = tabId;
    expState.tabSearch = "";
    const meta = getTabMeta(tabId);
    expState.sortBy = meta.defaultSort;
    expState.sortDir = meta.defaultDir;
    syncUrlFromQuery();
    executeExplorerQuery();
  }

  function commitQueryChange() {
    syncUrlFromQuery();
    renderChipsAndControls();
    executeExplorerQuery();
  }

  // ---------------------------------------------------------------------------
  // Autocomplete Search Index
  // ---------------------------------------------------------------------------
  function buildAutocompleteOptions(searchText, kindFilter = "all") {
    const cat = getCatalog();
    const q = foldSearch(searchText);
    const results = [];

    if (kindFilter === "all" || kindFilter === "unit") {
      const matchedUnits = [];
      for (const ch of cat.champions) {
        const nameVi = getChampName(ch);
        const hay = foldSearch(`${nameVi} ${ch.name_en || ""} ${ch.id} ${(ch.trait_names || []).join(" ")}`);
        if (!q || hay.includes(q)) {
          const starts = q && foldSearch(nameVi).startsWith(q) ? 0 : 1;
          matchedUnits.push({ ch, nameVi, starts });
        }
      }
      matchedUnits.sort((a, b) => a.starts - b.starts || Number(b.ch.cost || 1) - Number(a.ch.cost || 1) || a.nameVi.localeCompare(b.nameVi, "vi"));
      const unitLimit = kindFilter === "unit" ? 20 : q ? 7 : 6;
      for (const { ch, nameVi } of matchedUnits.slice(0, unitLimit)) {
        results.push({
          kind: "unit",
          group: "Tướng",
          id: ch.id,
          label: nameVi,
          meta: `${ch.cost} vàng · ${(ch.trait_names || []).join(", ")}`,
          cost: ch.cost,
          icon_url: getChampIcon(ch, ch.id),
        });
      }
    }

    if (kindFilter === "all" || kindFilter === "trait") {
      const matchedTraits = [];
      for (const tr of cat.traits) {
        const nameVi = getTraitName(tr);
        const hay = foldSearch(`${nameVi} ${tr.name_en || ""} ${tr.id}`);
        if (!q || hay.includes(q)) {
          const starts = q && foldSearch(nameVi).startsWith(q) ? 0 : 1;
          matchedTraits.push({ tr, nameVi, starts });
        }
      }
      matchedTraits.sort((a, b) => a.starts - b.starts || a.nameVi.localeCompare(b.nameVi, "vi"));
      const traitLimit = kindFilter === "trait" ? 16 : q ? 5 : 4;
      for (const { tr, nameVi } of matchedTraits.slice(0, traitLimit)) {
        const tiers = getTraitTiers(tr);
        const bpStr = tiers.map((t) => t.min_units).filter((v, i, a) => a.indexOf(v) === i).join("/");
        results.push({
          kind: "trait",
          group: "Tộc / Hệ",
          id: tr.id,
          tier_index: 0,
          label: nameVi,
          meta: `Bất kỳ mốc (${bpStr})`,
          style: tiers[0]?.style || (tr.is_unique ? 5 : 2),
          icon_url: getTraitIcon(tr, tr.id),
          tiers,
        });
        // When explicitly searching a trait, also surface its top breakpoints for 1-click pick!
        if ((q || kindFilter === "trait") && tiers.length > 1 && results.length < 28) {
          for (const t of tiers.slice(0, 3)) {
            results.push({
              kind: "trait",
              group: "Tộc / Hệ",
              id: tr.id,
              tier_index: t.tier_index,
              label: `${nameVi} (${t.label})`,
              meta: TRAIT_STYLE_LABEL[t.style] || "Kích hoạt",
              style: t.style,
              icon_url: getTraitIcon(tr, tr.id),
            });
          }
        }
      }
    }

    if (kindFilter === "all" || kindFilter === "item") {
      const matchedItems = [];
      for (const it of cat.items) {
        const rawCat = String(it.category || "").toLowerCase();
        if (rawCat === "consumable" && !q) continue;
        if (rawCat === "component" && !q) continue;
        const nameVi = getItemName(it);
        const hay = foldSearch(`${nameVi} ${it.name_en || ""} ${it.id} ${rawCat}`);
        if (!q || hay.includes(q)) {
          const starts = q && foldSearch(nameVi).startsWith(q) ? 0 : 1;
          const catPriority = rawCat === "craftable" ? 0 : rawCat === "emblem" ? 1 : rawCat === "artifact" ? 2 : 3;
          matchedItems.push({ it, nameVi, starts, catPriority });
        }
      }
      matchedItems.sort((a, b) => a.starts - b.starts || a.catPriority - b.catPriority || a.nameVi.localeCompare(b.nameVi, "vi"));
      const itemLimit = kindFilter === "item" ? 20 : q ? 7 : 5;
      for (const { it, nameVi } of matchedItems.slice(0, itemLimit)) {
        const catLabels = {
          craftable: "Trang Bị Lớn",
          emblem: "Ấn Tộc/Hệ",
          artifact: "Tạo Tác",
          radiant: "Ánh Sáng",
          support: "Hỗ Trợ",
          component: "Mảnh",
          special: "Đặc Biệt",
          consumable: "Tiêu Thụ",
        };
        results.push({
          kind: "item",
          group: "Trang Bị",
          id: it.id,
          label: nameVi,
          meta: catLabels[String(it.category || "").toLowerCase()] || "Trang Bị",
          icon_url: getItemIcon(it, it.id),
        });
      }
    }

    return results;
  }

  function applyAutocompleteOption(opt, isExclude = false) {
    if (!opt) return;
    if (opt.kind === "unit") addUnitFilter(opt.id, isExclude);
    else if (opt.kind === "item") addItemFilter(opt.id, isExclude);
    else if (opt.kind === "trait") addTraitFilter(opt.id, opt.tier_index || 0, isExclude);

    expState.searchText = "";
    expState.searchKind = "all";
    expState.acOpen = false;
    expState.acFocusedIdx = -1;
    const input = document.getElementById("expSearchInput");
    if (input) input.value = "";
    renderAutocompleteMenu();
  }

  // ---------------------------------------------------------------------------
  // Rendering: Shell, Sub-Nav, Query Builder, Chips, KPI, Tabs, Table, Board
  // ---------------------------------------------------------------------------
  function renderSubNavHtml() {
    const bridge = getBridge();
    const toHref = (path) =>
      bridge && typeof bridge.routeHref === "function"
        ? bridge.routeHref(path)
        : `${bridge && typeof bridge.getAppBase === "function" ? bridge.getAppBase() : "/"}${path.replace(/^\/+/, "")}`;
    const links = [
      { route: "units", label: "Tướng", href: toHref("/units"), extraCls: "" },
      { route: "items", label: "Trang Bị", href: toHref("/items"), extraCls: "" },
      { route: "traits", label: "Tộc / Hệ", href: toHref("/traits"), extraCls: "" },
      { route: "explorer", label: "Explorer", href: toHref("/explorer"), extraCls: " stats-subnav-pill--explorer" },
    ];
    return `
      <nav class="stats-subnav" aria-label="Điều hướng nhanh mục Thống Kê và Explorer">
        ${links
          .map((lnk) => {
            const isAct = lnk.route === "explorer";
            return `<a class="stats-subnav-pill${lnk.extraCls}${isAct ? " is-active" : ""}" data-route="${lnk.route}" href="${escapeHtml(lnk.href)}"${isAct ? ' aria-current="page"' : ""}>${escapeHtml(lnk.label)}</a>`;
          })
          .join("")}
      </nav>
    `;
  }

  function mountExplorerShell() {
    const panel = document.getElementById("panelExplorer");
    if (!panel) return false;

    panel.innerHTML = `
      <div class="stats-page-wrap">
        ${renderSubNavHtml()}
        <header class="stats-page-header">
          <div class="stats-page-title-group">
            <h2 class="stats-page-title">Phòng Lab Explorer &amp; Off-Meta</h2>
            <p class="stats-page-subtitle">Kết hợp không giới hạn Tướng, Tộc/Hệ, Trang Bị, Cấp Độ &amp; Loại Trừ để tìm bài Hidden OP</p>
          </div>
          <div class="stats-page-meta" id="expHeaderMeta">
            <span class="stats-meta-pill stats-meta-pill--accent">Xếp Hạng Mùa 19</span>
          </div>
        </header>

        <section class="exp-query-card" aria-label="Trình tạo truy vấn Explorer">
          <div class="exp-query-top">
            <div class="exp-autocomplete-wrap">
              <input
                id="expSearchInput"
                type="search"
                class="exp-autocomplete-input"
                placeholder="Thêm lọc: Tướng, Tộc/Hệ, Trang Bị…"
                aria-label="Tìm kiếm và thêm điều kiện lọc Tướng, Tộc/Hệ hoặc Trang Bị"
                aria-autocomplete="list"
                aria-controls="expAutocompleteMenu"
                aria-expanded="false"
                autocomplete="off"
              />
              <div id="expAutocompleteMenu" class="exp-autocomplete-menu" role="listbox" aria-label="Gợi ý điều kiện lọc" hidden></div>
            </div>

            <div class="exp-quick-btns" id="expQuickBtns" aria-label="Nút thêm nhanh điều kiện">
              <button type="button" class="exp-quick-btn" data-exp-quick="unit" aria-label="Thêm lọc tướng">+ Tướng</button>
              <button type="button" class="exp-quick-btn" data-exp-quick="trait" aria-label="Thêm lọc tộc hệ">+ Tộc/Hệ</button>
              <button type="button" class="exp-quick-btn" data-exp-quick="item" aria-label="Thêm lọc trang bị">+ Trang bị</button>
              <button type="button" class="exp-quick-btn" data-exp-quick="unit_item" aria-label="Thêm lọc tướng cầm trang bị">+ Tướng cầm đồ</button>
              <button type="button" class="exp-quick-btn" data-exp-quick="level" aria-label="Thêm lọc cấp độ">+ Cấp độ</button>
              <button type="button" class="exp-quick-btn exp-quick-btn--clear" data-exp-clear="1" id="expClearAllBtn" aria-label="Xóa tất cả điều kiện lọc">Xóa tất cả</button>
            </div>
          </div>

          <div id="expComposerSlot"></div>
          <div class="exp-chips-bar" id="expChipsSlot" aria-label="Danh sách điều kiện lọc đang bật"></div>
          <div class="exp-cohort-bar" id="expCohortControls" aria-label="Bộ lọc bậc rank, khung thời gian và số mẫu tối thiểu"></div>
          <div class="exp-presets-row" id="expPresetsSlot" aria-label="Tổ hợp Off-Meta gợi ý Mùa 19"></div>
        </section>

        <section id="expKpiSlot" aria-label="Chỉ số tổng quan tổ hợp đang lọc"></section>
        <section id="expTabsSlot" aria-label="Chọn bảng phân tích chi tiết"></section>
        <section id="expResultsSlot" aria-label="Kết quả phân tích Explorer"></section>
      </div>
    `;

    bindExplorerEvents(panel);
    expState.mounted = true;
    return true;
  }

  function renderCohortControls() {
    const el = document.getElementById("expCohortControls");
    if (!el) return;
    const q = expState.query;
    const rankPills = RANK_OPTIONS.map(
      (r) =>
        `<button type="button" class="stats-pill-btn${q.rank === r.id ? " is-active" : ""}" data-exp-rank="${r.id}" aria-pressed="${q.rank === r.id}">${escapeHtml(r.label)}</button>`
    ).join("");
    const daysPills = DAYS_OPTIONS.map(
      (d) =>
        `<button type="button" class="stats-pill-btn${q.days === d.value ? " is-active" : ""}" data-exp-days="${d.value}" aria-pressed="${q.days === d.value}">${escapeHtml(d.label)}</button>`
    ).join("");
    const mgPills = MIN_GAMES_OPTIONS.map(
      (m) =>
        `<button type="button" class="stats-pill-btn${q.minGames === m.value ? " is-active" : ""}" data-exp-mingames="${m.value}" aria-pressed="${q.minGames === m.value}">${escapeHtml(m.label)}</button>`
    ).join("");

    el.innerHTML = `
      <div class="stats-filter-group" role="group" aria-label="Chọn bậc xếp hạng">
        <span class="stats-filter-label">Bậc Rank</span>
        <div class="stats-pill-group">${rankPills}</div>
      </div>
      <div class="stats-filter-group" role="group" aria-label="Chọn khung thời gian">
        <span class="stats-filter-label">Khung thời gian</span>
        <div class="stats-pill-group">${daysPills}</div>
      </div>
      <div class="stats-filter-group" role="group" aria-label="Lọc số mẫu tối thiểu">
        <span class="stats-filter-label">Mẫu tối thiểu</span>
        <div class="stats-pill-group">${mgPills}</div>
      </div>
    `;
  }

  function renderPresetsRow() {
    const el = document.getElementById("expPresetsSlot");
    if (!el) return;
    const html = PRESET_SPECS.map((p) => {
      const isAct = expState.activePresetId === p.id;
      return `
        <button
          type="button"
          class="exp-preset-chip${isAct ? " is-active" : ""}"
          data-exp-preset="${escapeHtml(p.id)}"
          title="${escapeHtml(p.desc)}"
          aria-pressed="${isAct}"
        >
          ${escapeHtml(p.label)}
        </button>
      `;
    }).join("");
    el.innerHTML = `<span class="exp-presets-label">Mẫu Off-Meta:</span> ${html}`;
  }

  function renderComposerSlot() {
    const slot = document.getElementById("expComposerSlot");
    if (!slot) return;
    const mode = expState.composerMode;
    if (!mode || typeof mode === "object") {
      slot.innerHTML = "";
      return;
    }

    const cat = getCatalog();

    if (mode === "level") {
      const lvlBtns = [4, 5, 6, 7, 8, 9, 10]
        .map((n) => {
          const isAct = expState.query.level === n;
          return `<button type="button" class="stats-pill-btn${isAct ? " is-active" : ""}" data-exp-set-level="${n}" aria-label="Lọc cấp độ ${n}">Cấp ${n}</button>`;
        })
        .join("");
      slot.innerHTML = `
        <div class="exp-cohort-bar" role="region" aria-label="Chọn cấp độ người chơi">
          <div class="stats-filter-group">
            <span class="stats-filter-label">Chọn Cấp Độ</span>
            <div class="stats-pill-group">${lvlBtns}</div>
          </div>
          <button type="button" class="exp-chip-remove" data-exp-close-composer="1" aria-label="Đóng chọn cấp độ">×</button>
        </div>
      `;
      return;
    }

    if (mode === "unit_item") {
      const unitOpts = cat.champions
        .slice()
        .sort((a, b) => getChampName(a).localeCompare(getChampName(b), "vi"))
        .map(
          (c) =>
            `<option value="${escapeHtml(c.id)}"${expState.composerUnitId === c.id ? " selected" : ""}>${escapeHtml(getChampName(c))} (${c.cost}v)</option>`
        )
        .join("");
      const itemOpts = cat.items
        .filter((it) => !["consumable", "component"].includes(String(it.category || "").toLowerCase()))
        .sort((a, b) => getItemName(a).localeCompare(getItemName(b), "vi"))
        .map(
          (it) =>
            `<option value="${escapeHtml(it.id)}"${expState.composerItemId === it.id ? " selected" : ""}>${escapeHtml(getItemName(it))}</option>`
        )
        .join("");
      slot.innerHTML = `
        <div class="exp-cohort-bar" role="region" aria-label="Thêm điều kiện tướng cầm trang bị">
          <div class="stats-filter-group">
            <span class="stats-filter-label">Tướng cầm đồ</span>
            <select id="expCompUnitSelect" class="stats-select" aria-label="Chọn tướng">
              <option value="">— Chọn Tướng —</option>
              ${unitOpts}
            </select>
            <select id="expCompItemSelect" class="stats-select" aria-label="Chọn trang bị">
              <option value="">— Chọn Trang Bị —</option>
              ${itemOpts}
            </select>
            <button
              type="button"
              class="exp-chip-toggle${expState.composerExclude ? " exp-action-btn--exclude" : ""}"
              data-exp-comp-toggle-mode="1"
              aria-label="Chuyển đổi chế độ Có hoặc Loại"
            >
              ${expState.composerExclude ? "≠ Loại" : "= Có"}
            </button>
            <button type="button" class="exp-action-btn" data-exp-comp-submit="1" aria-label="Xác nhận thêm lọc tướng cầm đồ">+ Thêm</button>
          </div>
          <button type="button" class="exp-chip-remove" data-exp-close-composer="1" aria-label="Đóng">×</button>
        </div>
      `;
    }
  }

  function renderInlineChipItemPopover(unitId, cName, cat) {
    const qFold = foldSearch(expState.composerSearch);
    const matchedItems = cat.items
      .filter((it) => {
        const rawCat = String(it.category || "").toLowerCase();
        if (rawCat === "consumable" || rawCat === "component") return false;
        if (!qFold) return rawCat === "craftable" || rawCat === "artifact" || rawCat === "emblem";
        return foldSearch(`${getItemName(it)} ${it.name_en || ""}`).includes(qFold);
      })
      .slice(0, 12);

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
              <img class="exp-chip-icon" src="${escapeHtml(iSrc)}" alt="${escapeHtml(iName)}" width="20" height="20" loading="lazy" />
              <span>${escapeHtml(iName)}</span>
            </span>
          </button>
        `;
      })
      .join("");

    return `
      <div class="exp-chip-popover" role="region" aria-label="Chọn trang bị gắn lên ${escapeHtml(cName)}">
        <div class="exp-tab-toolbar">
          <span class="exp-kpi-label">Gắn đồ · ${escapeHtml(cName)}</span>
          <button type="button" class="exp-chip-remove" data-exp-close-composer="1" aria-label="Đóng chọn đồ">×</button>
        </div>
        <input
          id="expChipItemSearch"
          type="search"
          class="stats-search-input"
          value="${escapeHtml(expState.composerSearch)}"
          placeholder="Tìm trang bị…"
          aria-label="Tìm trang bị gắn cho ${escapeHtml(cName)}"
        />
        ${rows || '<div class="exp-chips-empty">Không tìm thấy trang bị phù hợp</div>'}
      </div>
    `;
  }

  function renderChipsBar() {
    const slot = document.getElementById("expChipsSlot");
    if (!slot) return;
    const cat = getCatalog();
    const q = expState.query;
    const chips = [];

    const activeChipPopoverUnit =
      expState.composerMode && typeof expState.composerMode === "object" && expState.composerMode.type === "chip_item"
        ? expState.composerMode.unitId
        : "";

    // 1. Unit chips (Include & Exclude)
    const renderUnitChip = (uid, isEx) => {
      const ch = findChamp(cat, uid);
      const name = getChampName(ch, uid);
      const src = getChampIcon(ch, uid);
      const cCls = costClass(ch?.cost || 1);
      const showPopover = !isEx && activeChipPopoverUnit === uid;
      return `
        <div class="exp-chip${isEx ? " exp-chip--exclude" : ""}" data-chip-kind="unit" data-chip-id="${escapeHtml(uid)}">
          <img class="exp-chip-icon ${cCls}" src="${escapeHtml(src)}" alt="${escapeHtml(name)}" width="22" height="22" loading="lazy" />
          <span class="exp-chip-name">${escapeHtml(name)}</span>
          <button type="button" class="exp-chip-toggle" data-exp-toggle-unit="${escapeHtml(uid)}" title="Đổi giữa Có (=) và Loại (≠)" aria-label="Đổi chế độ lọc ${escapeHtml(name)}">${isEx ? "≠" : "="}</button>
          ${
            !isEx
              ? `<button type="button" class="exp-chip-add-item" data-exp-open-chip-item="${escapeHtml(uid)}" title="Gắn trang bị cụ thể lên ${escapeHtml(name)}" aria-label="Gắn đồ lên ${escapeHtml(name)}">+ Đồ</button>`
              : ""
          }
          <button type="button" class="exp-chip-remove" data-exp-remove-unit="${escapeHtml(uid)}" aria-label="Bỏ lọc tướng ${escapeHtml(name)}">×</button>
          ${showPopover ? renderInlineChipItemPopover(uid, name, cat) : ""}
        </div>
      `;
    };
    for (const uid of q.includeUnits) chips.push(renderUnitChip(uid, false));
    for (const uid of q.excludeUnits) chips.push(renderUnitChip(uid, true));

    // 2. Unit + Item chips
    const renderUnitItemChip = (pair, isEx) => {
      const ch = findChamp(cat, pair.unit_id);
      const it = findItem(cat, pair.item_id);
      const uName = getChampName(ch, pair.unit_id);
      const iName = getItemName(it, pair.item_id);
      const uSrc = getChampIcon(ch, pair.unit_id);
      const iSrc = getItemIcon(it, pair.item_id);
      const cCls = costClass(ch?.cost || 1);
      const key = `${pair.unit_id}|${pair.item_id}`;
      return `
        <div class="exp-chip${isEx ? " exp-chip--exclude" : ""}" data-chip-kind="unit_item">
          <img class="exp-chip-icon ${cCls}" src="${escapeHtml(uSrc)}" alt="${escapeHtml(uName)}" width="22" height="22" loading="lazy" />
          <span aria-hidden="true">+</span>
          <img class="exp-chip-icon" src="${escapeHtml(iSrc)}" alt="${escapeHtml(iName)}" data-item-id="${escapeHtml(pair.item_id)}" width="20" height="20" loading="lazy" />
          <span class="exp-chip-name">${escapeHtml(uName)} · ${escapeHtml(iName)}</span>
          <button type="button" class="exp-chip-toggle" data-exp-toggle-ui="${escapeHtml(key)}" aria-label="Đổi chế độ lọc ${escapeHtml(uName)} cầm ${escapeHtml(iName)}">${isEx ? "≠" : "="}</button>
          <button type="button" class="exp-chip-remove" data-exp-remove-ui="${escapeHtml(key)}" aria-label="Bỏ lọc ${escapeHtml(uName)} cầm ${escapeHtml(iName)}">×</button>
        </div>
      `;
    };
    for (const pair of q.includeUnitItems) chips.push(renderUnitItemChip(pair, false));
    for (const pair of q.excludeUnitItems) chips.push(renderUnitItemChip(pair, true));

    // 3. Trait chips with inline breakpoint <select>
    const renderTraitChip = (tf, isEx) => {
      const tr = findTrait(cat, tf.trait_id);
      const name = getTraitName(tr, tf.trait_id);
      const src = getTraitIcon(tr, tf.trait_id);
      const tiers = getTraitTiers(tr);
      const activeMeta = resolveTraitTierMeta(tr, tf.tier_index);
      const hexCls = getTraitHexClass(activeMeta.style);
      const optionsHtml = [
        `<option value="0"${tf.tier_index === 0 ? " selected" : ""}>Bất kỳ</option>`,
        ...tiers.map(
          (t) =>
            `<option value="${t.tier_index}"${tf.tier_index === t.tier_index ? " selected" : ""}>${escapeHtml(t.label)}</option>`
        ),
      ].join("");

      return `
        <div class="exp-chip${isEx ? " exp-chip--exclude" : ""}" data-chip-kind="trait">
          <span class="trait-hex trait-hex--sm ${hexCls}" data-trait-id="${escapeHtml(tf.trait_id)}" data-trait-count="${activeMeta.min_units}" data-trait-bp="${activeMeta.min_units}">
            <img src="${escapeHtml(src)}" alt="${escapeHtml(name)}" width="14" height="14" loading="lazy" />
          </span>
          <span class="exp-chip-name">${escapeHtml(name)}</span>
          <select
            class="exp-chip-select"
            data-exp-trait-tier="${escapeHtml(tf.trait_id)}"
            data-exp-trait-exclude="${isEx ? "1" : "0"}"
            aria-label="Chọn mốc kích hoạt cho ${escapeHtml(name)}"
          >
            ${optionsHtml}
          </select>
          <button type="button" class="exp-chip-toggle" data-exp-toggle-trait="${escapeHtml(tf.trait_id)}" aria-label="Đổi chế độ lọc tộc hệ ${escapeHtml(name)}">${isEx ? "≠" : "="}</button>
          <button type="button" class="exp-chip-remove" data-exp-remove-trait="${escapeHtml(tf.trait_id)}" aria-label="Bỏ lọc tộc hệ ${escapeHtml(name)}">×</button>
        </div>
      `;
    };
    for (const tf of q.includeTraits) chips.push(renderTraitChip(tf, false));
    for (const tf of q.excludeTraits) chips.push(renderTraitChip(tf, true));

    // 4. Item chips
    const renderItemChip = (iid, isEx) => {
      const it = findItem(cat, iid);
      const name = getItemName(it, iid);
      const src = getItemIcon(it, iid);
      return `
        <div class="exp-chip${isEx ? " exp-chip--exclude" : ""}" data-chip-kind="item">
          <img class="exp-chip-icon" src="${escapeHtml(src)}" alt="${escapeHtml(name)}" data-item-id="${escapeHtml(iid)}" width="20" height="20" loading="lazy" />
          <span class="exp-chip-name">${escapeHtml(name)}</span>
          <button type="button" class="exp-chip-toggle" data-exp-toggle-item="${escapeHtml(iid)}" aria-label="Đổi chế độ lọc trang bị ${escapeHtml(name)}">${isEx ? "≠" : "="}</button>
          <button type="button" class="exp-chip-remove" data-exp-remove-item="${escapeHtml(iid)}" aria-label="Bỏ lọc trang bị ${escapeHtml(name)}">×</button>
        </div>
      `;
    };
    for (const iid of q.includeItems) chips.push(renderItemChip(iid, false));
    for (const iid of q.excludeItems) chips.push(renderItemChip(iid, true));

    // 5. Level chip
    if (q.level) {
      const lvlOpts = [4, 5, 6, 7, 8, 9, 10]
        .map((n) => `<option value="${n}"${q.level === n ? " selected" : ""}>Cấp ${n}</option>`)
        .join("");
      chips.push(`
        <div class="exp-chip" data-chip-kind="level">
          <span class="exp-chip-name">Cấp độ</span>
          <select class="exp-chip-select" data-exp-level-select="1" aria-label="Đổi cấp độ lọc">${lvlOpts}</select>
          <button type="button" class="exp-chip-remove" data-exp-remove-level="1" aria-label="Bỏ lọc cấp độ">×</button>
        </div>
      `);
    }

    if (!chips.length) {
      slot.innerHTML = `<span class="exp-chips-empty">Chưa chọn điều kiện — đang phân tích toàn bộ dữ liệu Mùa 19. Chọn Tướng, Tộc/Hệ, Trang Bị hoặc nhấn một mẫu Off-Meta bên dưới.</span>`;
    } else {
      slot.innerHTML = chips.join("");
    }

    const clearBtn = document.getElementById("expClearAllBtn");
    if (clearBtn) clearBtn.disabled = chips.length === 0;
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

    const opts = buildAutocompleteOptions(expState.searchText, expState.searchKind);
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
      let iconHtml = "";
      if (opt.kind === "unit") {
        iconHtml = `<img class="exp-chip-icon ${costClass(opt.cost)}" src="${escapeHtml(opt.icon_url)}" alt="${escapeHtml(opt.label)}" width="24" height="24" loading="lazy" />`;
      } else if (opt.kind === "trait") {
        iconHtml = `<span class="trait-hex trait-hex--sm ${getTraitHexClass(opt.style)}"><img src="${escapeHtml(opt.icon_url)}" alt="${escapeHtml(opt.label)}" width="14" height="14" loading="lazy" /></span>`;
      } else {
        iconHtml = `<img class="exp-chip-icon" src="${escapeHtml(opt.icon_url)}" alt="${escapeHtml(opt.label)}" width="22" height="22" loading="lazy" />`;
      }

      parts.push(`
        <div
          class="exp-autocomplete-item${focused ? " is-focused" : ""}"
          role="option"
          aria-selected="${focused}"
          data-exp-ac-idx="${idx}"
        >
          <span class="exp-autocomplete-item-left">
            ${iconHtml}
            <span>${escapeHtml(opt.label)}</span>
            <span class="exp-autocomplete-item-meta">${escapeHtml(opt.meta)}</span>
          </span>
          <span class="exp-action-group">
            <button type="button" class="exp-action-btn" data-exp-ac-pick="${idx}" data-exp-ac-ex="0" aria-label="Thêm lọc ${escapeHtml(opt.label)}">+ Có</button>
            <button type="button" class="exp-action-btn exp-action-btn--exclude" data-exp-ac-pick="${idx}" data-exp-ac-ex="1" aria-label="Loại trừ ${escapeHtml(opt.label)}">≠ Loại</button>
          </span>
        </div>
      `);
    });

    menu.innerHTML = parts.join("");
    menu.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  function renderKpiStrip() {
    const slot = document.getElementById("expKpiSlot");
    if (!slot) return;
    const res = expState.lastResult;
    const metaEl = document.getElementById("expHeaderMeta");

    if (!res) {
      slot.innerHTML = `<div class="stats-loading" role="status"><span class="stats-spinner" aria-hidden="true"></span><span>Đang tải dữ liệu thống kê Mùa 19…</span></div>`;
      return;
    }

    const s = res.summary || {};
    const q = expState.query;
    const isFallback = res.mode === "local_fallback";
    const conf = getSampleConfidence(s.games, res.mode);
    const badge = classifyMetaStatus(s, q, res.mode);

    if (metaEl) {
      const rankLbl = res.rank_label || getRankMeta(q.rank).label;
      const totalPill =
        res.total_games > 0
          ? `<span class="stats-meta-pill stats-meta-pill--ok">${fmtNum(res.total_games)} trận nền</span>`
          : "";
      metaEl.innerHTML = `
        <span class="stats-meta-pill stats-meta-pill--accent">Xếp Hạng Mùa 19 · Patch ${escapeHtml(res.patch || "19.2")}</span>
        <span class="stats-meta-pill">${escapeHtml(rankLbl)} · ${q.days} ngày</span>
        ${totalPill}
      `;
    }

    const gamesMain = isFallback ? `${fmtNum(s.matched_comps || 0)} bài` : fmtNum(s.games || 0);
    const gamesSub = isFallback
      ? "Khớp dữ liệu cục bộ"
      : s.games > 0 && !isUnfiltered(q)
        ? `${fmtPct(s.pick_rate, 2)} tổng trận · ${conf.text}`
        : conf.text;

    const places = Array.isArray(s.places) && s.places.length === 8 ? s.places : [];
    const totalPlaces = places.reduce((acc, v) => acc + Number(v || 0), 0);
    const maxPct = totalPlaces > 0 ? Math.max(...places.map((v) => (Number(v || 0) / totalPlaces) * 100), 1) : 1;

    const histHtml =
      totalPlaces > 0
        ? `
          <div class="exp-hist-wrap" aria-label="Biểu đồ phân bố thứ hạng từ 1 đến 8">
            <div class="exp-kpi-label">Phân bố hạng #1 – #8</div>
            <div class="place-hist">
              ${places
                .map((cnt, idx) => {
                  const pct = (Number(cnt || 0) / totalPlaces) * 100;
                  const heightPct = Math.max(4, Math.round((pct / maxPct) * 100));
                  const rankNum = idx + 1;
                  const barCls = rankNum <= 4 ? `place-hist-bar--p${rankNum}` : "place-hist-bar--bot";
                  return `
                    <div
                      class="place-hist-col"
                      title="Hạng #${rankNum}: ${fmtPct(pct, 1)} (${fmtNum(cnt)} trận)"
                      aria-label="Hạng ${rankNum}: ${fmtPct(pct, 1)}"
                    >
                      <span class="place-hist-pct">${pct >= 1 ? `${pct.toFixed(0)}%` : `${pct.toFixed(1)}%`}</span>
                      <div class="place-hist-bar-track">
                        <div class="place-hist-bar ${barCls}" style="height:${heightPct}%"></div>
                      </div>
                      <span class="place-hist-label">#${rankNum}</span>
                    </div>
                  `;
                })
                .join("")}
            </div>
          </div>
        `
        : "";

    const top4FillCls = Number(s.top4_rate) >= 58 ? "stat-bar-fill--high" : Number(s.top4_rate) < 46 ? "stat-bar-fill--low" : "stat-bar-fill--mid";
    const statusBanner = isFallback
      ? `<div class="exp-mode-note" role="status">Chế độ dữ liệu cục bộ — ước tính cộng hưởng từ tổ hợp hiện có (không bịa số trận thô khi mất kết nối).</div>`
      : expState.loading
        ? `<div class="exp-loading-bar" role="status" aria-label="Đang cập nhật dữ liệu mới"></div>`
        : "";

    slot.innerHTML = `
      ${statusBanner}
      <div class="exp-kpi-grid">
        <div class="exp-kpi-card">
          <div class="exp-kpi-label">Số trận khớp</div>
          <div class="exp-kpi-val num-tabular">${escapeHtml(gamesMain)}</div>
          <div class="exp-kpi-sub"><span class="exp-confidence-dot ${conf.cls}" aria-hidden="true"></span> ${escapeHtml(gamesSub)}</div>
        </div>
        <div class="exp-kpi-card">
          <div class="exp-kpi-label">Hạng TB</div>
          <div class="exp-kpi-val num-tabular ${placeColorClass(s.avg_place)}">${fmtPlace(s.avg_place)}</div>
          <div class="exp-kpi-sub">Chuẩn máy chủ: 4.50</div>
        </div>
        <div class="exp-kpi-card">
          <div class="exp-kpi-label">Delta Δ (vs 4.50)</div>
          <div class="exp-kpi-val num-tabular ${deltaColorClass(s.delta)}">${fmtDelta(s.delta)}</div>
          <div class="exp-kpi-sub">${Number(s.delta) <= 0 ? "Vượt mức trung bình" : "Thấp hơn trung bình"}</div>
        </div>
        <div class="exp-kpi-card">
          <div class="exp-kpi-label">Top 4%</div>
          <div class="exp-kpi-val num-tabular ${top4ColorClass(s.top4_rate)}">${fmtPct(s.top4_rate, 1)}</div>
          <div class="stat-bar-track"><div class="stat-bar-fill ${top4FillCls}" style="width:${Math.max(0, Math.min(100, Number(s.top4_rate || 0)))}%"></div></div>
        </div>
        <div class="exp-kpi-card">
          <div class="exp-kpi-label">Top 1%</div>
          <div class="exp-kpi-val num-tabular ${winColorClass(s.win_rate)}">${fmtPct(s.win_rate, 1)}</div>
          <div class="stat-bar-track"><div class="stat-bar-fill stat-bar-fill--mid" style="width:${Math.max(0, Math.min(100, Number(s.win_rate || 0) * 2.5))}%"></div></div>
        </div>
        <div class="exp-kpi-card">
          <div class="exp-kpi-label">Phân loại Meta / Off-Meta</div>
          <div><span class="exp-meta-badge ${badge.cls}">${escapeHtml(badge.label)}</span></div>
          <div class="exp-kpi-sub">${escapeHtml(badge.note)}</div>
        </div>
      </div>
      ${histHtml}
    `;
  }

  function renderTabsBar() {
    const slot = document.getElementById("expTabsSlot");
    if (!slot) return;
    const activeTab = expState.query.tab;
    slot.innerHTML = `
      <div class="exp-tabs-bar" role="tablist" aria-label="Bảng phân tích thành phần tổ hợp">
        ${TAB_DEFS.map((t) => {
          const isAct = t.id === activeTab;
          return `
            <button
              type="button"
              role="tab"
              class="exp-tab-btn${isAct ? " is-active" : ""}"
              data-exp-tab="${t.id}"
              aria-selected="${isAct}"
            >
              ${escapeHtml(t.label)}
            </button>
          `;
        }).join("")}
      </div>
    `;
  }

  function getFilteredSortedRows() {
    const res = expState.lastResult;
    if (!res || !Array.isArray(res.rows)) return [];
    const q = expState.query;
    const tab = q.tab;
    const minGames = res.mode === "local_fallback" ? 0 : Number(q.minGames || 0);
    const searchFold = foldSearch(expState.tabSearch);

    let list = res.rows.filter((r) => {
      if (minGames > 0 && Number(r.games || 0) < minGames) return false;
      if (tab === "items" && expState.itemCategory !== "all" && r.category !== expState.itemCategory) {
        return false;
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
      if (sortBy === "name") {
        return String(a.name || "").localeCompare(String(b.name || ""), "vi") * dir;
      }
      const va = Number(a[sortBy] ?? 0);
      const vb = Number(b[sortBy] ?? 0);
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
      <th
        scope="col"
        class="stats-th-sortable${extraCls ? ` ${extraCls}` : ""}"
        data-exp-sort="${colKey}"
        aria-sort="${ariaSort}"
        tabindex="0"
        aria-label="Sắp xếp theo ${escapeHtml(label)}"
      >
        ${escapeHtml(label)}<span class="stats-sort-arrow" aria-hidden="true">${arrow}</span>
      </th>
    `;
  }

  function renderTableTab() {
    const tab = expState.query.tab;
    const q = expState.query;
    const res = expState.lastResult;
    const rows = getFilteredSortedRows();
    const isFallback = res?.mode === "local_fallback";
    const gamesColLabel = isFallback ? "Số bài" : "Số trận";

    const itemCatHtml =
      tab === "items"
        ? `
          <div class="stats-pill-group" role="group" aria-label="Lọc theo nhóm trang bị">
            ${ITEM_CAT_FILTERS.map(
              (c) =>
                `<button type="button" class="stats-pill-btn${expState.itemCategory === c.id ? " is-active" : ""}" data-exp-item-cat="${c.id}" aria-pressed="${expState.itemCategory === c.id}">${escapeHtml(c.label)}</button>`
            ).join("")}
          </div>
        `
        : "";

    const toolbarHtml =
      tab !== "level"
        ? `
          <div class="exp-tab-toolbar">
            <div class="stats-search-wrap">
              <input
                id="expTabSearchInput"
                type="search"
                class="stats-search-input"
                value="${escapeHtml(expState.tabSearch)}"
                placeholder="Lọc nhanh trong bảng…"
                aria-label="Tìm nhanh trong bảng kết quả"
              />
            </div>
            ${itemCatHtml}
            <span class="stats-results-count"><strong>${fmtNum(rows.length)}</strong> kết quả</span>
          </div>
        `
        : "";

    if (!rows.length) {
      return `
        ${toolbarHtml}
        <div class="exp-empty-state">
          <p>Không có dữ liệu phù hợp với bộ lọc hiện tại. Thử hạ <strong>Mẫu tối thiểu</strong> về <strong>Tất cả</strong> hoặc nới lỏng 1 điều kiện lọc.</p>
        </div>
      `;
    }

    const headCols = [];
    if (tab === "units") {
      headCols.push(
        renderSortableTh("name", "Tướng", "stats-col-left stats-col-sticky"),
        renderSortableTh("cost", "Giá", "stats-col-center"),
        renderSortableTh("avg_place", "Hạng TB"),
        renderSortableTh("delta", "Delta Δ"),
        renderSortableTh("top4_rate", "Top 4%"),
        renderSortableTh("win_rate", "Top 1%"),
        renderSortableTh("pick_rate", "Tỉ lệ xuất hiện"),
        `<th scope="col">Thao tác</th>`
      );
    } else if (tab === "items") {
      headCols.push(
        renderSortableTh("name", "Trang Bị", "stats-col-left stats-col-sticky"),
        renderSortableTh("avg_place", "Hạng TB"),
        renderSortableTh("delta", "Delta Δ"),
        renderSortableTh("top4_rate", "Top 4%"),
        renderSortableTh("win_rate", "Top 1%"),
        renderSortableTh("pick_rate", "Tỉ lệ xuất hiện"),
        `<th scope="col">Thao tác</th>`
      );
    } else if (tab === "traits") {
      headCols.push(
        renderSortableTh("name", "Tộc / Hệ", "stats-col-left stats-col-sticky"),
        renderSortableTh("min_units", "Mốc", "stats-col-center"),
        renderSortableTh("avg_place", "Hạng TB"),
        renderSortableTh("delta", "Delta Δ"),
        renderSortableTh("top4_rate", "Top 4%"),
        renderSortableTh("win_rate", "Top 1%"),
        renderSortableTh("pick_rate", "Tỉ lệ xuất hiện"),
        `<th scope="col">Thao tác</th>`
      );
    } else if (tab === "unit_items") {
      headCols.push(
        renderSortableTh("name", "Tướng + Trang Bị", "stats-col-left stats-col-sticky"),
        renderSortableTh("avg_place", "Hạng TB"),
        renderSortableTh("delta", "Delta Δ"),
        renderSortableTh("top4_rate", "Top 4%"),
        renderSortableTh("win_rate", "Top 1%"),
        renderSortableTh("pick_rate", "Tỉ lệ xuất hiện"),
        `<th scope="col">Thao tác</th>`
      );
    } else if (tab === "unit_builds") {
      headCols.push(
        renderSortableTh("name", "Tướng &amp; Bộ 3 Trang Bị", "stats-col-left stats-col-sticky"),
        renderSortableTh("avg_place", "Hạng TB"),
        renderSortableTh("delta", "Delta Δ"),
        renderSortableTh("top4_rate", "Top 4%"),
        renderSortableTh("win_rate", "Top 1%"),
        renderSortableTh("games", gamesColLabel),
        `<th scope="col">Thao tác</th>`
      );
    } else if (tab === "level") {
      headCols.push(
        renderSortableTh("level", "Cấp Độ", "stats-col-left stats-col-sticky"),
        renderSortableTh("avg_place", "Hạng TB"),
        renderSortableTh("delta", "Delta Δ"),
        renderSortableTh("top4_rate", "Top 4%"),
        renderSortableTh("win_rate", "Top 1%"),
        renderSortableTh("pick_rate", "Tỉ lệ đạt cấp"),
        `<th scope="col">Thao tác</th>`
      );
    }

    const maxRows = tab === "unit_items" || tab === "unit_builds" ? 120 : 200;
    const bodyHtml = rows
      .slice(0, maxRows)
      .map((r) => {
        const placeHtml = `<td class="num-tabular ${placeColorClass(r.avg_place)}">${fmtPlace(r.avg_place)}</td>`;
        const deltaHtml = `<td class="num-tabular ${deltaColorClass(r.delta)}">${fmtDelta(r.delta)}</td>`;
        const top4Html = `<td class="num-tabular ${top4ColorClass(r.top4_rate)}">${fmtPct(r.top4_rate, 1)}</td>`;
        const winHtml = `<td class="num-tabular ${winColorClass(r.win_rate)}">${fmtPct(r.win_rate, 1)}</td>`;
        const pickHtml = `
          <td class="num-tabular">
            <div class="stat-pick-cell">
              <span class="stat-pick-main">${fmtPct(r.pick_rate, 1)}</span>
              <span class="stat-pick-sub">${fmtNum(r.games)} ${isFallback ? "bài" : "trận"}</span>
            </div>
          </td>
        `;

        if (tab === "units") {
          const isInc = q.includeUnits.includes(r.id);
          const isEx = q.excludeUnits.includes(r.id);
          const cCls = costClass(r.cost);
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell">
                  <button type="button" class="exp-unit-avatar ${cCls}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem kỹ năng tướng ${escapeHtml(r.name)}">
                    <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="32" height="32" loading="lazy" />
                  </button>
                  <div>
                    <strong>${escapeHtml(r.name)}</strong>
                    ${r.sub_label ? `<div class="exp-kpi-sub">${escapeHtml(r.sub_label)}</div>` : ""}
                  </div>
                </div>
              </td>
              <td class="stats-col-center num-tabular">${Number(r.cost || 1)}v</td>
              ${placeHtml}${deltaHtml}${top4Html}${winHtml}${pickHtml}
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn${isInc ? " is-active" : ""}" data-exp-row-add-unit="${escapeHtml(r.id)}" aria-label="Thêm lọc tướng ${escapeHtml(r.name)}">${isInc ? "✓ Đang lọc" : "+ Lọc"}</button>
                  <button type="button" class="exp-action-btn exp-action-btn--exclude${isEx ? " is-active" : ""}" data-exp-row-ex-unit="${escapeHtml(r.id)}" aria-label="Loại trừ tướng ${escapeHtml(r.name)}">≠ Loại</button>
                </div>
              </td>
            </tr>
          `;
        }

        if (tab === "items") {
          const isInc = q.includeItems.includes(r.id);
          const isEx = q.excludeItems.includes(r.id);
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell" data-item-id="${escapeHtml(r.id)}">
                  <img class="exp-item-icon" src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" data-item-id="${escapeHtml(r.id)}" width="28" height="28" loading="lazy" />
                  <strong>${escapeHtml(r.name)}</strong>
                </div>
              </td>
              ${placeHtml}${deltaHtml}${top4Html}${winHtml}${pickHtml}
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn${isInc ? " is-active" : ""}" data-exp-row-add-item="${escapeHtml(r.id)}" aria-label="Thêm lọc trang bị ${escapeHtml(r.name)}">${isInc ? "✓ Đang lọc" : "+ Lọc"}</button>
                  <button type="button" class="exp-action-btn exp-action-btn--exclude${isEx ? " is-active" : ""}" data-exp-row-ex-item="${escapeHtml(r.id)}" aria-label="Loại trừ trang bị ${escapeHtml(r.name)}">≠ Loại</button>
                </div>
              </td>
            </tr>
          `;
        }

        if (tab === "traits") {
          const isInc = q.includeTraits.some((t) => t.trait_id === r.trait_id && t.tier_index === r.tier_index);
          const isEx = q.excludeTraits.some((t) => t.trait_id === r.trait_id && t.tier_index === r.tier_index);
          const hexCls = getTraitHexClass(r.style);
          const tKey = `${r.trait_id}|${r.tier_index}`;
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell" data-trait-id="${escapeHtml(r.trait_id)}" data-trait-count="${r.min_units}" data-trait-bp="${r.min_units}">
                  <span class="trait-hex trait-hex--sm ${hexCls}">
                    <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="14" height="14" loading="lazy" />
                  </span>
                  <strong>${escapeHtml(r.name)}</strong>
                </div>
              </td>
              <td class="stats-col-center num-tabular">
                <span class="trait-bp-num trait-bp-num--style-${Math.max(1, Math.min(5, Number(r.style) || 2))}">${r.min_units}</span>
              </td>
              ${placeHtml}${deltaHtml}${top4Html}${winHtml}${pickHtml}
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn${isInc ? " is-active" : ""}" data-exp-row-add-trait="${escapeHtml(tKey)}" aria-label="Thêm lọc ${escapeHtml(r.name)} ${escapeHtml(r.sub_label)}">${isInc ? "✓ Đang lọc" : "+ Lọc"}</button>
                  <button type="button" class="exp-action-btn exp-action-btn--exclude${isEx ? " is-active" : ""}" data-exp-row-ex-trait="${escapeHtml(tKey)}" aria-label="Loại trừ ${escapeHtml(r.name)} ${escapeHtml(r.sub_label)}">≠ Loại</button>
                </div>
              </td>
            </tr>
          `;
        }

        if (tab === "unit_items") {
          const isInc = q.includeUnitItems.some((x) => x.unit_id === r.id && x.item_id === r.secondary_id);
          const isEx = q.excludeUnitItems.some((x) => x.unit_id === r.id && x.item_id === r.secondary_id);
          const cCls = costClass(r.cost);
          const uiKey = `${r.id}|${r.secondary_id}`;
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell">
                  <button type="button" class="exp-unit-avatar ${cCls}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem tướng ${escapeHtml(r.name)}">
                    <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="32" height="32" loading="lazy" />
                  </button>
                  <img class="exp-item-icon" src="${escapeHtml(r.secondary_icon_url)}" alt="${escapeHtml(r.secondary_name)}" data-item-id="${escapeHtml(r.secondary_id)}" width="26" height="26" loading="lazy" />
                  <div>
                    <strong>${escapeHtml(r.name)}</strong>
                    <div class="exp-kpi-sub" data-item-id="${escapeHtml(r.secondary_id)}">${escapeHtml(r.secondary_name)}</div>
                  </div>
                </div>
              </td>
              ${placeHtml}${deltaHtml}${top4Html}${winHtml}${pickHtml}
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn${isInc ? " is-active" : ""}" data-exp-row-add-ui="${escapeHtml(uiKey)}" aria-label="Thêm lọc ${escapeHtml(r.name)} cầm ${escapeHtml(r.secondary_name)}">${isInc ? "✓ Đang lọc" : "+ Lọc"}</button>
                  <button type="button" class="exp-action-btn exp-action-btn--exclude${isEx ? " is-active" : ""}" data-exp-row-ex-ui="${escapeHtml(uiKey)}" aria-label="Loại trừ ${escapeHtml(r.name)} cầm ${escapeHtml(r.secondary_name)}">≠ Loại</button>
                </div>
              </td>
            </tr>
          `;
        }

        if (tab === "unit_builds") {
          const cCls = costClass(r.cost);
          const buildIconsHtml = (r.build_item_objs || [])
            .map(
              (bi) =>
                `<img class="exp-item-icon" src="${escapeHtml(bi.icon_url)}" alt="${escapeHtml(bi.name)}" data-item-id="${escapeHtml(bi.id)}" width="26" height="26" loading="lazy" />`
            )
            .join("");
          const bKey = `${r.id}|${(r.build_items || []).join(",")}`;
          return `
            <tr class="stats-row">
              <td class="stats-col-left stats-col-sticky">
                <div class="exp-entity-cell">
                  <button type="button" class="exp-unit-avatar ${cCls}" data-open-champ-modal="${escapeHtml(r.id)}" aria-label="Xem tướng ${escapeHtml(r.name)}">
                    <img src="${escapeHtml(r.icon_url)}" alt="${escapeHtml(r.name)}" width="32" height="32" loading="lazy" />
                  </button>
                  <div>
                    <strong>${escapeHtml(r.name)}</strong>
                    <div class="exp-build-icons">${buildIconsHtml}</div>
                  </div>
                </div>
              </td>
              ${placeHtml}${deltaHtml}${top4Html}${winHtml}
              <td class="num-tabular">${fmtNum(r.games)}</td>
              <td>
                <div class="exp-action-group">
                  <button type="button" class="exp-action-btn" data-exp-row-add-build="${escapeHtml(bKey)}" aria-label="Áp dụng bộ trang bị cho ${escapeHtml(r.name)}">+ Lọc bộ</button>
                </div>
              </td>
            </tr>
          `;
        }

        // Level tab
        const isActLvl = q.level === r.level;
        return `
          <tr class="stats-row${isActLvl ? " is-expanded" : ""}">
            <td class="stats-col-left stats-col-sticky"><strong>Cấp ${r.level}</strong></td>
            ${placeHtml}${deltaHtml}${top4Html}${winHtml}${pickHtml}
            <td>
              <div class="exp-action-group">
                <button type="button" class="exp-action-btn${isActLvl ? " is-active" : ""}" data-exp-set-level="${r.level}" aria-label="Lọc theo cấp ${r.level}">${isActLvl ? "✓ Đang lọc" : `+ Cấp ${r.level}`}</button>
              </div>
            </td>
          </tr>
        `;
      })
      .join("");

    return `
      ${toolbarHtml}
      <div class="stats-table-wrap">
        <table class="stats-table" aria-label="Bảng phân tích Explorer theo ${escapeHtml(getTabMeta(tab).label)}">
          <thead><tr>${headCols.join("")}</tr></thead>
          <tbody>${bodyHtml}</tbody>
        </table>
      </div>
    `;
  }

  function renderBoardsTab() {
    const board = expState.synthesizedBoard || synthesizeOffMetaBoard();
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
            wrapClass: "exp-hex-wrap",
          })
        : `<div class="stats-loading" role="status"><span class="stats-spinner" aria-hidden="true"></span><span>Đang khởi tạo bàn cờ 4×7…</span></div>`;

    const levelPills = [6, 7, 8, 9, 10]
      .map((n) => {
        const isAct = board.level === n;
        return `<button type="button" class="stats-pill-btn${isAct ? " is-active" : ""}" data-exp-board-lvl="${n}" aria-pressed="${isAct}">Lv ${n}</button>`;
      })
      .join("");

    const traitsHtml = board.activeTraits.length
      ? board.activeTraits
          .map((t) => {
            const hexCls = t.is_active ? getTraitHexClass(t.style) : "trait-hex--inactive";
            return `
              <div class="exp-chip" data-trait-id="${escapeHtml(t.id)}" data-trait-count="${t.count}" data-trait-bp="${t.active_bp || 0}">
                <span class="trait-hex trait-hex--sm ${hexCls}">
                  <img src="${escapeHtml(t.icon_url)}" alt="${escapeHtml(t.name)}" width="14" height="14" loading="lazy" />
                </span>
                <span class="exp-chip-name">${t.count} ${escapeHtml(t.name)}</span>
              </div>
            `;
          })
          .join("")
      : `<span class="exp-chips-empty">Chưa kích hoạt tộc/hệ</span>`;

    const compsHtml = board.matchingComps.length
      ? board.matchingComps
          .map((c) => {
            const compHref =
              bridge && typeof bridge.routeHref === "function"
                ? bridge.routeHref(`/comp/${c.id}`)
                : `${bridge && typeof bridge.getAppBase === "function" ? bridge.getAppBase() : "/"}comp/${c.id}`;
            const augs = (Array.isArray(c.augments_suggested) ? c.augments_suggested : []).slice(0, 3);
            const augHtml = augs.length
              ? `<div class="exp-kpi-sub">Lõi gợi ý: ${augs.map((a) => escapeHtml(typeof a === "string" ? a : a?.name_vi || a?.name || "")).filter(Boolean).join(" · ")}</div>`
              : "";
            return `
              <a class="exp-comp-card" data-route="comp" href="${escapeHtml(compHref)}">
                <div>
                  <strong>${escapeHtml(c.name)}</strong>
                  <div class="exp-kpi-sub num-tabular">Top 4: ${fmtPct(c.top4_rate, 1)} · Top 1: ${fmtPct(c.win_rate, 1)}</div>
                  ${augHtml}
                </div>
                <span class="num-tabular ${placeColorClass(c.avg_placement)}">${fmtPlace(c.avg_placement)}</span>
              </a>
            `;
          })
          .join("")
      : `<div class="exp-chips-empty">Tổ hợp Off-Meta độc lập — chưa có bài mẫu trùng hoàn toàn trong Tier List. Nhấn <strong>Mở trong Builder</strong> để tinh chỉnh trực tiếp!</div>`;

    return `
      <div class="exp-board-grid">
        <div class="exp-board-main">
          <div class="exp-board-header">
            <div>
              <strong>${escapeHtml(board.compName)}</strong>
              <div class="exp-kpi-sub">Tự động xếp chống chịu hàng 1–2, chủ lực hàng 3–4 từ dữ liệu cộng hưởng Explorer</div>
            </div>
            <div class="exp-quick-btns">
              <div class="stats-pill-group" role="group" aria-label="Chọn số lượng tướng bàn cờ">${levelPills}</div>
              <button type="button" class="exp-board-cta" data-exp-open-builder="1" aria-label="Mở đội hình này trong Bàn Cờ Builder">
                Mở trong Builder →
              </button>
            </div>
          </div>
          ${hexBoardHtml}
        </div>
        <aside class="exp-board-side" aria-label="Tộc hệ kích hoạt và đội hình gần nhất">
          <div>
            <h3 class="exp-kpi-label">Tộc / Hệ Kích Hoạt (${board.activeTraits.filter((t) => t.is_active).length})</h3>
            <div class="exp-board-traits">${traitsHtml}</div>
          </div>
          <div class="exp-board-comps">
            <h3 class="exp-kpi-label">Đội hình liên quan &amp; Lõi gợi ý</h3>
            ${compsHtml}
          </div>
        </aside>
      </div>
    `;
  }

  function renderResultsSlot() {
    const slot = document.getElementById("expResultsSlot");
    if (!slot) return;
    if (!expState.lastResult && expState.loading) {
      slot.innerHTML = `<div class="stats-loading" role="status"><span class="stats-spinner" aria-hidden="true"></span><span>Đang tải bảng phân tích…</span></div>`;
      return;
    }
    if (expState.query.tab === "boards") {
      slot.innerHTML = renderBoardsTab();
    } else {
      slot.innerHTML = renderTableTab();
    }
  }

  function renderChipsAndControls() {
    renderCohortControls();
    renderComposerSlot();
    renderChipsBar();
    renderPresetsRow();
    renderTabsBar();
  }

  function renderDynamicSlots() {
    renderChipsAndControls();
    renderKpiStrip();
    renderResultsSlot();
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
      expState.sortDir = key === "avg_place" || key === "delta" || key === "name" || key === "level" ? "asc" : "desc";
    }
    renderResultsSlot();
  }

  function bindExplorerEvents(panel) {
    // Search input typing & keyboard nav
    panel.addEventListener("input", (e) => {
      const target = e.target;
      if (target.id === "expSearchInput") {
        expState.searchText = target.value || "";
        expState.acOpen = true;
        expState.acFocusedIdx = 0;
        renderAutocompleteMenu();
        return;
      }
      if (target.id === "expTabSearchInput") {
        expState.tabSearch = target.value || "";
        const selStart = target.selectionStart;
        renderResultsSlot();
        const fresh = document.getElementById("expTabSearchInput");
        if (fresh) {
          fresh.focus();
          if (typeof selStart === "number") fresh.setSelectionRange(selStart, selStart);
        }
        return;
      }
      if (target.id === "expChipItemSearch") {
        expState.composerSearch = target.value || "";
        const selStart = target.selectionStart;
        renderChipsBar();
        const fresh = document.getElementById("expChipItemSearch");
        if (fresh) {
          fresh.focus();
          if (typeof selStart === "number") fresh.setSelectionRange(selStart, selStart);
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
          expState.searchKind = "all";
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
            expState.acFocusedIdx =
              expState.acFocusedIdx <= 0 ? expState.acOptions.length - 1 : expState.acFocusedIdx - 1;
            renderAutocompleteMenu();
          }
          return;
        }
        if (e.key === "Enter" && expState.acOpen && expState.acOptions.length) {
          e.preventDefault();
          const idx = expState.acFocusedIdx >= 0 ? expState.acFocusedIdx : 0;
          applyAutocompleteOption(expState.acOptions[idx], e.shiftKey);
          return;
        }
      }

      // Keyboard sort on focused <th data-exp-sort>
      const sortTh = target.closest?.("th[data-exp-sort]");
      if (sortTh && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault();
        handleSortToggle(sortTh.dataset.expSort);
        return;
      }

      // Tab bar arrow-key navigation
      const tabBtn = target.closest?.("[data-exp-tab]");
      if (tabBtn && (e.key === "ArrowRight" || e.key === "ArrowLeft")) {
        e.preventDefault();
        const curIdx = TAB_DEFS.findIndex((t) => t.id === tabBtn.dataset.expTab);
        if (curIdx >= 0) {
          const delta = e.key === "ArrowRight" ? 1 : -1;
          const nextIdx = (curIdx + delta + TAB_DEFS.length) % TAB_DEFS.length;
          setTab(TAB_DEFS[nextIdx].id);
          const nextBtn = panel.querySelector(`[data-exp-tab="${TAB_DEFS[nextIdx].id}"]`);
          if (nextBtn) nextBtn.focus();
        }
        return;
      }

      if (e.key === "Escape" && expState.composerMode) {
        expState.composerMode = null;
        renderComposerSlot();
        renderChipsBar();
      }
    });

    panel.addEventListener("change", (e) => {
      const target = e.target;
      if (target.matches("[data-exp-trait-tier]")) {
        const tid = target.dataset.expTraitTier;
        const isEx = target.dataset.expTraitExclude === "1";
        updateTraitTier(tid, Number(target.value) || 0, isEx);
        return;
      }
      if (target.matches("[data-exp-level-select]")) {
        setLevelFilter(Number(target.value));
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

      // Sub-nav & comp links: let SPA bridge navigate cleanly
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

      // Let champion modal clicks bubble to global app.js listener
      if (target.closest("[data-open-champ-modal]")) {
        return;
      }

      // Autocomplete option buttons / rows
      const acPickBtn = target.closest("[data-exp-ac-pick]");
      if (acPickBtn) {
        e.preventDefault();
        e.stopPropagation();
        const idx = Number(acPickBtn.dataset.expAcPick);
        const isEx = acPickBtn.dataset.expAcEx === "1";
        applyAutocompleteOption(expState.acOptions[idx], isEx);
        return;
      }
      const acRow = target.closest("[data-exp-ac-idx]");
      if (acRow) {
        const idx = Number(acRow.dataset.expAcIdx);
        applyAutocompleteOption(expState.acOptions[idx], false);
        return;
      }

      // Quick-add buttons
      const quickBtn = target.closest("[data-exp-quick]");
      if (quickBtn) {
        const kind = quickBtn.dataset.expQuick;
        if (kind === "unit" || kind === "trait" || kind === "item") {
          expState.composerMode = null;
          expState.searchKind = kind;
          expState.acOpen = true;
          expState.acFocusedIdx = 0;
          renderComposerSlot();
          renderChipsBar();
          renderAutocompleteMenu();
          const input = document.getElementById("expSearchInput");
          if (input) input.focus();
        } else if (kind === "unit_item") {
          expState.acOpen = false;
          expState.composerMode = expState.composerMode === "unit_item" ? null : "unit_item";
          renderAutocompleteMenu();
          renderComposerSlot();
          renderChipsBar();
        } else if (kind === "level") {
          expState.acOpen = false;
          expState.composerMode = expState.composerMode === "level" ? null : "level";
          renderAutocompleteMenu();
          renderComposerSlot();
          renderChipsBar();
        }
        return;
      }

      if (target.closest("[data-exp-clear]")) {
        clearAllFilters();
        return;
      }

      // Cohort buttons
      const rankBtn = target.closest("[data-exp-rank]");
      if (rankBtn) {
        expState.query.rank = rankBtn.dataset.expRank;
        commitQueryChange();
        return;
      }
      const daysBtn = target.closest("[data-exp-days]");
      if (daysBtn) {
        expState.query.days = Number(daysBtn.dataset.expDays) || 2;
        commitQueryChange();
        return;
      }
      const mgBtn = target.closest("[data-exp-mingames]");
      if (mgBtn) {
        expState.query.minGames = Number(mgBtn.dataset.expMingames) || 0;
        syncUrlFromQuery();
        renderCohortControls();
        renderResultsSlot();
        return;
      }

      // Presets
      const presetBtn = target.closest("[data-exp-preset]");
      if (presetBtn) {
        applyPreset(presetBtn.dataset.expPreset);
        return;
      }

      // Chip actions
      const toggleUnit = target.closest("[data-exp-toggle-unit]");
      if (toggleUnit) {
        toggleUnitFilterMode(toggleUnit.dataset.expToggleUnit);
        return;
      }
      const removeUnit = target.closest("[data-exp-remove-unit]");
      if (removeUnit) {
        removeUnitFilter(removeUnit.dataset.expRemoveUnit);
        return;
      }
      const openChipItem = target.closest("[data-exp-open-chip-item]");
      if (openChipItem) {
        const uid = openChipItem.dataset.expOpenChipItem;
        const alreadyOpen =
          expState.composerMode && typeof expState.composerMode === "object" && expState.composerMode.unitId === uid;
        expState.composerMode = alreadyOpen ? null : { type: "chip_item", unitId: uid };
        expState.composerSearch = "";
        renderComposerSlot();
        renderChipsBar();
        const inp = document.getElementById("expChipItemSearch");
        if (inp) inp.focus();
        return;
      }
      const pairBtn = target.closest("[data-exp-pair-unit]");
      if (pairBtn) {
        expState.composerMode = null;
        addUnitItemFilter(pairBtn.dataset.expPairUnit, pairBtn.dataset.expPairItem, false);
        return;
      }

      const toggleItem = target.closest("[data-exp-toggle-item]");
      if (toggleItem) {
        toggleItemFilterMode(toggleItem.dataset.expToggleItem);
        return;
      }
      const removeItem = target.closest("[data-exp-remove-item]");
      if (removeItem) {
        removeItemFilter(removeItem.dataset.expRemoveItem);
        return;
      }

      const toggleUI = target.closest("[data-exp-toggle-ui]");
      if (toggleUI) {
        const [u, i] = toggleUI.dataset.expToggleUi.split("|");
        toggleUnitItemFilterMode(u, i);
        return;
      }
      const removeUI = target.closest("[data-exp-remove-ui]");
      if (removeUI) {
        const [u, i] = removeUI.dataset.expRemoveUi.split("|");
        removeUnitItemFilter(u, i);
        return;
      }

      const toggleTrait = target.closest("[data-exp-toggle-trait]");
      if (toggleTrait) {
        toggleTraitFilterMode(toggleTrait.dataset.expToggleTrait);
        return;
      }
      const removeTrait = target.closest("[data-exp-remove-trait]");
      if (removeTrait) {
        removeTraitFilter(removeTrait.dataset.expRemoveTrait);
        return;
      }

      if (target.closest("[data-exp-remove-level]")) {
        setLevelFilter(null);
        return;
      }

      const setLvlBtn = target.closest("[data-exp-set-level]");
      if (setLvlBtn) {
        setLevelFilter(Number(setLvlBtn.dataset.expSetLevel));
        return;
      }

      // Composer controls
      if (target.closest("[data-exp-close-composer]")) {
        expState.composerMode = null;
        renderComposerSlot();
        renderChipsBar();
        return;
      }
      if (target.closest("[data-exp-comp-toggle-mode]")) {
        expState.composerExclude = !expState.composerExclude;
        renderComposerSlot();
        return;
      }
      if (target.closest("[data-exp-comp-submit]")) {
        if (expState.composerUnitId && expState.composerItemId) {
          addUnitItemFilter(expState.composerUnitId, expState.composerItemId, expState.composerExclude);
          expState.composerMode = null;
          renderComposerSlot();
        } else {
          const bridge = getBridge();
          if (bridge && typeof bridge.showToast === "function") {
            bridge.showToast("Vui lòng chọn cả Tướng và Trang Bị.");
          }
        }
        return;
      }

      // Tabs & sorting
      const tabBtn = target.closest("[data-exp-tab]");
      if (tabBtn) {
        setTab(tabBtn.dataset.expTab);
        return;
      }
      const sortBtn = target.closest("[data-exp-sort]");
      if (sortBtn) {
        handleSortToggle(sortBtn.dataset.expSort);
        return;
      }

      const itemCatBtn = target.closest("[data-exp-item-cat]");
      if (itemCatBtn) {
        expState.itemCategory = itemCatBtn.dataset.expItemCat;
        renderResultsSlot();
        return;
      }

      // Row drill-down actions
      const rAddUnit = target.closest("[data-exp-row-add-unit]");
      if (rAddUnit) {
        addUnitFilter(rAddUnit.dataset.expRowAddUnit, false);
        return;
      }
      const rExUnit = target.closest("[data-exp-row-ex-unit]");
      if (rExUnit) {
        addUnitFilter(rExUnit.dataset.expRowExUnit, true);
        return;
      }
      const rAddItem = target.closest("[data-exp-row-add-item]");
      if (rAddItem) {
        addItemFilter(rAddItem.dataset.expRowAddItem, false);
        return;
      }
      const rExItem = target.closest("[data-exp-row-ex-item]");
      if (rExItem) {
        addItemFilter(rExItem.dataset.expRowExItem, true);
        return;
      }
      const rAddTrait = target.closest("[data-exp-row-add-trait]");
      if (rAddTrait) {
        const [tid, tIdx] = rAddTrait.dataset.expRowAddTrait.split("|");
        addTraitFilter(tid, Number(tIdx) || 0, false);
        return;
      }
      const rExTrait = target.closest("[data-exp-row-ex-trait]");
      if (rExTrait) {
        const [tid, tIdx] = rExTrait.dataset.expRowExTrait.split("|");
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
      const rAddBuild = target.closest("[data-exp-row-add-build]");
      if (rAddBuild) {
        const [u, itemsCsv] = rAddBuild.dataset.expRowAddBuild.split("|");
        const items = String(itemsCsv || "").split(",").filter(Boolean);
        resetPresetFlag();
        for (const iid of items) {
          const exists = expState.query.includeUnitItems.some((x) => x.unit_id === u && x.item_id === iid);
          if (!exists) expState.query.includeUnitItems.push({ unit_id: u, item_id: iid });
        }
        commitQueryChange();
        return;
      }

      // Board synthesizer controls
      const bLvlBtn = target.closest("[data-exp-board-lvl]");
      if (bLvlBtn) {
        expState.boardTargetLevel = Number(bLvlBtn.dataset.expBoardLvl) || 8;
        expState.synthesizedBoard = synthesizeOffMetaBoard();
        renderResultsSlot();
        return;
      }

      if (target.closest("[data-exp-open-builder]")) {
        const bridge = getBridge();
        const board = expState.synthesizedBoard || synthesizeOffMetaBoard();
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

      // Prevent [data-trait-id] hover cells inside Explorer from bubbling to Builder's toggleTraitLock
      if (target.closest("[data-trait-id]")) {
        e.stopPropagation();
      }
    });

    // Outside click closes autocomplete & inline chip popover
    document.addEventListener("click", (e) => {
      if (expState.acOpen && !e.target.closest?.(".exp-autocomplete-wrap") && !e.target.closest?.("[data-exp-quick]")) {
        expState.acOpen = false;
        renderAutocompleteMenu();
      }
      if (
        expState.composerMode &&
        typeof expState.composerMode === "object" &&
        !e.target.closest?.(".exp-chip-popover") &&
        !e.target.closest?.("[data-exp-open-chip-item]")
      ) {
        expState.composerMode = null;
        renderChipsBar();
      }
    });
  }

  // ---------------------------------------------------------------------------
  // Lifecycle Hooks (tft:catalog-ready & tft:route-change)
  // ---------------------------------------------------------------------------
  function activateExplorer(searchStr) {
    if (!expState.mounted) {
      if (!mountExplorerShell()) return;
    }

    const incomingSearch = typeof searchStr === "string" ? searchStr : window.location.search || "";
    if (expState.lastParsedSearch !== incomingSearch) {
      expState.query = parseQueryFromUrl(incomingSearch);
      expState.lastParsedSearch = incomingSearch;
      const tabMeta = getTabMeta(expState.query.tab);
      expState.sortBy = tabMeta.defaultSort;
      expState.sortDir = tabMeta.defaultDir;
      expState.boardTargetLevel = expState.query.level;
    }

    renderChipsAndControls();
    executeExplorerQuery();
  }

  function checkAndActivate(detail = null) {
    const bridge = getBridge();
    const activeRoute = detail?.route || (bridge && typeof bridge.getActiveRoute === "function" ? bridge.getActiveRoute() : "");
    if (activeRoute !== "explorer") return;
    activateExplorer(typeof detail?.search === "string" ? detail.search : window.location.search);
  }

  window.addEventListener("tft:catalog-ready", (ev) => {
    expState.catalogReady = true;
    // Re-parse URL once catalog is ready so names/IDs resolve cleanly
    if (expState.mounted) {
      expState.lastParsedSearch = null;
    }
    checkAndActivate(ev?.detail);
  });

  window.addEventListener("tft:route-change", (ev) => {
    checkAndActivate(ev?.detail);
  });

  window.addEventListener("popstate", () => {
    checkAndActivate({ search: window.location.search });
  });

  function bootstrap() {
    const bridge = getBridge();
    if (!bridge) return;
    const st = typeof bridge.getState === "function" ? bridge.getState() : null;
    if (st && Array.isArray(st.champions) && st.champions.length > 0) {
      expState.catalogReady = true;
    }
    if (typeof bridge.getActiveRoute === "function" && bridge.getActiveRoute() === "explorer") {
      activateExplorer(window.location.search);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap, { once: true });
  } else {
    bootstrap();
  }

  window.TFTExplorer = {
    activate: activateExplorer,
    getQuery: () => ({ ...expState.query }),
    applyPreset,
    clearAllFilters,
  };
})();
