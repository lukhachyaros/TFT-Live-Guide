(() => {
  "use strict";

  const METATFT_STAT_API = "https://api-hc.metatft.com/tft-stat-api";
  const DEFAULT_DETAIL_PARAMS =
    "queue=1100&patch=current&days=2&rank=diamond,master,grandmaster,challenger&permit_filter_adjustment=true";

  const COST_TIERS = [1, 2, 3, 4, 5, 7];

  const ITEM_CATEGORIES = [
    { key: "craftable", label: "Trang Bị Lớn" },
    { key: "artifact", label: "Tạo Tác" },
    { key: "emblem", label: "Ấn Tộc/Hệ" },
    { key: "radiant", label: "Ánh Sáng" },
    { key: "support", label: "Hỗ Trợ" },
    { key: "component", label: "Mảnh" },
    { key: "all", label: "Tất cả" },
  ];

  const COMPONENT_ORDER = [
    "DA_Component_BFSword",
    "DA_Component_RecurveBow",
    "DA_Component_NeedlesslyLargeRod",
    "DA_Component_TearOfTheGoddess",
    "DA_Component_ChainVest",
    "DA_Component_NegatronCloak",
    "DA_Component_GiantsBelt",
    "DA_Component_SparringGloves",
    "DA_Component_Spatula",
    "DA_Component_FryingPan",
  ];

  const TRAIT_STYLE_META = {
    4: { key: "prismatic", cls: "trait-hex--prismatic", label: "Kim Cương" },
    3: { key: "gold", cls: "trait-hex--gold", label: "Vàng" },
    2: { key: "silver", cls: "trait-hex--silver", label: "Bạc" },
    1: { key: "bronze", cls: "trait-hex--bronze", label: "Đồng" },
    5: { key: "unique", cls: "trait-hex--unique", label: "Độc Nhất" },
    0: { key: "inactive", cls: "trait-hex--inactive", label: "Thường" },
  };

  const RICH_TOKEN_CLASSES = {
    ad: "spell-tok--ad",
    ap: "spell-tok--ap",
    true: "spell-tok--true",
    hp: "spell-tok--hp",
    shield: "spell-tok--shield",
    armor: "spell-tok--armor",
    mr: "spell-tok--mr",
    as: "spell-tok--as",
    kw: "spell-tok--kw",
    gold: "aug-tok--gold",
    mana: "aug-tok--mana",
    crit: "aug-tok--crit",
    stat: "aug-tok--stat",
  };

  const dataStore = {
    units: { status: "idle", payload: null, promise: null },
    items: { status: "idle", payload: null, promise: null },
    traits: { status: "idle", payload: null, promise: null },
  };

  const detailCache = {
    units: new Map(),
    items: new Map(),
  };

  const uiState = {
    units: {
      mounted: false,
      view: "list",
      search: "",
      star: "all",
      costs: new Set(),
      trait: "",
      damage: "all",
      unlockOnly: false,
      sortKey: "pick_rate",
      sortDir: "desc",
      expandedId: null,
      drawerBuildSort: "delta",
    },
    items: {
      mounted: false,
      category: "craftable",
      selectedComps: [],
      search: "",
      sortKey: "pick_rate",
      sortDir: "desc",
      expandedId: null,
    },
    traits: {
      mounted: false,
      view: "breakpoints",
      search: "",
      tierStyle: "all",
      emblemOnly: false,
      sortKey: "pick_rate",
      sortDir: "desc",
      expandedKey: null,
    },
  };

  /* --------------------------------------------------------------------------
     1. Bridge & Safe Utilities
     -------------------------------------------------------------------------- */
  function getBridge() {
    return window.TFTStatsBridge || null;
  }

  function escapeHtml(val) {
    const b = getBridge();
    if (b && typeof b.escapeHtml === "function") return b.escapeHtml(val);
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function foldSearch(val) {
    const b = getBridge();
    if (b && typeof b.foldSearch === "function") return b.foldSearch(val);
    return String(val ?? "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "d")
      .toLowerCase()
      .trim();
  }

  function resolveAssetUrl(path) {
    if (!path) return "";
    const b = getBridge();
    if (b && typeof b.resolveAssetUrl === "function") return b.resolveAssetUrl(path);
    const cleaned = String(path).replace(/^\/+/, "");
    const base = b && typeof b.getAppBase === "function" ? b.getAppBase() : "./";
    return `${base}${cleaned}`;
  }

  function resolveRouteHref(routePath) {
    const b = getBridge();
    if (b && typeof b.routeHref === "function") return b.routeHref(routePath);
    const base = b && typeof b.getAppBase === "function" ? b.getAppBase() : "/";
    const clean = String(routePath || "").replace(/^\/+/, "");
    return `${base}${clean}`;
  }

  function navigateTo(routePath) {
    const b = getBridge();
    if (b && typeof b.navigate === "function") {
      b.navigate(routePath);
      return;
    }
    window.location.assign(resolveRouteHref(routePath));
  }

  let _catalogMapCache = null;

  function getCatalogSig() {
    const b = getBridge();
    const st = b && typeof b.getState === "function" ? b.getState() || {} : {};
    const cLen = Array.isArray(st.champions) ? st.champions.length : 0;
    const iLen = Array.isArray(st.items) ? st.items.length : 0;
    const tLen = Array.isArray(st.traits) ? st.traits.length : 0;
    const compLen = Array.isArray(st.comps) ? st.comps.length : 0;
    return `${cLen}|${iLen}|${tLen}|${compLen}`;
  }

  function getCatalogMaps() {
    const b = getBridge();
    const st = b && typeof b.getState === "function" ? b.getState() || {} : {};
    const champs = Array.isArray(st.champions) ? st.champions : [];
    const items = Array.isArray(st.items) ? st.items : [];
    const traits = Array.isArray(st.traits) ? st.traits : [];
    const comps = Array.isArray(st.comps) ? st.comps : [];

    if (
      _catalogMapCache &&
      _catalogMapCache.champs === champs &&
      _catalogMapCache.items === items &&
      _catalogMapCache.traits === traits &&
      _catalogMapCache.comps === comps
    ) {
      return _catalogMapCache;
    }

    const champById = new Map();
    for (const c of champs) {
      if (c && c.id) champById.set(c.id, c);
    }
    const itemById = new Map();
    for (const it of items) {
      if (it && it.id) itemById.set(it.id, it);
    }
    const traitById = new Map();
    for (const tr of traits) {
      if (tr && tr.id) traitById.set(tr.id, tr);
    }
    _catalogMapCache = { champs, items, traits, comps, champById, itemById, traitById };
    return _catalogMapCache;
  }

  function costClass(cost) {
    const n = Number(cost) || 1;
    const clamped = n >= 1 && n <= 7 ? n : 1;
    return `cost-${clamped}`;
  }

  function traitStyleMeta(styleCode) {
    return TRAIT_STYLE_META[Number(styleCode)] || TRAIT_STYLE_META[0];
  }

  function placeClass(avg) {
    const n = Number(avg);
    if (!Number.isFinite(n) || n <= 0) return "stat-place--b";
    if (n <= 3.8) return "stat-place--s";
    if (n <= 4.25) return "stat-place--a";
    if (n <= 4.6) return "stat-place--b";
    if (n <= 4.95) return "stat-place--c";
    return "stat-place--d";
  }

  function deltaClass(delta) {
    const n = Number(delta);
    if (!Number.isFinite(n)) return "stat-delta--flat";
    if (n <= -0.4) return "stat-delta--great";
    if (n <= -0.1) return "stat-delta--good";
    if (n <= 0.09) return "stat-delta--flat";
    if (n <= 0.34) return "stat-delta--warn";
    return "stat-delta--bad";
  }

  function top4Class(pct) {
    const n = Number(pct);
    if (!Number.isFinite(n)) return "stat-top4--mid";
    if (n >= 58) return "stat-top4--high";
    if (n >= 46) return "stat-top4--mid";
    return "stat-top4--low";
  }

  function top4BarClass(pct) {
    const n = Number(pct);
    if (!Number.isFinite(n)) return "stat-bar-fill--mid";
    if (n >= 55) return "stat-bar-fill--high";
    if (n >= 46) return "stat-bar-fill--mid";
    return "stat-bar-fill--low";
  }

  function winClass(pct) {
    const n = Number(pct);
    if (!Number.isFinite(n)) return "stat-win--low";
    if (n >= 18) return "stat-win--high";
    if (n >= 13) return "stat-win--mid";
    return "stat-win--low";
  }

  function compTierBadgeClass(tier) {
    const t = String(tier || "").toUpperCase();
    if (t === "S+") return "stats-tier-badge--sp";
    if (t === "S") return "stats-tier-badge--s";
    if (t === "A") return "stats-tier-badge--a";
    if (t === "B") return "stats-tier-badge--b";
    return "stats-tier-badge--c";
  }

  function fmtPlace(val) {
    const n = Number(val);
    return Number.isFinite(n) && n > 0 ? n.toFixed(2) : "—";
  }

  function fmtDelta(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    const sign = n > 0.004 ? "+" : "";
    return `${sign}${n.toFixed(2)}`;
  }

  function fmtPct(val, digits = 1) {
    const n = Number(val);
    return Number.isFinite(n) ? `${n.toFixed(digits)}%` : "—";
  }

  function fmtGames(n) {
    const v = Number(n);
    if (!Number.isFinite(v) || v <= 0) return "0";
    if (v >= 1000000) return `${(v / 1000000).toFixed(2)}M`;
    if (v >= 10000) return `${(v / 1000).toFixed(1)}K`;
    return v.toLocaleString("vi-VN");
  }

  function computePickPerLobby(item, totalGames) {
    const pr = Number(item?.pick_rate);
    const playPct = Number(item?.play_pct);
    if (Number.isFinite(pr) && pr > 0 && Number.isFinite(playPct) && playPct > 0) {
      return { perLobby: pr, gamePct: playPct };
    }
    const games = Number(item?.games);
    const total = Number(totalGames);
    if (Number.isFinite(games) && games > 0 && Number.isFinite(total) && total > 0) {
      const lobbyVal = (games / total) * 8;
      return {
        perLobby: lobbyVal,
        gamePct: (games / total) * 100,
      };
    }
    if (Number.isFinite(pr) && pr > 0) {
      if (pr <= 8) {
        return { perLobby: pr, gamePct: (pr / 8) * 100 };
      }
      return { perLobby: (pr / 100) * 8, gamePct: pr };
    }
    return { perLobby: 0, gamePct: 0 };
  }

  function renderRichText(raw) {
    let html = escapeHtml(String(raw || "").trim());
    if (!html) return "";
    for (const [tag, cls] of Object.entries(RICH_TOKEN_CLASSES)) {
      const re = new RegExp(`\\[${tag}\\]([\\s\\S]*?)\\[\\/${tag}\\]`, "gi");
      html = html.replace(re, (_, inner) => `<span class="${cls}">${inner}</span>`);
    }
    return html;
  }

  function computeStatsFromPlaces(places) {
    if (!Array.isArray(places) || places.length < 8) return null;
    let total = 0;
    let weighted = 0;
    let top4 = 0;
    const wins = Number(places[0]) || 0;
    for (let i = 0; i < 8; i++) {
      const c = Number(places[i]) || 0;
      total += c;
      weighted += c * (i + 1);
      if (i < 4) top4 += c;
    }
    if (total <= 0) return null;
    return {
      games: total,
      avg_place: weighted / total,
      top4_rate: (top4 / total) * 100,
      win_rate: (wins / total) * 100,
      places: places.slice(0, 8).map((x) => Number(x) || 0),
    };
  }

  function renderPlaceHistogramHtml(places) {
    if (!Array.isArray(places) || places.length < 8) return "";
    const nums = places.slice(0, 8).map((n) => Math.max(0, Number(n) || 0));
    const total = nums.reduce((a, b) => a + b, 0);
    if (total <= 0) return "";
    const pcts = nums.map((n) => (n / total) * 100);
    const maxPct = Math.max(...pcts, 1);

    const cols = pcts
      .map((pct, idx) => {
        const h = Math.max(4, Math.round((pct / maxPct) * 100));
        const barCls =
          idx === 0
            ? "place-hist-bar--p1"
            : idx === 1
              ? "place-hist-bar--p2"
              : idx === 2
                ? "place-hist-bar--p3"
                : idx === 3
                  ? "place-hist-bar--p4"
                  : "place-hist-bar--bot";
        return `
          <div class="place-hist-col" title="Hạng #${idx + 1}: ${pct.toFixed(1)}% (${fmtGames(nums[idx])} trận)">
            <span class="place-hist-pct">${pct >= 10 ? Math.round(pct) : pct.toFixed(1)}%</span>
            <div class="place-hist-bar-track">
              <div class="place-hist-bar ${barCls}" style="height:${h}%"></div>
            </div>
            <span class="place-hist-label">#${idx + 1}</span>
          </div>
        `;
      })
      .join("");

    return `<div class="place-hist" role="img" aria-label="Biểu đồ phân bổ thứ hạng từ 1 đến 8">${cols}</div>`;
  }

  /* --------------------------------------------------------------------------
     2. Shared Contextual 4-Pill Sub-Navigation
     -------------------------------------------------------------------------- */
  function renderSubnavHtml(activeKey) {
    const items = [
      { key: "units", route: "/units", label: "Tướng", cls: "" },
      { key: "items", route: "/items", label: "Trang Bị", cls: "" },
      { key: "traits", route: "/traits", label: "Tộc / Hệ", cls: "" },
      { key: "explorer", route: "/explorer", label: "Explorer", cls: " stats-subnav-pill--explorer" },
    ];
    return `
      <nav class="stats-subnav" aria-label="Điều hướng nhóm thống kê Mùa 19">
        ${items
          .map((tab) => {
            const isActive = tab.key === activeKey;
            return `
              <a
                class="stats-subnav-pill${tab.cls}${isActive ? " is-active" : ""}"
                href="${escapeHtml(resolveRouteHref(tab.route))}"
                data-stats-nav="${escapeHtml(tab.route)}"
                ${isActive ? 'aria-current="page"' : ""}
              >${escapeHtml(tab.label)}</a>
            `;
          })
          .join("")}
      </nav>
    `;
  }

  /* --------------------------------------------------------------------------
     3. Dual-Mode Data Loader & On-Demand Live Detail Loaders
     -------------------------------------------------------------------------- */
  async function fetchJsonWithTimeout(url, timeoutMs = 6500) {
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
    try {
      const resp = await fetch(url, {
        headers: { Accept: "application/json" },
        signal: controller ? controller.signal : undefined,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      return await resp.json();
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function buildCatalogFallbackPayload(kind) {
    const { champs, items, traits, comps, champById } = getCatalogMaps();
    if (kind === "units") {
      return {
        set: 19,
        patch: "19.2",
        rank_label: "Kim Cương+",
        total_games: 0,
        updated_at: "",
        units: champs.map((c) => ({
          id: c.id,
          name: c.name_vi || c.name || c.id,
          name_vi: c.name_vi || c.name || c.id,
          name_en: c.name_en || c.name || c.id,
          cost: c.cost || 1,
          traits: c.traits || [],
          trait_names: c.trait_names || [],
          icon_url: c.icon_url || "",
          role: c.role || "",
          role_vi: c.role_vi || "",
          damage_type: c.damage_type || "hybrid",
          is_unlockable: Boolean(c.is_unlockable),
          has_stats: false,
          games: 0,
          pick_rate: 0,
          avg_place: 0,
          delta: 0,
          top4_rate: 0,
          win_rate: 0,
          places: [],
          star_stats: {},
          top_items: [],
          top_builds: [],
          best_pairs: [],
          top_comps: comps
            .filter((comp) => Array.isArray(comp.units) && comp.units.some((u) => (u.champion_id || u.id) === c.id))
            .slice(0, 4)
            .map((comp) => ({ id: comp.id, name: comp.name, tier: comp.tier, avg_placement: comp.avg_placement })),
        })),
      };
    }
    if (kind === "items") {
      return {
        set: 19,
        patch: "19.2",
        rank_label: "Kim Cương+",
        total_games: 0,
        updated_at: "",
        items: items.map((it) => ({
          id: it.id,
          name: it.name_vi || it.name || it.id,
          name_vi: it.name_vi || it.name || it.id,
          name_en: it.name_en || it.name || it.id,
          category: it.category || "craftable",
          icon_url: it.icon_url || "",
          components: it.components || [],
          desc_vi: it.desc_vi || it.desc || "",
          desc_rich: it.desc_rich || it.desc_vi || it.desc || "",
          stats: it.stats || [],
          has_stats: false,
          games: 0,
          pick_rate: 0,
          avg_place: 0,
          delta: 0,
          adj_delta: null,
          top4_rate: 0,
          win_rate: 0,
          places: [],
          best_holders: [],
        })),
      };
    }
    const tiers = [];
    for (const tr of traits) {
      const bps = Array.isArray(tr.breakpoints) && tr.breakpoints.length ? tr.breakpoints : [1];
      const traitUnits = champs
        .filter((c) => Array.isArray(c.traits) && c.traits.includes(tr.id))
        .sort((a, b) => (a.cost || 1) - (b.cost || 1))
        .map((c) => ({ id: c.id, name: c.name_vi || c.name, cost: c.cost || 1, icon_url: c.icon_url || "" }));
      const hasEmblem = items.some(
        (it) => it.category === "emblem" && Array.isArray(it.associated_traits) && it.associated_traits.includes(tr.id)
      );
      bps.forEach((bp, idx) => {
        const style = Number(tr.breakpoint_styles?.[String(bp)] ?? (tr.is_unique ? 5 : 1));
        const eff = (tr.effects || []).find((e) => Number(e.min_units) === Number(bp));
        tiers.push({
          key: `${tr.id}_${idx + 1}`,
          trait_id: tr.id,
          name: tr.name_vi || tr.name || tr.id,
          name_vi: tr.name_vi || tr.name || tr.id,
          name_en: tr.name_en || tr.name || tr.id,
          icon_url: tr.icon_url || "",
          tier_index: idx + 1,
          min_units: bp,
          tier_label: traitStyleMeta(style).label,
          style,
          is_unique: Boolean(tr.is_unique),
          has_emblem: hasEmblem,
          has_stats: false,
          games: 0,
          pick_rate: 0,
          avg_place: 0,
          delta: 0,
          top4_rate: 0,
          win_rate: 0,
          places: [],
          breakpoints: bps,
          effect_desc: eff?.desc_vi || "",
          units: traitUnits,
          top_comps: [],
        });
      });
    }
    void champById;
    return {
      set: 19,
      patch: "19.2",
      rank_label: "Kim Cương+",
      total_games: 0,
      updated_at: "",
      tiers,
    };
  }

  async function loadStatsData(kind) {
    const slot = dataStore[kind];
    if (slot.status === "ready" && slot.payload) return slot.payload;
    if (slot.promise) return slot.promise;

    slot.status = "loading";
    slot.promise = (async () => {
      const b = getBridge();
      const apiBase = b && typeof b.getApiBase === "function" ? String(b.getApiBase() || "").replace(/\/+$/, "") : "";
      const isStatic = b && typeof b.isStaticMode === "function" ? Boolean(b.isStaticMode()) : false;
      const staticUrl =
        b && typeof b.resolveDataUrl === "function"
          ? b.resolveDataUrl(`stats_${kind}.json`)
          : `./data/stats_${kind}.json`;

      const candidates = [];
      if (!isStatic) {
        candidates.push(`${apiBase}/api/stats/${kind}`);
      } else if (apiBase) {
        candidates.push(staticUrl);
        candidates.push(`${apiBase}/api/stats/${kind}`);
      }
      if (!candidates.includes(staticUrl)) {
        candidates.push(staticUrl);
      }

      for (const url of candidates) {
        try {
          const data = await fetchJsonWithTimeout(url, 6000);
          if (data && typeof data === "object") {
            slot.payload = data;
            slot.status = "ready";
            return data;
          }
        } catch {
          // Try next fallback source
        }
      }

      const fallback = buildCatalogFallbackPayload(kind);
      slot.payload = fallback;
      slot.status = "ready";
      return fallback;
    })().finally(() => {
      slot.promise = null;
    });

    return slot.promise;
  }

  function normalizeUnitDetailResponse(raw, unitBaseline) {
    if (!raw || typeof raw !== "object") return null;
    const { itemById } = getCatalogMaps();

    const starStats = {};
    if (raw.star_stats && typeof raw.star_stats === "object") {
      for (const [k, v] of Object.entries(raw.star_stats)) {
        if (v && typeof v === "object") starStats[String(k)] = v;
      }
    }

    const starAcc = {
      1: [0, 0, 0, 0, 0, 0, 0, 0],
      2: [0, 0, 0, 0, 0, 0, 0, 0],
      3: [0, 0, 0, 0, 0, 0, 0, 0],
    };
    const totalPlaces = [0, 0, 0, 0, 0, 0, 0, 0];
    const anyItemPlaces = [0, 0, 0, 0, 0, 0, 0, 0];
    const threeItemPlaces = [0, 0, 0, 0, 0, 0, 0, 0];
    if (Array.isArray(raw.levels)) {
      for (const row of raw.levels) {
        const star = Number(Array.isArray(row.lvl_items) ? row.lvl_items[0] : row.star);
        const itemCnt = Array.isArray(row.lvl_items) && row.lvl_items.length >= 2 ? Number(row.lvl_items[1]) || 0 : 0;
        const places = Array.isArray(row.places) ? row.places : [];
        if (places.length >= 8) {
          for (let i = 0; i < 8; i++) {
            const c = Number(places[i]) || 0;
            totalPlaces[i] += c;
            if (starAcc[star]) starAcc[star][i] += c;
            if (itemCnt >= 1) anyItemPlaces[i] += c;
            if (itemCnt >= 3) threeItemPlaces[i] += c;
          }
        } else if (star >= 1 && star <= 3 && !starStats[String(star)] && (row.avg_place || row.games)) {
          starStats[String(star)] = {
            games: Number(row.games) || 0,
            share: Number(row.share ?? row.rate) || 0,
            rate: Number(row.rate ?? row.share) || 0,
            avg_place: Number(row.avg_place) || 0,
            top4_rate: Number(row.top4_rate) || 0,
            win_rate: Number(row.win_rate) || 0,
          };
        }
      }
    } else if (raw.levels && typeof raw.levels === "object") {
      for (const [k, v] of Object.entries(raw.levels)) {
        if (v && typeof v === "object" && !starStats[String(k)]) {
          starStats[String(k)] = v;
        }
      }
    }

    const overallStats = computeStatsFromPlaces(totalPlaces);
    const anyItemStats = computeStatsFromPlaces(anyItemPlaces);
    const threeItemStats = computeStatsFromPlaces(threeItemPlaces);

    const totalUnitGames = overallStats?.games || Number(raw.games) || Number(unitBaseline?.games) || 0;
    const baseAvg = overallStats?.avg_place || Number(raw.avg_place) || Number(unitBaseline?.avg_place) || 4.5;
    const itemAvgPlace =
      anyItemStats && anyItemStats.games >= 20
        ? anyItemStats.avg_place
        : Number(raw.item_avg_place) > 0
          ? Number(raw.item_avg_place)
          : Number(unitBaseline?.item_avg_place) > 0
            ? Number(unitBaseline.item_avg_place)
            : null;
    const threeItemAvgPlace =
      threeItemStats && threeItemStats.games >= 20
        ? threeItemStats.avg_place
        : Number(raw.three_item_avg_place) > 0
          ? Number(raw.three_item_avg_place)
          : Number(unitBaseline?.three_item_avg_place) > 0
            ? Number(unitBaseline.three_item_avg_place)
            : null;
    const effItemBase = itemAvgPlace ?? baseAvg;
    const effThreeBase = threeItemAvgPlace ?? effItemBase;

    for (const s of [1, 2, 3]) {
      if (starStats[String(s)]) continue;
      const st = computeStatsFromPlaces(starAcc[s]);
      if (st && st.games > 0) {
        starStats[String(s)] = {
          games: st.games,
          share: totalUnitGames > 0 ? (st.games / totalUnitGames) * 100 : 0,
          rate: totalUnitGames > 0 ? (st.games / totalUnitGames) * 100 : 0,
          avg_place: st.avg_place,
          top4_rate: st.top4_rate,
          win_rate: st.win_rate,
        };
      }
    }

    const rawItems = Array.isArray(raw.top_items) && raw.top_items.length ? raw.top_items : raw.items;
    const topItems = [];
    if (Array.isArray(rawItems)) {
      for (const row of rawItems) {
        const iid = row.item_id || row.itemName || row.id;
        if (!iid) continue;
        const meta = itemById.get(iid);
        if ((row.category || meta?.category) === "component") continue;
        if (Array.isArray(row.places) && row.places.length >= 8 && !row.avg_place) {
          const st = computeStatsFromPlaces(row.places);
          if (!st || st.games < 15) continue;
          topItems.push({
            item_id: iid,
            name: meta?.name_vi || meta?.name || iid,
            category: meta?.category || "craftable",
            icon_url: meta?.icon_url || `/static/assets/items/${iid}.webp`,
            games: st.games,
            avg_place: st.avg_place,
            delta: st.avg_place - effItemBase,
            delta_overall: st.avg_place - baseAvg,
            top4_rate: st.top4_rate,
            win_rate: st.win_rate,
          });
        } else if (Number(row.avg_place) > 0) {
          topItems.push({
            item_id: iid,
            name: row.name || meta?.name_vi || meta?.name || iid,
            category: row.category || meta?.category || "craftable",
            icon_url: row.icon_url || meta?.icon_url || `/static/assets/items/${iid}.webp`,
            games: Number(row.games) || 0,
            avg_place: Number(row.avg_place),
            delta: Number.isFinite(Number(row.delta)) ? Number(row.delta) : Number(row.avg_place) - effItemBase,
            delta_overall: Number.isFinite(Number(row.delta_overall))
              ? Number(row.delta_overall)
              : Number(row.avg_place) - baseAvg,
            top4_rate: Number(row.top4_rate) || 0,
            win_rate: Number(row.win_rate) || 0,
          });
        }
      }
      topItems.sort((a, b) => a.delta - b.delta || b.games - a.games);
    }

    const rawBuilds = Array.isArray(raw.top_builds) && raw.top_builds.length ? raw.top_builds : raw.builds;
    const topBuilds = [];
    const seenBuilds = new Set();
    if (Array.isArray(rawBuilds)) {
      for (const row of rawBuilds) {
        const parts = Array.isArray(row.items)
          ? row.items.filter(Boolean)
          : String(row.buildNames || "")
              .split("|")
              .map((s) => s.trim())
              .filter(Boolean);
        if (parts.length < 2) continue;
        if (parts.some((iid) => itemById.get(iid)?.category === "component")) continue;
        const bKey = [...parts].slice(0, 3).sort().join("|");
        if (seenBuilds.has(bKey)) continue;
        seenBuilds.add(bKey);
        const bBase = parts.length >= 3 ? effThreeBase : effItemBase;
        if (Array.isArray(row.places) && row.places.length >= 8 && !row.avg_place) {
          const st = computeStatsFromPlaces(row.places);
          if (!st || st.games < 10) continue;
          topBuilds.push({
            items: parts.slice(0, 3),
            games: st.games,
            avg_place: st.avg_place,
            delta: st.avg_place - bBase,
            delta_overall: st.avg_place - baseAvg,
            win_rate: st.win_rate,
            top4_rate: st.top4_rate,
          });
        } else if (Number(row.avg_place) > 0) {
          topBuilds.push({
            items: parts.slice(0, 3),
            games: Number(row.games) || 0,
            avg_place: Number(row.avg_place),
            delta: Number.isFinite(Number(row.delta)) ? Number(row.delta) : Number(row.avg_place) - bBase,
            delta_overall: Number.isFinite(Number(row.delta_overall))
              ? Number(row.delta_overall)
              : Number(row.avg_place) - baseAvg,
            win_rate: Number(row.win_rate) || 0,
            top4_rate: Number(row.top4_rate) || 0,
          });
        }
      }
      topBuilds.sort((a, b) => a.delta - b.delta || b.games - a.games);
    }

    return {
      games: totalUnitGames,
      avg_place: baseAvg,
      item_avg_place: itemAvgPlace,
      three_item_avg_place: threeItemAvgPlace,
      places: (Array.isArray(raw.places) && raw.places.length === 8 ? raw.places : overallStats?.places) || unitBaseline?.places || [],
      star_stats: Object.keys(starStats).length ? starStats : null,
      top_items: topItems.slice(0, 30),
      top_builds: topBuilds.slice(0, 24),
    };
  }

  async function fetchUnitDetail(unitId, unitBaseline) {
    if (detailCache.units.has(unitId)) return detailCache.units.get(unitId);

    const b = getBridge();
    const apiBase = b && typeof b.getApiBase === "function" ? String(b.getApiBase() || "").replace(/\/+$/, "") : "";
    const isStatic = b && typeof b.isStaticMode === "function" ? Boolean(b.isStaticMode()) : false;

    const directUrl = `${METATFT_STAT_API}/unit_detail?${DEFAULT_DETAIL_PARAMS}&unit=${encodeURIComponent(unitId)}`;
    const backendUrl = `${apiBase}/api/stats/units/${encodeURIComponent(unitId)}`;
    const urls = isStatic
      ? apiBase
        ? [directUrl, backendUrl]
        : [directUrl]
      : [backendUrl, directUrl];

    for (const url of urls) {
      try {
        const raw = await fetchJsonWithTimeout(url, 6000);
        const normalized = normalizeUnitDetailResponse(raw, unitBaseline);
        if (normalized) {
          detailCache.units.set(unitId, normalized);
          return normalized;
        }
      } catch {
        // Fallback to next URL or preloaded data
      }
    }
    return null;
  }

  function normalizeItemDetailResponse(raw) {
    if (!raw || typeof raw !== "object") return null;
    const { champById } = getCatalogMaps();

    const precomputed = Array.isArray(raw.best_holders)
      ? raw.best_holders
      : Array.isArray(raw.holders)
        ? raw.holders
        : null;
    if (precomputed && precomputed.length && !raw.units_overall) {
      return {
        best_holders: precomputed,
        games: Number(raw.games) || 0,
      };
    }

    const overallMap = new Map();
    if (Array.isArray(raw.units_overall)) {
      for (const row of raw.units_overall) {
        const uid = row.unit || row.unit_id;
        const st = computeStatsFromPlaces(row.places);
        if (uid && st) overallMap.set(uid, st.avg_place);
      }
    }

    const holders = [];
    if (Array.isArray(raw.units)) {
      for (const row of raw.units) {
        const uid = row.unit || row.unit_id;
        if (!uid) continue;
        const champ = champById.get(uid);
        if (Array.isArray(row.places) && row.places.length >= 8 && !row.avg_place) {
          const st = computeStatsFromPlaces(row.places);
          if (!st || st.games < 15) continue;
          const base = overallMap.get(uid) ?? 4.5;
          holders.push({
            unit_id: uid,
            name: champ?.name_vi || champ?.name || uid,
            cost: champ?.cost || 1,
            icon_url: champ?.icon_url || `/static/assets/champions/${uid}.webp`,
            games: st.games,
            avg_place: st.avg_place,
            delta: st.avg_place - base,
            top4_rate: st.top4_rate,
            win_rate: st.win_rate,
          });
        } else if (Number(row.avg_place) > 0) {
          holders.push({
            unit_id: uid,
            name: row.name || champ?.name_vi || champ?.name || uid,
            cost: row.cost || champ?.cost || 1,
            icon_url: row.icon_url || champ?.icon_url || `/static/assets/champions/${uid}.webp`,
            games: Number(row.games) || 0,
            avg_place: Number(row.avg_place),
            delta: Number.isFinite(Number(row.delta)) ? Number(row.delta) : Number(row.avg_place) - 4.5,
            top4_rate: Number(row.top4_rate) || 0,
            win_rate: Number(row.win_rate) || 0,
          });
        }
      }
      holders.sort((a, b) => a.delta - b.delta);
    }

    return {
      best_holders: holders.slice(0, 16),
      games: Number(raw.games) || 0,
    };
  }

  async function fetchItemDetail(itemId) {
    if (detailCache.items.has(itemId)) return detailCache.items.get(itemId);

    const b = getBridge();
    const apiBase = b && typeof b.getApiBase === "function" ? String(b.getApiBase() || "").replace(/\/+$/, "") : "";
    const isStatic = b && typeof b.isStaticMode === "function" ? Boolean(b.isStaticMode()) : false;

    const directUrl = `${METATFT_STAT_API}/item_detail?${DEFAULT_DETAIL_PARAMS}&itemName=${encodeURIComponent(itemId)}`;
    const backendUrl = `${apiBase}/api/stats/items/${encodeURIComponent(itemId)}`;
    const urls = isStatic
      ? apiBase
        ? [directUrl, backendUrl]
        : [directUrl]
      : [backendUrl, directUrl];

    for (const url of urls) {
      try {
        const raw = await fetchJsonWithTimeout(url, 6000);
        const normalized = normalizeItemDetailResponse(raw);
        if (normalized) {
          detailCache.items.set(itemId, normalized);
          return normalized;
        }
      } catch {
        // Try next source
      }
    }
    return null;
  }

  /* --------------------------------------------------------------------------
     4. Page 1 — /units (#panelUnits)
     -------------------------------------------------------------------------- */
  function getUnitMetricsForStar(unit, starFilter, totalGames) {
    const basePick = computePickPerLobby(unit, totalGames);
    const cachedDetail = detailCache.units.get(unit.id);
    const mergedStars = { ...(unit.star_stats || {}), ...(cachedDetail?.star_stats || {}) };
    const s3 = mergedStars["3"] || null;
    const star3Rate = Number(s3?.rate ?? s3?.share ?? 0);
    const star3Place = Number(s3?.avg_place ?? 0);

    if (starFilter !== "all" && mergedStars[starFilter]) {
      const st = mergedStars[starFilter];
      const stGames = Number(st.games) || 0;
      const stPick = computePickPerLobby({ games: stGames, pick_rate: st.share || st.rate || 0 }, totalGames);
      return {
        avg_place: Number(st.avg_place) || 0,
        top4_rate: Number(st.top4_rate) || 0,
        win_rate: Number(st.win_rate) || 0,
        games: stGames,
        pick_per_lobby: stGames > 0 && totalGames > 0 ? stPick.perLobby : basePick.perLobby * ((Number(st.share ?? st.rate ?? 0) || 0) / 100),
        game_pct: stGames > 0 && totalGames > 0 ? stPick.gamePct : Number(st.share ?? st.rate ?? 0),
        star3_rate: star3Rate,
        star3_place: star3Place,
        has_star_data: stGames > 0 || Number(st.avg_place) > 0,
      };
    }

    return {
      avg_place: Number(unit.avg_place) || 0,
      top4_rate: Number(unit.top4_rate) || 0,
      win_rate: Number(unit.win_rate) || 0,
      games: Number(unit.games) || 0,
      pick_per_lobby: basePick.perLobby,
      game_pct: basePick.gamePct,
      star3_rate: star3Rate,
      star3_place: star3Place,
      has_star_data: Number(unit.avg_place) > 0,
    };
  }

  function renderUnitDrawerHtml(unit, totalGames) {
    const { itemById, champById } = getCatalogMaps();
    const detail = detailCache.units.get(unit.id);
    const catalogChamp = champById.get(unit.id);
    const starStats = detail?.star_stats || unit.star_stats || {};
    const topItems = (detail?.top_items?.length ? detail.top_items : unit.top_items) || [];
    const topBuilds = (detail?.top_builds?.length ? detail.top_builds : unit.top_builds) || [];
    const bestPairs = unit.best_pairs || [];
    const topComps = unit.top_comps || [];
    const places = (detail?.places?.length === 8 ? detail.places : unit.places) || [];

    const starCardsHtml = [1, 2, 3]
      .map((s) => {
        const st = starStats[String(s)];
        const starsText = "★".repeat(s);
        if (!st || (!st.avg_place && !st.games)) {
          return `
            <div class="stats-star-card">
              <span class="stats-star-label">${starsText}</span>
              <span class="stats-star-place num-tabular">—</span>
              <span class="stats-star-sub">Chưa đủ mẫu</span>
            </div>
          `;
        }
        const shareVal = Number(st.share ?? st.rate);
        return `
          <div class="stats-star-card">
            <span class="stats-star-label">${starsText}</span>
            <span class="stats-star-place num-tabular ${placeClass(st.avg_place)}">${fmtPlace(st.avg_place)}</span>
            <span class="stats-star-sub">
              ${Number.isFinite(shareVal) && shareVal > 0 ? `${shareVal.toFixed(1)}% chọn` : `${fmtGames(st.games)} trận`}
              ${Number.isFinite(Number(st.top4_rate)) && Number(st.top4_rate) > 0 ? ` · Top4 ${fmtPct(st.top4_rate)}` : ""}
            </span>
          </div>
        `;
      })
      .join("");

    const threeBaseRef =
      Number(detail?.three_item_avg_place) > 0
        ? Number(detail.three_item_avg_place)
        : Number(unit.three_item_avg_place) > 0
          ? Number(unit.three_item_avg_place)
          : Number(detail?.item_avg_place || unit.item_avg_place || unit.avg_place || 0);
    const buildSortMode = uiState.units.drawerBuildSort || "delta";

    const itemsRowsHtml = topItems.slice(0, 8).length
      ? `
        <table class="stats-mini-table">
          <thead>
            <tr>
              <th>Trang bị</th>
              <th>Hạng TB</th>
              <th>Delta Δ</th>
              <th>Top 4%</th>
              <th>Trận</th>
            </tr>
          </thead>
          <tbody>
            ${topItems
              .slice(0, 8)
              .map((it) => {
                const meta = itemById.get(it.item_id);
                const iconUrl = resolveAssetUrl(it.icon_url || meta?.icon_url || `/static/assets/items/${it.item_id}.webp`);
                const iName = it.name || meta?.name_vi || meta?.name || it.item_id;
                const uiParam = encodeURIComponent(`${unit.id}:${it.item_id}`);
                return `
                  <tr
                    class="stats-mini-row-btn"
                    data-stats-nav="/explorer?u=${encodeURIComponent(unit.id)}&ui=${uiParam}"
                    title="Phân tích ${escapeHtml(unit.name_vi || unit.name)} cầm ${escapeHtml(iName)} trong Explorer · Hạng TB ${fmtPlace(it.avg_place)} · Δ ${fmtDelta(it.delta)}"
                  >
                    <td>
                      <span class="stats-mini-entity" data-item-id="${escapeHtml(it.item_id)}">
                        <img
                          class="stats-bis-item"
                          src="${escapeHtml(iconUrl)}"
                          alt="${escapeHtml(iName)}"
                          width="24"
                          height="24"
                          loading="lazy" decoding="async"
                        >
                        <span>${escapeHtml(iName)}</span>
                      </span>
                    </td>
                    <td class="num-tabular ${placeClass(it.avg_place)}">${fmtPlace(it.avg_place)}</td>
                    <td class="num-tabular ${deltaClass(it.delta)}">${fmtDelta(it.delta)}</td>
                    <td class="num-tabular ${top4Class(it.top4_rate)}">${fmtPct(it.top4_rate)}</td>
                    <td class="num-tabular stat-pick-sub">${it.games > 0 ? fmtGames(it.games) : "—"}</td>
                  </tr>
                `;
              })
              .join("")}
          </tbody>
        </table>
      `
      : `<div class="stats-results-count">Đang tải chi tiết trang bị tối ưu…</div>`;

    const sortedBuilds = [...topBuilds]
      .filter((b) => Array.isArray(b.items) && b.items.length >= 2)
      .sort((a, b) =>
        buildSortMode === "games"
          ? (Number(b.games) || 0) - (Number(a.games) || 0) || (Number(a.delta) || 0) - (Number(b.delta) || 0)
          : (Number(a.delta) || 0) - (Number(b.delta) || 0) || (Number(b.games) || 0) - (Number(a.games) || 0)
      );

    const buildsHtml = sortedBuilds.slice(0, 8).length
      ? `
        <table class="stats-mini-table stats-builds-table">
          <thead>
            <tr>
              <th>Tổ hợp trang bị</th>
              <th>Hạng TB</th>
              <th>Delta Δ</th>
              <th>Top 4%</th>
              <th>Top 1%</th>
              <th>Trận</th>
            </tr>
          </thead>
          <tbody>
            ${sortedBuilds
              .slice(0, 8)
              .map((b) => {
                const bItems = Array.isArray(b.items) ? b.items : [];
                const bNames = bItems
                  .map((iid) => {
                    const meta = itemById.get(iid);
                    return meta?.name_vi || meta?.name || iid;
                  })
                  .join(" + ");
                const iconsHtml = bItems
                  .map((iid) => {
                    const meta = itemById.get(iid);
                    const iconUrl = resolveAssetUrl(meta?.icon_url || `/static/assets/items/${iid}.webp`);
                    const iName = meta?.name_vi || meta?.name || iid;
                    return `<img class="stats-bis-item" src="${escapeHtml(iconUrl)}" alt="${escapeHtml(iName)}" data-item-id="${escapeHtml(iid)}" width="24" height="24" loading="lazy" decoding="async">`;
                  })
                  .join("");
                const uiQuery = bItems.map((iid) => `ui=${encodeURIComponent(`${unit.id}:${iid}`)}`).join("&");
                return `
                  <tr
                    class="stats-mini-row-btn"
                    data-stats-nav="/explorer?u=${encodeURIComponent(unit.id)}&${uiQuery}"
                    title="${escapeHtml(bNames)} · Hạng TB ${fmtPlace(b.avg_place)} · Delta ${fmtDelta(b.delta)} (mốc 3 đồ ${fmtPlace(threeBaseRef)}) · Bấm để mở trong Explorer"
                  >
                    <td>
                      <div class="stats-build-icons">${iconsHtml}</div>
                    </td>
                    <td class="num-tabular ${placeClass(b.avg_place)}">${fmtPlace(b.avg_place)}</td>
                    <td class="num-tabular ${deltaClass(b.delta)}"><strong>${fmtDelta(b.delta)}</strong></td>
                    <td class="num-tabular ${top4Class(b.top4_rate)}">${Number(b.top4_rate) > 0 ? fmtPct(b.top4_rate) : "—"}</td>
                    <td class="num-tabular ${winClass(b.win_rate)}">${Number(b.win_rate) > 0 ? fmtPct(b.win_rate) : "—"}</td>
                    <td class="num-tabular stat-pick-sub">${b.games > 0 ? fmtGames(b.games) : "—"}</td>
                  </tr>
                `;
              })
              .join("")}
          </tbody>
        </table>
      `
      : "";

    const pairsHtml = bestPairs.slice(0, 6).length
      ? `
        <div class="stats-pairs-list">
          ${bestPairs
            .slice(0, 6)
            .map((p) => {
              const pChamp = champById.get(p.unit_id);
              const iconUrl = resolveAssetUrl(p.icon_url || pChamp?.icon_url || `/static/assets/champions/${p.unit_id}.webp`);
              const pName = p.name || pChamp?.name_vi || pChamp?.name || p.unit_id;
              return `
                <button
                  type="button"
                  class="stats-pair-chip"
                  data-stats-nav="/explorer?u=${encodeURIComponent(unit.id)}&u=${encodeURIComponent(p.unit_id)}"
                  aria-label="Phân tích cặp ${escapeHtml(unit.name_vi || unit.name)} và ${escapeHtml(pName)} trong Explorer"
                >
                  <img class="stats-avatar-img ${costClass(p.cost || pChamp?.cost)}" src="${escapeHtml(iconUrl)}" alt="${escapeHtml(pName)}" width="22" height="22" loading="lazy" decoding="async">
                  <span>${escapeHtml(pName)}</span>
                  ${Number.isFinite(Number(p.avg_place)) && Number(p.avg_place) > 0 ? `<span class="num-tabular ${placeClass(p.avg_place)}">${fmtPlace(p.avg_place)}</span>` : ""}
                </button>
              `;
            })
            .join("")}
        </div>
      `
      : `<div class="stats-results-count">Dùng Explorer để xem mọi cặp tướng kết hợp mạnh nhất.</div>`;

    const compsHtml = topComps.slice(0, 5).length
      ? `
        <div class="stats-comps-list">
          ${topComps
            .slice(0, 5)
            .map((comp) => {
              return `
                <a
                  class="stats-comp-chip"
                  href="${escapeHtml(resolveRouteHref(`/comp/${comp.id}`))}"
                  data-stats-nav="/comp/${encodeURIComponent(comp.id)}"
                >
                  <span class="stats-tier-badge ${compTierBadgeClass(comp.tier)}">${escapeHtml(comp.tier || "A")}</span>
                  <span>${escapeHtml(comp.name || comp.id)}</span>
                  ${Number.isFinite(Number(comp.avg_placement)) ? `<span class="num-tabular ${placeClass(comp.avg_placement)}">${fmtPlace(comp.avg_placement)}</span>` : ""}
                </a>
              `;
            })
            .join("")}
        </div>
      `
      : `<div class="stats-results-count">Chưa có đội hình meta cố định — thử tổ hợp mới trong Explorer!</div>`;

    const roleLabel = unit.role_vi || catalogChamp?.role_vi || unit.role || "";
    const pick = computePickPerLobby(unit, totalGames);

    return `
      <div class="stats-drawer-card" data-drawer-unit="${escapeHtml(unit.id)}">
        <div class="stats-drawer-top">
          <div class="stats-page-meta">
            <span class="stats-meta-pill stats-meta-pill--accent">${escapeHtml(unit.name_vi || unit.name)} · ${unit.cost} Vàng</span>
            ${roleLabel ? `<span class="stats-meta-pill">${escapeHtml(roleLabel)}</span>` : ""}
            ${unit.games ? `<span class="stats-meta-pill">${fmtGames(unit.games)} trận (${pick.perLobby.toFixed(2)}/8)</span>` : ""}
            ${threeBaseRef > 0 ? `<span class="stats-meta-pill" title="Hạng trung bình của tướng khi cầm đủ 3 trang bị — dùng làm mốc tính Delta Δ tổ hợp">Mốc 3 đồ: ${fmtPlace(threeBaseRef)}</span>` : ""}
          </div>
          <div class="stats-drawer-actions">
            <button
              type="button"
              class="stats-cta-btn"
              data-open-champ="${escapeHtml(unit.id)}"
              aria-label="Xem kỹ năng và chỉ số chi tiết của ${escapeHtml(unit.name_vi || unit.name)}"
            >Xem kỹ năng</button>
            <button
              type="button"
              class="stats-cta-btn"
              data-open-champ-items-tab="${escapeHtml(unit.id)}"
              aria-label="Mở bộ thử tổ hợp 1 đến 3 trang bị và bảng Delta của ${escapeHtml(unit.name_vi || unit.name)}"
            >Thử tổ hợp đồ (Δ)</button>
            <a
              class="stats-cta-btn stats-cta-btn--primary"
              href="${escapeHtml(resolveRouteHref(`/explorer?u=${encodeURIComponent(unit.id)}`))}"
              data-stats-nav="/explorer?u=${encodeURIComponent(unit.id)}"
            >Phân tích trong Explorer</a>
          </div>
        </div>

        <div class="stats-drawer-grid">
          <section class="stats-drawer-section" aria-label="Phân bổ cấp sao và thứ hạng của ${escapeHtml(unit.name_vi || unit.name)}">
            <h4 class="stats-drawer-heading">Phân bổ Cấp Sao</h4>
            <div class="stats-star-grid">${starCardsHtml}</div>
            ${places.length === 8 ? `<h4 class="stats-drawer-heading">Phân bổ Thứ Hạng (#1–#8)</h4>${renderPlaceHistogramHtml(places)}` : ""}
          </section>

          <section class="stats-drawer-section" aria-label="Trang bị và tổ hợp tối ưu của ${escapeHtml(unit.name_vi || unit.name)}">
            <h4 class="stats-drawer-heading">
              <span>Top Trang Bị (Hạng TB &amp; Δ)</span>
              ${!detail ? `<span class="stats-pill-count">Đang cập nhật…</span>` : ""}
            </h4>
            ${itemsRowsHtml}
            ${
              buildsHtml
                ? `
                  <div class="stats-drawer-subhead">
                    <h4 class="stats-drawer-heading">Tổ Hợp Trang Bị Tối Ưu (${sortedBuilds.length})</h4>
                    <div class="stats-mini-sort-group" role="group" aria-label="Sắp xếp tổ hợp trang bị">
                      <button type="button" class="stats-mini-sort-btn${buildSortMode === "delta" ? " is-active" : ""}" data-unit-build-sort="delta">Δ tốt nhất</button>
                      <button type="button" class="stats-mini-sort-btn${buildSortMode === "games" ? " is-active" : ""}" data-unit-build-sort="games">Phổ biến</button>
                    </div>
                  </div>
                  ${buildsHtml}
                `
                : ""
            }
          </section>

          <section class="stats-drawer-section" aria-label="Tướng đi kèm và đội hình tiêu biểu của ${escapeHtml(unit.name_vi || unit.name)}">
            <h4 class="stats-drawer-heading">Tướng Đi Kèm Tốt Nhất</h4>
            ${pairsHtml}
            <h4 class="stats-drawer-heading">Đội Hình Tiêu Biểu</h4>
            ${compsHtml}
          </section>
        </div>
      </div>
    `;
  }

  function getFilteredSortedUnits(payload) {
    const st = uiState.units;
    const totalGames = Number(payload?.total_games) || 0;
    const rawUnits = Array.isArray(payload?.units) ? payload.units : [];
    const q = foldSearch(st.search);

    const filtered = rawUnits.filter((u) => {
      if (st.costs.size > 0 && !st.costs.has(Number(u.cost))) return false;
      if (st.trait && !(Array.isArray(u.traits) && u.traits.includes(st.trait))) return false;
      if (st.damage !== "all" && String(u.damage_type || "").toLowerCase() !== st.damage) return false;
      if (st.unlockOnly && !u.is_unlockable) return false;
      if (q) {
        const hay = foldSearch(
          `${u.name_vi || ""} ${u.name_en || ""} ${u.name || ""} ${(u.trait_names || []).join(" ")} ${u.role_vi || ""}`
        );
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const enriched = filtered.map((u) => ({
      unit: u,
      m: getUnitMetricsForStar(u, st.star, totalGames),
    }));

    const dir = st.sortDir === "asc" ? 1 : -1;
    enriched.sort((a, b) => {
      switch (st.sortKey) {
        case "name":
          return dir * String(a.unit.name_vi || a.unit.name).localeCompare(String(b.unit.name_vi || b.unit.name), "vi");
        case "cost":
          return dir * ((Number(a.unit.cost) || 0) - (Number(b.unit.cost) || 0));
        case "avg_place": {
          const av = a.m.avg_place > 0 ? a.m.avg_place : 99;
          const bv = b.m.avg_place > 0 ? b.m.avg_place : 99;
          return dir * (av - bv);
        }
        case "top4_rate":
          return dir * (a.m.top4_rate - b.m.top4_rate);
        case "win_rate":
          return dir * (a.m.win_rate - b.m.win_rate);
        case "star3":
          return dir * (a.m.star3_rate - b.m.star3_rate);
        case "pick_rate":
        default:
          return dir * (a.m.pick_per_lobby - b.m.pick_per_lobby);
      }
    });

    return enriched;
  }

  function renderUnitsResults(panel, payload) {
    const region = panel.querySelector('[data-stats-region="units-results"]');
    if (!region) return;

    const st = uiState.units;
    const totalGames = Number(payload?.total_games) || 0;
    const { itemById } = getCatalogMaps();
    const rows = getFilteredSortedUnits(payload);
    const totalCount = Array.isArray(payload?.units) ? payload.units.length : 0;

    const resultsCountEl = panel.querySelector('[data-stats-region="units-count"]');
    if (resultsCountEl) {
      resultsCountEl.innerHTML = `Hiển thị <strong>${rows.length}</strong> / ${totalCount} tướng${st.star !== "all" ? ` · Chỉ số ở mức <strong>${st.star}★</strong>` : ""}`;
    }

    if (!rows.length) {
      region.innerHTML = `
        <div class="stats-empty">
          <strong>Không tìm thấy tướng nào phù hợp bộ lọc.</strong>
          <button type="button" class="stats-cta-btn" data-units-reset="1">Đặt lại bộ lọc</button>
        </div>
      `;
      return;
    }

    if (st.view === "grid") {
      const groupedHtml = COST_TIERS.map((cost) => {
        const list = rows.filter((r) => Number(r.unit.cost) === cost);
        if (!list.length) return "";
        const cards = list
          .map(({ unit, m }) => {
            const isExp = st.expandedId === unit.id;
            const iconUrl = resolveAssetUrl(unit.icon_url || `/static/assets/champions/${unit.id}.webp`);
            const bisHtml = (unit.top_items || [])
              .slice(0, 3)
              .map((it) => {
                const meta = itemById.get(it.item_id);
                const iUrl = resolveAssetUrl(it.icon_url || meta?.icon_url || `/static/assets/items/${it.item_id}.webp`);
                const iName = it.name || meta?.name_vi || meta?.name || it.item_id;
                return `<img class="stats-bis-item" src="${escapeHtml(iUrl)}" alt="${escapeHtml(iName)}" data-item-id="${escapeHtml(it.item_id)}" width="24" height="24" loading="lazy" decoding="async">`;
              })
              .join("");

            return `
              <article
                class="unit-grid-card${isExp ? " is-expanded" : ""}"
                data-unit-toggle="${escapeHtml(unit.id)}"
                tabindex="0"
                role="button"
                aria-expanded="${isExp ? "true" : "false"}"
                aria-label="Chi tiết thống kê tướng ${escapeHtml(unit.name_vi || unit.name)}"
              >
                <div class="unit-grid-top">
                  <button
                    type="button"
                    class="stats-avatar-btn ${costClass(unit.cost)}"
                    data-open-champ="${escapeHtml(unit.id)}"
                    aria-label="Xem kỹ năng ${escapeHtml(unit.name_vi || unit.name)}"
                  >
                    <img class="stats-avatar-img" src="${escapeHtml(iconUrl)}" alt="${escapeHtml(unit.name_vi || unit.name)}" width="40" height="40" loading="lazy" decoding="async">
                  </button>
                  <div class="unit-grid-meta">
                    <div class="stats-unit-name-row">
                      <span class="unit-grid-name">${escapeHtml(unit.name_vi || unit.name)}</span>
                      ${unit.is_unlockable ? `<span class="stats-unlock-badge" title="Tướng Mở Khóa">MK</span>` : ""}
                    </div>
                    <div class="unit-grid-stats">
                      <span class="${placeClass(m.avg_place)}">${fmtPlace(m.avg_place)}</span>
                      <span class="stat-pick-sub">${m.pick_per_lobby > 0 ? `${m.pick_per_lobby.toFixed(2)}/8` : "—"}</span>
                    </div>
                  </div>
                </div>
                <div class="unit-bis-strip">
                  <span class="stats-bis-strip">${bisHtml || '<span class="stat-pick-sub">Chưa có BiS</span>'}</span>
                  <span class="stat-pick-sub num-tabular">Top4 ${fmtPct(m.top4_rate)}</span>
                </div>
              </article>
              ${isExp ? `<div class="unit-grid-drawer">${renderUnitDrawerHtml(unit, totalGames)}</div>` : ""}
            `;
          })
          .join("");

        return `
          <section class="units-cost-section" aria-label="Nhóm tướng giá ${cost} vàng">
            <div class="units-cost-header">
              <h3 class="units-cost-title">
                <span class="stats-cost-pill ${costClass(cost)}">${cost}</span>
                <span>Tướng ${cost} Vàng</span>
              </h3>
              <span class="stats-pill-count">${list.length} tướng</span>
            </div>
            <div class="units-cost-cards">${cards}</div>
          </section>
        `;
      }).join("");

      region.innerHTML = `<div class="units-cost-grid">${groupedHtml}</div>`;
      return;
    }

    const thSort = (key, label, alignCls = "") => {
      const ariaSort = st.sortKey === key ? (st.sortDir === "asc" ? "ascending" : "descending") : "none";
      const arrow = st.sortKey === key ? (st.sortDir === "asc" ? "▲" : "▼") : "⇅";
      return `
        <th
          class="stats-th-sortable ${alignCls}"
          data-units-sort="${key}"
          aria-sort="${ariaSort}"
          tabindex="0"
          role="columnheader"
        >${label}<span class="stats-sort-arrow" aria-hidden="true">${arrow}</span></th>
      `;
    };

    const bodyRows = rows
      .map(({ unit, m }) => {
        const isExp = st.expandedId === unit.id;
        const iconUrl = resolveAssetUrl(unit.icon_url || `/static/assets/champions/${unit.id}.webp`);
        const uName = unit.name_vi || unit.name || unit.id;
        const traitTags = (unit.trait_names || [])
          .map((tn) => `<span class="stats-mini-trait">${escapeHtml(tn)}</span>`)
          .join("");
        const bisIcons = (unit.top_items || [])
          .slice(0, 3)
          .map((it) => {
            const meta = itemById.get(it.item_id);
            const iUrl = resolveAssetUrl(it.icon_url || meta?.icon_url || `/static/assets/items/${it.item_id}.webp`);
            const iName = it.name || meta?.name_vi || meta?.name || it.item_id;
            const hasStat = Number(it.avg_place) > 0 && Number.isFinite(Number(it.delta));
            const tip = hasStat ? `${iName} · Hạng TB ${fmtPlace(it.avg_place)} · Δ ${fmtDelta(it.delta)}` : iName;
            return `
              <span class="stats-bis-chip" title="${escapeHtml(tip)}">
                <img class="stats-bis-item" src="${escapeHtml(iUrl)}" alt="${escapeHtml(iName)}" data-item-id="${escapeHtml(it.item_id)}" width="26" height="26" loading="lazy" decoding="async">
                ${hasStat ? `<span class="stats-bis-delta num-tabular ${deltaClass(it.delta)}">${fmtDelta(it.delta)}</span>` : ""}
              </span>
            `;
          })
          .join("");
        const bestUnitBuild = Array.isArray(unit.top_builds)
          ? [...unit.top_builds]
              .filter((b) => Array.isArray(b.items) && b.items.length >= 2 && Number(b.avg_place) > 0)
              .sort((a, b) => (Number(a.delta) || 0) - (Number(b.delta) || 0))[0] || null
          : null;
        const comboDeltaChip = bestUnitBuild
          ? `<span class="stats-combo-delta-pill num-tabular ${deltaClass(bestUnitBuild.delta)}" title="Tổ hợp ${bestUnitBuild.items.length} đồ mạnh nhất: Hạng TB ${fmtPlace(bestUnitBuild.avg_place)} · Δ ${fmtDelta(bestUnitBuild.delta)} (${fmtGames(bestUnitBuild.games)} trận)">3đ ${fmtDelta(bestUnitBuild.delta)}</span>`
          : "";
        const top4BarW = Math.max(0, Math.min(100, Number(m.top4_rate) || 0));

        return `
          <tr
            class="stats-row${isExp ? " is-expanded" : ""}"
            data-unit-toggle="${escapeHtml(unit.id)}"
            tabindex="0"
            aria-expanded="${isExp ? "true" : "false"}"
          >
            <td class="stats-col-left stats-col-sticky">
              <div class="stats-unit-cell">
                <button
                  type="button"
                  class="stats-avatar-btn ${costClass(unit.cost)}"
                  data-open-champ="${escapeHtml(unit.id)}"
                  aria-label="Mở chi tiết kỹ năng ${escapeHtml(uName)}"
                >
                  <img class="stats-avatar-img" src="${escapeHtml(iconUrl)}" alt="${escapeHtml(uName)}" width="36" height="36" loading="lazy" decoding="async">
                </button>
                <div class="stats-unit-info">
                  <div class="stats-unit-name-row">
                    <span class="stats-unit-name">${escapeHtml(uName)}</span>
                    ${unit.is_unlockable ? `<span class="stats-unlock-badge" title="Tướng Mở Khóa">Mở Khóa</span>` : ""}
                  </div>
                  <div class="stats-unit-traits">${traitTags}</div>
                </div>
              </div>
            </td>
            <td class="stats-col-center">
              <span class="stats-cost-pill ${costClass(unit.cost)}">${unit.cost}</span>
            </td>
            <td class="num-tabular ${placeClass(m.avg_place)}">${fmtPlace(m.avg_place)}</td>
            <td class="num-tabular">
              <div class="stat-bar-wrap">
                <span class="${top4Class(m.top4_rate)}">${fmtPct(m.top4_rate)}</span>
                <div class="stat-bar-track" aria-hidden="true">
                  <div class="stat-bar-fill ${top4BarClass(m.top4_rate)}" style="width:${top4BarW.toFixed(0)}%"></div>
                </div>
              </div>
            </td>
            <td class="num-tabular ${winClass(m.win_rate)}">${fmtPct(m.win_rate)}</td>
            <td class="num-tabular">
              <div class="stat-pick-cell">
                <span class="stat-pick-main">${m.pick_per_lobby > 0 ? `${m.pick_per_lobby.toFixed(2)}/8` : "—"}</span>
                <span class="stat-pick-sub">${m.game_pct > 0 ? `${m.game_pct.toFixed(1)}% ván` : "—"}</span>
              </div>
            </td>
            <td class="num-tabular">
              <div class="stat-star3-cell">
                <span class="stat-star3-rate">${m.star3_rate > 0 ? `${m.star3_rate.toFixed(1)}%` : "—"}</span>
                <span class="stat-star3-place ${placeClass(m.star3_place)}">${m.star3_place > 0 ? fmtPlace(m.star3_place) : "—"}</span>
              </div>
            </td>
            <td>
              <div class="stats-bis-cell">
                <span class="stats-bis-strip">${bisIcons || '<span class="stat-pick-sub">—</span>'}</span>
                ${comboDeltaChip}
                <span class="stats-row-chevron" aria-hidden="true">▾</span>
              </div>
            </td>
          </tr>
          ${
            isExp
              ? `<tr class="stats-drawer-row"><td class="stats-drawer-cell" colspan="8">${renderUnitDrawerHtml(unit, totalGames)}</td></tr>`
              : ""
          }
        `;
      })
      .join("");

    region.innerHTML = `
      <div class="stats-table-wrap">
        <table class="stats-table" aria-label="Bảng thống kê tướng Mùa 19">
          <thead>
            <tr>
              ${thSort("name", "Tướng", "stats-col-left stats-col-sticky")}
              ${thSort("cost", "Giá", "stats-col-center")}
              ${thSort("avg_place", "Hạng TB")}
              ${thSort("top4_rate", "Top 4%")}
              ${thSort("win_rate", "Top 1%")}
              ${thSort("pick_rate", "Tỉ lệ")}
              ${thSort("star3", "3★")}
              <th>Trang Bị Chuẩn</th>
            </tr>
          </thead>
          <tbody>${bodyRows}</tbody>
        </table>
      </div>
    `;
  }

  function syncUnitsToolbarUI(panel) {
    const st = uiState.units;
    panel.querySelectorAll("[data-units-view]").forEach((btn) => {
      const active = btn.dataset.unitsView === st.view;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    panel.querySelectorAll("[data-units-star]").forEach((btn) => {
      const active = btn.dataset.unitsStar === st.star;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    panel.querySelectorAll("[data-units-cost]").forEach((btn) => {
      const val = btn.dataset.unitsCost;
      const active = val === "all" ? st.costs.size === 0 : st.costs.has(Number(val));
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    panel.querySelectorAll("[data-units-dmg]").forEach((btn) => {
      const active = btn.dataset.unitsDmg === st.damage;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    const unlockBtn = panel.querySelector("[data-units-unlock]");
    if (unlockBtn) {
      unlockBtn.classList.toggle("is-active", st.unlockOnly);
      unlockBtn.setAttribute("aria-pressed", st.unlockOnly ? "true" : "false");
    }
    const sel = panel.querySelector("#unitsTraitFilter");
    if (sel && sel.value !== st.trait) sel.value = st.trait;
    const inp = panel.querySelector("#unitsSearchInput");
    if (inp && inp.value !== st.search) inp.value = st.search;
    const clearBtn = panel.querySelector("[data-units-clear-search]");
    if (clearBtn) clearBtn.hidden = !st.search;
    const hasFilter = Boolean(st.search || st.star !== "all" || st.costs.size || st.trait || st.damage !== "all" || st.unlockOnly);
    const resetBtn = panel.querySelector("[data-units-reset]");
    if (resetBtn) resetBtn.hidden = !hasFilter;
  }

  async function renderUnitsPage() {
    const panel = document.getElementById("panelUnits");
    if (!panel) return;

    const catalogSig = getCatalogSig();
    if (
      uiState.units.mounted &&
      dataStore.units.payload &&
      uiState.units.renderedPayload === dataStore.units.payload &&
      uiState.units.renderedCatalogSig === catalogSig &&
      panel.childElementCount > 0
    ) {
      return;
    }

    if (!dataStore.units.payload) {
      panel.innerHTML = `
        <div class="stats-page-wrap">
          ${renderSubnavHtml("units")}
          <div class="stats-loading" role="status" aria-live="polite">
            <div class="stats-spinner" aria-hidden="true"></div>
            <span>Đang tải bảng thống kê tướng Mùa 19…</span>
          </div>
        </div>
      `;
    }

    const payload = await loadStatsData("units");
    const readyCatalogSig = getCatalogSig();
    if (
      uiState.units.mounted &&
      uiState.units.renderedPayload === payload &&
      uiState.units.renderedCatalogSig === readyCatalogSig &&
      panel.childElementCount > 0
    ) {
      return;
    }
    const { traits } = getCatalogMaps();
    let traitSource = traits;
    if (!traitSource.length && Array.isArray(payload.units)) {
      const seen = new Map();
      for (const u of payload.units) {
        const ids = Array.isArray(u.traits) ? u.traits : [];
        const names = Array.isArray(u.trait_names) ? u.trait_names : [];
        ids.forEach((tid, idx) => {
          if (tid && !seen.has(tid)) {
            seen.set(tid, { id: tid, name_vi: names[idx] || tid, name: names[idx] || tid });
          }
        });
      }
      traitSource = [...seen.values()];
    }
    const sortedTraits = [...traitSource].sort((a, b) =>
      String(a.name_vi || a.name).localeCompare(String(b.name_vi || b.name), "vi")
    );
    const unlockCount = (payload.units || []).filter((u) => u.is_unlockable).length;
    const patchLabel = payload.patch || "19.2";
    const rankLabel = payload.rank_label || "Kim Cương+";
    const totalGames = Number(payload.total_games) || 0;

    panel.innerHTML = `
      <div class="stats-page-wrap">
        ${renderSubnavHtml("units")}

        <header class="stats-page-header">
          <div class="stats-page-title-group">
            <h1 class="stats-page-title">Thống Kê Tướng Mùa 19</h1>
            <p class="stats-page-subtitle">Hiệu suất từng tướng, tỉ lệ lên 3★, trang bị chuẩn BiS và phân bổ cấp sao — bấm từng dòng để mở phân tích chuyên sâu.</p>
          </div>
          <div class="stats-page-meta">
            <span class="stats-meta-pill stats-meta-pill--accent">Xếp Hạng Mùa 19 · Patch ${escapeHtml(patchLabel)}</span>
            <span class="stats-meta-pill">${escapeHtml(rankLabel)}</span>
            ${totalGames > 0 ? `<span class="stats-meta-pill stats-meta-pill--ok">${fmtGames(totalGames)} trận</span>` : ""}
            <div class="stats-view-toggle" role="group" aria-label="Chế độ hiển thị bảng tướng">
              <button type="button" class="stats-view-btn" data-units-view="list" aria-pressed="true">Bảng</button>
              <button type="button" class="stats-view-btn" data-units-view="grid" aria-pressed="false">Lưới theo Giá</button>
            </div>
          </div>
        </header>

        <section class="stats-toolbar" aria-label="Bộ lọc thống kê tướng">
          <div class="stats-toolbar-row">
            <div class="stats-search-wrap">
              <input
                id="unitsSearchInput"
                class="stats-search-input"
                type="search"
                autocomplete="off"
                placeholder="Tìm tướng, tộc/hệ hoặc vai trò…"
                aria-label="Tìm tướng theo tên, tộc hệ hoặc vai trò"
                value="${escapeHtml(uiState.units.search)}"
              >
              <button type="button" class="stats-search-clear" data-units-clear-search="1" aria-label="Xóa từ khóa tìm kiếm" hidden>×</button>
            </div>

            <div class="stats-filter-group">
              <span class="stats-filter-label">Cấp Sao</span>
              <div class="stats-pill-group" role="group" aria-label="Lọc theo cấp sao">
                <button type="button" class="stats-pill-btn" data-units-star="all">Tất cả</button>
                <button type="button" class="stats-pill-btn" data-units-star="1">1★</button>
                <button type="button" class="stats-pill-btn" data-units-star="2">2★</button>
                <button type="button" class="stats-pill-btn" data-units-star="3">3★</button>
              </div>
            </div>

            <div class="stats-filter-group">
              <span class="stats-filter-label">Giá Vàng</span>
              <div class="stats-pill-group" role="group" aria-label="Lọc theo giá vàng">
                <button type="button" class="stats-pill-btn" data-units-cost="all">Tất cả</button>
                ${COST_TIERS.map(
                  (c) => `<button type="button" class="stats-pill-btn stats-pill-btn--cost-${c}" data-units-cost="${c}">${c}</button>`
                ).join("")}
              </div>
            </div>
          </div>

          <div class="stats-toolbar-row">
            <div class="stats-filter-group">
              <label class="stats-filter-label" for="unitsTraitFilter">Tộc/Hệ</label>
              <select id="unitsTraitFilter" class="stats-select" aria-label="Lọc theo Tộc/Hệ">
                <option value="">Tất cả Tộc/Hệ (${sortedTraits.length})</option>
                ${sortedTraits
                  .map((tr) => `<option value="${escapeHtml(tr.id)}">${escapeHtml(tr.name_vi || tr.name)}</option>`)
                  .join("")}
              </select>
            </div>

            <div class="stats-filter-group">
              <span class="stats-filter-label">Sát Thương</span>
              <div class="stats-pill-group" role="group" aria-label="Lọc theo loại sát thương">
                <button type="button" class="stats-pill-btn" data-units-dmg="all">Tất cả</button>
                <button type="button" class="stats-pill-btn stats-pill-btn--ad" data-units-dmg="physical">Vật Lý (AD)</button>
                <button type="button" class="stats-pill-btn stats-pill-btn--ap" data-units-dmg="magic">Phép (AP)</button>
                <button type="button" class="stats-pill-btn stats-pill-btn--hybrid" data-units-dmg="hybrid">Hỗn Hợp</button>
              </div>
            </div>

            <button type="button" class="stats-pill-btn stats-pill-btn--unlock" data-units-unlock="1" aria-pressed="false">
              Mở Khóa <span class="stats-pill-count">(${unlockCount})</span>
            </button>

            <button type="button" class="stats-reset-btn" data-units-reset="1" hidden>Đặt lại</button>
          </div>
        </section>

        <div class="stats-results-bar">
          <div class="stats-results-count" data-stats-region="units-count"></div>
        </div>

        <div data-stats-region="units-results"></div>
      </div>
    `;

    syncUnitsToolbarUI(panel);
    renderUnitsResults(panel, payload);
    uiState.units.renderedPayload = payload;
    uiState.units.renderedCatalogSig = readyCatalogSig;
    uiState.units.mounted = true;
  }

  /* --------------------------------------------------------------------------
     5. Page 2 — /items (#panelItems)
     -------------------------------------------------------------------------- */
  function getItemDelta(item) {
    if (item.adj_delta != null && Number.isFinite(Number(item.adj_delta))) return Number(item.adj_delta);
    if (item.delta != null && Number.isFinite(Number(item.delta))) return Number(item.delta);
    return null;
  }

  function itemMatchesComponents(item, selectedComps) {
    if (!selectedComps.length) return true;
    const comps = Array.isArray(item.components) ? [...item.components] : [];
    if (!comps.length) return false;
    for (const need of selectedComps) {
      const idx = comps.indexOf(need);
      if (idx === -1) return false;
      comps.splice(idx, 1);
    }
    return true;
  }

  function findExactRecipeItem(items, selectedComps) {
    if (selectedComps.length !== 2) return null;
    const [a, b] = selectedComps;
    return (
      items.find((it) => {
        const c = Array.isArray(it.components) ? it.components : [];
        return c.length === 2 && ((c[0] === a && c[1] === b) || (c[0] === b && c[1] === a));
      }) || null
    );
  }

  function renderItemDrawerHtml(item, totalGames) {
    const { itemById, champById } = getCatalogMaps();
    const detail = detailCache.items.get(item.id);
    const catalogItem = itemById.get(item.id);
    const holders = (detail?.best_holders?.length ? detail.best_holders : item.best_holders) || [];
    const components = Array.isArray(item.components) && item.components.length ? item.components : catalogItem?.components || [];
    const statsList = Array.isArray(item.stats) && item.stats.length ? item.stats : catalogItem?.stats || [];
    const descRich = item.desc_rich || catalogItem?.desc_rich || item.desc_vi || catalogItem?.desc_vi || "";
    const places = Array.isArray(item.places) ? item.places : [];
    const pick = computePickPerLobby(item, totalGames);

    const recipeHtml = components.length
      ? `
        <div class="stats-item-recipe">
          ${components
            .map((cid, idx) => {
              const cm = itemById.get(cid);
              const cUrl = resolveAssetUrl(cm?.icon_url || `/static/assets/items/${cid}.webp`);
              const cName = cm?.name_vi || cm?.name || cid;
              return `${idx > 0 ? '<span class="stats-recipe-plus">+</span>' : ""}<img class="stats-bis-item" src="${escapeHtml(cUrl)}" alt="${escapeHtml(cName)}" data-item-id="${escapeHtml(cid)}" width="24" height="24" loading="lazy" decoding="async">`;
            })
            .join("")}
        </div>
      `
      : "";

    const statBadgesHtml = statsList.length
      ? `
        <div class="stats-stat-badges">
          ${statsList
            .map((s) => `<span class="stats-stat-badge">${escapeHtml(s.value || "")} ${escapeHtml(s.short || s.label || "")}</span>`)
            .join("")}
        </div>
      `
      : "";

    const holdersTableHtml = holders.slice(0, 8).length
      ? `
        <table class="stats-mini-table">
          <thead>
            <tr>
              <th>Tướng</th>
              <th>Hạng TB</th>
              <th>Delta Δ</th>
              <th>Top 4%</th>
              <th>Top 1%</th>
            </tr>
          </thead>
          <tbody>
            ${holders
              .slice(0, 8)
              .map((h) => {
                const champ = champById.get(h.unit_id);
                const cUrl = resolveAssetUrl(h.icon_url || champ?.icon_url || `/static/assets/champions/${h.unit_id}.webp`);
                const cName = h.name || champ?.name_vi || champ?.name || h.unit_id;
                const cCost = h.cost || champ?.cost || 1;
                return `
                  <tr
                    class="stats-mini-row-btn"
                    data-stats-nav="/explorer?u=${encodeURIComponent(h.unit_id)}&i=${encodeURIComponent(item.id)}"
                    title="Phân tích ${escapeHtml(cName)} cầm ${escapeHtml(item.name_vi || item.name)} trong Explorer"
                  >
                    <td>
                      <span class="stats-mini-entity">
                        <button
                          type="button"
                          class="stats-avatar-btn ${costClass(cCost)}"
                          data-open-champ="${escapeHtml(h.unit_id)}"
                          aria-label="Mở kỹ năng ${escapeHtml(cName)}"
                        >
                          <img class="stats-avatar-img" src="${escapeHtml(cUrl)}" alt="${escapeHtml(cName)}" width="26" height="26" loading="lazy" decoding="async">
                        </button>
                        <span>${escapeHtml(cName)}</span>
                      </span>
                    </td>
                    <td class="num-tabular ${placeClass(h.avg_place)}">${fmtPlace(h.avg_place)}</td>
                    <td class="num-tabular ${deltaClass(h.delta)}">${fmtDelta(h.delta)}</td>
                    <td class="num-tabular ${top4Class(h.top4_rate)}">${fmtPct(h.top4_rate)}</td>
                    <td class="num-tabular ${winClass(h.win_rate)}">${fmtPct(h.win_rate)}</td>
                  </tr>
                `;
              })
              .join("")}
          </tbody>
        </table>
      `
      : `<div class="stats-results-count">Chưa đủ dữ liệu tướng cầm trang bị này.</div>`;

    return `
      <div class="stats-drawer-card" data-drawer-item="${escapeHtml(item.id)}">
        <div class="stats-drawer-top">
          <div class="stats-page-meta">
            <span class="stats-meta-pill stats-meta-pill--accent">${escapeHtml(item.name_vi || item.name)}</span>
            ${recipeHtml}
            ${item.games ? `<span class="stats-meta-pill">${fmtGames(item.games)} trận (${pick.perLobby.toFixed(2)}/8)</span>` : ""}
          </div>
          <div class="stats-drawer-actions">
            <a
              class="stats-cta-btn stats-cta-btn--primary"
              href="${escapeHtml(resolveRouteHref(`/explorer?i=${encodeURIComponent(item.id)}`))}"
              data-stats-nav="/explorer?i=${encodeURIComponent(item.id)}"
            >Thử trong Explorer</a>
          </div>
        </div>

        <div class="stats-drawer-grid">
          <section class="stats-drawer-section" aria-label="Công thức và hiệu ứng ${escapeHtml(item.name_vi || item.name)}">
            <h4 class="stats-drawer-heading">Chỉ Số &amp; Hiệu Ứng</h4>
            ${statBadgesHtml}
            <p class="stats-rich-desc">${renderRichText(descRich) || "Không có mô tả bổ sung."}</p>
            ${places.length === 8 ? `<h4 class="stats-drawer-heading">Phân bổ Thứ Hạng (#1–#8)</h4>${renderPlaceHistogramHtml(places)}` : ""}
          </section>

          <section class="stats-drawer-section" aria-label="Top 8 tướng cầm ${escapeHtml(item.name_vi || item.name)} tốt nhất">
            <h4 class="stats-drawer-heading">
              <span>Top 8 Tướng Cầm Tốt Nhất (bấm dòng → Explorer)</span>
              ${!detail && item.has_stats ? `<span class="stats-pill-count">Đang cập nhật chi tiết…</span>` : ""}
            </h4>
            ${holdersTableHtml}
          </section>
        </div>
      </div>
    `;
  }

  function renderItemsResults(panel, payload) {
    const region = panel.querySelector('[data-stats-region="items-results"]');
    const spotlightRegion = panel.querySelector('[data-stats-region="items-spotlight"]');
    if (!region) return;

    const st = uiState.items;
    const totalGames = Number(payload?.total_games) || 0;
    const allItems = Array.isArray(payload?.items) ? payload.items : [];
    const { itemById, champById } = getCatalogMaps();
    const q = foldSearch(st.search);

    const exactMatch = findExactRecipeItem(allItems, st.selectedComps);
    if (spotlightRegion) {
      if (exactMatch) {
        const eUrl = resolveAssetUrl(exactMatch.icon_url || `/static/assets/items/${exactMatch.id}.webp`);
        const eDelta = getItemDelta(exactMatch);
        spotlightRegion.innerHTML = `
          <div class="item-spotlight-card">
            <div class="stats-item-cell" data-item-id="${escapeHtml(exactMatch.id)}">
              <img class="stats-item-icon" src="${escapeHtml(eUrl)}" alt="${escapeHtml(exactMatch.name_vi || exactMatch.name)}" width="34" height="34" loading="lazy" decoding="async">
              <div class="stats-item-info">
                <div class="stats-unit-name-row">
                  <span class="item-spotlight-badge">Công thức khớp</span>
                  <span class="stats-item-name">${escapeHtml(exactMatch.name_vi || exactMatch.name)}</span>
                </div>
                <span class="stats-results-count">
                  Hạng TB <strong class="${placeClass(exactMatch.avg_place)}">${fmtPlace(exactMatch.avg_place)}</strong>
                  · Delta <strong class="${deltaClass(eDelta)}">${fmtDelta(eDelta)}</strong>
                  · Top 4 <strong class="${top4Class(exactMatch.top4_rate)}">${fmtPct(exactMatch.top4_rate)}</strong>
                </span>
              </div>
            </div>
            <div class="stats-drawer-actions">
              <button type="button" class="stats-cta-btn" data-item-toggle="${escapeHtml(exactMatch.id)}">Xem chi tiết</button>
              <a
                class="stats-cta-btn stats-cta-btn--primary"
                href="${escapeHtml(resolveRouteHref(`/explorer?i=${encodeURIComponent(exactMatch.id)}`))}"
                data-stats-nav="/explorer?i=${encodeURIComponent(exactMatch.id)}"
              >Thử trong Explorer</a>
            </div>
          </div>
        `;
      } else {
        spotlightRegion.innerHTML = "";
      }
    }

    const filtered = allItems.filter((it) => {
      if (st.category !== "all" && it.category !== st.category) return false;
      if (st.category === "all" && it.category === "consumable" && !q) return false;
      if (st.selectedComps.length && !itemMatchesComponents(it, st.selectedComps)) return false;
      if (q) {
        const compNames = (it.components || [])
          .map((cid) => itemById.get(cid)?.name_vi || itemById.get(cid)?.name || "")
          .join(" ");
        const statText = (it.stats || []).map((s) => `${s.label || ""} ${s.short || ""}`).join(" ");
        const hay = foldSearch(`${it.name_vi || ""} ${it.name_en || ""} ${it.name || ""} ${it.desc_vi || ""} ${compNames} ${statText}`);
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const dir = st.sortDir === "asc" ? 1 : -1;
    filtered.sort((a, b) => {
      // Spotlight exact recipe always floats to row #1
      if (exactMatch) {
        if (a.id === exactMatch.id) return -1;
        if (b.id === exactMatch.id) return 1;
      }
      // Keep items with live stats above zero-sample catalog items when sorting by numeric metrics
      if (st.sortKey !== "name") {
        const aHas = Number(a.games) > 0 || Number(a.avg_place) > 0;
        const bHas = Number(b.games) > 0 || Number(b.avg_place) > 0;
        if (aHas !== bHas) return aHas ? -1 : 1;
      }
      switch (st.sortKey) {
        case "name":
          return dir * String(a.name_vi || a.name).localeCompare(String(b.name_vi || b.name), "vi");
        case "avg_place": {
          const av = Number(a.avg_place) > 0 ? Number(a.avg_place) : 99;
          const bv = Number(b.avg_place) > 0 ? Number(b.avg_place) : 99;
          return dir * (av - bv);
        }
        case "delta": {
          const ad = getItemDelta(a) ?? 99;
          const bd = getItemDelta(b) ?? 99;
          return dir * (ad - bd);
        }
        case "top4_rate":
          return dir * ((Number(a.top4_rate) || 0) - (Number(b.top4_rate) || 0));
        case "win_rate":
          return dir * ((Number(a.win_rate) || 0) - (Number(b.win_rate) || 0));
        case "pick_rate":
        default: {
          const ap = computePickPerLobby(a, totalGames).perLobby;
          const bp = computePickPerLobby(b, totalGames).perLobby;
          return dir * (ap - bp);
        }
      }
    });

    const countEl = panel.querySelector('[data-stats-region="items-count"]');
    if (countEl) {
      countEl.innerHTML = `Hiển thị <strong>${filtered.length}</strong> trang bị`;
    }

    if (!filtered.length) {
      region.innerHTML = `
        <div class="stats-empty">
          <strong>Không tìm thấy trang bị nào khớp công thức hoặc từ khóa.</strong>
          <button type="button" class="stats-cta-btn" data-items-reset="1">Đặt lại bộ lọc</button>
        </div>
      `;
      return;
    }

    const thSort = (key, label, alignCls = "") => {
      const ariaSort = st.sortKey === key ? (st.sortDir === "asc" ? "ascending" : "descending") : "none";
      const arrow = st.sortKey === key ? (st.sortDir === "asc" ? "▲" : "▼") : "⇅";
      return `
        <th
          class="stats-th-sortable ${alignCls}"
          data-items-sort="${key}"
          aria-sort="${ariaSort}"
          tabindex="0"
          role="columnheader"
        >${label}<span class="stats-sort-arrow" aria-hidden="true">${arrow}</span></th>
      `;
    };

    const bodyRows = filtered
      .map((item) => {
        const isExp = st.expandedId === item.id;
        const iUrl = resolveAssetUrl(item.icon_url || `/static/assets/items/${item.id}.webp`);
        const iName = item.name_vi || item.name || item.id;
        const comps = Array.isArray(item.components) ? item.components : [];
        const recipeHtml = comps.length
          ? `<div class="stats-item-recipe">${comps
              .map((cid, idx) => {
                const cm = itemById.get(cid);
                const cUrl = resolveAssetUrl(cm?.icon_url || `/static/assets/items/${cid}.webp`);
                const cName = cm?.name_vi || cm?.name || cid;
                return `${idx > 0 ? '<span class="stats-recipe-plus">+</span>' : ""}<img class="stats-recipe-icon" src="${escapeHtml(cUrl)}" alt="${escapeHtml(cName)}" data-item-id="${escapeHtml(cid)}" width="16" height="16" loading="lazy" decoding="async">`;
              })
              .join("")}</div>`
          : "";

        const deltaVal = getItemDelta(item);
        const pick = computePickPerLobby(item, totalGames);
        const top4W = Math.max(0, Math.min(100, Number(item.top4_rate) || 0));

        const holdersHtml = (item.best_holders || [])
          .slice(0, 5)
          .map((h) => {
            const champ = champById.get(h.unit_id);
            const hUrl = resolveAssetUrl(h.icon_url || champ?.icon_url || `/static/assets/champions/${h.unit_id}.webp`);
            const hName = h.name || champ?.name_vi || champ?.name || h.unit_id;
            const hCost = h.cost || champ?.cost || 1;
            return `
              <button
                type="button"
                class="stats-avatar-btn ${costClass(hCost)}"
                data-open-champ="${escapeHtml(h.unit_id)}"
                title="${escapeHtml(hName)}${Number.isFinite(Number(h.delta)) ? ` (Δ ${fmtDelta(h.delta)})` : ""}"
                aria-label="Mở kỹ năng ${escapeHtml(hName)}"
              >
                <img class="stats-avatar-img" src="${escapeHtml(hUrl)}" alt="${escapeHtml(hName)}" width="30" height="30" loading="lazy" decoding="async">
              </button>
            `;
          })
          .join("");

        return `
          <tr
            class="stats-row${isExp ? " is-expanded" : ""}"
            data-item-toggle="${escapeHtml(item.id)}"
            tabindex="0"
            aria-expanded="${isExp ? "true" : "false"}"
          >
            <td class="stats-col-left stats-col-sticky">
              <div class="stats-item-cell">
                <img
                  class="stats-item-icon"
                  src="${escapeHtml(iUrl)}"
                  alt="${escapeHtml(iName)}"
                  data-item-id="${escapeHtml(item.id)}"
                  width="34"
                  height="34"
                  loading="lazy" decoding="async"
                >
                <div class="stats-item-info">
                  <span class="stats-item-name" data-item-id="${escapeHtml(item.id)}">${escapeHtml(iName)}</span>
                  ${recipeHtml}
                </div>
              </div>
            </td>
            <td class="num-tabular ${placeClass(item.avg_place)}">${fmtPlace(item.avg_place)}</td>
            <td class="num-tabular ${deltaClass(deltaVal)}">${fmtDelta(deltaVal)}</td>
            <td class="num-tabular">
              <div class="stat-bar-wrap">
                <span class="${top4Class(item.top4_rate)}">${Number(item.games) > 0 ? fmtPct(item.top4_rate) : "—"}</span>
                <div class="stat-bar-track" aria-hidden="true">
                  <div class="stat-bar-fill ${top4BarClass(item.top4_rate)}" style="width:${Number(item.games) > 0 ? top4W.toFixed(0) : 0}%"></div>
                </div>
              </div>
            </td>
            <td class="num-tabular ${winClass(item.win_rate)}">${Number(item.games) > 0 ? fmtPct(item.win_rate) : "—"}</td>
            <td class="num-tabular">
              <div class="stat-pick-cell">
                <span class="stat-pick-main">${pick.perLobby > 0 ? `${pick.perLobby.toFixed(2)}/8` : "—"}</span>
                <span class="stat-pick-sub">${Number(item.games) > 0 ? `${fmtGames(item.games)} trận` : "—"}</span>
              </div>
            </td>
            <td>
              <div class="stats-bis-cell">
                <span class="stats-holders-strip">${holdersHtml || '<span class="stat-pick-sub">—</span>'}</span>
                <span class="stats-row-chevron" aria-hidden="true">▾</span>
              </div>
            </td>
          </tr>
          ${
            isExp
              ? `<tr class="stats-drawer-row"><td class="stats-drawer-cell" colspan="7">${renderItemDrawerHtml(item, totalGames)}</td></tr>`
              : ""
          }
        `;
      })
      .join("");

    region.innerHTML = `
      <div class="stats-table-wrap">
        <table class="stats-table" aria-label="Bảng thống kê trang bị Mùa 19">
          <thead>
            <tr>
              ${thSort("name", "Trang Bị", "stats-col-left stats-col-sticky")}
              ${thSort("avg_place", "Hạng TB")}
              ${thSort("delta", "Delta Δ")}
              ${thSort("top4_rate", "Top 4%")}
              ${thSort("win_rate", "Top 1%")}
              ${thSort("pick_rate", "Tỉ lệ")}
              <th>Tướng Cầm Tốt Nhất</th>
            </tr>
          </thead>
          <tbody>${bodyRows}</tbody>
        </table>
      </div>
    `;
  }

  function syncItemsToolbarUI(panel) {
    const st = uiState.items;
    panel.querySelectorAll("[data-items-cat]").forEach((btn) => {
      const active = btn.dataset.itemsCat === st.category;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    const showCompBar = st.category === "craftable" || st.category === "emblem" || st.category === "all";
    const compBar = panel.querySelector("[data-items-comp-bar]");
    if (compBar) compBar.hidden = !showCompBar;

    panel.querySelectorAll("[data-items-comp]").forEach((btn) => {
      const cid = btn.dataset.itemsComp;
      const count = st.selectedComps.filter((x) => x === cid).length;
      btn.classList.toggle("is-active", count > 0);
      btn.setAttribute("aria-pressed", count > 0 ? "true" : "false");
      const badge = btn.querySelector(".item-comp-badge");
      if (badge) {
        badge.hidden = count === 0;
        badge.textContent = count > 1 ? `×${count}` : "✓";
      }
    });

    const clearCompsBtn = panel.querySelector("[data-items-clear-comps]");
    if (clearCompsBtn) clearCompsBtn.hidden = st.selectedComps.length === 0;

    const dupCompBtn = panel.querySelector("[data-items-dup-comp]");
    if (dupCompBtn) dupCompBtn.hidden = st.selectedComps.length !== 1;

    panel.querySelectorAll("[data-items-qsort]").forEach((btn) => {
      const active = btn.dataset.itemsQsort === st.sortKey;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    const inp = panel.querySelector("#itemsSearchInput");
    if (inp && inp.value !== st.search) inp.value = st.search;
    const clearSearch = panel.querySelector("[data-items-clear-search]");
    if (clearSearch) clearSearch.hidden = !st.search;
  }

  async function renderItemsPage() {
    const panel = document.getElementById("panelItems");
    if (!panel) return;

    const catalogSig = getCatalogSig();
    if (
      uiState.items.mounted &&
      dataStore.items.payload &&
      uiState.items.renderedPayload === dataStore.items.payload &&
      uiState.items.renderedCatalogSig === catalogSig &&
      panel.childElementCount > 0
    ) {
      return;
    }

    if (!dataStore.items.payload) {
      panel.innerHTML = `
        <div class="stats-page-wrap">
          ${renderSubnavHtml("items")}
          <div class="stats-loading" role="status" aria-live="polite">
            <div class="stats-spinner" aria-hidden="true"></div>
            <span>Đang tải bảng thống kê trang bị Mùa 19…</span>
          </div>
        </div>
      `;
    }

    const payload = await loadStatsData("items");
    const readyCatalogSig = getCatalogSig();
    if (
      uiState.items.mounted &&
      uiState.items.renderedPayload === payload &&
      uiState.items.renderedCatalogSig === readyCatalogSig &&
      panel.childElementCount > 0
    ) {
      return;
    }
    const allItems = Array.isArray(payload.items) ? payload.items : [];
    const { itemById } = getCatalogMaps();

    const catCounts = {};
    for (const cat of ITEM_CATEGORIES) {
      catCounts[cat.key] =
        cat.key === "all"
          ? allItems.filter((i) => i.category !== "consumable").length
          : allItems.filter((i) => i.category === cat.key).length;
    }

    const compButtonsHtml = COMPONENT_ORDER.map((cid) => {
      const meta = itemById.get(cid) || allItems.find((i) => i.id === cid);
      const cName = meta?.name_vi || meta?.name || cid;
      const cUrl = resolveAssetUrl(meta?.icon_url || `/static/assets/items/${cid}.webp`);
      return `
        <button
          type="button"
          class="item-comp-btn"
          data-items-comp="${escapeHtml(cid)}"
          data-item-id="${escapeHtml(cid)}"
          title="Lọc theo mảnh ${escapeHtml(cName)}"
          aria-label="Lọc trang bị dùng mảnh ${escapeHtml(cName)}"
          aria-pressed="false"
        >
          <img src="${escapeHtml(cUrl)}" alt="${escapeHtml(cName)}" width="32" height="32" loading="lazy" decoding="async">
          <span class="item-comp-badge" hidden>✓</span>
        </button>
      `;
    }).join("");

    const patchLabel = payload.patch || "19.2";
    const rankLabel = payload.rank_label || "Kim Cương+";
    const totalGames = Number(payload.total_games) || 0;

    panel.innerHTML = `
      <div class="stats-page-wrap">
        ${renderSubnavHtml("items")}

        <header class="stats-page-header">
          <div class="stats-page-title-group">
            <h1 class="stats-page-title">Thống Kê Trang Bị Mùa 19</h1>
            <p class="stats-page-subtitle">So sánh Hạng TB, Delta Δ tác động thực tế, công thức ghép mảnh và Top tướng cầm trang bị hiệu quả nhất.</p>
          </div>
          <div class="stats-page-meta">
            <span class="stats-meta-pill stats-meta-pill--accent">Xếp Hạng Mùa 19 · Patch ${escapeHtml(patchLabel)}</span>
            <span class="stats-meta-pill">${escapeHtml(rankLabel)}</span>
            ${totalGames > 0 ? `<span class="stats-meta-pill stats-meta-pill--ok">${fmtGames(totalGames)} trận</span>` : ""}
          </div>
        </header>

        <section class="stats-toolbar" aria-label="Bộ lọc nhóm trang bị và công thức mảnh">
          <div class="item-category-tabs" role="tablist" aria-label="Phân loại trang bị">
            ${ITEM_CATEGORIES.map(
              (cat) => `
                <button
                  type="button"
                  role="tab"
                  class="item-cat-tab"
                  data-items-cat="${cat.key}"
                  aria-selected="${uiState.items.category === cat.key ? "true" : "false"}"
                >
                  <span>${cat.label}</span>
                  <span class="item-cat-count">${catCounts[cat.key] || 0}</span>
                </button>
              `
            ).join("")}
          </div>

          <div class="item-comp-bar" data-items-comp-bar="1">
            <span class="stats-filter-label">Lọc Công Thức (chọn 1–2 mảnh):</span>
            <div class="item-comp-list" role="group" aria-label="10 mảnh trang bị cơ bản Mùa 19">${compButtonsHtml}</div>
            <button type="button" class="stats-pill-btn" data-items-dup-comp="1" hidden title="Chọn 2 mảnh giống nhau">×2 mảnh này</button>
            <button type="button" class="stats-reset-btn" data-items-clear-comps="1" hidden>Xóa mảnh</button>
          </div>

          <div class="stats-toolbar-row">
            <div class="stats-search-wrap">
              <input
                id="itemsSearchInput"
                class="stats-search-input"
                type="search"
                autocomplete="off"
                placeholder="Tìm trang bị, chỉ số, mảnh ghép…"
                aria-label="Tìm trang bị theo tên, chỉ số hoặc mảnh ghép"
                value="${escapeHtml(uiState.items.search)}"
              >
              <button type="button" class="stats-search-clear" data-items-clear-search="1" aria-label="Xóa từ khóa trang bị" hidden>×</button>
            </div>

            <div class="stats-quick-sorts" role="group" aria-label="Sắp xếp nhanh trang bị">
              <span class="stats-filter-label">Sắp xếp:</span>
              <button type="button" class="stats-pill-btn" data-items-qsort="pick_rate">Phổ biến</button>
              <button type="button" class="stats-pill-btn" data-items-qsort="delta">Delta tốt nhất</button>
              <button type="button" class="stats-pill-btn" data-items-qsort="avg_place">Hạng TB</button>
            </div>
          </div>
        </section>

        <div data-stats-region="items-spotlight"></div>

        <div class="stats-results-bar">
          <div class="stats-results-count" data-stats-region="items-count"></div>
        </div>

        <div data-stats-region="items-results"></div>
      </div>
    `;

    syncItemsToolbarUI(panel);
    renderItemsResults(panel, payload);
    uiState.items.renderedPayload = payload;
    uiState.items.renderedCatalogSig = readyCatalogSig;
    uiState.items.mounted = true;
  }

  /* --------------------------------------------------------------------------
     6. Page 3 — /traits (#panelTraits)
     -------------------------------------------------------------------------- */
  function renderTraitHexHtml(tier, size = 28) {
    const sMeta = traitStyleMeta(tier.style);
    const iconUrl = resolveAssetUrl(tier.icon_url || `/static/assets/traits/${tier.trait_id}.webp`);
    const tName = tier.name_vi || tier.name || tier.trait_id;
    const sizeCls = size <= 22 ? " trait-hex--sm" : size >= 32 ? " trait-hex--lg" : "";
    return `
      <span
        class="trait-hex ${sMeta.cls}${sizeCls}"
        data-trait-id="${escapeHtml(tier.trait_id)}"
        data-trait-count="${escapeHtml(tier.min_units)}"
        data-trait-bp="${escapeHtml(tier.min_units)}"
        aria-label="${escapeHtml(tName)} mốc ${escapeHtml(tier.min_units)}"
      >
        <img
          src="${escapeHtml(iconUrl)}"
          alt="${escapeHtml(tName)}"
          width="16"
          height="16"
          loading="lazy" decoding="async"
        >
      </span>
    `;
  }

  const STAT_ICON_LABELS = {
    hp: "Máu",
    ad: "SMCK",
    ap: "SMPT",
    armor: "Giáp",
    mr: "Kháng Phép",
    as: "Tốc Độ Đánh",
    crit: "Tỉ Lệ Chí Mạng",
    omnivamp: "Hút Máu Toàn Phần",
    dura: "Chống Chịu",
    shield: "Lá Chắn",
  };

  function renderStatIconMiniHtml(statKey) {
    const label = STAT_ICON_LABELS[statKey] || statKey;
    const src = resolveAssetUrl(`/static/assets/stats/${statKey}.webp`);
    return `<img class="stats-inline-stat-icon" src="${escapeHtml(src)}" alt="${escapeHtml(label)}" title="${escapeHtml(label)}" width="14" height="14" loading="lazy" decoding="async">`;
  }

  function renderTraitMemberBonusesHtml(memberBonuses, champById, itemById) {
    if (!Array.isArray(memberBonuses) || !memberBonuses.length) return "";
    const rows = memberBonuses
      .map((mb) => {
        const champ = mb.champion_id ? champById.get(mb.champion_id) : null;
        const item = mb.item_id ? itemById.get(mb.item_id) : null;
        const iconPath =
          champ?.icon_url ||
          item?.icon_url ||
          (mb.champion_id
            ? `/static/assets/champions/${mb.champion_id}.webp`
            : mb.item_id
              ? `/static/assets/items/${mb.item_id}.webp`
              : "");
        const iconUrl = iconPath ? resolveAssetUrl(iconPath) : "";
        const avatarCls = champ ? `stats-member-avatar ${costClass(champ.cost)}` : "stats-member-avatar is-emblem";
        const avatarHtml = iconUrl
          ? `<img class="${avatarCls}" src="${escapeHtml(iconUrl)}" alt="${escapeHtml(mb.label_vi || mb.label_en)}" width="22" height="22" loading="lazy" decoding="async">`
          : "";
        const iconsHtml = (mb.stat_icons || []).map((sk) => renderStatIconMiniHtml(sk)).join("");
        const tokCls = mb.token ? RICH_TOKEN_CLASSES[mb.token] || "aug-tok--stat" : "aug-tok--stat";
        const inner = `
          ${avatarHtml}
          <span class="stats-member-name">${escapeHtml(mb.label_vi || mb.label_en)}</span>
          <span class="stats-member-stat-wrap">
            <span class="stats-member-val ${tokCls}">${escapeHtml(mb.value)}</span>
            ${iconsHtml}
            <span class="stats-member-stat">${escapeHtml(mb.stat_vi || mb.stat_en)}</span>
          </span>
        `;
        if (mb.champion_id) {
          return `<button type="button" class="stats-member-bonus-item" data-open-champ="${escapeHtml(mb.champion_id)}" aria-label="${escapeHtml(mb.label_vi || mb.label_en)}: ${escapeHtml(mb.value)} ${escapeHtml(mb.stat_vi || mb.stat_en)} cho toàn đội">${inner}</button>`;
        }
        if (mb.item_id) {
          return `<div class="stats-member-bonus-item is-emblem" data-item-id="${escapeHtml(mb.item_id)}">${inner}</div>`;
        }
        return `<div class="stats-member-bonus-item">${inner}</div>`;
      })
      .join("");
    return `
      <div class="stats-member-bonuses-box" aria-label="Chỉ số thưởng cho toàn đội theo từng thành viên">
        <h5 class="stats-member-bonuses-title">Buff toàn đội theo từng thành viên</h5>
        <div class="stats-member-bonuses-grid">${rows}</div>
      </div>
    `;
  }

  function renderTraitDrawerHtml(tier, totalGames) {
    const { traitById, champById, itemById } = getCatalogMaps();
    const trMeta = traitById.get(tier.trait_id);
    const descRich = trMeta?.desc_rich || trMeta?.description_vi || trMeta?.description || "";
    const memberBonuses = Array.isArray(trMeta?.member_bonuses) ? trMeta.member_bonuses : [];
    const introDescRich = memberBonuses.length ? String(descRich || "").split("\n")[0].trim() : descRich;
    const effects = Array.isArray(trMeta?.effects) ? trMeta.effects : [];
    const units = Array.isArray(tier.units) ? tier.units : [];
    const topComps = Array.isArray(tier.top_comps) ? tier.top_comps : [];
    const places = Array.isArray(tier.places) ? tier.places : [];
    const pick = computePickPerLobby(tier, totalGames);
    const sMeta = traitStyleMeta(tier.style);

    const effectsHtml = effects.length
      ? `
        <div class="stats-effect-list">
          ${effects
            .map((eff) => {
              const isAct =
                Number(eff.min_units) === Number(tier.min_units) &&
                (!eff.style || Number(eff.style) === Number(tier.style) || effects.filter((e) => Number(e.min_units) === Number(tier.min_units)).length === 1);
              return `
                <div class="stats-effect-row${isAct ? " is-active" : ""}">
                  <span class="stats-effect-bp">(${escapeHtml(eff.label || eff.min_units)})</span>
                  <span>${renderRichText(eff.desc_rich || eff.desc_vi || "")}</span>
                </div>
              `;
            })
            .join("")}
        </div>
      `
      : tier.effect_desc
        ? `<div class="stats-effect-row is-active"><span class="stats-effect-bp">(${escapeHtml(tier.min_units)})</span><span>${renderRichText(tier.effect_desc)}</span></div>`
        : "";
    const memberBonusesHtml = renderTraitMemberBonusesHtml(memberBonuses, champById, itemById);

    const unitsHtml = units.length
      ? `
        <div class="stats-pairs-list">
          ${units
            .map((u) => {
              const champ = champById.get(u.id);
              const uUrl = resolveAssetUrl(u.icon_url || champ?.icon_url || `/static/assets/champions/${u.id}.webp`);
              const uName = u.name || champ?.name_vi || champ?.name || u.id;
              const uCost = u.cost || champ?.cost || 1;
              return `
                <button
                  type="button"
                  class="stats-pair-chip"
                  data-open-champ="${escapeHtml(u.id)}"
                  aria-label="Xem kỹ năng ${escapeHtml(uName)}"
                >
                  <img class="stats-avatar-img ${costClass(uCost)}" src="${escapeHtml(uUrl)}" alt="${escapeHtml(uName)}" width="24" height="24" loading="lazy" decoding="async">
                  <span>${escapeHtml(uName)}</span>
                  <span class="stats-cost-pill ${costClass(uCost)}">${uCost}</span>
                </button>
              `;
            })
            .join("")}
        </div>
      `
      : `<div class="stats-results-count">Không có tướng trực thuộc.</div>`;

    const compsHtml = topComps.slice(0, 5).length
      ? `
        <div class="stats-comps-list">
          ${topComps
            .slice(0, 5)
            .map((comp) => `
              <a
                class="stats-comp-chip"
                href="${escapeHtml(resolveRouteHref(`/comp/${comp.id}`))}"
                data-stats-nav="/comp/${encodeURIComponent(comp.id)}"
              >
                <span class="stats-tier-badge ${compTierBadgeClass(comp.tier)}">${escapeHtml(comp.tier || "A")}</span>
                <span>${escapeHtml(comp.name || comp.id)}</span>
                ${Number.isFinite(Number(comp.avg_placement)) ? `<span class="num-tabular ${placeClass(comp.avg_placement)}">${fmtPlace(comp.avg_placement)}</span>` : ""}
              </a>
            `)
            .join("")}
        </div>
      `
      : `<div class="stats-results-count">Dùng Explorer để khám phá mọi đội hình xoay quanh mốc kích hoạt này!</div>`;

    const expLink = `/explorer?t=${encodeURIComponent(tier.trait_id)}:${encodeURIComponent(tier.tier_index || 1)}`;
    const tierStyleLabel = resolveTraitTierLabel(tier);

    return `
      <div class="stats-drawer-card" data-drawer-trait="${escapeHtml(tier.key)}">
        <div class="stats-drawer-top">
          <div class="stats-page-meta">
            <span class="stats-meta-pill stats-meta-pill--accent">${escapeHtml(tier.name_vi || tier.name)} (${escapeHtml(tier.min_units)}) · ${escapeHtml(tierStyleLabel)}</span>
            ${tier.has_emblem ? `<span class="stats-meta-pill stats-meta-pill--ok">Có Ấn Tộc/Hệ</span>` : ""}
            ${tier.games ? `<span class="stats-meta-pill">${fmtGames(tier.games)} trận (${pick.perLobby.toFixed(2)}/8)</span>` : ""}
          </div>
          <div class="stats-drawer-actions">
            <a
              class="stats-cta-btn stats-cta-btn--primary"
              href="${escapeHtml(resolveRouteHref(expLink))}"
              data-stats-nav="${escapeHtml(expLink)}"
            >Khám phá trong Explorer</a>
          </div>
        </div>

        <div class="stats-drawer-grid">
          <section class="stats-drawer-section" aria-label="Mô tả và hiệu ứng các mốc của ${escapeHtml(tier.name_vi || tier.name)}">
            <h4 class="stats-drawer-heading">Hiệu Ứng Tộc / Hệ</h4>
            <p class="stats-rich-desc">${renderRichText(introDescRich)}</p>
            ${effectsHtml}
            ${memberBonusesHtml}
          </section>

          <section class="stats-drawer-section" aria-label="Tướng thuộc tộc hệ và phân bổ thứ hạng của ${escapeHtml(tier.name_vi || tier.name)}">
            <h4 class="stats-drawer-heading">Tướng Thuộc Tộc / Hệ (${units.length})</h4>
            ${unitsHtml}
            ${places.length === 8 ? `<h4 class="stats-drawer-heading">Phân bổ Thứ Hạng (#1–#8)</h4>${renderPlaceHistogramHtml(places)}` : ""}
            <h4 class="stats-drawer-heading">Đội Hình Meta Tiêu Biểu</h4>
            ${compsHtml}
          </section>
        </div>
      </div>
    `;
  }

  function resolveTraitTierLabel(tier) {
    const sMeta = traitStyleMeta(tier.style);
    const raw = String(tier.tier_label || "").trim();
    if (!raw || /^\d+[★+]?$/.test(raw) || raw === String(tier.min_units)) {
      return sMeta.label;
    }
    const sideMatch = raw.match(/\((Mặt [AB])\)/i);
    if (sideMatch) {
      return `${sideMatch[1]} · ${sMeta.label}`;
    }
    return sMeta.label;
  }

  function renderTraitsResults(panel, payload) {
    const region = panel.querySelector('[data-stats-region="traits-results"]');
    if (!region) return;

    const st = uiState.traits;
    const totalGames = Number(payload?.total_games) || 0;
    const allTiers = Array.isArray(payload?.tiers) ? payload.tiers : [];
    const { traitById, champById } = getCatalogMaps();
    const q = foldSearch(st.search);

    const filtered = allTiers.filter((t) => {
      if (st.tierStyle !== "all" && String(t.style) !== String(st.tierStyle)) return false;
      if (st.emblemOnly && !t.has_emblem) return false;
      if (q) {
        const unitNames = (t.units || []).map((u) => u.name || champById.get(u.id)?.name_vi || "").join(" ");
        const hay = foldSearch(`${t.name_vi || ""} ${t.name_en || ""} ${t.name || ""} ${unitNames} ${t.tier_label || ""} ${resolveTraitTierLabel(t)}`);
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const countEl = panel.querySelector('[data-stats-region="traits-count"]');
    if (countEl) {
      const uniqueTraits = new Set(filtered.map((t) => t.trait_id)).size;
      countEl.innerHTML = `Hiển thị <strong>${filtered.length}</strong> mốc kích hoạt thuộc <strong>${uniqueTraits}</strong> Tộc / Hệ`;
    }

    if (!filtered.length) {
      region.innerHTML = `
        <div class="stats-empty">
          <strong>Không tìm thấy Tộc / Hệ nào khớp bộ lọc.</strong>
          <button type="button" class="stats-cta-btn" data-traits-reset="1">Đặt lại bộ lọc</button>
        </div>
      `;
      return;
    }

    if (st.view === "grouped") {
      const byTrait = new Map();
      for (const tier of filtered) {
        if (!byTrait.has(tier.trait_id)) byTrait.set(tier.trait_id, []);
        byTrait.get(tier.trait_id).push(tier);
      }

      const cards = [...byTrait.entries()]
        .map(([traitId, tiersList]) => {
          tiersList.sort((a, b) => (Number(a.min_units) || 0) - (Number(b.min_units) || 0) || (Number(a.tier_index) || 0) - (Number(b.tier_index) || 0));
          const lead = tiersList.reduce((best, cur) => ((Number(cur.games) || 0) > (Number(best.games) || 0) ? cur : best), tiersList[0]);
          const trMeta = traitById.get(traitId);
          const expandedTier = tiersList.find((t) => t.key === st.expandedKey) || null;

          const bpChipsHtml = tiersList
            .map((t) => {
              const active = st.expandedKey === t.key;
              return `
                <button
                  type="button"
                  class="trait-bp-chip${active ? " is-active" : ""}"
                  data-trait-toggle="${escapeHtml(t.key)}"
                  aria-expanded="${active ? "true" : "false"}"
                >
                  <span class="trait-bp-num trait-bp-num--style-${Number(t.style) || 1}">${escapeHtml(t.min_units)}</span>
                  <span class="${placeClass(t.avg_place)}">${fmtPlace(t.avg_place)}</span>
                  <span class="stat-pick-sub">${computePickPerLobby(t, totalGames).perLobby > 0 ? `${computePickPerLobby(t, totalGames).perLobby.toFixed(2)}/8` : "—"}</span>
                </button>
              `;
            })
            .join("");

          const unitsStripHtml = (lead.units || [])
            .map((u) => {
              const champ = champById.get(u.id);
              const uUrl = resolveAssetUrl(u.icon_url || champ?.icon_url || `/static/assets/champions/${u.id}.webp`);
              const uName = u.name || champ?.name_vi || champ?.name || u.id;
              const uCost = u.cost || champ?.cost || 1;
              return `
                <button
                  type="button"
                  class="stats-avatar-btn ${costClass(uCost)}"
                  data-open-champ="${escapeHtml(u.id)}"
                  aria-label="Mở kỹ năng ${escapeHtml(uName)}"
                >
                  <img class="stats-avatar-img" src="${escapeHtml(uUrl)}" alt="${escapeHtml(uName)}" width="28" height="28" loading="lazy" decoding="async">
                </button>
              `;
            })
            .join("");

          const shortDesc = String(trMeta?.description_vi || trMeta?.description || "").split("\n")[0];
          const groupBonuses = Array.isArray(trMeta?.member_bonuses) ? trMeta.member_bonuses : [];
          const groupBonusesHtml = groupBonuses.length
            ? `<div class="trait-group-member-bonuses" aria-label="Buff toàn đội theo từng thành viên ${escapeHtml(lead.name_vi || lead.name)}">${groupBonuses
                .map(
                  (mb) =>
                    `<span class="trait-group-bonus-pill"><strong>${escapeHtml(mb.label_vi || mb.label_en)}</strong> <span class="${RICH_TOKEN_CLASSES[mb.token] || "aug-tok--stat"}">${escapeHtml(mb.value)}</span> ${escapeHtml(mb.stat_vi || mb.stat_en)}</span>`
                )
                .join("")}</div>`
            : "";

          return `
            <article class="trait-group-card">
              <div class="trait-group-head">
                <div class="trait-group-title">
                  ${renderTraitHexHtml(lead, 32)}
                  <div class="stats-trait-info">
                    <span class="stats-trait-name">${escapeHtml(lead.name_vi || lead.name)}</span>
                    ${lead.has_emblem ? `<span class="stats-unlock-badge">Có Ấn</span>` : ""}
                  </div>
                </div>
                <a
                  class="stats-cta-btn"
                  href="${escapeHtml(resolveRouteHref(`/explorer?t=${encodeURIComponent(traitId)}:${encodeURIComponent(lead.tier_index || 1)}`))}"
                  data-stats-nav="/explorer?t=${encodeURIComponent(traitId)}:${encodeURIComponent(lead.tier_index || 1)}"
                >Explorer</a>
              </div>
              <div class="trait-group-bps">${bpChipsHtml}</div>
              <div class="trait-group-units">${unitsStripHtml}</div>
              ${shortDesc ? `<p class="trait-group-desc">${escapeHtml(shortDesc)}</p>` : ""}
              ${groupBonusesHtml}
              ${expandedTier ? renderTraitDrawerHtml(expandedTier, totalGames) : ""}
            </article>
          `;
        })
        .join("");

      region.innerHTML = `<div class="trait-grouped-grid">${cards}</div>`;
      return;
    }

    const dir = st.sortDir === "asc" ? 1 : -1;
    filtered.sort((a, b) => {
      if (st.sortKey !== "name") {
        const aHas = Number(a.games) > 0 || Number(a.avg_place) > 0;
        const bHas = Number(b.games) > 0 || Number(b.avg_place) > 0;
        if (aHas !== bHas) return aHas ? -1 : 1;
      }
      switch (st.sortKey) {
        case "name":
          return dir * String(a.name_vi || a.name).localeCompare(String(b.name_vi || b.name), "vi");
        case "min_units":
          return dir * ((Number(a.min_units) || 0) - (Number(b.min_units) || 0));
        case "avg_place": {
          const av = Number(a.avg_place) > 0 ? Number(a.avg_place) : 99;
          const bv = Number(b.avg_place) > 0 ? Number(b.avg_place) : 99;
          return dir * (av - bv);
        }
        case "delta":
          return dir * ((Number(a.delta) || 0) - (Number(b.delta) || 0));
        case "top4_rate":
          return dir * ((Number(a.top4_rate) || 0) - (Number(b.top4_rate) || 0));
        case "win_rate":
          return dir * ((Number(a.win_rate) || 0) - (Number(b.win_rate) || 0));
        case "pick_rate":
        default: {
          const ap = computePickPerLobby(a, totalGames).perLobby;
          const bp = computePickPerLobby(b, totalGames).perLobby;
          return dir * (ap - bp);
        }
      }
    });

    const thSort = (key, label, alignCls = "") => {
      const ariaSort = st.sortKey === key ? (st.sortDir === "asc" ? "ascending" : "descending") : "none";
      const arrow = st.sortKey === key ? (st.sortDir === "asc" ? "▲" : "▼") : "⇅";
      return `
        <th
          class="stats-th-sortable ${alignCls}"
          data-traits-sort="${key}"
          aria-sort="${ariaSort}"
          tabindex="0"
          role="columnheader"
        >${label}<span class="stats-sort-arrow" aria-hidden="true">${arrow}</span></th>
      `;
    };

    const bodyRows = filtered
      .map((tier) => {
        const isExp = st.expandedKey === tier.key;
        const bps = Array.isArray(tier.breakpoints) && tier.breakpoints.length ? tier.breakpoints : [tier.min_units];
        const ladderHtml = bps
          .map((bp) => {
            const isAct = Number(bp) === Number(tier.min_units);
            return `<span class="stats-bp-step stats-bp-step--style-${Number(tier.style) || 1}${isAct ? " is-active" : ""}">${escapeHtml(bp)}</span>`;
          })
          .join("");
        const pick = computePickPerLobby(tier, totalGames);
        const top4W = Math.max(0, Math.min(100, Number(tier.top4_rate) || 0));
        const tierStyleLabel = resolveTraitTierLabel(tier);

        const unitsHtml = (tier.units || [])
          .slice(0, 7)
          .map((u) => {
            const champ = champById.get(u.id);
            const uUrl = resolveAssetUrl(u.icon_url || champ?.icon_url || `/static/assets/champions/${u.id}.webp`);
            const uName = u.name || champ?.name_vi || champ?.name || u.id;
            const uCost = u.cost || champ?.cost || 1;
            return `
              <button
                type="button"
                class="stats-avatar-btn ${costClass(uCost)}"
                data-open-champ="${escapeHtml(u.id)}"
                title="${escapeHtml(uName)} (${uCost} vàng)"
                aria-label="Mở kỹ năng ${escapeHtml(uName)}"
              >
                <img class="stats-avatar-img" src="${escapeHtml(uUrl)}" alt="${escapeHtml(uName)}" width="28" height="28" loading="lazy" decoding="async">
              </button>
            `;
          })
          .join("");

        return `
          <tr
            class="stats-row${isExp ? " is-expanded" : ""}"
            data-trait-toggle="${escapeHtml(tier.key)}"
            tabindex="0"
            aria-expanded="${isExp ? "true" : "false"}"
          >
            <td class="stats-col-left stats-col-sticky">
              <div class="stats-trait-cell">
                ${renderTraitHexHtml(tier, 28)}
                <div class="stats-trait-info">
                  <span
                    class="stats-trait-name"
                    data-trait-id="${escapeHtml(tier.trait_id)}"
                    data-trait-count="${escapeHtml(tier.min_units)}"
                    data-trait-bp="${escapeHtml(tier.min_units)}"
                  >${escapeHtml(tier.name_vi || tier.name)}</span>
                  ${tier.has_emblem ? `<span class="stats-mini-trait">Có Ấn Tộc/Hệ</span>` : ""}
                </div>
              </div>
            </td>
            <td class="stats-col-left">
              <div class="stats-bp-ladder">
                ${ladderHtml}
                <span class="stats-tier-label">${escapeHtml(tierStyleLabel)}</span>
              </div>
            </td>
            <td class="num-tabular ${placeClass(tier.avg_place)}">${fmtPlace(tier.avg_place)}</td>
            <td class="num-tabular ${deltaClass(tier.delta)}">${Number(tier.games) > 0 ? fmtDelta(tier.delta) : "—"}</td>
            <td class="num-tabular">
              <div class="stat-bar-wrap">
                <span class="${top4Class(tier.top4_rate)}">${Number(tier.games) > 0 ? fmtPct(tier.top4_rate) : "—"}</span>
                <div class="stat-bar-track" aria-hidden="true">
                  <div class="stat-bar-fill ${top4BarClass(tier.top4_rate)}" style="width:${Number(tier.games) > 0 ? top4W.toFixed(0) : 0}%"></div>
                </div>
              </div>
            </td>
            <td class="num-tabular ${winClass(tier.win_rate)}">${Number(tier.games) > 0 ? fmtPct(tier.win_rate) : "—"}</td>
            <td class="num-tabular">
              <div class="stat-pick-cell">
                <span class="stat-pick-main">${pick.perLobby > 0 ? `${pick.perLobby.toFixed(2)}/8` : "—"}</span>
                <span class="stat-pick-sub">${Number(tier.games) > 0 ? `${fmtGames(tier.games)} trận` : "—"}</span>
              </div>
            </td>
            <td>
              <div class="stats-bis-cell">
                <span class="stats-trait-units-strip">${unitsHtml}</span>
                <span class="stats-row-chevron" aria-hidden="true">▾</span>
              </div>
            </td>
          </tr>
          ${
            isExp
              ? `<tr class="stats-drawer-row"><td class="stats-drawer-cell" colspan="8">${renderTraitDrawerHtml(tier, totalGames)}</td></tr>`
              : ""
          }
        `;
      })
      .join("");

    region.innerHTML = `
      <div class="stats-table-wrap">
        <table class="stats-table" aria-label="Bảng thống kê tộc hệ Mùa 19">
          <thead>
            <tr>
              ${thSort("name", "Tộc / Hệ", "stats-col-left stats-col-sticky")}
              ${thSort("min_units", "Mốc Kích Hoạt", "stats-col-left")}
              ${thSort("avg_place", "Hạng TB")}
              ${thSort("delta", "Delta Δ")}
              ${thSort("top4_rate", "Top 4%")}
              ${thSort("win_rate", "Top 1%")}
              ${thSort("pick_rate", "Tỉ lệ")}
              <th>Tướng Thuộc Tộc / Hệ</th>
            </tr>
          </thead>
          <tbody>${bodyRows}</tbody>
        </table>
      </div>
    `;
  }

  function syncTraitsToolbarUI(panel) {
    const st = uiState.traits;
    panel.querySelectorAll("[data-traits-view]").forEach((btn) => {
      const active = btn.dataset.traitsView === st.view;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    panel.querySelectorAll("[data-traits-style]").forEach((btn) => {
      const active = btn.dataset.traitsStyle === st.tierStyle;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    const embBtn = panel.querySelector("[data-traits-emblem]");
    if (embBtn) {
      embBtn.classList.toggle("is-active", st.emblemOnly);
      embBtn.setAttribute("aria-pressed", st.emblemOnly ? "true" : "false");
    }
    const inp = panel.querySelector("#traitsSearchInput");
    if (inp && inp.value !== st.search) inp.value = st.search;
    const clearBtn = panel.querySelector("[data-traits-clear-search]");
    if (clearBtn) clearBtn.hidden = !st.search;
    const resetBtn = panel.querySelector("[data-traits-reset]");
    if (resetBtn) resetBtn.hidden = !(st.search || st.tierStyle !== "all" || st.emblemOnly);
  }

  async function renderTraitsPage() {
    const panel = document.getElementById("panelTraits");
    if (!panel) return;

    const catalogSig = getCatalogSig();
    if (
      uiState.traits.mounted &&
      dataStore.traits.payload &&
      uiState.traits.renderedPayload === dataStore.traits.payload &&
      uiState.traits.renderedCatalogSig === catalogSig &&
      panel.childElementCount > 0
    ) {
      return;
    }

    if (!dataStore.traits.payload) {
      panel.innerHTML = `
        <div class="stats-page-wrap">
          ${renderSubnavHtml("traits")}
          <div class="stats-loading" role="status" aria-live="polite">
            <div class="stats-spinner" aria-hidden="true"></div>
            <span>Đang tải bảng thống kê Tộc / Hệ Mùa 19…</span>
          </div>
        </div>
      `;
    }

    const payload = await loadStatsData("traits");
    const readyCatalogSig = getCatalogSig();
    if (
      uiState.traits.mounted &&
      uiState.traits.renderedPayload === payload &&
      uiState.traits.renderedCatalogSig === readyCatalogSig &&
      panel.childElementCount > 0
    ) {
      return;
    }
    const emblemTraitsCount = new Set((payload.tiers || []).filter((t) => t.has_emblem).map((t) => t.trait_id)).size;
    const patchLabel = payload.patch || "19.2";
    const rankLabel = payload.rank_label || "Kim Cương+";
    const totalGames = Number(payload.total_games) || 0;

    panel.innerHTML = `
      <div class="stats-page-wrap">
        ${renderSubnavHtml("traits")}

        <header class="stats-page-header">
          <div class="stats-page-title-group">
            <h1 class="stats-page-title">Thống Kê Tộc / Hệ Mùa 19</h1>
            <p class="stats-page-subtitle">Hiệu suất từng mốc kích hoạt Đồng · Bạc · Vàng · Kim Cương · Độc Nhất cùng toàn bộ hiệu ứng tiếng Việt và tướng trực thuộc.</p>
          </div>
          <div class="stats-page-meta">
            <span class="stats-meta-pill stats-meta-pill--accent">Xếp Hạng Mùa 19 · Patch ${escapeHtml(patchLabel)}</span>
            <span class="stats-meta-pill">${escapeHtml(rankLabel)}</span>
            ${totalGames > 0 ? `<span class="stats-meta-pill stats-meta-pill--ok">${fmtGames(totalGames)} trận</span>` : ""}
            <div class="stats-view-toggle" role="group" aria-label="Chế độ hiển thị bảng tộc hệ">
              <button type="button" class="stats-view-btn" data-traits-view="breakpoints" aria-pressed="true">Từng Mốc</button>
              <button type="button" class="stats-view-btn" data-traits-view="grouped" aria-pressed="false">Gộp Tộc/Hệ</button>
            </div>
          </div>
        </header>

        <section class="stats-toolbar" aria-label="Bộ lọc thống kê tộc hệ">
          <div class="stats-toolbar-row">
            <div class="stats-search-wrap">
              <input
                id="traitsSearchInput"
                class="stats-search-input"
                type="search"
                autocomplete="off"
                placeholder="Tìm tộc/hệ hoặc tên tướng…"
                aria-label="Tìm tộc hệ hoặc tướng trực thuộc"
                value="${escapeHtml(uiState.traits.search)}"
              >
              <button type="button" class="stats-search-clear" data-traits-clear-search="1" aria-label="Xóa từ khóa tộc hệ" hidden>×</button>
            </div>

            <div class="stats-filter-group">
              <span class="stats-filter-label">Bậc Mốc</span>
              <div class="stats-pill-group" role="group" aria-label="Lọc theo bậc mốc kích hoạt">
                <button type="button" class="stats-pill-btn" data-traits-style="all">Tất cả</button>
                <button type="button" class="stats-pill-btn" data-traits-style="4"><span class="stats-tier-dot stats-tier-dot--4"></span>Kim Cương</button>
                <button type="button" class="stats-pill-btn" data-traits-style="3"><span class="stats-tier-dot stats-tier-dot--3"></span>Vàng</button>
                <button type="button" class="stats-pill-btn" data-traits-style="2"><span class="stats-tier-dot stats-tier-dot--2"></span>Bạc</button>
                <button type="button" class="stats-pill-btn" data-traits-style="1"><span class="stats-tier-dot stats-tier-dot--1"></span>Đồng</button>
                <button type="button" class="stats-pill-btn" data-traits-style="5"><span class="stats-tier-dot stats-tier-dot--5"></span>Độc Nhất</button>
              </div>
            </div>

            <button type="button" class="stats-pill-btn stats-pill-btn--unlock" data-traits-emblem="1" aria-pressed="false">
              Có Ấn Tộc/Hệ <span class="stats-pill-count">(${emblemTraitsCount})</span>
            </button>

            <button type="button" class="stats-reset-btn" data-traits-reset="1" hidden>Đặt lại</button>
          </div>
        </section>

        <div class="stats-results-bar">
          <div class="stats-results-count" data-stats-region="traits-count"></div>
        </div>

        <div data-stats-region="traits-results"></div>
      </div>
    `;

    syncTraitsToolbarUI(panel);
    renderTraitsResults(panel, payload);
    uiState.traits.renderedPayload = payload;
    uiState.traits.renderedCatalogSig = readyCatalogSig;
    uiState.traits.mounted = true;
  }

  /* --------------------------------------------------------------------------
     7. Delegated Event Handling & Keyboard Navigation
     -------------------------------------------------------------------------- */
  function toggleSort(stateObj, key, defaultAscKeys) {
    if (stateObj.sortKey === key) {
      stateObj.sortDir = stateObj.sortDir === "asc" ? "desc" : "asc";
    } else {
      stateObj.sortKey = key;
      stateObj.sortDir = defaultAscKeys.includes(key) ? "asc" : "desc";
    }
  }

  function handleUnitExpand(unitId) {
    const panel = document.getElementById("panelUnits");
    const payload = dataStore.units.payload;
    if (!panel || !payload) return;
    uiState.units.expandedId = uiState.units.expandedId === unitId ? null : unitId;
    renderUnitsResults(panel, payload);

    if (uiState.units.expandedId === unitId && !detailCache.units.has(unitId)) {
      const unitObj = (payload.units || []).find((u) => u.id === unitId);
      fetchUnitDetail(unitId, unitObj).then((detail) => {
        if (detail && uiState.units.expandedId === unitId) {
          renderUnitsResults(panel, payload);
        }
      });
    }
  }

  function handleItemExpand(itemId) {
    const panel = document.getElementById("panelItems");
    const payload = dataStore.items.payload;
    if (!panel || !payload) return;
    uiState.items.expandedId = uiState.items.expandedId === itemId ? null : itemId;
    renderItemsResults(panel, payload);

    if (uiState.items.expandedId === itemId && !detailCache.items.has(itemId)) {
      fetchItemDetail(itemId).then((detail) => {
        if (detail && uiState.items.expandedId === itemId) {
          renderItemsResults(panel, payload);
        }
      });
    }
  }

  function handleTraitExpand(tierKey) {
    const panel = document.getElementById("panelTraits");
    const payload = dataStore.traits.payload;
    if (!panel || !payload) return;
    uiState.traits.expandedKey = uiState.traits.expandedKey === tierKey ? null : tierKey;
    renderTraitsResults(panel, payload);
  }

  function bindGlobalPanelEvents() {
    document.addEventListener("click", (e) => {
      const statsPanel = e.target.closest?.("#panelUnits, #panelItems, #panelTraits");
      if (!statsPanel) return;

      // Champion modal trigger (default tab or Trang bị & Tổ hợp tab)
      const champItemsBtn = e.target.closest?.("[data-open-champ-items-tab]");
      if (champItemsBtn) {
        e.stopPropagation();
        const cid = champItemsBtn.dataset.openChampItemsTab;
        const b = getBridge();
        if (cid && b && typeof b.openChampionModal === "function") {
          b.openChampionModal(cid, champItemsBtn, { tab: "items" });
        }
        return;
      }

      const champBtn = e.target.closest?.("[data-open-champ]");
      if (champBtn) {
        e.stopPropagation();
        const cid = champBtn.dataset.openChamp;
        const b = getBridge();
        if (cid && b && typeof b.openChampionModal === "function") {
          b.openChampionModal(cid, champBtn);
        }
        return;
      }

      // Internal SPA navigation (preserve middle-click / modifier-click on links)
      const navEl = e.target.closest?.("[data-stats-nav]");
      if (navEl) {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button === 1) return;
        e.preventDefault();
        e.stopPropagation();
        navigateTo(navEl.dataset.statsNav);
        return;
      }

      /* --- /units interactions --- */
      if (statsPanel.id === "panelUnits") {
        const payload = dataStore.units.payload;
        if (!payload) return;

        const buildSortBtn = e.target.closest?.("[data-unit-build-sort]");
        if (buildSortBtn) {
          e.stopPropagation();
          uiState.units.drawerBuildSort = buildSortBtn.dataset.unitBuildSort === "games" ? "games" : "delta";
          renderUnitsResults(statsPanel, payload);
          return;
        }

        const viewBtn = e.target.closest?.("[data-units-view]");
        if (viewBtn) {
          uiState.units.view = viewBtn.dataset.unitsView;
          syncUnitsToolbarUI(statsPanel);
          renderUnitsResults(statsPanel, payload);
          return;
        }
        const starBtn = e.target.closest?.("[data-units-star]");
        if (starBtn) {
          uiState.units.star = starBtn.dataset.unitsStar;
          syncUnitsToolbarUI(statsPanel);
          renderUnitsResults(statsPanel, payload);
          return;
        }
        const costBtn = e.target.closest?.("[data-units-cost]");
        if (costBtn) {
          const val = costBtn.dataset.unitsCost;
          if (val === "all") {
            uiState.units.costs.clear();
          } else {
            const num = Number(val);
            if (uiState.units.costs.has(num)) uiState.units.costs.delete(num);
            else uiState.units.costs.add(num);
          }
          syncUnitsToolbarUI(statsPanel);
          renderUnitsResults(statsPanel, payload);
          return;
        }
        const dmgBtn = e.target.closest?.("[data-units-dmg]");
        if (dmgBtn) {
          uiState.units.damage = dmgBtn.dataset.unitsDmg;
          syncUnitsToolbarUI(statsPanel);
          renderUnitsResults(statsPanel, payload);
          return;
        }
        const unlockBtn = e.target.closest?.("[data-units-unlock]");
        if (unlockBtn) {
          uiState.units.unlockOnly = !uiState.units.unlockOnly;
          syncUnitsToolbarUI(statsPanel);
          renderUnitsResults(statsPanel, payload);
          return;
        }
        if (e.target.closest?.("[data-units-clear-search]")) {
          uiState.units.search = "";
          syncUnitsToolbarUI(statsPanel);
          renderUnitsResults(statsPanel, payload);
          return;
        }
        if (e.target.closest?.("[data-units-reset]")) {
          uiState.units.search = "";
          uiState.units.star = "all";
          uiState.units.costs.clear();
          uiState.units.trait = "";
          uiState.units.damage = "all";
          uiState.units.unlockOnly = false;
          syncUnitsToolbarUI(statsPanel);
          renderUnitsResults(statsPanel, payload);
          return;
        }
        const sortTh = e.target.closest?.("[data-units-sort]");
        if (sortTh) {
          toggleSort(uiState.units, sortTh.dataset.unitsSort, ["name", "cost", "avg_place"]);
          renderUnitsResults(statsPanel, payload);
          return;
        }
        const rowEl = e.target.closest?.("[data-unit-toggle]");
        if (rowEl && !e.target.closest?.("a, button")) {
          handleUnitExpand(rowEl.dataset.unitToggle);
          return;
        }
      }

      /* --- /items interactions --- */
      if (statsPanel.id === "panelItems") {
        const payload = dataStore.items.payload;
        if (!payload) return;

        const catBtn = e.target.closest?.("[data-items-cat]");
        if (catBtn) {
          uiState.items.category = catBtn.dataset.itemsCat;
          if (!["craftable", "emblem", "all"].includes(uiState.items.category)) {
            uiState.items.selectedComps = [];
          }
          uiState.items.expandedId = null;
          syncItemsToolbarUI(statsPanel);
          renderItemsResults(statsPanel, payload);
          return;
        }
        const compBtn = e.target.closest?.("[data-items-comp]");
        if (compBtn) {
          const cid = compBtn.dataset.itemsComp;
          const idx = uiState.items.selectedComps.indexOf(cid);
          if (idx !== -1) {
            uiState.items.selectedComps.splice(idx, 1);
          } else if (uiState.items.selectedComps.length < 2) {
            uiState.items.selectedComps.push(cid);
          } else {
            uiState.items.selectedComps = [uiState.items.selectedComps[0], cid];
          }
          syncItemsToolbarUI(statsPanel);
          renderItemsResults(statsPanel, payload);
          return;
        }
        if (e.target.closest?.("[data-items-dup-comp]")) {
          if (uiState.items.selectedComps.length === 1) {
            uiState.items.selectedComps.push(uiState.items.selectedComps[0]);
            syncItemsToolbarUI(statsPanel);
            renderItemsResults(statsPanel, payload);
          }
          return;
        }
        if (e.target.closest?.("[data-items-clear-comps]")) {
          uiState.items.selectedComps = [];
          syncItemsToolbarUI(statsPanel);
          renderItemsResults(statsPanel, payload);
          return;
        }
        const qsortBtn = e.target.closest?.("[data-items-qsort]");
        if (qsortBtn) {
          const key = qsortBtn.dataset.itemsQsort;
          uiState.items.sortKey = key;
          uiState.items.sortDir = key === "pick_rate" ? "desc" : "asc";
          syncItemsToolbarUI(statsPanel);
          renderItemsResults(statsPanel, payload);
          return;
        }
        if (e.target.closest?.("[data-items-clear-search]")) {
          uiState.items.search = "";
          syncItemsToolbarUI(statsPanel);
          renderItemsResults(statsPanel, payload);
          return;
        }
        if (e.target.closest?.("[data-items-reset]")) {
          uiState.items.search = "";
          uiState.items.selectedComps = [];
          uiState.items.category = "craftable";
          syncItemsToolbarUI(statsPanel);
          renderItemsResults(statsPanel, payload);
          return;
        }
        const sortTh = e.target.closest?.("[data-items-sort]");
        if (sortTh) {
          toggleSort(uiState.items, sortTh.dataset.itemsSort, ["name", "avg_place", "delta"]);
          syncItemsToolbarUI(statsPanel);
          renderItemsResults(statsPanel, payload);
          return;
        }
        const rowEl = e.target.closest?.("[data-item-toggle]");
        if (rowEl && (!e.target.closest?.("a, button") || rowEl.tagName === "BUTTON")) {
          handleItemExpand(rowEl.dataset.itemToggle);
          return;
        }
      }

      /* --- /traits interactions --- */
      if (statsPanel.id === "panelTraits") {
        const payload = dataStore.traits.payload;
        if (!payload) return;

        const viewBtn = e.target.closest?.("[data-traits-view]");
        if (viewBtn) {
          if (uiState.traits.view !== viewBtn.dataset.traitsView) {
            uiState.traits.expandedKey = null;
          }
          uiState.traits.view = viewBtn.dataset.traitsView;
          syncTraitsToolbarUI(statsPanel);
          renderTraitsResults(statsPanel, payload);
          return;
        }
        const styleBtn = e.target.closest?.("[data-traits-style]");
        if (styleBtn) {
          uiState.traits.tierStyle = styleBtn.dataset.traitsStyle;
          syncTraitsToolbarUI(statsPanel);
          renderTraitsResults(statsPanel, payload);
          return;
        }
        const embBtn = e.target.closest?.("[data-traits-emblem]");
        if (embBtn) {
          uiState.traits.emblemOnly = !uiState.traits.emblemOnly;
          syncTraitsToolbarUI(statsPanel);
          renderTraitsResults(statsPanel, payload);
          return;
        }
        if (e.target.closest?.("[data-traits-clear-search]")) {
          uiState.traits.search = "";
          syncTraitsToolbarUI(statsPanel);
          renderTraitsResults(statsPanel, payload);
          return;
        }
        if (e.target.closest?.("[data-traits-reset]")) {
          uiState.traits.search = "";
          uiState.traits.tierStyle = "all";
          uiState.traits.emblemOnly = false;
          syncTraitsToolbarUI(statsPanel);
          renderTraitsResults(statsPanel, payload);
          return;
        }
        const sortTh = e.target.closest?.("[data-traits-sort]");
        if (sortTh) {
          toggleSort(uiState.traits, sortTh.dataset.traitsSort, ["name", "min_units", "avg_place", "delta"]);
          renderTraitsResults(statsPanel, payload);
          return;
        }
        const toggleEl = e.target.closest?.("[data-trait-toggle]");
        if (toggleEl && (!e.target.closest?.("a, button") || toggleEl.tagName === "BUTTON")) {
          handleTraitExpand(toggleEl.dataset.traitToggle);
        }
      }
    });

    // Live search inputs & select dropdowns
    document.addEventListener("input", (e) => {
      if (e.target.id === "unitsSearchInput") {
        const panel = document.getElementById("panelUnits");
        uiState.units.search = e.target.value;
        if (panel && dataStore.units.payload) {
          syncUnitsToolbarUI(panel);
          renderUnitsResults(panel, dataStore.units.payload);
        }
      } else if (e.target.id === "itemsSearchInput") {
        const panel = document.getElementById("panelItems");
        uiState.items.search = e.target.value;
        if (panel && dataStore.items.payload) {
          syncItemsToolbarUI(panel);
          renderItemsResults(panel, dataStore.items.payload);
        }
      } else if (e.target.id === "traitsSearchInput") {
        const panel = document.getElementById("panelTraits");
        uiState.traits.search = e.target.value;
        if (panel && dataStore.traits.payload) {
          syncTraitsToolbarUI(panel);
          renderTraitsResults(panel, dataStore.traits.payload);
        }
      }
    });

    document.addEventListener("change", (e) => {
      if (e.target.id === "unitsTraitFilter") {
        const panel = document.getElementById("panelUnits");
        uiState.units.trait = e.target.value;
        if (panel && dataStore.units.payload) {
          syncUnitsToolbarUI(panel);
          renderUnitsResults(panel, dataStore.units.payload);
        }
      }
    });

    // Keyboard navigation: Enter/Space expand & sort, Escape closes open drawer, ArrowLeft/ArrowRight switches tabs
    document.addEventListener("keydown", (e) => {
      const statsPanel = e.target.closest?.("#panelUnits, #panelItems, #panelTraits");
      if (!statsPanel) return;

      if (e.key === "Escape") {
        if (statsPanel.id === "panelUnits" && uiState.units.expandedId && dataStore.units.payload) {
          uiState.units.expandedId = null;
          renderUnitsResults(statsPanel, dataStore.units.payload);
          return;
        }
        if (statsPanel.id === "panelItems" && uiState.items.expandedId && dataStore.items.payload) {
          uiState.items.expandedId = null;
          renderItemsResults(statsPanel, dataStore.items.payload);
          return;
        }
        if (statsPanel.id === "panelTraits" && uiState.traits.expandedKey && dataStore.traits.payload) {
          uiState.traits.expandedKey = null;
          renderTraitsResults(statsPanel, dataStore.traits.payload);
          return;
        }
      }

      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        const tabBtn = e.target.closest?.(".item-cat-tab, .stats-subnav-pill");
        if (tabBtn && tabBtn.parentElement) {
          const siblings = [...tabBtn.parentElement.querySelectorAll(".item-cat-tab, .stats-subnav-pill")];
          const idx = siblings.indexOf(tabBtn);
          if (idx !== -1 && siblings.length > 1) {
            e.preventDefault();
            const nextIdx = e.key === "ArrowRight" ? (idx + 1) % siblings.length : (idx - 1 + siblings.length) % siblings.length;
            siblings[nextIdx].focus();
          }
          return;
        }
      }

      if (e.key === "Enter" || e.key === " ") {
        const sortTh = e.target.closest?.(".stats-th-sortable");
        if (sortTh) {
          e.preventDefault();
          sortTh.click();
          return;
        }
        const rowTarget = e.target.closest?.("[data-unit-toggle], [data-item-toggle], [data-trait-toggle]");
        if (rowTarget && e.target === rowTarget) {
          e.preventDefault();
          if (rowTarget.dataset.unitToggle) handleUnitExpand(rowTarget.dataset.unitToggle);
          else if (rowTarget.dataset.itemToggle) handleItemExpand(rowTarget.dataset.itemToggle);
          else if (rowTarget.dataset.traitToggle) handleTraitExpand(rowTarget.dataset.traitToggle);
        }
      }
    });

    // Keyboard focus tooltip support for items and traits inside stats panels
    document.addEventListener("focusin", (e) => {
      const statsPanel = e.target.closest?.("#panelUnits, #panelItems, #panelTraits");
      if (!statsPanel) return;
      const b = getBridge();
      if (!b) return;
      const itemEl = e.target.closest?.("[data-item-id]");
      if (itemEl && itemEl.dataset.itemId && typeof b.showItemTooltip === "function") {
        b.showItemTooltip(itemEl.dataset.itemId, itemEl);
        return;
      }
      const traitEl = e.target.closest?.("[data-trait-id]");
      if (traitEl && traitEl.dataset.traitId && typeof b.showTraitTooltip === "function") {
        b.showTraitTooltip(traitEl.dataset.traitId, traitEl, Number(traitEl.dataset.traitCount) || 0);
      }
    });

    document.addEventListener("focusout", (e) => {
      const statsPanel = e.target.closest?.("#panelUnits, #panelItems, #panelTraits");
      if (!statsPanel) return;
      const b = getBridge();
      if (!b) return;
      if (e.target.closest?.("[data-item-id]") && typeof b.hideItemTooltip === "function") {
        b.hideItemTooltip(true);
      }
      if (e.target.closest?.("[data-trait-id]") && typeof b.hideTraitTooltip === "function") {
        b.hideTraitTooltip(true);
      }
    });
  }

  /* --------------------------------------------------------------------------
     8. Route Activation & Catalog Boot
     -------------------------------------------------------------------------- */
  function activateRoute(route) {
    if (route === "units") {
      renderUnitsPage();
    } else if (route === "items") {
      renderItemsPage();
    } else if (route === "traits") {
      renderTraitsPage();
    }
  }

  function handleRouteOrCatalog(ev) {
    if (ev && ev.type === "tft:catalog-ready") {
      for (const kind of ["units", "items", "traits"]) {
        const p = dataStore[kind].payload;
        if (p && Number(p.total_games) === 0) {
          dataStore[kind].payload = null;
          dataStore[kind].status = "idle";
        }
      }
    }
    const b = getBridge();
    const route = ev?.detail?.route || (b && typeof b.getActiveRoute === "function" ? b.getActiveRoute() : "");
    if (route === "units" || route === "items" || route === "traits") {
      activateRoute(route);
    }
  }

  bindGlobalPanelEvents();

  window.addEventListener("tft:route-change", handleRouteOrCatalog);
  window.addEventListener("tft:catalog-ready", handleRouteOrCatalog);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => handleRouteOrCatalog(null));
  } else {
    handleRouteOrCatalog(null);
  }
})();
