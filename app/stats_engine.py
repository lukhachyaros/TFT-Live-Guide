"""Unified live Set 19 statistics and Explorer engine with TTL cache, snapshots, and offline fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import Settings, get_settings
from .http_client import PoliteHttpClient
from .schemas import (
    Comp,
    ExplorerQueryRequest,
    ExplorerQueryResponse,
    ExplorerRow,
    ExplorerSummary,
    ItemDetailResponse,
    ItemHolderStat,
    ItemStatRow,
    ItemStatsResponse,
    StatsCompRef,
    Trait,
    TraitStatsResponse,
    TraitTierStatRow,
    TraitUnitRef,
    UnitBestPair,
    UnitDetailResponse,
    UnitPositionCell,
    UnitStarStat,
    UnitStatRow,
    UnitStatsResponse,
    UnitTopBuild,
    UnitTopItem,
)
from .static_data import StaticCatalog

log = logging.getLogger("tft.stats")

METATFT_STAT_BASE = "https://api-hc.metatft.com/tft-stat-api"
METATFT_EXPLORER_BASE = "https://api-hc.metatft.com/tft-explorer-api"
TACTICS_TOOLS_UNITS_URL = "https://tactics.tools/units"

BASELINE_AVG = 4.5

RANK_CONFIG: dict[str, dict[str, str]] = {
    "platinum_plus": {
        "param": "CHALLENGER,DIAMOND,EMERALD,GRANDMASTER,MASTER,PLATINUM",
        "label": "Bạch Kim+",
    },
    "emerald_plus": {
        "param": "CHALLENGER,DIAMOND,EMERALD,GRANDMASTER,MASTER",
        "label": "Lục Bảo+",
    },
    "diamond_plus": {
        "param": "CHALLENGER,DIAMOND,GRANDMASTER,MASTER",
        "label": "Kim Cương+",
    },
    "master_plus": {
        "param": "CHALLENGER,GRANDMASTER,MASTER",
        "label": "Cao Thủ+",
    },
    "gm_plus": {
        "param": "CHALLENGER,GRANDMASTER",
        "label": "Đại Cao Thủ+",
    },
    "challenger": {
        "param": "CHALLENGER",
        "label": "Thách Đấu",
    },
}

RANK_TIER_META: dict[str, tuple[int, str]] = {
    "IRON": (0, "Sắt"),
    "BRONZE": (1, "Đồng"),
    "SILVER": (2, "Bạc"),
    "GOLD": (3, "Vàng"),
    "PLATINUM": (4, "Bạch Kim"),
    "EMERALD": (5, "Lục Bảo"),
    "DIAMOND": (6, "Kim Cương"),
    "MASTER": (7, "Cao Thủ"),
    "GRANDMASTER": (8, "Đại Cao Thủ"),
    "CHALLENGER": (9, "Thách Đấu"),
}

_NEXT_DATA_RE = re.compile(
    r"""<script\s+id=["']__NEXT_DATA__["'][^>]*>(.*?)</script>""",
    re.DOTALL | re.IGNORECASE,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if math.isnan(num) or math.isinf(num):
        return default
    return num


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _normalize_rank(rank: str | None) -> str:
    cleaned = (rank or "diamond_plus").strip().lower()
    return cleaned if cleaned in RANK_CONFIG else "diamond_plus"


def _normalize_days(days: int | None) -> int:
    if days in (1, 2, 7):
        return int(days)
    return 2


def _places_rigor(
    places: list[int],
    games: int,
    avg_place: float,
) -> tuple[float | None, float | None, float | None, float | None, float | None]:
    """Compute (std_dev, ci95, worst_case, top2_rate, bot2_rate) from an 8-element placement histogram."""
    if not isinstance(places, list) or len(places) < 8:
        return None, None, None, None, None
    total = sum(max(0, int(c)) for c in places[:8])
    n = total if total > 0 else games
    if n <= 0:
        return None, None, None, None, None
    if total > 0:
        mean = sum((idx + 1) * max(0, int(c)) for idx, c in enumerate(places[:8])) / total
        var = sum(max(0, int(c)) * ((idx + 1) - mean) ** 2 for idx, c in enumerate(places[:8])) / total
        std = math.sqrt(max(var, 0.0))
        top2 = round((places[0] + places[1]) / total * 100.0, 2)
        bot2 = round((places[6] + places[7]) / total * 100.0, 2)
    else:
        std = 2.29
        top2 = None
        bot2 = None
    ci95 = round(1.96 * std / math.sqrt(max(n, 1)), 2)
    worst = round(min(8.0, avg_place + ci95), 2)
    return round(std, 2), ci95, worst, top2, bot2


def _places_metrics(raw_places: Any) -> tuple[int, float, float, float, list[int]]:
    """Compute (games, avg_place, top4_rate, win_rate, places[8]) from an 8-element histogram."""
    if not isinstance(raw_places, list) or not raw_places:
        return 0, BASELINE_AVG, 50.0, 12.5, [0] * 8
    places = [_safe_int(p, 0) for p in raw_places[:8]]
    if len(places) < 8:
        places.extend([0] * (8 - len(places)))
    games = sum(places)
    if games <= 0:
        return 0, BASELINE_AVG, 50.0, 12.5, [0] * 8
    avg_place = round(sum((idx + 1) * cnt for idx, cnt in enumerate(places)) / games, 2)
    top4_rate = round(sum(places[:4]) / games * 100.0, 2)
    win_rate = round(places[0] / games * 100.0, 2)
    return games, avg_place, top4_rate, win_rate, places


def _extract_metatft_total_games(payload: Any) -> int:
    if not isinstance(payload, dict):
        return 0
    games_field = payload.get("games")
    if isinstance(games_field, list):
        resolved = payload.get("resolved_patch")
        target_patch = resolved.get("patch") if isinstance(resolved, dict) else None
        if target_patch:
            matched = 0
            for entry in games_field:
                if not isinstance(entry, dict):
                    continue
                p_val = entry.get("patch")
                p_str = p_val[0] if isinstance(p_val, list) and p_val else str(p_val or "")
                if p_str == target_patch:
                    matched += _safe_int(entry.get("count"), 0)
            if matched > 0:
                return matched
        total = sum(_safe_int(e.get("count"), 0) for e in games_field if isinstance(e, dict))
        if total > 0:
            return total
    if isinstance(games_field, (int, float)):
        return int(games_field)
    fa = payload.get("filter_adjustment")
    if isinstance(fa, dict) and fa.get("sample_size"):
        return _safe_int(fa.get("sample_size"), 0)
    return 0


def _extract_metatft_patch(payload: Any, fallback: str = "") -> str:
    if isinstance(payload, dict):
        resolved = payload.get("resolved_patch")
        if isinstance(resolved, dict) and resolved.get("patch"):
            return f"{resolved['patch']}{resolved.get('b_patch_version', '')}"
    return fallback


def _is_set19_metatft(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    tft_set = str(payload.get("tft_set") or "")
    return tft_set in ("", "TFTSet19")


def _parse_tactics_tools_units_html(html_text: str) -> dict[str, Any]:
    """Extract __NEXT_DATA__.props.pageProps.statsData from tactics.tools/units SSR HTML."""
    match = _NEXT_DATA_RE.search(html_text)
    if not match:
        return {}
    try:
        parsed = json.loads(match.group(1))
    except ValueError:
        return {}
    stats_data = (
        parsed.get("props", {})
        .get("pageProps", {})
        .get("statsData", {})
    )
    return stats_data if isinstance(stats_data, dict) else {}


def _trait_tier_count(trait: Trait) -> int:
    return max(len(trait.effects), len(trait.breakpoints), 1)


def _trait_tier_meta(trait: Trait, tier_index: int) -> tuple[int, int, str, str]:
    """Resolve (min_units, style, tier_label, effect_desc) for a 1-based trait tier_index."""
    idx = max(0, tier_index - 1)
    if trait.effects and idx < len(trait.effects):
        eff = trait.effects[idx]
        min_units = eff.min_units
        style = eff.style or trait.breakpoint_styles.get(str(min_units), 1)
        base_label = (eff.label or str(min_units)).strip()

        # Disambiguate duplicate labels (e.g. Heartsteel 7 Gold vs 7 Prismatic, True Damage 5 A/B Prismatic)
        same_label_styles = [
            (e.style or trait.breakpoint_styles.get(str(e.min_units), 1))
            for e in trait.effects
            if ((e.label or str(e.min_units)).strip() == base_label)
        ]
        if len(same_label_styles) > 1 and style == 4:
            tier_label = f"{base_label} (Kim Cương)"
        elif len(same_label_styles) > 1 and style == 3 and 4 in same_label_styles:
            tier_label = f"{base_label} (Vàng)"
        else:
            tier_label = base_label

        effect_desc = eff.desc_vi or eff.desc_rich or trait.description_vi or trait.desc_rich
        return min_units, style, tier_label, effect_desc

    if trait.breakpoints and idx < len(trait.breakpoints):
        min_units = trait.breakpoints[idx]
        style = trait.breakpoint_styles.get(str(min_units), 5 if trait.is_unique else 1)
        effect_desc = trait.description_vi or trait.desc_rich
        return min_units, style, str(min_units), effect_desc

    min_units = trait.breakpoints[-1] if trait.breakpoints else 1
    if not trait.breakpoints or trait.is_unique:
        style = 5
    else:
        style = 4 if tier_index > len(trait.breakpoints) else 1
    tier_label = str(min_units) if tier_index == 1 else f"{min_units} (Bậc {tier_index})"
    effect_desc = trait.description_vi or trait.desc_rich
    return min_units, style, tier_label, effect_desc


def _compute_avg_level(level_rows: Any) -> float | None:
    if not isinstance(level_rows, list) or not level_rows:
        return None
    total_games = 0
    weighted_sum = 0.0
    for row in level_rows:
        if not isinstance(row, dict):
            continue
        raw_lv = row.get("level")
        if raw_lv is None:
            continue
        try:
            lv = int(str(raw_lv).strip())
        except ValueError:
            continue
        cnt = _safe_int(row.get("total_games"), 0)
        if cnt > 0 and 1 <= lv <= 12:
            total_games += cnt
            weighted_sum += lv * cnt
    if total_games <= 0:
        return None
    return round(weighted_sum / total_games, 2)


def _split_trait_key(raw_key: str) -> tuple[str, int]:
    """Split MetaTFT 'DA_KDA19_2' or Tactics.tools 'DA_KDA19__2' into (trait_id, tier_index)."""
    if "__" in raw_key:
        tid, tier_str = raw_key.rsplit("__", 1)
        if tier_str.isdigit():
            return tid, max(1, int(tier_str))
    if "_" in raw_key:
        tid, tier_str = raw_key.rsplit("_", 1)
        if tier_str.isdigit():
            return tid, max(1, int(tier_str))
    return raw_key, 1


def _select_diverse_unit_items(items_all: list[UnitTopItem], max_items: int = 18) -> list[UnitTopItem]:
    """Select a diverse mix of craftable, artifact, emblem, and radiant items for a champion."""
    if not items_all:
        return []
    by_games = sorted(items_all, key=lambda x: (-x.games, x.delta, x.item_id))
    chosen: list[UnitTopItem] = []
    seen: set[str] = set()

    def _take(cat_set: set[str], limit: int, min_games: int = 1) -> None:
        taken = 0
        for row in by_games:
            if taken >= limit or len(chosen) >= max_items:
                break
            if row.item_id in seen or row.category not in cat_set or row.games < min_games:
                continue
            seen.add(row.item_id)
            chosen.append(row)
            taken += 1

    # Core craftables (top popular + best delta craftables)
    _take({"craftable"}, min(8, max_items), min_games=10)
    craft_by_delta = sorted(
        (r for r in items_all if r.category == "craftable" and r.item_id not in seen and r.games >= 15),
        key=lambda x: (x.delta, -x.games),
    )
    for row in craft_by_delta[:2]:
        if len(chosen) >= max_items:
            break
        seen.add(row.item_id)
        chosen.append(row)

    # Top Ornn artifacts, Emblems, and Radiant/Support items
    _take({"artifact"}, 4, min_games=5)
    _take({"emblem"}, 2, min_games=5)
    _take({"radiant", "support"}, 2, min_games=5)

    # Fill any remaining capacity by popularity
    for row in by_games:
        if len(chosen) >= max_items:
            break
        if row.item_id not in seen:
            seen.add(row.item_id)
            chosen.append(row)
    return chosen


def _select_diverse_unit_builds(
    builds_all: list[UnitTopBuild],
    catalog: StaticCatalog | None = None,
    max_builds: int = 10,
) -> list[UnitTopBuild]:
    """Pick multi-item builds balancing popular meta combos, best-delta craftables, and special Artifact/Radiant combos."""
    if not builds_all:
        return []
    three = [b for b in builds_all if len(b.items) == 3]
    two = [b for b in builds_all if len(b.items) == 2]
    pool = three if len(three) >= 4 else (three + two if (three or two) else [])
    if not pool:
        return []

    by_pop = sorted(pool, key=lambda b: (-b.games, b.delta))
    max_g = by_pop[0].games if by_pop else 0
    reliable_min = max(15, min(60, max_g // 25)) if max_g >= 150 else 10

    def _is_pure_craftable(b: UnitTopBuild) -> bool:
        if catalog is None:
            return not any("Artifact" in iid or "Radiant" in iid or "Emblem" in iid for iid in b.items)
        return all((catalog.items.get(iid) and catalog.items[iid].category == "craftable") for iid in b.items)

    craft_pool = [b for b in pool if _is_pure_craftable(b)]
    special_pool = [b for b in pool if not _is_pure_craftable(b)]

    craft_by_delta = sorted(
        (b for b in craft_pool if b.games >= reliable_min),
        key=lambda b: (b.delta, b.avg_place, -b.games),
    ) or sorted(craft_pool, key=lambda b: (b.delta, b.avg_place, -b.games))

    special_by_delta = sorted(
        (b for b in special_pool if b.games >= reliable_min),
        key=lambda b: (b.delta, b.avg_place, -b.games),
    ) or sorted(special_pool, key=lambda b: (b.delta, b.avg_place, -b.games))

    chosen: list[UnitTopBuild] = []
    seen_keys: set[tuple[str, ...]] = set()

    def _add_from(src: list[UnitTopBuild], limit: int) -> None:
        added = 0
        for b in src:
            if added >= limit or len(chosen) >= max_builds:
                break
            key = tuple(sorted(b.items))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            chosen.append(b)
            added += 1

    pop_quota = max(4, max_builds // 2)
    craft_delta_quota = max(3, max_builds // 3)
    special_quota = max(2, max_builds - pop_quota - craft_delta_quota)

    _add_from(by_pop, pop_quota)
    _add_from(craft_by_delta, craft_delta_quota)
    _add_from(special_by_delta, special_quota)
    _add_from(by_pop, max_builds)

    return chosen


def _parse_unit_detail_payload(
    raw: dict[str, Any],
    catalog: StaticCatalog,
    fallback_avg: float = BASELINE_AVG,
) -> dict[str, Any]:
    """Parse MetaTFT unit_detail payload with fair 1+-item and 3-item baseline deltas."""
    star_places: dict[str, list[int]] = defaultdict(lambda: [0] * 8)
    total_places = [0] * 8
    any_item_places = [0] * 8
    three_item_places = [0] * 8

    for entry in raw.get("levels") or []:
        if not isinstance(entry, dict):
            continue
        lvl_items = entry.get("lvl_items")
        places_raw = entry.get("places")
        if not (isinstance(lvl_items, list) and lvl_items and isinstance(places_raw, list)):
            continue
        star_key = str(lvl_items[0]).strip()
        item_cnt = _safe_int(lvl_items[1], 0) if len(lvl_items) >= 2 else 0
        if star_key not in ("1", "2", "3", "4"):
            continue
        for idx in range(min(8, len(places_raw))):
            cnt = _safe_int(places_raw[idx], 0)
            star_places[star_key][idx] += cnt
            total_places[idx] += cnt
            if item_cnt >= 1:
                any_item_places[idx] += cnt
            if item_cnt >= 3:
                three_item_places[idx] += cnt

    total_games, overall_avg, overall_top4, overall_win, clean_places = _places_metrics(total_places)
    if total_games <= 0:
        overall_avg = fallback_avg

    item_games_cnt, item_avg_calc, _, _, _ = _places_metrics(any_item_places)
    three_games_cnt, three_avg_calc, _, _, _ = _places_metrics(three_item_places)
    item_avg_place = item_avg_calc if item_games_cnt >= 20 else None
    three_item_avg_place = three_avg_calc if three_games_cnt >= 20 else None

    eff_item_base = item_avg_place if item_avg_place is not None else overall_avg
    eff_three_base = three_item_avg_place if three_item_avg_place is not None else eff_item_base

    levels_out: dict[str, UnitStarStat] = {}
    for star_key in ("1", "2", "3", "4"):
        if star_key not in star_places:
            continue
        g, avg_p, t4, wr, _ = _places_metrics(star_places[star_key])
        if g <= 0:
            continue
        share = round(g / total_games * 100.0, 2) if total_games > 0 else 0.0
        levels_out[star_key] = UnitStarStat(
            games=g,
            share=share,
            rate=share,
            avg_place=avg_p,
            top4_rate=t4,
            win_rate=wr,
        )

    items_all: list[UnitTopItem] = []
    for row in raw.get("items") or []:
        if not isinstance(row, dict):
            continue
        it = catalog.resolve_item(str(row.get("itemName") or ""))
        if it is None or it.category == "component":
            continue
        g, avg_p, t4, wr, _ = _places_metrics(row.get("places"))
        if g <= 0:
            continue
        items_all.append(
            UnitTopItem(
                item_id=it.id,
                name=it.name,
                category=it.category,
                icon_url=it.icon_url,
                online_icon_url=it.online_icon_url,
                games=g,
                avg_place=avg_p,
                delta=round(avg_p - eff_item_base, 2),
                delta_overall=round(avg_p - overall_avg, 2),
                top4_rate=t4,
                win_rate=wr,
            )
        )

    builds_all: list[UnitTopBuild] = []
    for row in raw.get("builds") or []:
        if not isinstance(row, dict):
            continue
        b_raw = str(row.get("buildNames") or "").strip()
        if not b_raw:
            continue
        i_ids: list[str] = []
        has_component = False
        for token in b_raw.split("|"):
            it = catalog.resolve_item(token.strip())
            if it is None:
                continue
            if it.category == "component":
                has_component = True
                break
            i_ids.append(it.id)
        if has_component or len(i_ids) < 2:
            continue
        g, avg_p, t4, wr, _ = _places_metrics(row.get("places"))
        if g <= 0:
            continue
        build_base = eff_three_base if len(i_ids) >= 3 else eff_item_base
        builds_all.append(
            UnitTopBuild(
                items=i_ids[:3],
                item_names=[catalog.items[i].name for i in i_ids[:3] if i in catalog.items],
                item_icons=[catalog.items[i].icon_url for i in i_ids[:3] if i in catalog.items],
                games=g,
                avg_place=avg_p,
                delta=round(avg_p - build_base, 2),
                delta_overall=round(avg_p - overall_avg, 2),
                top4_rate=t4,
                win_rate=wr,
            )
        )

    return {
        "games": total_games,
        "avg_place": overall_avg,
        "item_avg_place": item_avg_place,
        "three_item_avg_place": three_item_avg_place,
        "top4_rate": overall_top4,
        "win_rate": overall_win,
        "places": clean_places,
        "levels": levels_out,
        "items_all": items_all,
        "builds_all": builds_all,
    }


@dataclass
class StatsBundleData:
    """In-memory aggregate of all 4 statistical datasets for one (rank, days) cohort."""

    units: UnitStatsResponse
    items: ItemStatsResponse
    traits: TraitStatsResponse
    explorer_dataset: dict[str, Any]
    fetched_monotonic: float


class StatsEngine:
    """TTL-cached async Set 19 statistics and live Explorer engine."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client_factory: Callable[[], PoliteHttpClient] | None = None,
        stats_ttl_seconds: float = 1800.0,
        explorer_ttl_seconds: float = 300.0,
        detail_ttl_seconds: float = 1800.0,
    ) -> None:
        self.settings = settings or get_settings()
        self._client_factory = client_factory
        self.stats_ttl_seconds = max(1.0, float(stats_ttl_seconds))
        self.explorer_ttl_seconds = max(1.0, float(explorer_ttl_seconds))
        self.detail_ttl_seconds = max(1.0, float(detail_ttl_seconds))

        self._bundle_cache: dict[tuple[str, int], StatsBundleData] = {}
        self._bundle_locks: dict[tuple[str, int], asyncio.Lock] = {}
        self._unit_detail_cache: dict[tuple[str, str, int], tuple[float, UnitDetailResponse]] = {}
        self._item_detail_cache: dict[tuple[str, str, int], tuple[float, ItemDetailResponse]] = {}
        self._explorer_cache: dict[str, tuple[float, ExplorerQueryResponse]] = {}
        self._baseline_total_cache: dict[tuple[str, int], tuple[float, int, str]] = {}

    def _make_client(self) -> PoliteHttpClient:
        if self._client_factory is not None:
            return self._client_factory()
        return PoliteHttpClient(
            user_agent=self.settings.user_agent,
            min_interval=0.15,
            timeout=self.settings.source_timeout_seconds,
            max_retries=2,
            backoff_base=0.5,
        )

    def _lock_for(self, key: tuple[str, int]) -> asyncio.Lock:
        lock = self._bundle_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._bundle_locks[key] = lock
        return lock

    def _snapshot_paths(self) -> dict[str, Path]:
        snap_dir = self.settings.snapshot_dir
        set_num = self.settings.tft_set
        return {
            "units": snap_dir / f"stats_units_set{set_num}.json",
            "items": snap_dir / f"stats_items_set{set_num}.json",
            "traits": snap_dir / f"stats_traits_set{set_num}.json",
            "explorer": snap_dir / f"explorer_dataset_set{set_num}.json",
        }

    def _web_data_paths(self) -> dict[str, Path]:
        data_dir = self.settings.web_dir / "data"
        return {
            "units": data_dir / "stats_units.json",
            "items": data_dir / "stats_items.json",
            "traits": data_dir / "stats_traits.json",
            "explorer": data_dir / "explorer_dataset.json",
        }

    def _persist_default_snapshots(self, bundle: StatsBundleData) -> None:
        paths = self._snapshot_paths()
        try:
            _atomic_write_json(paths["units"], bundle.units.model_dump())
            _atomic_write_json(paths["items"], bundle.items.model_dump())
            _atomic_write_json(paths["traits"], bundle.traits.model_dump())
            _atomic_write_json(paths["explorer"], bundle.explorer_dataset)
        except Exception as exc:
            log.warning("failed to persist stats snapshots: %s", exc)

    def _load_bundle_from_disk(self) -> StatsBundleData | None:
        for paths in (self._snapshot_paths(), self._web_data_paths()):
            if not all(p.is_file() for p in paths.values()):
                continue
            try:
                units = UnitStatsResponse.model_validate_json(paths["units"].read_text(encoding="utf-8"))
                items = ItemStatsResponse.model_validate_json(paths["items"].read_text(encoding="utf-8"))
                traits = TraitStatsResponse.model_validate_json(paths["traits"].read_text(encoding="utf-8"))
                explorer_ds = json.loads(paths["explorer"].read_text(encoding="utf-8"))
                if units.units and items.items and traits.tiers and isinstance(explorer_ds, dict):
                    return StatsBundleData(
                        units=units,
                        items=items,
                        traits=traits,
                        explorer_dataset=explorer_ds,
                        fetched_monotonic=time.monotonic(),
                    )
            except Exception as exc:
                log.warning("failed to read stats snapshot from disk: %s", exc)
        return None

    async def get_all_stats(
        self,
        catalog: StaticCatalog,
        comps: list[Comp],
        *,
        rank: str = "diamond_plus",
        days: int = 2,
        force_refresh: bool = False,
    ) -> StatsBundleData:
        """Return TTL-cached units/items/traits/explorer baseline stats, fetching live with resilient fallback."""
        norm_rank = _normalize_rank(rank)
        norm_days = _normalize_days(days)
        cache_key = (norm_rank, norm_days)

        cached = self._bundle_cache.get(cache_key)
        if not force_refresh and cached is not None:
            if (time.monotonic() - cached.fetched_monotonic) < self.stats_ttl_seconds:
                return cached

        async with self._lock_for(cache_key):
            cached = self._bundle_cache.get(cache_key)
            if not force_refresh and cached is not None:
                if (time.monotonic() - cached.fetched_monotonic) < self.stats_ttl_seconds:
                    return cached

            try:
                bundle = await self._fetch_live_bundle(catalog, comps, norm_rank, norm_days)
                self._bundle_cache[cache_key] = bundle
                if norm_rank == "diamond_plus" and norm_days == 2:
                    self._persist_default_snapshots(bundle)
                return bundle
            except Exception as exc:
                log.warning(
                    "live stats bundle refresh failed (%s/%dd): %s",
                    norm_rank,
                    norm_days,
                    exc,
                )
                if cached is not None:
                    return cached
                if norm_rank == "diamond_plus" and norm_days == 2:
                    disk_bundle = self._load_bundle_from_disk()
                    if disk_bundle is not None:
                        self._bundle_cache[cache_key] = disk_bundle
                        return disk_bundle

                fallback_bundle = self._build_comp_fallback_bundle(catalog, comps, norm_rank, norm_days)
                self._bundle_cache[cache_key] = fallback_bundle
                return fallback_bundle

    async def get_unit_stats(
        self,
        catalog: StaticCatalog,
        comps: list[Comp],
        *,
        rank: str = "diamond_plus",
        days: int = 2,
        force_refresh: bool = False,
    ) -> UnitStatsResponse:
        bundle = await self.get_all_stats(catalog, comps, rank=rank, days=days, force_refresh=force_refresh)
        return bundle.units

    async def get_item_stats(
        self,
        catalog: StaticCatalog,
        comps: list[Comp],
        *,
        rank: str = "diamond_plus",
        days: int = 2,
        force_refresh: bool = False,
    ) -> ItemStatsResponse:
        bundle = await self.get_all_stats(catalog, comps, rank=rank, days=days, force_refresh=force_refresh)
        return bundle.items

    async def get_trait_stats(
        self,
        catalog: StaticCatalog,
        comps: list[Comp],
        *,
        rank: str = "diamond_plus",
        days: int = 2,
        force_refresh: bool = False,
    ) -> TraitStatsResponse:
        bundle = await self.get_all_stats(catalog, comps, rank=rank, days=days, force_refresh=force_refresh)
        return bundle.traits

    async def get_explorer_dataset(
        self,
        catalog: StaticCatalog,
        comps: list[Comp],
        *,
        rank: str = "diamond_plus",
        days: int = 2,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        bundle = await self.get_all_stats(catalog, comps, rank=rank, days=days, force_refresh=force_refresh)
        return bundle.explorer_dataset

    async def _fetch_live_bundle(
        self,
        catalog: StaticCatalog,
        comps: list[Comp],
        rank: str,
        days: int,
    ) -> StatsBundleData:
        rank_cfg = RANK_CONFIG[rank]
        params = [
            ("queue", "1100"),
            ("patch", "current"),
            ("days", str(days)),
            ("rank", rank_cfg["param"]),
            ("permit_filter_adjustment", "true"),
        ]

        mt_unit_details: dict[str, dict[str, Any]] = {}
        async with self._make_client() as client:
            results = await asyncio.gather(
                client.get_json(f"{METATFT_STAT_BASE}/units", params=params),
                client.get_json(f"{METATFT_STAT_BASE}/items", params=params),
                client.get_json(f"{METATFT_STAT_BASE}/traits", params=params),
                client.get_json(f"{METATFT_EXPLORER_BASE}/unit_items", params=params),
                client.get_json(f"{METATFT_EXPLORER_BASE}/unit_builds", params=params),
                client.get_json(f"{METATFT_EXPLORER_BASE}/level", params=params),
                client.get_json(f"{METATFT_EXPLORER_BASE}/unit_tier", params=params),
                client.get_text(TACTICS_TOOLS_UNITS_URL),
                return_exceptions=True,
            )

            (
                stat_units_raw,
                stat_items_raw,
                stat_traits_raw,
                exp_ui_raw,
                exp_ub_raw,
                exp_lv_raw,
                exp_ut_raw,
                tt_html,
            ) = results

            mt_units_ok = isinstance(stat_units_raw, dict) and _is_set19_metatft(stat_units_raw) and bool(stat_units_raw.get("results"))
            mt_items_ok = isinstance(stat_items_raw, dict) and _is_set19_metatft(stat_items_raw) and bool(stat_items_raw.get("results"))
            mt_traits_ok = isinstance(stat_traits_raw, dict) and _is_set19_metatft(stat_traits_raw) and bool(stat_traits_raw.get("results"))
            tt_data = _parse_tactics_tools_units_html(tt_html) if isinstance(tt_html, str) else {}

            if not (mt_units_ok or mt_items_ok or mt_traits_ok or tt_data):
                errs = [str(r) for r in results if isinstance(r, Exception)]
                raise RuntimeError(f"All upstream stats endpoints unavailable: {'; '.join(errs[:3])}")

            if mt_units_ok:
                sem = asyncio.Semaphore(12)

                async def _fetch_one_detail(unit_id: str) -> tuple[str, dict[str, Any] | None]:
                    async with sem:
                        try:
                            raw_d = await client.get_json(
                                f"{METATFT_STAT_BASE}/unit_detail",
                                params=[("unit", unit_id), *params],
                            )
                            if isinstance(raw_d, dict) and _is_set19_metatft(raw_d):
                                return unit_id, raw_d
                        except Exception:
                            return unit_id, None
                        return unit_id, None

                detail_pairs = await asyncio.gather(
                    *(_fetch_one_detail(cid) for cid in catalog.champions.keys())
                )
                for cid, raw_d in detail_pairs:
                    if raw_d is not None:
                        mt_unit_details[cid] = raw_d

        patch = (
            _extract_metatft_patch(stat_units_raw if mt_units_ok else None)
            or _extract_metatft_patch(stat_items_raw if mt_items_ok else None)
            or _extract_metatft_patch(stat_traits_raw if mt_traits_ok else None)
            or catalog.patch
            or self.settings.tft_patch
            or "19.2"
        )
        updated_at = _utc_now_iso()

        tt_total_entries = _safe_int(tt_data.get("totalEntries"), 0)
        units_total_games = _extract_metatft_total_games(stat_units_raw) if mt_units_ok else tt_total_entries
        items_total_games = _extract_metatft_total_games(stat_items_raw) if mt_items_ok else units_total_games
        traits_total_games = _extract_metatft_total_games(stat_traits_raw) if mt_traits_ok else units_total_games
        master_total_games = max(units_total_games, items_total_games, traits_total_games, tt_total_entries, 1)

        if mt_units_ok and units_total_games > 0:
            self._baseline_total_cache[(rank, days)] = (time.monotonic(), units_total_games, patch)

        # Index MetaTFT unit, item, and trait stats
        mt_units: dict[str, list[int]] = {}
        if mt_units_ok:
            for row in stat_units_raw.get("results") or []:
                ch = catalog.resolve_champion(str(row.get("unit") or ""))
                if ch is not None and isinstance(row.get("places"), list):
                    mt_units[ch.id] = [_safe_int(p, 0) for p in row["places"][:8]]

        mt_items: dict[str, list[int]] = {}
        if mt_items_ok:
            for row in stat_items_raw.get("results") or []:
                it = catalog.resolve_item(str(row.get("itemName") or ""))
                if it is not None and isinstance(row.get("places"), list):
                    mt_items[it.id] = [_safe_int(p, 0) for p in row["places"][:8]]

        mt_traits: dict[tuple[str, int], list[int]] = {}
        max_seen_tier_by_trait: dict[str, int] = {}
        if mt_traits_ok:
            for row in stat_traits_raw.get("results") or []:
                raw_t = str(row.get("trait") or "")
                tid_raw, tier_idx = _split_trait_key(raw_t)
                tr = catalog.resolve_trait(tid_raw)
                if tr is not None and isinstance(row.get("places"), list):
                    mt_traits[(tr.id, tier_idx)] = [_safe_int(p, 0) for p in row["places"][:8]]
                    max_seen_tier_by_trait[tr.id] = max(max_seen_tier_by_trait.get(tr.id, 0), tier_idx)

        # Index Tactics.tools SSR enrichments
        tt_units: dict[str, dict[str, Any]] = {}
        if isinstance(tt_data.get("units"), dict):
            for raw_uid, u_obj in tt_data["units"].items():
                ch = catalog.resolve_champion(str(raw_uid))
                if ch is not None and isinstance(u_obj, dict):
                    tt_units[ch.id] = u_obj

        tt_items: dict[str, dict[str, Any]] = {}
        if isinstance(tt_data.get("items"), list):
            for it_obj in tt_data["items"]:
                if not isinstance(it_obj, dict):
                    continue
                it = catalog.resolve_item(str(it_obj.get("itemId") or ""))
                if it is not None:
                    tt_items[it.id] = it_obj

        tt_traits: dict[tuple[str, int], dict[str, Any]] = {}
        if isinstance(tt_data.get("traits"), dict):
            for raw_tk, t_obj in tt_data["traits"].items():
                tid_raw, tier_idx = _split_trait_key(str(raw_tk))
                tr = catalog.resolve_trait(tid_raw)
                if tr is not None and isinstance(t_obj, dict):
                    tt_traits[(tr.id, tier_idx)] = t_obj
                    max_seen_tier_by_trait[tr.id] = max(max_seen_tier_by_trait.get(tr.id, 0), tier_idx)

        # Precompute overall unit avg_place map for exact delta calculations
        unit_avg_map: dict[str, float] = {}
        for ch_id in catalog.champions:
            if ch_id in mt_units:
                g, avg_p, _, _, _ = _places_metrics(mt_units[ch_id])
                unit_avg_map[ch_id] = avg_p if g > 0 else BASELINE_AVG
            elif ch_id in tt_units:
                unit_avg_map[ch_id] = round(_safe_float(tt_units[ch_id].get("place"), BASELINE_AVG), 2)
            else:
                unit_avg_map[ch_id] = BASELINE_AVG

        # Index MetaTFT Explorer unit_items and unit_builds
        ui_by_unit: dict[str, list[dict[str, Any]]] = defaultdict(list)
        ui_by_item: dict[str, list[dict[str, Any]]] = defaultdict(list)
        explorer_unit_items_rows: list[dict[str, Any]] = []
        if isinstance(exp_ui_raw, list):
            for row in exp_ui_raw:
                if not isinstance(row, dict):
                    continue
                raw_pair = row.get("unit_items")
                if not raw_pair or "&" not in str(raw_pair):
                    continue
                u_raw, i_raw = str(raw_pair).split("&", 1)
                ch = catalog.resolve_champion(u_raw)
                it = catalog.resolve_item(i_raw)
                if ch is None or it is None:
                    continue
                games = _safe_int(row.get("total_games"), 0)
                if games <= 0:
                    continue
                avg_p = round(_safe_float(row.get("avg_placement"), BASELINE_AVG), 2)
                top4 = round(_safe_float(row.get("top4_percentage"), 50.0), 2)
                win = round(_safe_float(row.get("win_percentage"), 12.5), 2)
                _, _, _, _, places = _places_metrics(row.get("placement_count"))
                u_base = unit_avg_map.get(ch.id, BASELINE_AVG)
                delta = round(avg_p - u_base, 2)
                rec = {
                    "unit_id": ch.id,
                    "item_id": it.id,
                    "games": games,
                    "avg_place": avg_p,
                    "delta": delta,
                    "top4_rate": top4,
                    "win_rate": win,
                    "places": places,
                }
                ui_by_unit[ch.id].append(rec)
                ui_by_item[it.id].append(rec)
                explorer_unit_items_rows.append(rec)

        ub_by_unit: dict[str, list[dict[str, Any]]] = defaultdict(list)
        explorer_unit_builds_rows: list[dict[str, Any]] = []
        if isinstance(exp_ub_raw, list):
            for row in exp_ub_raw:
                if not isinstance(row, dict):
                    continue
                raw_b = row.get("unit_builds")
                if not raw_b or "&" not in str(raw_b):
                    continue
                u_raw, items_raw = str(raw_b).split("&", 1)
                ch = catalog.resolve_champion(u_raw)
                if ch is None:
                    continue
                resolved_items: list[str] = []
                for part in items_raw.split("|"):
                    it = catalog.resolve_item(part.strip())
                    if it is not None:
                        resolved_items.append(it.id)
                if not resolved_items:
                    continue
                games = _safe_int(row.get("total_games"), 0)
                if games <= 0:
                    continue
                avg_p = round(_safe_float(row.get("avg_placement"), BASELINE_AVG), 2)
                top4 = round(_safe_float(row.get("top4_percentage"), 50.0), 2)
                win = round(_safe_float(row.get("win_percentage"), 12.5), 2)
                _, _, _, _, places = _places_metrics(row.get("placement_count"))
                u_base = unit_avg_map.get(ch.id, BASELINE_AVG)
                delta = round(avg_p - u_base, 2)
                rec = {
                    "unit_id": ch.id,
                    "items": resolved_items[:3],
                    "games": games,
                    "avg_place": avg_p,
                    "delta": delta,
                    "top4_rate": top4,
                    "win_rate": win,
                    "places": places,
                }
                ub_by_unit[ch.id].append(rec)
                explorer_unit_builds_rows.append(rec)

        # Precompute comp-level indices (top_comps, best_pairs, comp core_items)
        comps_by_unit: dict[str, list[Comp]] = defaultdict(list)
        comp_items_by_unit: dict[str, list[str]] = defaultdict(list)
        comp_holders_by_item: dict[str, list[tuple[str, float]]] = defaultdict(list)
        pair_accum: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0.0]))
        for comp in comps:
            weight = max(float(comp.pick_rate or 0.2), 0.2)
            for cid in comp.champions:
                if cid in catalog.champions:
                    comps_by_unit[cid].append(comp)
            for cid, i_list in (comp.core_items or {}).items():
                if cid not in catalog.champions:
                    continue
                for iid in i_list:
                    if iid in catalog.items:
                        if iid not in comp_items_by_unit[cid]:
                            comp_items_by_unit[cid].append(iid)
                        comp_holders_by_item[iid].append((cid, comp.avg_placement))
            valid_c = [cid for cid in comp.champions if cid in catalog.champions]
            for i_idx, u1 in enumerate(valid_c):
                for u2 in valid_c[i_idx + 1 :]:
                    pair_accum[u1][u2][0] += weight
                    pair_accum[u1][u2][1] += comp.avg_placement * weight
                    pair_accum[u1][u2][2] += 1.0
                    pair_accum[u2][u1][0] += weight
                    pair_accum[u2][u1][1] += comp.avg_placement * weight
                    pair_accum[u2][u1][2] += 1.0

        # Precompute reverse lookup from Tactics.tools topItems (item -> units recommending it)
        tt_item_reverse_holders: dict[str, list[str]] = defaultdict(list)
        for ch_id, u_obj in tt_units.items():
            for raw_iid in u_obj.get("topItems") or []:
                it = catalog.resolve_item(str(raw_iid))
                if it is not None and ch_id not in tt_item_reverse_holders[it.id]:
                    tt_item_reverse_holders[it.id].append(ch_id)

        # Precompute Tactics.tools item topUsers map: (unit_id, item_id) -> delta
        tt_pair_delta: dict[tuple[str, str], float] = {}
        for iid, it_obj in tt_items.items():
            for entry in it_obj.get("topUsers") or []:
                if isinstance(entry, list) and len(entry) >= 2:
                    ch = catalog.resolve_champion(str(entry[0]))
                    if ch is not None:
                        tt_pair_delta[(ch.id, iid)] = round(_safe_float(entry[1], 0.0), 2)

        # 1. Build UnitStatsResponse (all 94 Set 19 champions)
        unit_rows: list[UnitStatRow] = []
        for ch in catalog.champions.values():
            has_stats = False
            games = 0
            avg_place = BASELINE_AVG
            top4_rate = 50.0
            win_rate = 12.5
            places = [0] * 8

            if ch.id in mt_units:
                games, avg_place, top4_rate, win_rate, places = _places_metrics(mt_units[ch.id])
                has_stats = games > 0
            elif ch.id in tt_units:
                u_tt = tt_units[ch.id]
                games = _safe_int(u_tt.get("count"), 0)
                avg_place = round(_safe_float(u_tt.get("place"), BASELINE_AVG), 2)
                top4_rate = round(_safe_float(u_tt.get("top4"), 50.0), 2)
                win_rate = round(_safe_float(u_tt.get("won"), 12.5), 2)
                has_stats = games > 0

            denom = units_total_games if units_total_games > 0 else master_total_games
            pick_rate = round((games / denom) * 8.0, 2) if has_stats and denom > 0 else 0.0
            play_pct = round((games / denom) * 100.0, 2) if has_stats and denom > 0 else 0.0
            delta = round(avg_place - BASELINE_AVG, 2) if has_stats else 0.0

            detail_parsed = (
                _parse_unit_detail_payload(mt_unit_details[ch.id], catalog, fallback_avg=avg_place)
                if ch.id in mt_unit_details
                else None
            )
            item_avg_place = detail_parsed["item_avg_place"] if detail_parsed else None
            three_item_avg_place = detail_parsed["three_item_avg_place"] if detail_parsed else None
            eff_item_base = item_avg_place if item_avg_place is not None else avg_place
            eff_three_base = three_item_avg_place if three_item_avg_place is not None else eff_item_base

            star_stats: dict[str, UnitStarStat] = dict(detail_parsed["levels"]) if detail_parsed else {}
            u_tt = tt_units.get(ch.id)
            if u_tt and "3" not in star_stats:
                s3_games = _safe_int(u_tt.get("starCount"), 0)
                tt_cnt = max(_safe_int(u_tt.get("count"), 0), 1)
                if s3_games > 0:
                    s3_rate = round(min(100.0, s3_games / tt_cnt * 100.0), 2)
                    star_stats["3"] = UnitStarStat(
                        games=s3_games,
                        share=s3_rate,
                        rate=s3_rate,
                        avg_place=round(_safe_float(u_tt.get("starPlace"), avg_place), 2),
                        top4_rate=round(_safe_float(u_tt.get("starTop4"), top4_rate), 2),
                        win_rate=round(_safe_float(u_tt.get("starWon"), win_rate), 2),
                    )

            # Top items for this unit (unit_detail diverse mix -> Explorer unit_items -> Tactics.tools -> comps)
            top_items: list[UnitTopItem] = []
            seen_iids: set[str] = set()
            if detail_parsed and detail_parsed["items_all"]:
                for row_it in _select_diverse_unit_items(detail_parsed["items_all"], max_items=18):
                    seen_iids.add(row_it.item_id)
                    top_items.append(row_it)

            mt_ui_list = sorted(
                ui_by_unit.get(ch.id, []),
                key=lambda r: (-r["games"], r["delta"]),
            )
            for rec in mt_ui_list:
                if len(top_items) >= 18:
                    break
                it = catalog.items[rec["item_id"]]
                if it.id in seen_iids or it.category == "component":
                    continue
                seen_iids.add(it.id)
                top_items.append(
                    UnitTopItem(
                        item_id=it.id,
                        name=it.name,
                        category=it.category,
                        icon_url=it.icon_url,
                        online_icon_url=it.online_icon_url,
                        games=rec["games"],
                        avg_place=rec["avg_place"],
                        delta=round(rec["avg_place"] - eff_item_base, 2),
                        delta_overall=round(rec["avg_place"] - avg_place, 2),
                        top4_rate=rec["top4_rate"],
                        win_rate=rec["win_rate"],
                    )
                )

            if u_tt and len(top_items) < 6:
                for raw_iid in u_tt.get("topItems") or []:
                    it = catalog.resolve_item(str(raw_iid))
                    if it is None or it.id in seen_iids or it.category == "component":
                        continue
                    seen_iids.add(it.id)
                    it_delta = tt_pair_delta.get((ch.id, it.id), 0.0)
                    est_avg = round(avg_place + it_delta, 2)
                    top_items.append(
                        UnitTopItem(
                            item_id=it.id,
                            name=it.name,
                            category=it.category,
                            icon_url=it.icon_url,
                            online_icon_url=it.online_icon_url,
                            games=0,
                            avg_place=est_avg,
                            delta=it_delta,
                            delta_overall=it_delta,
                            top4_rate=top4_rate,
                            win_rate=win_rate,
                        )
                    )
                    if len(top_items) >= 6:
                        break

            if len(top_items) < 3:
                for iid in comp_items_by_unit.get(ch.id, []):
                    if iid in seen_iids:
                        continue
                    it = catalog.items[iid]
                    if it.category == "component":
                        continue
                    seen_iids.add(iid)
                    top_items.append(
                        UnitTopItem(
                            item_id=it.id,
                            name=it.name,
                            category=it.category,
                            icon_url=it.icon_url,
                            online_icon_url=it.online_icon_url,
                            games=0,
                            avg_place=avg_place,
                            delta=0.0,
                            delta_overall=0.0,
                            top4_rate=top4_rate,
                            win_rate=win_rate,
                        )
                    )
                    if len(top_items) >= 3:
                        break

            # Top multi-item builds (3-item prioritized, strictly >=2 completed items, never single components)
            builds_candidates: list[UnitTopBuild] = []
            seen_build_keys: set[tuple[str, ...]] = set()
            if detail_parsed and detail_parsed["builds_all"]:
                for b in detail_parsed["builds_all"]:
                    bkey = tuple(sorted(b.items))
                    if bkey not in seen_build_keys:
                        seen_build_keys.add(bkey)
                        builds_candidates.append(b)

            for b in ub_by_unit.get(ch.id, []):
                b_items = [i for i in b["items"] if i in catalog.items and catalog.items[i].category != "component"]
                if len(b_items) < 2 or len(b_items) != len(b["items"]):
                    continue
                bkey = tuple(sorted(b_items))
                if bkey in seen_build_keys:
                    continue
                seen_build_keys.add(bkey)
                b_base = eff_three_base if len(b_items) >= 3 else eff_item_base
                builds_candidates.append(
                    UnitTopBuild(
                        items=b_items[:3],
                        item_names=[catalog.items[i].name for i in b_items[:3]],
                        item_icons=[catalog.items[i].icon_url for i in b_items[:3]],
                        games=b["games"],
                        avg_place=b["avg_place"],
                        delta=round(b["avg_place"] - b_base, 2),
                        delta_overall=round(b["avg_place"] - avg_place, 2),
                        top4_rate=b["top4_rate"],
                        win_rate=b["win_rate"],
                    )
                )

            top_builds = _select_diverse_unit_builds(builds_candidates, catalog=catalog, max_builds=10)

            # Best co-occurring pairs from comps
            best_pairs: list[UnitBestPair] = []
            for partner_id, (w_sum, avg_w_sum, comp_cnt) in pair_accum.get(ch.id, {}).items():
                if partner_id not in catalog.champions or w_sum <= 0:
                    continue
                p_ch = catalog.champions[partner_id]
                p_avg = round(avg_w_sum / w_sum, 2)
                p_delta = round(p_avg - avg_place, 2)
                best_pairs.append(
                    UnitBestPair(
                        unit_id=p_ch.id,
                        name=p_ch.name,
                        cost=p_ch.cost,
                        icon_url=p_ch.icon_url,
                        online_icon_url=p_ch.online_icon_url,
                        games=int(comp_cnt),
                        avg_place=p_avg,
                        delta=p_delta,
                    )
                )
            best_pairs.sort(key=lambda p: (p.avg_place, -p.games, p.name))
            best_pairs = best_pairs[:6]

            # Top comps featuring this unit
            u_comps = sorted(
                comps_by_unit.get(ch.id, []),
                key=lambda c: (c.avg_placement, -c.pick_rate, c.name),
            )[:5]
            top_comps = [
                StatsCompRef(
                    id=c.id,
                    name=c.name,
                    tier=c.tier,
                    avg_placement=round(c.avg_placement, 2),
                )
                for c in u_comps
            ]

            unit_rows.append(
                UnitStatRow(
                    id=ch.id,
                    name=ch.name,
                    name_vi=ch.name_vi,
                    name_en=ch.name_en,
                    cost=ch.cost,
                    traits=list(ch.traits),
                    trait_names=list(ch.trait_names),
                    icon_url=ch.icon_url,
                    online_icon_url=ch.online_icon_url,
                    role=ch.role,
                    role_vi=ch.role_vi,
                    damage_type=ch.damage_type,
                    is_unlockable=ch.is_unlockable,
                    has_stats=has_stats,
                    games=games,
                    pick_rate=pick_rate,
                    play_pct=play_pct,
                    avg_place=avg_place,
                    item_avg_place=item_avg_place,
                    three_item_avg_place=three_item_avg_place,
                    delta=delta,
                    top4_rate=top4_rate,
                    win_rate=win_rate,
                    places=places,
                    star_stats=star_stats,
                    top_items=top_items,
                    top_builds=top_builds,
                    best_pairs=best_pairs,
                    top_comps=top_comps,
                )
            )

        unit_rows.sort(key=lambda u: (-u.games, u.avg_place, u.name))
        units_response = UnitStatsResponse(
            set=catalog.set,
            patch=patch,
            rank=rank,
            rank_label=rank_cfg["label"],
            days=days,
            total_games=units_total_games or master_total_games,
            updated_at=updated_at,
            units=unit_rows,
        )

        # 2. Build ItemStatsResponse (all 176 Set 19 items)
        unit_row_by_id = {u.id: u for u in unit_rows}
        item_rows: list[ItemStatRow] = []
        for it in catalog.items.values():
            has_stats = False
            games = 0
            avg_place = BASELINE_AVG
            top4_rate = 50.0
            win_rate = 12.5
            places = [0] * 8

            if it.id in mt_items:
                games, avg_place, top4_rate, win_rate, places = _places_metrics(mt_items[it.id])
                has_stats = games > 0
            elif it.id in tt_items:
                it_tt = tt_items[it.id]
                games = _safe_int(it_tt.get("count"), 0)
                avg_place = round(_safe_float(it_tt.get("place"), BASELINE_AVG), 2)
                top4_rate = round(_safe_float(it_tt.get("top4"), 50.0), 2)
                win_rate = round(_safe_float(it_tt.get("won"), 12.5), 2)
                has_stats = games > 0

            denom = items_total_games if items_total_games > 0 else master_total_games
            pick_rate = round((games / denom) * 8.0, 2) if has_stats and denom > 0 else 0.0
            play_pct = round((games / denom) * 100.0, 2) if has_stats and denom > 0 else 0.0
            delta = round(avg_place - BASELINE_AVG, 2) if has_stats else 0.0

            # Best holders: MetaTFT unit_items -> Tactics.tools topUsers -> TT unit topItems reverse -> comps
            holders: list[ItemHolderStat] = []
            seen_uids: set[str] = set()
            mt_holders = sorted(
                ui_by_item.get(it.id, []),
                key=lambda r: (-r["games"], r["delta"]),
            )
            for rec in mt_holders[:8]:
                ch = catalog.champions[rec["unit_id"]]
                seen_uids.add(ch.id)
                holders.append(
                    ItemHolderStat(
                        unit_id=ch.id,
                        name=ch.name,
                        cost=ch.cost,
                        icon_url=ch.icon_url,
                        online_icon_url=ch.online_icon_url,
                        games=rec["games"],
                        avg_place=rec["avg_place"],
                        delta=rec["delta"],
                        top4_rate=rec["top4_rate"],
                        win_rate=rec["win_rate"],
                    )
                )

            it_tt = tt_items.get(it.id)
            tt_user_deltas: list[float] = []
            if it_tt and isinstance(it_tt.get("topUsers"), list):
                for entry in it_tt["topUsers"]:
                    if not (isinstance(entry, list) and len(entry) >= 2):
                        continue
                    ch = catalog.resolve_champion(str(entry[0]))
                    if ch is None:
                        continue
                    h_delta = round(_safe_float(entry[1], 0.0), 2)
                    tt_user_deltas.append(h_delta)
                    if ch.id in seen_uids or len(holders) >= 8:
                        continue
                    seen_uids.add(ch.id)
                    u_row = unit_row_by_id.get(ch.id)
                    u_avg = u_row.avg_place if u_row else BASELINE_AVG
                    holders.append(
                        ItemHolderStat(
                            unit_id=ch.id,
                            name=ch.name,
                            cost=ch.cost,
                            icon_url=ch.icon_url,
                            online_icon_url=ch.online_icon_url,
                            games=0,
                            avg_place=round(u_avg + h_delta, 2),
                            delta=h_delta,
                            top4_rate=u_row.top4_rate if u_row else top4_rate,
                            win_rate=u_row.win_rate if u_row else win_rate,
                        )
                    )

            if len(holders) < 5:
                for ch_id in tt_item_reverse_holders.get(it.id, []):
                    if ch_id in seen_uids or ch_id not in catalog.champions:
                        continue
                    ch = catalog.champions[ch_id]
                    seen_uids.add(ch.id)
                    u_row = unit_row_by_id.get(ch.id)
                    u_avg = u_row.avg_place if u_row else avg_place
                    holders.append(
                        ItemHolderStat(
                            unit_id=ch.id,
                            name=ch.name,
                            cost=ch.cost,
                            icon_url=ch.icon_url,
                            online_icon_url=ch.online_icon_url,
                            games=0,
                            avg_place=avg_place if has_stats else u_avg,
                            delta=round((avg_place - u_avg), 2) if has_stats else 0.0,
                            top4_rate=u_row.top4_rate if u_row else top4_rate,
                            win_rate=u_row.win_rate if u_row else win_rate,
                        )
                    )
                    if len(holders) >= 5:
                        break

            if len(holders) < 5 and it.id in comp_holders_by_item:
                for ch_id, c_avg in sorted(comp_holders_by_item[it.id], key=lambda x: x[1]):
                    if ch_id in seen_uids or ch_id not in catalog.champions:
                        continue
                    ch = catalog.champions[ch_id]
                    seen_uids.add(ch.id)
                    u_row = unit_row_by_id.get(ch.id)
                    u_avg = u_row.avg_place if u_row else BASELINE_AVG
                    holders.append(
                        ItemHolderStat(
                            unit_id=ch.id,
                            name=ch.name,
                            cost=ch.cost,
                            icon_url=ch.icon_url,
                            online_icon_url=ch.online_icon_url,
                            games=0,
                            avg_place=round(c_avg, 2),
                            delta=round(c_avg - u_avg, 2),
                            top4_rate=u_row.top4_rate if u_row else top4_rate,
                            win_rate=u_row.win_rate if u_row else win_rate,
                        )
                    )
                    if len(holders) >= 5:
                        break

            # Adjusted delta: prefer Tactics.tools non-zero adjDelta -> weighted holder delta -> TT topUsers mean -> raw delta
            raw_tt_adj = _safe_float(it_tt.get("adjDelta"), 0.0) if it_tt else 0.0
            if raw_tt_adj != 0.0:
                adj_delta = round(raw_tt_adj, 2)
            elif mt_holders:
                w_total = sum(r["games"] for r in mt_holders)
                adj_delta = (
                    round(sum(r["delta"] * r["games"] for r in mt_holders) / w_total, 2)
                    if w_total > 0
                    else delta
                )
            elif tt_user_deltas:
                adj_delta = round(sum(tt_user_deltas) / len(tt_user_deltas), 2)
            else:
                adj_delta = delta

            comp_icons = [
                catalog.items[cid].icon_url
                for cid in it.components
                if cid in catalog.items
            ]

            item_rows.append(
                ItemStatRow(
                    id=it.id,
                    name=it.name,
                    name_vi=it.name_vi,
                    name_en=it.name_en,
                    category=it.category,
                    icon_url=it.icon_url,
                    online_icon_url=it.online_icon_url,
                    components=list(it.components),
                    component_icons=comp_icons,
                    desc_vi=it.desc_vi or it.desc,
                    stats=list(it.stats),
                    has_stats=has_stats,
                    games=games,
                    pick_rate=pick_rate,
                    play_pct=play_pct,
                    avg_place=avg_place,
                    delta=delta,
                    adj_delta=adj_delta,
                    top4_rate=top4_rate,
                    win_rate=win_rate,
                    places=places,
                    best_holders=holders,
                )
            )

        # Radiant items inherit base craftable item's top holders (games=0) when absent from global top-600 pairs
        item_row_by_id = {row.id: row for row in item_rows}
        for row in item_rows:
            if row.category == "radiant" and not row.best_holders:
                base_id = re.sub(r"_?Radiant$", "", row.id)
                base_row = item_row_by_id.get(base_id)
                if base_row and base_row.best_holders:
                    row.best_holders = [
                        h.model_copy(update={"games": 0, "delta": 0.0})
                        for h in base_row.best_holders[:5]
                    ]

        item_rows.sort(key=lambda i: (not i.has_stats, -i.games, i.avg_place, i.name))
        items_response = ItemStatsResponse(
            set=catalog.set,
            patch=patch,
            rank=rank,
            rank_label=rank_cfg["label"],
            days=days,
            total_games=items_total_games or master_total_games,
            updated_at=updated_at,
            items=item_rows,
        )

        # 3. Build TraitStatsResponse (all 50 traits × all breakpoint tiers)
        emblem_trait_ids: set[str] = set()
        for it in catalog.items.values():
            if it.category == "emblem":
                for tid in it.associated_traits:
                    emblem_trait_ids.add(tid)

        units_by_trait: dict[str, list[TraitUnitRef]] = defaultdict(list)
        for ch in sorted(catalog.champions.values(), key=lambda c: (c.cost, c.name)):
            for tid in ch.traits:
                units_by_trait[tid].append(
                    TraitUnitRef(
                        id=ch.id,
                        name=ch.name,
                        cost=ch.cost,
                        icon_url=ch.icon_url,
                        online_icon_url=ch.online_icon_url,
                    )
                )

        trait_rows: list[TraitTierStatRow] = []
        for tr in catalog.traits.values():
            num_tiers = max(
                len(tr.effects),
                len(tr.breakpoints),
                max_seen_tier_by_trait.get(tr.id, 0),
                1,
            )
            tr_units = units_by_trait.get(tr.id, [])
            has_emblem = tr.id in emblem_trait_ids

            for tier_idx in range(1, num_tiers + 1):
                key = f"{tr.id}_{tier_idx}"
                min_units, style, tier_label, effect_desc = _trait_tier_meta(tr, tier_idx)

                has_stats = False
                games = 0
                avg_place = BASELINE_AVG
                top4_rate = 50.0
                win_rate = 12.5
                places = [0] * 8

                if (tr.id, tier_idx) in mt_traits:
                    games, avg_place, top4_rate, win_rate, places = _places_metrics(mt_traits[(tr.id, tier_idx)])
                    has_stats = games > 0
                elif (tr.id, tier_idx) in tt_traits:
                    t_tt = tt_traits[(tr.id, tier_idx)]
                    games = _safe_int(t_tt.get("count"), 0)
                    avg_place = round(_safe_float(t_tt.get("place"), BASELINE_AVG), 2)
                    top4_rate = round(_safe_float(t_tt.get("top4"), 50.0), 2)
                    win_rate = round(_safe_float(t_tt.get("won"), 12.5), 2)
                    has_stats = games > 0

                denom = traits_total_games if traits_total_games > 0 else master_total_games
                pick_rate = round((games / denom) * 8.0, 2) if has_stats and denom > 0 else 0.0
                play_pct = round((games / denom) * 100.0, 2) if has_stats and denom > 0 else 0.0
                delta = round(avg_place - BASELINE_AVG, 2) if has_stats else 0.0

                matching_comps = [
                    c
                    for c in comps
                    if any(ct.id == tr.id and ct.count >= min_units for ct in c.traits)
                ]
                matching_comps.sort(key=lambda c: (c.avg_placement, -c.pick_rate, c.name))
                top_comps = [
                    StatsCompRef(
                        id=c.id,
                        name=c.name,
                        tier=c.tier,
                        avg_placement=round(c.avg_placement, 2),
                    )
                    for c in matching_comps[:5]
                ]

                trait_rows.append(
                    TraitTierStatRow(
                        key=key,
                        trait_id=tr.id,
                        name=tr.name,
                        name_vi=tr.name_vi,
                        name_en=tr.name_en,
                        icon_url=tr.icon_url,
                        online_icon_url=tr.online_icon_url,
                        tier_index=tier_idx,
                        min_units=min_units,
                        tier_label=tier_label,
                        style=style,
                        is_unique=tr.is_unique,
                        has_emblem=has_emblem,
                        has_stats=has_stats,
                        games=games,
                        pick_rate=pick_rate,
                        play_pct=play_pct,
                        avg_place=avg_place,
                        delta=delta,
                        top4_rate=top4_rate,
                        win_rate=win_rate,
                        places=places,
                        breakpoints=list(tr.breakpoints),
                        effect_desc=effect_desc,
                        units=tr_units,
                        top_comps=top_comps,
                    )
                )

        trait_rows.sort(key=lambda r: (not r.has_stats, -r.games, r.avg_place, r.name, r.tier_index))
        traits_response = TraitStatsResponse(
            set=catalog.set,
            patch=patch,
            rank=rank,
            rank_label=rank_cfg["label"],
            days=days,
            total_games=traits_total_games or master_total_games,
            updated_at=updated_at,
            tiers=trait_rows,
        )

        # 4. Build precomputed Explorer baseline dataset (for 0ms static load & offline fallback)
        explorer_dataset = self._build_explorer_dataset(
            catalog=catalog,
            comps=comps,
            units_resp=units_response,
            items_resp=items_response,
            traits_resp=traits_response,
            unit_items_raw=explorer_unit_items_rows,
            unit_builds_raw=explorer_unit_builds_rows,
            level_raw=exp_lv_raw if isinstance(exp_lv_raw, list) else [],
            unit_tier_raw=exp_ut_raw if isinstance(exp_ut_raw, list) else [],
        )

        return StatsBundleData(
            units=units_response,
            items=items_response,
            traits=traits_response,
            explorer_dataset=explorer_dataset,
            fetched_monotonic=time.monotonic(),
        )

    def _build_explorer_dataset(
        self,
        *,
        catalog: StaticCatalog,
        comps: list[Comp],
        units_resp: UnitStatsResponse,
        items_resp: ItemStatsResponse,
        traits_resp: TraitStatsResponse,
        unit_items_raw: list[dict[str, Any]],
        unit_builds_raw: list[dict[str, Any]],
        level_raw: list[dict[str, Any]],
        unit_tier_raw: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        total_games = max(units_resp.total_games, 1)
        avg_level = _compute_avg_level(level_raw)
        even_place = total_games // 8
        summary = ExplorerSummary(
            games=units_resp.total_games,
            pick_rate=100.0 if units_resp.total_games > 0 else 0.0,
            avg_place=BASELINE_AVG,
            delta=0.0,
            top4_rate=50.0,
            win_rate=12.5,
            places=[even_place] * 8,
            avg_level=avg_level,
        )

        exp_units = [
            ExplorerRow(
                id=u.id,
                name=u.name,
                sub_label=", ".join(u.trait_names[:2]) if u.trait_names else None,
                cost=u.cost,
                icon_url=u.icon_url,
                online_icon_url=u.online_icon_url,
                games=u.games,
                pick_rate=u.play_pct,
                avg_place=u.avg_place,
                delta=u.delta,
                top4_rate=u.top4_rate,
                win_rate=u.win_rate,
                places=u.places,
            ).model_dump()
            for u in units_resp.units
            if u.has_stats
        ]

        exp_items = [
            ExplorerRow(
                id=it.id,
                name=it.name,
                category=it.category,
                icon_url=it.icon_url,
                online_icon_url=it.online_icon_url,
                games=it.games,
                pick_rate=it.play_pct,
                avg_place=it.avg_place,
                delta=it.delta,
                top4_rate=it.top4_rate,
                win_rate=it.win_rate,
                places=it.places,
            ).model_dump()
            for it in items_resp.items
            if it.has_stats
        ]

        exp_traits = [
            ExplorerRow(
                id=t.key,
                secondary_id=t.trait_id,
                tier_index=t.tier_index,
                min_units=t.min_units,
                style=t.style,
                name=t.name,
                sub_label=t.tier_label,
                icon_url=t.icon_url,
                online_icon_url=t.online_icon_url,
                games=t.games,
                pick_rate=t.play_pct,
                avg_place=t.avg_place,
                delta=t.delta,
                top4_rate=t.top4_rate,
                win_rate=t.win_rate,
                places=t.places,
            ).model_dump()
            for t in traits_resp.tiers
            if t.has_stats
        ]

        exp_unit_items = []
        for rec in sorted(unit_items_raw, key=lambda r: (-r["games"], r["avg_place"]))[:300]:
            ch = catalog.champions.get(rec["unit_id"])
            it = catalog.items.get(rec["item_id"])
            if ch is None or it is None:
                continue
            exp_unit_items.append(
                ExplorerRow(
                    id=ch.id,
                    secondary_id=it.id,
                    name=ch.name,
                    sub_label=it.name,
                    cost=ch.cost,
                    category=it.category,
                    icon_url=ch.icon_url,
                    online_icon_url=ch.online_icon_url,
                    secondary_icon_url=it.icon_url,
                    games=rec["games"],
                    pick_rate=round(rec["games"] / total_games * 100.0, 2),
                    avg_place=rec["avg_place"],
                    delta=round(rec["avg_place"] - BASELINE_AVG, 2),
                    top4_rate=rec["top4_rate"],
                    win_rate=rec["win_rate"],
                    places=rec["places"],
                ).model_dump()
            )

        exp_unit_builds = []
        for rec in sorted(unit_builds_raw, key=lambda r: (-r["games"], r["avg_place"]))[:200]:
            ch = catalog.champions.get(rec["unit_id"])
            if ch is None:
                continue
            i_ids = rec["items"]
            i_names = [catalog.items[i].name for i in i_ids if i in catalog.items]
            i_icons = [catalog.items[i].icon_url for i in i_ids if i in catalog.items]
            exp_unit_builds.append(
                ExplorerRow(
                    id=ch.id,
                    build_items=i_ids,
                    build_item_names=i_names,
                    build_item_icons=i_icons,
                    name=ch.name,
                    sub_label=" + ".join(i_names),
                    cost=ch.cost,
                    icon_url=ch.icon_url,
                    online_icon_url=ch.online_icon_url,
                    games=rec["games"],
                    pick_rate=round(rec["games"] / total_games * 100.0, 2),
                    avg_place=rec["avg_place"],
                    delta=round(rec["avg_place"] - BASELINE_AVG, 2),
                    top4_rate=rec["top4_rate"],
                    win_rate=rec["win_rate"],
                    places=rec["places"],
                ).model_dump()
            )

        exp_levels = self._map_explorer_level_rows(level_raw, summary.games, BASELINE_AVG)
        exp_unit_tiers = self._map_explorer_tab_rows(
            "unit_tier",
            unit_tier_raw or [],
            catalog,
            summary.games,
            BASELINE_AVG,
            0,
        )

        compact_comps = []
        for c in comps:
            c_traits = []
            for ct in c.traits:
                tr = catalog.traits.get(ct.id)
                tier_idx = 0
                if tr is not None:
                    for idx, bp in enumerate(tr.breakpoints, start=1):
                        if ct.count >= bp:
                            tier_idx = idx
                if tier_idx > 0:
                    c_traits.append({"trait_id": ct.id, "tier_index": tier_idx, "count": ct.count})
            compact_comps.append(
                {
                    "id": c.id,
                    "name": c.name,
                    "tier": c.tier,
                    "avg_placement": round(c.avg_placement, 2),
                    "top4_rate": round(c.top4_rate if c.top4_rate is not None else 50.0, 2),
                    "win_rate": round(c.win_rate, 2),
                    "pick_rate": round(c.pick_rate, 2),
                    "champions": list(c.champions),
                    "core_items": dict(c.core_items),
                    "traits": c_traits,
                }
            )

        return {
            "set": units_resp.set,
            "patch": units_resp.patch,
            "rank": units_resp.rank,
            "rank_label": units_resp.rank_label,
            "days": units_resp.days,
            "updated_at": units_resp.updated_at,
            "total_games": units_resp.total_games,
            "baseline_avg": BASELINE_AVG,
            "summary": summary.model_dump(),
            "units": exp_units,
            "unit_tier": [r.model_dump() for r in exp_unit_tiers],
            "items": exp_items,
            "traits": exp_traits,
            "unit_items": exp_unit_items,
            "unit_builds": exp_unit_builds,
            "level": [r.model_dump() for r in exp_levels],
            "comps": compact_comps,
        }

    def _build_comp_fallback_bundle(
        self,
        catalog: StaticCatalog,
        comps: list[Comp],
        rank: str,
        days: int,
    ) -> StatsBundleData:
        """Deterministic comp-based statistical fallback so the engine always succeeds offline."""
        rank_cfg = RANK_CONFIG[rank]
        patch = catalog.patch or self.settings.tft_patch or "19.2"
        updated_at = _utc_now_iso()
        synthetic_total = max(len(comps) * 250, 1000)

        unit_acc: dict[str, dict[str, Any]] = {}
        item_acc: dict[str, dict[str, Any]] = {}
        trait_acc: dict[tuple[str, int], dict[str, Any]] = {}
        comps_by_unit: dict[str, list[Comp]] = defaultdict(list)

        for comp in comps:
            w = max(int(round(max(comp.pick_rate, 0.25) * 120)), 20)
            c_top4 = comp.top4_rate if comp.top4_rate is not None else max(20.0, min(85.0, (6.5 - comp.avg_placement) * 25.0))
            for cid in comp.champions:
                if cid not in catalog.champions:
                    continue
                comps_by_unit[cid].append(comp)
                st = unit_acc.setdefault(cid, {"games": 0, "avg_w": 0.0, "top4_w": 0.0, "win_w": 0.0, "items": defaultdict(int)})
                st["games"] += w
                st["avg_w"] += comp.avg_placement * w
                st["top4_w"] += c_top4 * w
                st["win_w"] += comp.win_rate * w
            for cid, i_list in (comp.core_items or {}).items():
                for iid in i_list:
                    if iid not in catalog.items:
                        continue
                    if cid in unit_acc:
                        unit_acc[cid]["items"][iid] += w
                    ist = item_acc.setdefault(iid, {"games": 0, "avg_w": 0.0, "top4_w": 0.0, "win_w": 0.0, "holders": defaultdict(int)})
                    ist["games"] += w
                    ist["avg_w"] += comp.avg_placement * w
                    ist["top4_w"] += c_top4 * w
                    ist["win_w"] += comp.win_rate * w
                    if cid in catalog.champions:
                        ist["holders"][cid] += w
            for ct in comp.traits:
                tr = catalog.traits.get(ct.id)
                if tr is None:
                    continue
                t_idx = 0
                for idx, bp in enumerate(tr.breakpoints, start=1):
                    if ct.count >= bp:
                        t_idx = idx
                if t_idx > 0:
                    tst = trait_acc.setdefault((tr.id, t_idx), {"games": 0, "avg_w": 0.0, "top4_w": 0.0, "win_w": 0.0})
                    tst["games"] += w
                    tst["avg_w"] += comp.avg_placement * w
                    tst["top4_w"] += c_top4 * w
                    tst["win_w"] += comp.win_rate * w

        unit_rows: list[UnitStatRow] = []
        for ch in catalog.champions.values():
            st = unit_acc.get(ch.id)
            games = st["games"] if st else 0
            has_stats = games > 0
            avg_place = round(st["avg_w"] / games, 2) if has_stats else BASELINE_AVG
            top4_rate = round(st["top4_w"] / games, 2) if has_stats else 50.0
            win_rate = round(st["win_w"] / games, 2) if has_stats else 12.5
            top_items = []
            if st:
                for iid, cnt in sorted(st["items"].items(), key=lambda x: -x[1])[:6]:
                    it = catalog.items[iid]
                    top_items.append(
                        UnitTopItem(
                            item_id=it.id,
                            name=it.name,
                            icon_url=it.icon_url,
                            online_icon_url=it.online_icon_url,
                            games=cnt,
                            avg_place=avg_place,
                            delta=0.0,
                            top4_rate=top4_rate,
                            win_rate=win_rate,
                        )
                    )
            top_comps = [
                StatsCompRef(id=c.id, name=c.name, tier=c.tier, avg_placement=round(c.avg_placement, 2))
                for c in sorted(comps_by_unit.get(ch.id, []), key=lambda c: c.avg_placement)[:5]
            ]
            unit_rows.append(
                UnitStatRow(
                    id=ch.id,
                    name=ch.name,
                    name_vi=ch.name_vi,
                    name_en=ch.name_en,
                    cost=ch.cost,
                    traits=list(ch.traits),
                    trait_names=list(ch.trait_names),
                    icon_url=ch.icon_url,
                    online_icon_url=ch.online_icon_url,
                    role=ch.role,
                    role_vi=ch.role_vi,
                    damage_type=ch.damage_type,
                    is_unlockable=ch.is_unlockable,
                    has_stats=has_stats,
                    games=games,
                    pick_rate=round(games / synthetic_total * 8.0, 2) if has_stats else 0.0,
                    play_pct=round(games / synthetic_total * 100.0, 2) if has_stats else 0.0,
                    avg_place=avg_place,
                    delta=round(avg_place - BASELINE_AVG, 2) if has_stats else 0.0,
                    top4_rate=top4_rate,
                    win_rate=win_rate,
                    top_items=top_items,
                    top_comps=top_comps,
                )
            )
        unit_rows.sort(key=lambda u: (-u.games, u.avg_place, u.name))
        units_resp = UnitStatsResponse(
            set=catalog.set,
            patch=patch,
            rank=rank,
            rank_label=rank_cfg["label"],
            days=days,
            total_games=synthetic_total,
            updated_at=updated_at,
            units=unit_rows,
        )

        item_rows: list[ItemStatRow] = []
        for it in catalog.items.values():
            st = item_acc.get(it.id)
            games = st["games"] if st else 0
            has_stats = games > 0
            avg_place = round(st["avg_w"] / games, 2) if has_stats else BASELINE_AVG
            top4_rate = round(st["top4_w"] / games, 2) if has_stats else 50.0
            win_rate = round(st["win_w"] / games, 2) if has_stats else 12.5
            delta = round(avg_place - BASELINE_AVG, 2) if has_stats else 0.0
            holders = []
            if st:
                for cid, cnt in sorted(st["holders"].items(), key=lambda x: -x[1])[:5]:
                    ch = catalog.champions[cid]
                    holders.append(
                        ItemHolderStat(
                            unit_id=ch.id,
                            name=ch.name,
                            cost=ch.cost,
                            icon_url=ch.icon_url,
                            online_icon_url=ch.online_icon_url,
                            games=cnt,
                            avg_place=avg_place,
                            delta=0.0,
                            top4_rate=top4_rate,
                            win_rate=win_rate,
                        )
                    )
            item_rows.append(
                ItemStatRow(
                    id=it.id,
                    name=it.name,
                    name_vi=it.name_vi,
                    name_en=it.name_en,
                    category=it.category,
                    icon_url=it.icon_url,
                    online_icon_url=it.online_icon_url,
                    components=list(it.components),
                    component_icons=[catalog.items[cid].icon_url for cid in it.components if cid in catalog.items],
                    desc_vi=it.desc_vi or it.desc,
                    stats=list(it.stats),
                    has_stats=has_stats,
                    games=games,
                    pick_rate=round(games / synthetic_total * 8.0, 2) if has_stats else 0.0,
                    play_pct=round(games / synthetic_total * 100.0, 2) if has_stats else 0.0,
                    avg_place=avg_place,
                    delta=delta,
                    adj_delta=delta,
                    top4_rate=top4_rate,
                    win_rate=win_rate,
                    best_holders=holders,
                )
            )
        item_rows.sort(key=lambda i: (not i.has_stats, -i.games, i.avg_place, i.name))
        items_resp = ItemStatsResponse(
            set=catalog.set,
            patch=patch,
            rank=rank,
            rank_label=rank_cfg["label"],
            days=days,
            total_games=synthetic_total,
            updated_at=updated_at,
            items=item_rows,
        )

        emblem_trait_ids = {
            tid
            for it in catalog.items.values()
            if it.category == "emblem"
            for tid in it.associated_traits
        }
        units_by_trait: dict[str, list[TraitUnitRef]] = defaultdict(list)
        for ch in sorted(catalog.champions.values(), key=lambda c: (c.cost, c.name)):
            for tid in ch.traits:
                units_by_trait[tid].append(
                    TraitUnitRef(id=ch.id, name=ch.name, cost=ch.cost, icon_url=ch.icon_url, online_icon_url=ch.online_icon_url)
                )

        trait_rows: list[TraitTierStatRow] = []
        for tr in catalog.traits.values():
            num_tiers = _trait_tier_count(tr)
            for tier_idx in range(1, num_tiers + 1):
                min_units, style, tier_label, effect_desc = _trait_tier_meta(tr, tier_idx)
                st = trait_acc.get((tr.id, tier_idx))
                games = st["games"] if st else 0
                has_stats = games > 0
                avg_place = round(st["avg_w"] / games, 2) if has_stats else BASELINE_AVG
                top4_rate = round(st["top4_w"] / games, 2) if has_stats else 50.0
                win_rate = round(st["win_w"] / games, 2) if has_stats else 12.5
                trait_rows.append(
                    TraitTierStatRow(
                        key=f"{tr.id}_{tier_idx}",
                        trait_id=tr.id,
                        name=tr.name,
                        name_vi=tr.name_vi,
                        name_en=tr.name_en,
                        icon_url=tr.icon_url,
                        online_icon_url=tr.online_icon_url,
                        tier_index=tier_idx,
                        min_units=min_units,
                        tier_label=tier_label,
                        style=style,
                        is_unique=tr.is_unique,
                        has_emblem=tr.id in emblem_trait_ids,
                        has_stats=has_stats,
                        games=games,
                        pick_rate=round(games / synthetic_total * 8.0, 2) if has_stats else 0.0,
                        play_pct=round(games / synthetic_total * 100.0, 2) if has_stats else 0.0,
                        avg_place=avg_place,
                        delta=round(avg_place - BASELINE_AVG, 2) if has_stats else 0.0,
                        top4_rate=top4_rate,
                        win_rate=win_rate,
                        breakpoints=list(tr.breakpoints),
                        effect_desc=effect_desc,
                        units=units_by_trait.get(tr.id, []),
                    )
                )
        trait_rows.sort(key=lambda r: (not r.has_stats, -r.games, r.avg_place, r.name, r.tier_index))
        traits_resp = TraitStatsResponse(
            set=catalog.set,
            patch=patch,
            rank=rank,
            rank_label=rank_cfg["label"],
            days=days,
            total_games=synthetic_total,
            updated_at=updated_at,
            tiers=trait_rows,
        )

        explorer_ds = self._build_explorer_dataset(
            catalog=catalog,
            comps=comps,
            units_resp=units_resp,
            items_resp=items_resp,
            traits_resp=traits_resp,
            unit_items_raw=[],
            unit_builds_raw=[],
            level_raw=[],
        )
        return StatsBundleData(
            units=units_resp,
            items=items_resp,
            traits=traits_resp,
            explorer_dataset=explorer_ds,
            fetched_monotonic=time.monotonic(),
        )

    async def fetch_unit_detail(
        self,
        unit_id: str,
        catalog: StaticCatalog,
        comps: list[Comp],
        *,
        rank: str = "diamond_plus",
        days: int = 2,
    ) -> UnitDetailResponse:
        """Fetch live MetaTFT unit_detail (1★/2★/3★ levels, top 30 items, top 12 builds, 28-hex positions)."""
        ch = catalog.resolve_champion(unit_id)
        if ch is None:
            raise KeyError(f"Unknown champion '{unit_id}'")

        norm_rank = _normalize_rank(rank)
        norm_days = _normalize_days(days)
        rank_cfg = RANK_CONFIG[norm_rank]
        cache_key = (ch.id, norm_rank, norm_days)

        cached = self._unit_detail_cache.get(cache_key)
        if cached is not None and (time.monotonic() - cached[0]) < self.detail_ttl_seconds:
            return cached[1]

        params = [
            ("unit", ch.id),
            ("queue", "1100"),
            ("patch", "current"),
            ("days", str(norm_days)),
            ("rank", rank_cfg["param"]),
            ("permit_filter_adjustment", "true"),
        ]

        try:
            async with self._make_client() as client:
                raw = await client.get_json(f"{METATFT_STAT_BASE}/unit_detail", params=params)
            if not isinstance(raw, dict) or not _is_set19_metatft(raw):
                raise RuntimeError("Invalid unit_detail payload")

            patch = _extract_metatft_patch(raw, catalog.patch or "19.2")
            parsed = _parse_unit_detail_payload(raw, catalog, fallback_avg=BASELINE_AVG)

            total_games = parsed["games"]
            overall_avg = parsed["avg_place"]
            overall_top4 = parsed["top4_rate"]
            overall_win = parsed["win_rate"]
            clean_places = parsed["places"]
            levels_out = parsed["levels"]
            items_out = sorted(parsed["items_all"], key=lambda x: (-x.games, x.delta))[:60]
            builds_out = _select_diverse_unit_builds(parsed["builds_all"], catalog=catalog, max_builds=24)

            # 28 hex cells
            positions_out: list[UnitPositionCell] = []
            for row in raw.get("position") or []:
                if not isinstance(row, dict):
                    continue
                pos_str = str(row.get("position") or "").strip()
                m = re.fullmatch(r"cell_(\d+)", pos_str)
                if not m:
                    continue
                cell_idx = int(m.group(1)) - 1
                cnt = _safe_int(row.get("count"), 0)
                win_cnt = _safe_int(row.get("win"), 0)
                wr = round(win_cnt / cnt * 100.0, 2) if cnt > 0 else 0.0
                positions_out.append(
                    UnitPositionCell(
                        cell=cell_idx,
                        position=pos_str,
                        count=cnt,
                        win=win_cnt,
                        win_rate=wr,
                    )
                )
            positions_out.sort(key=lambda p: p.cell)

            resp = UnitDetailResponse(
                unit_id=ch.id,
                name=ch.name,
                cost=ch.cost,
                icon_url=ch.icon_url,
                patch=patch,
                rank=norm_rank,
                rank_label=rank_cfg["label"],
                days=norm_days,
                mode="live",
                games=total_games,
                avg_place=overall_avg,
                item_avg_place=parsed["item_avg_place"],
                three_item_avg_place=parsed["three_item_avg_place"],
                top4_rate=overall_top4,
                win_rate=overall_win,
                places=clean_places,
                levels=levels_out,
                items=items_out,
                builds=builds_out,
                position=positions_out,
            )
            self._unit_detail_cache[cache_key] = (time.monotonic(), resp)
            return resp
        except Exception as exc:
            log.warning("unit_detail live fetch failed for %s: %s; using precomputed fallback", ch.id, exc)
            stats = await self.get_unit_stats(catalog, comps, rank=norm_rank, days=norm_days)
            row = next((u for u in stats.units if u.id == ch.id), None)
            if row is None:
                return UnitDetailResponse(
                    unit_id=ch.id,
                    name=ch.name,
                    cost=ch.cost,
                    icon_url=ch.icon_url,
                    patch=stats.patch,
                    rank=norm_rank,
                    rank_label=rank_cfg["label"],
                    days=norm_days,
                    mode="fallback",
                )
            return UnitDetailResponse(
                unit_id=row.id,
                name=row.name,
                cost=row.cost,
                icon_url=row.icon_url,
                patch=stats.patch,
                rank=norm_rank,
                rank_label=rank_cfg["label"],
                days=norm_days,
                mode="fallback",
                games=row.games,
                avg_place=row.avg_place,
                item_avg_place=row.item_avg_place,
                three_item_avg_place=row.three_item_avg_place,
                top4_rate=row.top4_rate,
                win_rate=row.win_rate,
                places=row.places,
                levels=row.star_stats,
                items=row.top_items,
                builds=row.top_builds,
                position=[],
            )

    async def fetch_item_detail(
        self,
        item_id: str,
        catalog: StaticCatalog,
        comps: list[Comp],
        *,
        rank: str = "diamond_plus",
        days: int = 2,
    ) -> ItemDetailResponse:
        """Fetch live MetaTFT item_detail (top 20 holders with baseline-adjusted delta)."""
        it = catalog.resolve_item(item_id)
        if it is None:
            raise KeyError(f"Unknown item '{item_id}'")

        norm_rank = _normalize_rank(rank)
        norm_days = _normalize_days(days)
        rank_cfg = RANK_CONFIG[norm_rank]
        cache_key = (it.id, norm_rank, norm_days)

        cached = self._item_detail_cache.get(cache_key)
        if cached is not None and (time.monotonic() - cached[0]) < self.detail_ttl_seconds:
            return cached[1]

        params = [
            ("itemName", it.id),
            ("queue", "1100"),
            ("patch", "current"),
            ("days", str(norm_days)),
            ("rank", rank_cfg["param"]),
            ("permit_filter_adjustment", "true"),
        ]

        try:
            async with self._make_client() as client:
                raw = await client.get_json(f"{METATFT_STAT_BASE}/item_detail", params=params)
            if not isinstance(raw, dict) or not _is_set19_metatft(raw):
                raise RuntimeError("Invalid item_detail payload")

            patch = _extract_metatft_patch(raw, catalog.patch or "19.2")

            overall_unit_avg: dict[str, float] = {}
            for row in raw.get("units_overall") or []:
                if not isinstance(row, dict):
                    continue
                ch = catalog.resolve_champion(str(row.get("unit") or ""))
                if ch is None:
                    continue
                g, avg_p, _, _, _ = _places_metrics(row.get("places"))
                if g > 0:
                    overall_unit_avg[ch.id] = avg_p

            holders: list[ItemHolderStat] = []
            agg_places = [0] * 8
            for row in raw.get("units") or []:
                if not isinstance(row, dict):
                    continue
                ch = catalog.resolve_champion(str(row.get("unit") or ""))
                if ch is None:
                    continue
                g, avg_p, t4, wr, places = _places_metrics(row.get("places"))
                if g <= 0:
                    continue
                for idx in range(8):
                    agg_places[idx] += places[idx]
                base_avg = overall_unit_avg.get(ch.id, BASELINE_AVG)
                holders.append(
                    ItemHolderStat(
                        unit_id=ch.id,
                        name=ch.name,
                        cost=ch.cost,
                        icon_url=ch.icon_url,
                        online_icon_url=ch.online_icon_url,
                        games=g,
                        avg_place=avg_p,
                        delta=round(avg_p - base_avg, 2),
                        top4_rate=t4,
                        win_rate=wr,
                    )
                )

            total_games, item_avg, item_top4, item_win, clean_places = _places_metrics(agg_places)
            item_delta = round(item_avg - BASELINE_AVG, 2) if total_games > 0 else 0.0
            adj_delta = (
                round(sum(h.delta * h.games for h in holders) / total_games, 2)
                if total_games > 0 and holders
                else item_delta
            )

            # Prioritize statistically solid holders (>= 15 games), then sort by games DESC
            solid = [h for h in holders if h.games >= 15]
            ordered_holders = sorted(solid if solid else holders, key=lambda h: (-h.games, h.delta))[:20]

            resp = ItemDetailResponse(
                item_id=it.id,
                name=it.name,
                category=it.category,
                icon_url=it.icon_url,
                patch=patch,
                rank=norm_rank,
                rank_label=rank_cfg["label"],
                days=norm_days,
                mode="live",
                games=total_games,
                avg_place=item_avg,
                delta=item_delta,
                adj_delta=adj_delta,
                top4_rate=item_top4,
                win_rate=item_win,
                places=clean_places,
                best_holders=ordered_holders,
            )
            self._item_detail_cache[cache_key] = (time.monotonic(), resp)
            return resp
        except Exception as exc:
            log.warning("item_detail live fetch failed for %s: %s; using precomputed fallback", it.id, exc)
            stats = await self.get_item_stats(catalog, comps, rank=norm_rank, days=norm_days)
            row = next((i for i in stats.items if i.id == it.id), None)
            if row is None:
                return ItemDetailResponse(
                    item_id=it.id,
                    name=it.name,
                    category=it.category,
                    icon_url=it.icon_url,
                    patch=stats.patch,
                    rank=norm_rank,
                    rank_label=rank_cfg["label"],
                    days=norm_days,
                    mode="fallback",
                )
            return ItemDetailResponse(
                item_id=row.id,
                name=row.name,
                category=row.category,
                icon_url=row.icon_url,
                patch=stats.patch,
                rank=norm_rank,
                rank_label=rank_cfg["label"],
                days=norm_days,
                mode="fallback",
                games=row.games,
                avg_place=row.avg_place,
                delta=row.delta,
                adj_delta=row.adj_delta,
                top4_rate=row.top4_rate,
                win_rate=row.win_rate,
                places=row.places,
                best_holders=row.best_holders,
            )

    def _build_explorer_query_params(
        self,
        req: ExplorerQueryRequest,
        catalog: StaticCatalog,
        *,
        override_rank_param: str | None = None,
    ) -> list[tuple[str, str]]:
        rank_cfg = RANK_CONFIG[_normalize_rank(req.rank)]
        queue_code = "1160" if getattr(req, "queue", "1100") == "1160" else "1100"
        params: list[tuple[str, str]] = [
            ("queue", queue_code),
            ("patch", "current"),
            ("days", str(_normalize_days(req.days))),
            ("rank", override_rank_param or rank_cfg["param"]),
            ("permit_filter_adjustment", "true"),
        ]

        for raw_u in req.include_units:
            ch = catalog.resolve_champion(raw_u)
            uid = ch.id if ch is not None else raw_u.strip()
            if uid:
                params.append(("unit", uid))
        for raw_u in req.exclude_units:
            ch = catalog.resolve_champion(raw_u)
            uid = ch.id if ch is not None else raw_u.strip()
            if uid:
                params.append(("unit", f"!{uid}"))
        for group in getattr(req, "or_units", None) or []:
            resolved_grp: list[str] = []
            for raw_u in group:
                ch = catalog.resolve_champion(raw_u)
                uid = ch.id if ch is not None else raw_u.strip()
                if uid and uid not in resolved_grp:
                    resolved_grp.append(uid)
            if resolved_grp:
                params.append(("unit", ",".join(resolved_grp)))

        for raw_i in req.include_items:
            it = catalog.resolve_item(raw_i)
            iid = it.id if it is not None else raw_i.strip()
            if iid:
                params.append(("item", iid))
        for raw_i in req.exclude_items:
            it = catalog.resolve_item(raw_i)
            iid = it.id if it is not None else raw_i.strip()
            if iid:
                params.append(("item", f"!{iid}"))
        for group in getattr(req, "or_items", None) or []:
            resolved_igrp: list[str] = []
            for raw_i in group:
                it = catalog.resolve_item(raw_i)
                iid = it.id if it is not None else raw_i.strip()
                if iid and iid not in resolved_igrp:
                    resolved_igrp.append(iid)
            if resolved_igrp:
                params.append(("item", ",".join(resolved_igrp)))

        for pair in req.include_unit_items:
            ch = catalog.resolve_champion(pair.unit_id)
            it = catalog.resolve_item(pair.item_id)
            uid = ch.id if ch is not None else pair.unit_id.strip()
            iid = it.id if it is not None else pair.item_id.strip()
            if uid and iid:
                params.append(("unit_item", f"{uid}&{iid}"))
        for pair in req.exclude_unit_items:
            ch = catalog.resolve_champion(pair.unit_id)
            it = catalog.resolve_item(pair.item_id)
            uid = ch.id if ch is not None else pair.unit_id.strip()
            iid = it.id if it is not None else pair.item_id.strip()
            if uid and iid:
                params.append(("unit_item", f"!{uid}&{iid}"))

        for tf in req.include_traits:
            tr = catalog.resolve_trait(tf.trait_id)
            tid = tr.id if tr is not None else tf.trait_id.strip()
            if not tid:
                continue
            if tf.tier_index is not None:
                params.append(("trait", f"{tid}_{tf.tier_index}"))
            else:
                max_t = _trait_tier_count(tr) if tr is not None else 4
                params.append(("trait", ",".join(f"{tid}_{i}" for i in range(1, max_t + 1))))

        for tf in req.exclude_traits:
            tr = catalog.resolve_trait(tf.trait_id)
            tid = tr.id if tr is not None else tf.trait_id.strip()
            if not tid:
                continue
            if tf.tier_index is not None:
                params.append(("trait", f"!{tid}_{tf.tier_index}"))
            else:
                max_t = _trait_tier_count(tr) if tr is not None else 4
                for i in range(1, max_t + 1):
                    params.append(("trait", f"!{tid}_{i}"))

        lvl_list = [lv for lv in (getattr(req, "levels", None) or []) if 4 <= int(lv) <= 11]
        if lvl_list:
            params.append(("level", ",".join(str(int(lv)) for lv in sorted(set(lvl_list)))))
        elif req.level is not None:
            params.append(("level", str(req.level)))

        for ex_lv in getattr(req, "exclude_levels", None) or []:
            if 4 <= int(ex_lv) <= 11:
                params.append(("level", f"!{int(ex_lv)}"))

        raw_place = getattr(req, "placement", None)
        if raw_place:
            clean_p = ",".join(
                tok.strip()
                for tok in str(raw_place).split(",")
                if tok.strip().lstrip("!").isdigit() and 1 <= int(tok.strip().lstrip("!")) <= 8
            )
            if clean_p:
                params.append(("placement", clean_p))

        return params

    def _map_explorer_level_rows(
        self,
        raw_rows: list[dict[str, Any]],
        cohort_games: int,
        cohort_avg: float,
    ) -> list[ExplorerRow]:
        out: list[ExplorerRow] = []
        denom = max(cohort_games, 1)
        for row in raw_rows:
            if not isinstance(row, dict):
                continue
            raw_lv = row.get("level")
            if raw_lv is None:
                continue
            lv_str = str(raw_lv).strip()
            if not lv_str.isdigit():
                continue
            lv_num = int(lv_str)
            games = _safe_int(row.get("total_games"), 0)
            if games <= 0:
                continue
            avg_p = round(_safe_float(row.get("avg_placement"), cohort_avg), 2)
            top4 = round(_safe_float(row.get("top4_percentage"), 50.0), 2)
            win = round(_safe_float(row.get("win_percentage"), 12.5), 2)
            _, _, _, _, places = _places_metrics(row.get("placement_count"))
            _, ci95, worst_case, _, _ = _places_rigor(places, games, avg_p)
            out.append(
                ExplorerRow(
                    id=lv_str,
                    name=f"Cấp {lv_num}",
                    sub_label=f"Level {lv_num}",
                    games=games,
                    pick_rate=round(games / denom * 100.0, 2),
                    avg_place=avg_p,
                    delta=round(avg_p - cohort_avg, 2),
                    top4_rate=top4,
                    win_rate=win,
                    ci95=ci95,
                    worst_case=worst_case,
                    places=places,
                )
            )
        out.sort(key=lambda r: int(r.id))
        return out

    def _map_explorer_tab_rows(
        self,
        tab: str,
        raw_rows: Any,
        catalog: StaticCatalog,
        cohort_games: int,
        cohort_avg: float,
        min_games: int,
    ) -> list[ExplorerRow]:
        if not isinstance(raw_rows, list) or cohort_games <= 0:
            return []
        if tab == "level":
            rows = self._map_explorer_level_rows(raw_rows, cohort_games, cohort_avg)
            return [r for r in rows if r.games >= min_games]

        out: list[ExplorerRow] = []
        denom = max(cohort_games, 1)
        for row in raw_rows:
            if not isinstance(row, dict):
                continue
            games = _safe_int(row.get("total_games"), 0)
            if games <= 0 or games < min_games:
                continue
            avg_p = round(_safe_float(row.get("avg_placement"), cohort_avg), 2)
            top4 = round(_safe_float(row.get("top4_percentage"), 50.0), 2)
            win = round(_safe_float(row.get("win_percentage"), 12.5), 2)
            _, _, _, _, places = _places_metrics(row.get("placement_count"))
            _, ci95, worst_case, _, _ = _places_rigor(places, games, avg_p)
            pick_pct = round(games / denom * 100.0, 2)
            delta = round(avg_p - cohort_avg, 2)

            if tab == "units":
                raw_u = row.get("units")
                if not raw_u:
                    continue
                ch = catalog.resolve_champion(str(raw_u))
                if ch is None:
                    continue
                out.append(
                    ExplorerRow(
                        id=ch.id,
                        name=ch.name,
                        sub_label=", ".join(ch.trait_names[:2]) if ch.trait_names else None,
                        cost=ch.cost,
                        icon_url=ch.icon_url,
                        online_icon_url=ch.online_icon_url,
                        games=games,
                        pick_rate=pick_pct,
                        avg_place=avg_p,
                        delta=delta,
                        top4_rate=top4,
                        win_rate=win,
                        ci95=ci95,
                        worst_case=worst_case,
                        places=places,
                    )
                )
            elif tab == "unit_tier":
                raw_ut = row.get("unit_tier")
                if not raw_ut or "_" not in str(raw_ut):
                    continue
                u_part, star_part = str(raw_ut).rsplit("_", 1)
                if not star_part.isdigit():
                    continue
                star_num = int(star_part)
                if star_num < 1 or star_num > 4:
                    continue
                ch = catalog.resolve_champion(u_part)
                if ch is None:
                    continue
                out.append(
                    ExplorerRow(
                        id=ch.id,
                        secondary_id=str(raw_ut),
                        star=star_num,
                        name=ch.name,
                        sub_label="★" * star_num,
                        cost=ch.cost,
                        icon_url=ch.icon_url,
                        online_icon_url=ch.online_icon_url,
                        games=games,
                        pick_rate=pick_pct,
                        avg_place=avg_p,
                        delta=delta,
                        top4_rate=top4,
                        win_rate=win,
                        ci95=ci95,
                        worst_case=worst_case,
                        places=places,
                    )
                )
            elif tab == "rank":
                raw_rk = str(row.get("rank") or "").strip().upper()
                if raw_rk not in RANK_TIER_META:
                    continue
                rk_order, rk_label = RANK_TIER_META[raw_rk]
                out.append(
                    ExplorerRow(
                        id=raw_rk,
                        tier_index=rk_order,
                        name=rk_label,
                        sub_label=raw_rk.title(),
                        games=games,
                        pick_rate=pick_pct,
                        avg_place=avg_p,
                        delta=round(avg_p - BASELINE_AVG, 2),
                        top4_rate=top4,
                        win_rate=win,
                        ci95=ci95,
                        worst_case=worst_case,
                        places=places,
                    )
                )
            elif tab == "items":
                raw_i = row.get("items")
                if not raw_i:
                    continue
                it = catalog.resolve_item(str(raw_i))
                if it is None:
                    continue
                out.append(
                    ExplorerRow(
                        id=it.id,
                        name=it.name,
                        category=it.category,
                        icon_url=it.icon_url,
                        online_icon_url=it.online_icon_url,
                        games=games,
                        pick_rate=pick_pct,
                        avg_place=avg_p,
                        delta=delta,
                        top4_rate=top4,
                        win_rate=win,
                        ci95=ci95,
                        worst_case=worst_case,
                        places=places,
                    )
                )
            elif tab == "traits":
                raw_t = row.get("traits")
                if not raw_t:
                    continue
                tid_raw, tier_idx = _split_trait_key(str(raw_t))
                tr = catalog.resolve_trait(tid_raw)
                if tr is None:
                    continue
                min_u, style, tier_label, _ = _trait_tier_meta(tr, tier_idx)
                out.append(
                    ExplorerRow(
                        id=f"{tr.id}_{tier_idx}",
                        secondary_id=tr.id,
                        tier_index=tier_idx,
                        min_units=min_u,
                        style=style,
                        name=tr.name,
                        sub_label=tier_label,
                        icon_url=tr.icon_url,
                        online_icon_url=tr.online_icon_url,
                        games=games,
                        pick_rate=pick_pct,
                        avg_place=avg_p,
                        delta=delta,
                        top4_rate=top4,
                        win_rate=win,
                        ci95=ci95,
                        worst_case=worst_case,
                        places=places,
                    )
                )
            elif tab == "unit_items":
                raw_ui = row.get("unit_items")
                if not raw_ui or "&" not in str(raw_ui):
                    continue
                u_raw, i_raw = str(raw_ui).split("&", 1)
                ch = catalog.resolve_champion(u_raw)
                it = catalog.resolve_item(i_raw)
                if ch is None or it is None:
                    continue
                out.append(
                    ExplorerRow(
                        id=ch.id,
                        secondary_id=it.id,
                        name=ch.name,
                        sub_label=it.name,
                        cost=ch.cost,
                        category=it.category,
                        icon_url=ch.icon_url,
                        online_icon_url=ch.online_icon_url,
                        secondary_icon_url=it.icon_url,
                        games=games,
                        pick_rate=pick_pct,
                        avg_place=avg_p,
                        delta=delta,
                        top4_rate=top4,
                        win_rate=win,
                        ci95=ci95,
                        worst_case=worst_case,
                        places=places,
                    )
                )
            elif tab == "unit_builds":
                raw_ub = row.get("unit_builds")
                if not raw_ub or "&" not in str(raw_ub):
                    continue
                u_raw, items_raw = str(raw_ub).split("&", 1)
                ch = catalog.resolve_champion(u_raw)
                if ch is None:
                    continue
                i_ids = []
                for token in items_raw.split("|"):
                    it = catalog.resolve_item(token.strip())
                    if it is not None:
                        i_ids.append(it.id)
                if not i_ids:
                    continue
                i_names = [catalog.items[i].name for i in i_ids[:3] if i in catalog.items]
                i_icons = [catalog.items[i].icon_url for i in i_ids[:3] if i in catalog.items]
                out.append(
                    ExplorerRow(
                        id=ch.id,
                        build_items=i_ids[:3],
                        build_item_names=i_names,
                        build_item_icons=i_icons,
                        name=ch.name,
                        sub_label=" + ".join(i_names),
                        cost=ch.cost,
                        icon_url=ch.icon_url,
                        online_icon_url=ch.online_icon_url,
                        games=games,
                        pick_rate=pick_pct,
                        avg_place=avg_p,
                        delta=delta,
                        top4_rate=top4,
                        win_rate=win,
                        ci95=ci95,
                        worst_case=worst_case,
                        places=places,
                    )
                )

        if tab == "rank":
            out.sort(key=lambda r: (r.tier_index or 0))
        else:
            out.sort(key=lambda r: (-r.games, r.delta, r.name))
        return out

    async def _get_baseline_total_games(
        self,
        client: PoliteHttpClient,
        rank: str,
        days: int,
        fallback_patch: str,
        queue: str = "1100",
    ) -> tuple[int, str]:
        cache_key = (f"{rank}:{queue}", days)
        cached = self._baseline_total_cache.get(cache_key)
        if cached is not None and (time.monotonic() - cached[0]) < self.stats_ttl_seconds:
            return cached[1], cached[2]

        rank_cfg = RANK_CONFIG[rank]
        params = [
            ("queue", queue),
            ("patch", "current"),
            ("days", str(days)),
            ("rank", rank_cfg["param"]),
            ("permit_filter_adjustment", "true"),
        ]
        raw = await client.get_json(f"{METATFT_EXPLORER_BASE}/total", params=params)
        if isinstance(raw, list) and raw and isinstance(raw[0], dict):
            total_g = _safe_int(raw[0].get("total_games"), 0)
            if total_g > 0:
                self._baseline_total_cache[cache_key] = (time.monotonic(), total_g, fallback_patch)
                return total_g, fallback_patch
        return 0, fallback_patch

    async def query_explorer(
        self,
        req: ExplorerQueryRequest,
        catalog: StaticCatalog,
        comps: list[Comp],
        *,
        force_local: bool = False,
    ) -> ExplorerQueryResponse:
        """Execute an arbitrary AND/OR/NOT Explorer cohort query against live telemetry (5m TTL) with honest local fallback."""
        norm_rank = _normalize_rank(req.rank)
        norm_days = _normalize_days(req.days)
        queue_code = "1160" if getattr(req, "queue", "1100") == "1160" else "1100"
        rank_cfg = RANK_CONFIG[norm_rank]
        has_filters = bool(
            req.include_units
            or req.exclude_units
            or getattr(req, "or_units", None)
            or req.include_items
            or req.exclude_items
            or getattr(req, "or_items", None)
            or req.include_unit_items
            or req.exclude_unit_items
            or req.include_traits
            or req.exclude_traits
            or req.level is not None
            or getattr(req, "levels", None)
            or getattr(req, "exclude_levels", None)
            or getattr(req, "placement", None)
        )

        cache_key = json.dumps(req.model_dump(), sort_keys=True, ensure_ascii=False)
        if not force_local:
            cached = self._explorer_cache.get(cache_key)
            if cached is not None and (time.monotonic() - cached[0]) < self.explorer_ttl_seconds:
                return cached[1]

        if not force_local:
            try:
                params = self._build_explorer_query_params(req, catalog)
                tab_params = (
                    self._build_explorer_query_params(
                        req,
                        catalog,
                        override_rank_param=RANK_CONFIG["platinum_plus"]["param"],
                    )
                    if req.tab == "rank"
                    else params
                )
                async with self._make_client() as client:
                    tasks: list[Any] = [
                        client.get_json(f"{METATFT_EXPLORER_BASE}/total", params=params),
                        client.get_json(f"{METATFT_EXPLORER_BASE}/{req.tab}", params=tab_params),
                    ]
                    if req.tab != "level":
                        tasks.append(client.get_json(f"{METATFT_EXPLORER_BASE}/level", params=params))
                    if has_filters:
                        tasks.append(
                            self._get_baseline_total_games(
                                client,
                                norm_rank,
                                norm_days,
                                catalog.patch or "19.2",
                                queue=queue_code,
                            )
                        )

                    results = await asyncio.gather(*tasks, return_exceptions=True)

                total_raw = results[0]
                tab_raw = results[1]
                if isinstance(total_raw, Exception) or not isinstance(total_raw, list):
                    raise RuntimeError(f"Explorer /total failed: {total_raw}")
                if isinstance(tab_raw, Exception) or not isinstance(tab_raw, list):
                    raise RuntimeError(f"Explorer /{req.tab} failed: {tab_raw}")

                level_raw = tab_raw if req.tab == "level" else (
                    results[2] if len(results) > 2 and isinstance(results[2], list) else []
                )

                summary_obj = total_raw[0] if total_raw and isinstance(total_raw[0], dict) else {}
                cohort_games = _safe_int(summary_obj.get("total_games"), 0)
                cohort_avg = round(_safe_float(summary_obj.get("avg_placement"), BASELINE_AVG), 2) if cohort_games > 0 else BASELINE_AVG
                cohort_top4 = round(_safe_float(summary_obj.get("top4_percentage"), 50.0), 2) if cohort_games > 0 else 0.0
                cohort_win = round(_safe_float(summary_obj.get("win_percentage"), 12.5), 2) if cohort_games > 0 else 0.0
                _, _, _, _, cohort_places = _places_metrics(summary_obj.get("placement_count"))
                std_dev, ci95, _, top2_rate, bot2_rate = _places_rigor(cohort_places, cohort_games, cohort_avg)

                baseline_total = cohort_games
                patch = catalog.patch or self.settings.tft_patch or "19.2"
                if has_filters:
                    base_res = results[-1]
                    if isinstance(base_res, tuple) and base_res[0] > 0:
                        baseline_total = max(base_res[0], cohort_games)
                        patch = base_res[1] or patch
                elif cohort_games > 0:
                    self._baseline_total_cache[(f"{norm_rank}:{queue_code}", norm_days)] = (
                        time.monotonic(),
                        cohort_games,
                        patch,
                    )

                avg_level = float(req.level) if req.level is not None else _compute_avg_level(level_raw)
                summary = ExplorerSummary(
                    games=cohort_games,
                    pick_rate=round(cohort_games / baseline_total * 100.0, 2) if baseline_total > 0 else 0.0,
                    avg_place=cohort_avg,
                    delta=round(cohort_avg - BASELINE_AVG, 2) if cohort_games > 0 else 0.0,
                    top4_rate=cohort_top4,
                    win_rate=cohort_win,
                    places=cohort_places,
                    avg_level=avg_level,
                    std_dev=std_dev,
                    ci95=ci95,
                    top2_rate=top2_rate,
                    bot2_rate=bot2_rate,
                )

                rows = self._map_explorer_tab_rows(
                    req.tab,
                    tab_raw,
                    catalog,
                    cohort_games,
                    cohort_avg,
                    req.min_games,
                )

                resp = ExplorerQueryResponse(
                    mode="live",
                    patch=patch,
                    rank=norm_rank,
                    rank_label=rank_cfg["label"],
                    days=norm_days,
                    total_games=baseline_total,
                    baseline_avg=BASELINE_AVG,
                    summary=summary,
                    tab=req.tab,
                    rows=rows,
                )
                self._explorer_cache[cache_key] = (time.monotonic(), resp)
                return resp
            except Exception as exc:
                log.warning("live explorer query failed; falling back to local_fallback: %s", exc)

        return await self._query_explorer_local_fallback(req, catalog, comps)

    async def _query_explorer_local_fallback(
        self,
        req: ExplorerQueryRequest,
        catalog: StaticCatalog,
        comps: list[Comp],
    ) -> ExplorerQueryResponse:
        """Honest local evaluation against cached/disk explorer_dataset + merged comps (never fabricates raw match counts)."""
        norm_rank = _normalize_rank(req.rank)
        norm_days = _normalize_days(req.days)
        rank_cfg = RANK_CONFIG[norm_rank]

        bundle = self._bundle_cache.get((norm_rank, norm_days))
        if bundle is None:
            bundle = self._load_bundle_from_disk()
        if bundle is None:
            bundle = self._build_comp_fallback_bundle(catalog, comps, norm_rank, norm_days)

        ds = bundle.explorer_dataset
        patch = str(ds.get("patch") or catalog.patch or "19.2")
        base_total = _safe_int(ds.get("total_games"), 0)

        inc_u = {
            (ch.id if (ch := catalog.resolve_champion(u)) else u.strip())
            for u in req.include_units
            if u.strip()
        }
        exc_u = {
            (ch.id if (ch := catalog.resolve_champion(u)) else u.strip())
            for u in req.exclude_units
            if u.strip()
        }
        inc_i = {
            (it.id if (it := catalog.resolve_item(i)) else i.strip())
            for i in req.include_items
            if i.strip()
        }
        exc_i = {
            (it.id if (it := catalog.resolve_item(i)) else i.strip())
            for i in req.exclude_items
            if i.strip()
        }
        inc_ui = [
            (
                (ch.id if (ch := catalog.resolve_champion(p.unit_id)) else p.unit_id.strip()),
                (it.id if (it := catalog.resolve_item(p.item_id)) else p.item_id.strip()),
            )
            for p in req.include_unit_items
        ]
        exc_ui = [
            (
                (ch.id if (ch := catalog.resolve_champion(p.unit_id)) else p.unit_id.strip()),
                (it.id if (it := catalog.resolve_item(p.item_id)) else p.item_id.strip()),
            )
            for p in req.exclude_unit_items
        ]
        inc_t = [
            ((tr.id if (tr := catalog.resolve_trait(tf.trait_id)) else tf.trait_id.strip()), tf.tier_index)
            for tf in req.include_traits
        ]
        exc_t = [
            ((tr.id if (tr := catalog.resolve_trait(tf.trait_id)) else tf.trait_id.strip()), tf.tier_index)
            for tf in req.exclude_traits
        ]

        or_u_groups = [
            {
                (ch.id if (ch := catalog.resolve_champion(u)) else u.strip())
                for u in grp
                if u.strip()
            }
            for grp in (getattr(req, "or_units", None) or [])
        ]
        or_u_groups = [g for g in or_u_groups if g]
        or_i_groups = [
            {
                (it.id if (it := catalog.resolve_item(i)) else i.strip())
                for i in grp
                if i.strip()
            }
            for grp in (getattr(req, "or_items", None) or [])
        ]
        or_i_groups = [g for g in or_i_groups if g]

        has_filters = bool(
            inc_u
            or exc_u
            or or_u_groups
            or inc_i
            or exc_i
            or or_i_groups
            or inc_ui
            or exc_ui
            or inc_t
            or exc_t
            or req.level is not None
            or getattr(req, "levels", None)
            or getattr(req, "exclude_levels", None)
            or getattr(req, "placement", None)
        )

        # Unfiltered fallback returns the precomputed baseline tab directly
        if not has_filters:
            raw_sum = ds.get("summary") or {}
            summary = ExplorerSummary.model_validate(raw_sum) if isinstance(raw_sum, dict) else ExplorerSummary()
            raw_rows = ds.get(req.tab) or []
            rows = [
                ExplorerRow.model_validate(r)
                for r in raw_rows
                if isinstance(r, dict) and _safe_int(r.get("games"), 0) >= req.min_games
            ]
            return ExplorerQueryResponse(
                mode="local_fallback",
                patch=patch,
                rank=norm_rank,
                rank_label=rank_cfg["label"],
                days=norm_days,
                total_games=base_total,
                baseline_avg=BASELINE_AVG,
                summary=summary,
                tab=req.tab,
                rows=rows,
            )

        # Filter merged comps honestly
        matched_comps: list[Comp] = []
        for comp in comps:
            c_units = set(comp.champions)
            if not inc_u.issubset(c_units):
                continue
            if exc_u & c_units:
                continue
            if any(not (grp & c_units) for grp in or_u_groups):
                continue
            c_items = {iid for lst in (comp.core_items or {}).values() for iid in lst}
            if not inc_i.issubset(c_items):
                continue
            if exc_i & c_items:
                continue
            if any(not (grp & c_items) for grp in or_i_groups):
                continue
            if any(uid not in comp.core_items or iid not in comp.core_items.get(uid, []) for uid, iid in inc_ui):
                continue
            if any(uid in comp.core_items and iid in comp.core_items.get(uid, []) for uid, iid in exc_ui):
                continue

            c_trait_tiers: dict[str, int] = {}
            for ct in comp.traits:
                tr = catalog.traits.get(ct.id)
                if tr is None:
                    continue
                t_idx = 0
                for idx, bp in enumerate(tr.breakpoints, start=1):
                    if ct.count >= bp:
                        t_idx = idx
                if t_idx > 0:
                    c_trait_tiers[tr.id] = t_idx

            trait_ok = True
            for tid, req_tier in inc_t:
                cur_t = c_trait_tiers.get(tid, 0)
                if cur_t <= 0 or (req_tier is not None and cur_t < req_tier):
                    trait_ok = False
                    break
            if not trait_ok:
                continue
            for tid, exc_tier in exc_t:
                cur_t = c_trait_tiers.get(tid, 0)
                if cur_t > 0 and (exc_tier is None or cur_t == exc_tier):
                    trait_ok = False
                    break
            if not trait_ok:
                continue
            matched_comps.append(comp)

        if matched_comps:
            w_sum = sum(max(c.pick_rate, 0.2) for c in matched_comps)
            est_avg = round(sum(c.avg_placement * max(c.pick_rate, 0.2) for c in matched_comps) / w_sum, 2)
            est_top4 = round(
                sum((c.top4_rate if c.top4_rate is not None else 50.0) * max(c.pick_rate, 0.2) for c in matched_comps) / w_sum,
                2,
            )
            est_win = round(sum(c.win_rate * max(c.pick_rate, 0.2) for c in matched_comps) / w_sum, 2)
            # Honest comp-match count (do not fabricate inflated match counts)
            summary = ExplorerSummary(
                games=len(matched_comps),
                pick_rate=round(len(matched_comps) / max(len(comps), 1) * 100.0, 2),
                avg_place=est_avg,
                delta=round(est_avg - BASELINE_AVG, 2),
                top4_rate=est_top4,
                win_rate=est_win,
                places=[0] * 8,
                avg_level=float(req.level) if req.level is not None else 8.5,
            )
            rows = self._rows_from_matched_comps(req.tab, matched_comps, catalog, est_avg, req.min_games)
        else:
            # Zero exact comp matches (off-meta combo offline): estimate synergy honestly from baseline components with games=0
            unit_lookup = {u["id"]: u for u in (ds.get("units") or []) if isinstance(u, dict)}
            item_lookup = {i["id"]: i for i in (ds.get("items") or []) if isinstance(i, dict)}
            trait_lookup = {t["id"]: t for t in (ds.get("traits") or []) if isinstance(t, dict)}

            component_avgs: list[float] = []
            for uid in inc_u:
                if uid in unit_lookup:
                    component_avgs.append(_safe_float(unit_lookup[uid].get("avg_place"), BASELINE_AVG))
            for iid in inc_i:
                if iid in item_lookup:
                    component_avgs.append(_safe_float(item_lookup[iid].get("avg_place"), BASELINE_AVG))
            for tid, t_idx in inc_t:
                k = f"{tid}_{t_idx or 1}"
                if k in trait_lookup:
                    component_avgs.append(_safe_float(trait_lookup[k].get("avg_place"), BASELINE_AVG))

            est_avg = round(sum(component_avgs) / len(component_avgs), 2) if component_avgs else BASELINE_AVG
            est_top4 = round(max(15.0, min(85.0, 50.0 + (BASELINE_AVG - est_avg) * 16.0)), 2)
            est_win = round(max(2.0, min(40.0, 12.5 + (BASELINE_AVG - est_avg) * 6.5)), 2)
            summary = ExplorerSummary(
                games=0,
                pick_rate=0.0,
                avg_place=est_avg,
                delta=round(est_avg - BASELINE_AVG, 2),
                top4_rate=est_top4,
                win_rate=est_win,
                places=[0] * 8,
                avg_level=float(req.level) if req.level is not None else None,
            )
            rows = []
            if req.min_games == 0:
                for raw_r in (ds.get(req.tab) or [])[:30]:
                    if not isinstance(raw_r, dict):
                        continue
                    r = ExplorerRow.model_validate(raw_r)
                    if req.tab == "units" and r.id in exc_u:
                        continue
                    if req.tab == "items" and r.id in exc_i:
                        continue
                    rows.append(r.model_copy(update={"delta": round(r.avg_place - est_avg, 2)}))

        return ExplorerQueryResponse(
            mode="local_fallback",
            patch=patch,
            rank=norm_rank,
            rank_label=rank_cfg["label"],
            days=norm_days,
            total_games=base_total,
            baseline_avg=BASELINE_AVG,
            summary=summary,
            tab=req.tab,
            rows=rows,
        )

    def _rows_from_matched_comps(
        self,
        tab: str,
        matched_comps: list[Comp],
        catalog: StaticCatalog,
        cohort_avg: float,
        min_games: int,
    ) -> list[ExplorerRow]:
        denom = max(len(matched_comps), 1)
        acc: dict[str, dict[str, Any]] = {}
        for comp in matched_comps:
            t4 = comp.top4_rate if comp.top4_rate is not None else 50.0
            if tab == "units":
                for cid in comp.champions:
                    if cid not in catalog.champions:
                        continue
                    st = acc.setdefault(cid, {"cnt": 0, "avg": 0.0, "t4": 0.0, "win": 0.0})
                    st["cnt"] += 1
                    st["avg"] += comp.avg_placement
                    st["t4"] += t4
                    st["win"] += comp.win_rate
            elif tab == "unit_tier":
                for cid in comp.champions:
                    if cid not in catalog.champions:
                        continue
                    star = int((comp.star_levels or {}).get(cid) or 2)
                    star = max(1, min(3, star))
                    k = f"{cid}_{star}"
                    st = acc.setdefault(k, {"cnt": 0, "avg": 0.0, "t4": 0.0, "win": 0.0, "cid": cid, "star": star})
                    st["cnt"] += 1
                    st["avg"] += comp.avg_placement
                    st["t4"] += t4
                    st["win"] += comp.win_rate
            elif tab == "items":
                for iid in {i for lst in (comp.core_items or {}).values() for i in lst}:
                    if iid not in catalog.items:
                        continue
                    st = acc.setdefault(iid, {"cnt": 0, "avg": 0.0, "t4": 0.0, "win": 0.0})
                    st["cnt"] += 1
                    st["avg"] += comp.avg_placement
                    st["t4"] += t4
                    st["win"] += comp.win_rate
            elif tab == "traits":
                for ct in comp.traits:
                    tr = catalog.traits.get(ct.id)
                    if tr is None:
                        continue
                    t_idx = 0
                    for idx, bp in enumerate(tr.breakpoints, start=1):
                        if ct.count >= bp:
                            t_idx = idx
                    if t_idx <= 0:
                        continue
                    k = f"{tr.id}_{t_idx}"
                    st = acc.setdefault(k, {"cnt": 0, "avg": 0.0, "t4": 0.0, "win": 0.0, "tid": tr.id, "tidx": t_idx})
                    st["cnt"] += 1
                    st["avg"] += comp.avg_placement
                    st["t4"] += t4
                    st["win"] += comp.win_rate
            elif tab == "unit_items":
                for cid, i_list in (comp.core_items or {}).items():
                    if cid not in catalog.champions:
                        continue
                    for iid in i_list:
                        if iid not in catalog.items:
                            continue
                        k = f"{cid}&{iid}"
                        st = acc.setdefault(k, {"cnt": 0, "avg": 0.0, "t4": 0.0, "win": 0.0, "cid": cid, "iid": iid})
                        st["cnt"] += 1
                        st["avg"] += comp.avg_placement
                        st["t4"] += t4
                        st["win"] += comp.win_rate
            elif tab == "unit_builds":
                for cid, i_list in (comp.core_items or {}).items():
                    valid_i = [i for i in i_list if i in catalog.items][:3]
                    if cid not in catalog.champions or not valid_i:
                        continue
                    k = f"{cid}&{'|'.join(valid_i)}"
                    st = acc.setdefault(k, {"cnt": 0, "avg": 0.0, "t4": 0.0, "win": 0.0, "cid": cid, "items": valid_i})
                    st["cnt"] += 1
                    st["avg"] += comp.avg_placement
                    st["t4"] += t4
                    st["win"] += comp.win_rate
            elif tab == "level":
                lv = str(max(6, min(10, len(comp.champions))))
                st = acc.setdefault(lv, {"cnt": 0, "avg": 0.0, "t4": 0.0, "win": 0.0})
                st["cnt"] += 1
                st["avg"] += comp.avg_placement
                st["t4"] += t4
                st["win"] += comp.win_rate

        out: list[ExplorerRow] = []
        for key, st in acc.items():
            cnt = st["cnt"]
            if cnt < min_games:
                continue
            avg_p = round(st["avg"] / cnt, 2)
            t4 = round(st["t4"] / cnt, 2)
            wr = round(st["win"] / cnt, 2)
            pick = round(cnt / denom * 100.0, 2)
            delta = round(avg_p - cohort_avg, 2)

            if tab == "units":
                ch = catalog.champions[key]
                out.append(ExplorerRow(id=ch.id, name=ch.name, cost=ch.cost, icon_url=ch.icon_url, online_icon_url=ch.online_icon_url, games=cnt, pick_rate=pick, avg_place=avg_p, delta=delta, top4_rate=t4, win_rate=wr))
            elif tab == "unit_tier":
                ch = catalog.champions[st["cid"]]
                star = st["star"]
                out.append(ExplorerRow(id=ch.id, secondary_id=key, star=star, name=ch.name, sub_label="★" * star, cost=ch.cost, icon_url=ch.icon_url, online_icon_url=ch.online_icon_url, games=cnt, pick_rate=pick, avg_place=avg_p, delta=delta, top4_rate=t4, win_rate=wr))
            elif tab == "items":
                it = catalog.items[key]
                out.append(ExplorerRow(id=it.id, name=it.name, category=it.category, icon_url=it.icon_url, online_icon_url=it.online_icon_url, games=cnt, pick_rate=pick, avg_place=avg_p, delta=delta, top4_rate=t4, win_rate=wr))
            elif tab == "traits":
                tr = catalog.traits[st["tid"]]
                min_u, style, tier_label, _ = _trait_tier_meta(tr, st["tidx"])
                out.append(ExplorerRow(id=key, secondary_id=tr.id, tier_index=st["tidx"], min_units=min_u, style=style, name=tr.name, sub_label=tier_label, icon_url=tr.icon_url, online_icon_url=tr.online_icon_url, games=cnt, pick_rate=pick, avg_place=avg_p, delta=delta, top4_rate=t4, win_rate=wr))
            elif tab == "unit_items":
                ch = catalog.champions[st["cid"]]
                it = catalog.items[st["iid"]]
                out.append(ExplorerRow(id=ch.id, secondary_id=it.id, name=ch.name, sub_label=it.name, cost=ch.cost, category=it.category, icon_url=ch.icon_url, online_icon_url=ch.online_icon_url, secondary_icon_url=it.icon_url, games=cnt, pick_rate=pick, avg_place=avg_p, delta=delta, top4_rate=t4, win_rate=wr))
            elif tab == "unit_builds":
                ch = catalog.champions[st["cid"]]
                i_ids = st["items"]
                i_names = [catalog.items[i].name for i in i_ids]
                i_icons = [catalog.items[i].icon_url for i in i_ids]
                out.append(ExplorerRow(id=ch.id, build_items=i_ids, build_item_names=i_names, build_item_icons=i_icons, name=ch.name, sub_label=" + ".join(i_names), cost=ch.cost, icon_url=ch.icon_url, online_icon_url=ch.online_icon_url, games=cnt, pick_rate=pick, avg_place=avg_p, delta=delta, top4_rate=t4, win_rate=wr))
            elif tab == "level":
                out.append(ExplorerRow(id=key, name=f"Cấp {key}", sub_label=f"Level {key}", games=cnt, pick_rate=pick, avg_place=avg_p, delta=delta, top4_rate=t4, win_rate=wr))

        out.sort(key=lambda r: (-r.games, r.delta, r.name))
        return out


def create_stats_engine(settings: Settings | None = None) -> StatsEngine:
    """Factory creating a configured StatsEngine instance."""
    return StatsEngine(settings=settings)


__all__ = [
    "BASELINE_AVG",
    "METATFT_EXPLORER_BASE",
    "METATFT_STAT_BASE",
    "RANK_CONFIG",
    "StatsBundleData",
    "StatsEngine",
    "TACTICS_TOOLS_UNITS_URL",
    "create_stats_engine",
]
