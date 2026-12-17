"""Multi-source TFT Set 19 comp deduplication, weighted aggregation, and tier calibration."""

from __future__ import annotations

from collections import Counter
import statistics

from app.adapters.base import (
    AdapterResult,
    RawComp,
    dedupe_preserve_order,
    derive_positioning,
    normalize_tier,
    patch_sort_key,
    slugify,
    utc_iso_now,
)
from app.schemas import Comp, LevelStep
from app.static_data import StaticCatalog

_TIER_ORDER = {"S+": 0, "S": 1, "A": 2, "B": 3, "C": 4}
_SOURCE_PRIORITY_NAME = {"opgg": 0, "tftacademy": 1, "tftactics": 2, "metatft": 3}
_SOURCE_PRIORITY_GUIDE = {"tftacademy": 0, "tftactics": 1, "opgg": 2, "metatft": 3}
_SOURCE_PRIORITY_STATS = {"metatft": 0, "opgg": 1, "tftacademy": 2, "tftactics": 3}

_DEFAULT_TIER_BASELINES: dict[str, tuple[float, float, float, float]] = {
    # (win_rate, top4_rate, avg_placement, pick_rate)
    "S+": (13.8, 60.5, 4.05, 2.6),
    "S": (12.4, 57.5, 4.18, 2.2),
    "A": (10.5, 52.8, 4.38, 1.6),
    "B": (8.6, 47.6, 4.62, 1.1),
    "C": (6.8, 42.0, 4.88, 0.7),
}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 0.0
    return len(a & b) / len(union)


def _primary_carry(comp: RawComp, catalog: StaticCatalog) -> str | None:
    """Identify the primary itemized carry champion ID for overlap tie-breaking."""
    best: tuple[int, int, int, str] | None = None
    for cid, items in comp.core_items.items():
        if not items:
            continue
        champ = catalog.champions.get(cid)
        is_carry = 1 if (champ is not None and ("tank" not in champ.role.lower() or champ.range >= 3)) else 0
        cost = champ.cost if champ is not None else 1
        candidate = (is_carry, len(items), cost, cid)
        if best is None or candidate > best:
            best = candidate
    if best is not None:
        return best[3]
    # Fallback to highest-cost unit in roster
    if not comp.champions:
        return None
    return max(
        comp.champions,
        key=lambda cid: (catalog.champions[cid].cost if cid in catalog.champions else 0, cid),
    )


def _build_tier_baselines(
    raw_comps: list[RawComp],
) -> dict[str, tuple[float, float | None, float, float]]:
    """Compute live median (win_rate, top4_rate, avg_placement, pick_rate) per tier."""
    by_tier: dict[str, list[RawComp]] = {}
    all_telemetry: list[RawComp] = []

    for comp in raw_comps:
        if comp.win_rate is None or comp.avg_placement is None:
            continue
        all_telemetry.append(comp)
        tier_key = normalize_tier(comp.tier, comp.avg_placement)
        by_tier.setdefault(tier_key, []).append(comp)
        if tier_key == "S+":
            by_tier.setdefault("S", []).append(comp)

    def _median_tuple(group: list[RawComp], tier_fallback: str) -> tuple[float, float | None, float, float]:
        if not group:
            w, t4, avg, pk = _DEFAULT_TIER_BASELINES.get(tier_fallback, _DEFAULT_TIER_BASELINES["B"])
            return w, t4, avg, pk
        wins = [c.win_rate for c in group if c.win_rate is not None]
        avgs = [c.avg_placement for c in group if c.avg_placement is not None]
        picks = [c.pick_rate for c in group if c.pick_rate is not None]
        top4s = [c.top4_rate for c in group if c.top4_rate is not None]
        return (
            round(float(statistics.median(wins)), 2),
            round(float(statistics.median(top4s)), 2) if top4s else None,
            round(float(statistics.median(avgs)), 2),
            round(float(statistics.median(picks)), 2) if picks else 1.0,
        )

    baselines: dict[str, tuple[float, float | None, float, float]] = {}
    for tier in ("S+", "S", "A", "B", "C"):
        if tier in by_tier:
            baselines[tier] = _median_tuple(by_tier[tier], tier)
        elif tier == "S+" and "S" in by_tier:
            baselines[tier] = _median_tuple(by_tier["S"], tier)
        elif all_telemetry:
            # Blend nearest available tier or overall telemetry adjusted cleanly
            default_w, default_t4, default_avg, default_pk = _DEFAULT_TIER_BASELINES[tier]
            if tier in ("S+", "S"):
                top_slice = sorted(all_telemetry, key=lambda c: c.avg_placement or 4.5)[: max(1, len(all_telemetry) // 4)]
                baselines[tier] = _median_tuple(top_slice, tier)
            elif tier == "A":
                mid_slice = sorted(all_telemetry, key=lambda c: c.avg_placement or 4.5)[: max(1, len(all_telemetry) // 2)]
                baselines[tier] = _median_tuple(mid_slice, tier)
            else:
                baselines[tier] = (default_w, default_t4, default_avg, default_pk)
        else:
            baselines[tier] = _DEFAULT_TIER_BASELINES[tier]
    return baselines


def _raw_sort_key(item: tuple[RawComp, set[str], str | None]) -> tuple[int, int, float, float, int]:
    comp, _, _ = item
    has_telemetry = 0 if (comp.win_rate is not None and comp.avg_placement is not None) else 1
    tier_rank = _TIER_ORDER.get(normalize_tier(comp.tier, comp.avg_placement), 9)
    win = -(comp.win_rate or 0.0)
    avg = comp.avg_placement if comp.avg_placement is not None else 9.0
    src_rank = _SOURCE_PRIORITY_STATS.get(comp.source, 9)
    return (has_telemetry, tier_rank, win, avg, src_rank)


def _merge_cluster(
    cluster: list[RawComp],
    catalog: StaticCatalog,
    tier_baselines: dict[str, tuple[float, float | None, float, float]],
    used_ids: set[str],
) -> Comp | None:
    if not cluster:
        return None

    # Deduplicate same-source representation metadata while keeping all contributing telemetry
    telemetry_members = [
        c for c in cluster if c.win_rate is not None and c.avg_placement is not None
    ]

    # Pick consensus tier (best tier among sources, prioritizing telemetry/curated order)
    tiers = [normalize_tier(c.tier, c.avg_placement) for c in cluster]
    best_tier = min(tiers, key=lambda t: _TIER_ORDER.get(t, 9))

    patch_candidates = [c.patch for c in cluster if c.patch]
    patch = max(patch_candidates, key=patch_sort_key) if patch_candidates else (catalog.patch or "")
    fetched_at = max((c.fetched_at for c in cluster if c.fetched_at), default=utc_iso_now())

    if telemetry_members:
        weights = [max(float(c.pick_rate or 0.0), 0.1) for c in telemetry_members]
        w_sum = sum(weights)
        win_rate = round(
            sum(w * float(c.win_rate) for w, c in zip(weights, telemetry_members)) / w_sum,
            2,
        )
        avg_placement = round(
            sum(w * float(c.avg_placement) for w, c in zip(weights, telemetry_members)) / w_sum,
            2,
        )
        pick_vals = [float(c.pick_rate) for c in telemetry_members if c.pick_rate is not None]
        pick_rate = round(sum(pick_vals) / len(pick_vals), 2) if pick_vals else 0.5

        top4_pairs = [
            (max(float(c.pick_rate or 0.0), 0.1), float(c.top4_rate))
            for c in telemetry_members
            if c.top4_rate is not None
        ]
        top4_rate = (
            round(sum(w * t4 for w, t4 in top4_pairs) / sum(w for w, _ in top4_pairs), 2)
            if top4_pairs
            else None
        )
        src_list = ", ".join(dedupe_preserve_order(c.source for c in telemetry_members))
        stats_formula = (
            f"Weighted average across telemetry sources [{src_list}] with w_i = max(pick_rate_i, 0.1): "
            "win_rate = sum(w_i * win_rate_i)/sum(w_i), "
            "avg_placement = sum(w_i * avg_placement_i)/sum(w_i), "
            "pick_rate = mean(pick_rate_i)"
        )
    else:
        win_rate, top4_rate, avg_placement, pick_rate = tier_baselines.get(
            best_tier, tier_baselines["B"]
        )
        stats_formula = (
            f"tier-calibrated baseline from Patch {patch} telemetry "
            f"(median stats for Tier {best_tier})"
        )

    # Merge roster: preserve modal/representative comp size without inflating to 12+ champions
    freq: Counter[str] = Counter()
    itemized_set: set[str] = set()
    for comp in cluster:
        for cid in comp.champions:
            if cid in catalog.champions:
                freq[cid] += 1
        for cid, items in comp.core_items.items():
            if items and cid in catalog.champions:
                itemized_set.add(cid)

    if not freq:
        return None

    anchor_by_guide = min(cluster, key=lambda c: _SOURCE_PRIORITY_GUIDE.get(c.source, 9))
    anchor_by_stats = min(cluster, key=lambda c: _SOURCE_PRIORITY_STATS.get(c.source, 9))

    if len(cluster) == 1:
        champions = [cid for cid in cluster[0].champions if cid in catalog.champions]
    else:
        anchor_roster = set(anchor_by_stats.champions) | set(anchor_by_guide.champions)
        target_size = max(
            len(anchor_by_stats.champions),
            min(9, round(statistics.median(len(c.champions) for c in cluster))),
        )
        target_size = max(1, min(target_size, 9))
        ranked_units = sorted(
            freq.keys(),
            key=lambda cid: (
                -freq[cid],
                -(1 if cid in itemized_set else 0),
                -(1 if cid in anchor_roster else 0),
                -(catalog.champions[cid].cost if cid in catalog.champions else 0),
                cid,
            ),
        )
        champions = ranked_units[:target_size]

    champ_set = set(champions)

    # Merge core_items prioritizing telemetry BIS then curated guides
    core_items: dict[str, list[str]] = {}
    for comp in sorted(cluster, key=lambda c: _SOURCE_PRIORITY_STATS.get(c.source, 9)):
        for cid, items in comp.core_items.items():
            if cid in champ_set and items and cid not in core_items:
                core_items[cid] = dedupe_preserve_order(items)[:3]

    # Pick cleanest localized display name
    name_source = min(cluster, key=lambda c: _SOURCE_PRIORITY_NAME.get(c.source, 9))
    name = name_source.name.strip()

    # Merge augments, early game, level-up plan, positioning from best guide source
    augments_suggested = dedupe_preserve_order(
        aug
        for comp in sorted(cluster, key=lambda c: _SOURCE_PRIORITY_GUIDE.get(c.source, 9))
        for aug in comp.augments_suggested
    )[:8]

    guide_ordered = sorted(cluster, key=lambda c: _SOURCE_PRIORITY_GUIDE.get(c.source, 9))
    early_game = next((c.early_game for c in guide_ordered if c.early_game.strip()), "")
    early_champions = dedupe_preserve_order(
        cid
        for c in guide_ordered
        for cid in c.early_champions
        if cid in catalog.champions
    )[:6]
    level_up_plan: list[LevelStep] = next(
        (c.level_up_plan for c in guide_ordered if c.level_up_plan),
        [],
    )

    # Positioning from highest-priority guide source that provides valid slots
    positioning: dict[str, int] = {}
    used_cells: set[int] = set()
    for comp in guide_ordered:
        if not comp.positioning:
            continue
        candidate_pos = {
            cid: cell
            for cid, cell in comp.positioning.items()
            if cid in champ_set and 0 <= cell <= 27
        }
        if candidate_pos:
            for cid, cell in candidate_pos.items():
                if cell not in used_cells:
                    positioning[cid] = cell
                    used_cells.add(cell)
            break

    if len(positioning) < len(champions):
        fallback_pos = derive_positioning(champions, core_items, catalog)
        for cid in champions:
            if cid not in positioning:
                cell = fallback_pos.get(cid)
                if cell is not None and cell not in used_cells:
                    positioning[cid] = cell
                    used_cells.add(cell)
                else:
                    for open_cell in range(28):
                        if open_cell not in used_cells:
                            positioning[cid] = open_cell
                            used_cells.add(open_cell)
                            break

    sources_contributing = dedupe_preserve_order(
        c.source for c in sorted(cluster, key=lambda c: _SOURCE_PRIORITY_STATS.get(c.source, 9))
    )
    primary_source = sources_contributing[0]

    base_slug = slugify(name)
    comp_id = base_slug
    suffix = 2
    while comp_id in used_ids:
        comp_id = f"{base_slug}-{suffix}"
        suffix += 1
    used_ids.add(comp_id)

    traits = catalog.compute_traits(champions)

    return Comp(
        id=comp_id,
        name=name,
        tier=best_tier,
        win_rate=win_rate,
        top4_rate=top4_rate,
        avg_placement=avg_placement,
        pick_rate=pick_rate,
        champions=champions,
        core_items=core_items,
        traits=traits,
        augments_suggested=augments_suggested,
        early_game=early_game,
        early_champions=early_champions,
        level_up_plan=level_up_plan,
        positioning=positioning,
        team_planner_code=catalog.build_team_planner_code(champions),
        source=primary_source,
        sources_contributing=sources_contributing,
        stats_formula=stats_formula,
        patch=patch,
        fetched_at=fetched_at,
    )


def merge_adapter_results(results: list[AdapterResult], catalog: StaticCatalog) -> list[Comp]:
    """Deduplicate, aggregate, calibrate, and sort compositions from all adapters."""
    raw_comps: list[RawComp] = [
        comp
        for res in results
        if res.ok or res.comps
        for comp in res.comps
        if comp.champions
    ]
    if not raw_comps:
        return []

    tier_baselines = _build_tier_baselines(raw_comps)

    prepared: list[tuple[RawComp, set[str], str | None]] = [
        (comp, set(comp.champions), _primary_carry(comp, catalog))
        for comp in raw_comps
    ]
    prepared.sort(key=_raw_sort_key)

    clusters: list[tuple[list[RawComp], set[str], str | None, set[str]]] = []
    # Each cluster: (members, union_or_anchor_roster, anchor_primary_carry, sources_present)

    for comp, roster, carry in prepared:
        best_idx: int | None = None
        best_sim = 0.0
        for idx, (members, anchor_roster, anchor_carry, present_sources) in enumerate(clusters):
            if comp.source in present_sources:
                continue
            sim = _jaccard(roster, anchor_roster)
            same_carry = carry is not None and anchor_carry is not None and carry == anchor_carry
            threshold = 0.50 if same_carry else 0.60
            if sim >= threshold and sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx is not None:
            members, anchor_roster, anchor_carry, present_sources = clusters[best_idx]
            members.append(comp)
            present_sources.add(comp.source)
        else:
            clusters.append(([comp], roster, carry, {comp.source}))

    used_ids: set[str] = set()
    merged: list[Comp] = []
    for members, _, _, _ in clusters:
        comp_obj = _merge_cluster(members, catalog, tier_baselines, used_ids)
        if comp_obj is not None:
            merged.append(comp_obj)

    merged.sort(key=lambda c: (-c.win_rate, c.avg_placement, -c.pick_rate, c.name))
    return merged
