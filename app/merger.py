"""Multi-source TFT Set 19 comp deduplication, weighted aggregation, and tier calibration."""

from __future__ import annotations

from collections import Counter
import re
import statistics
from typing import Any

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
from app.schemas import Comp, CompTraitSummary, LevelStep
from app.static_data import (
    StaticCatalog,
    infer_trait_breakpoint_styles,
    norm_text,
    resolve_trait_style,
    sort_trait_summaries,
)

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

    comp_obj = Comp(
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
    return enrich_comp(comp_obj, catalog)


_PHYSICAL_ITEM_IDS: frozenset[str] = frozenset(
    {
        "DA_InfinityEdge",
        "DA_InfinityEdgeRadiant",
        "DA_Deathblade",
        "DA_DeathbladeRadiant",
        "DA_LastWhisper",
        "DA_LastWhisperRadiant",
        "DA_Bloodthirster",
        "DA_BloodthirsterRadiant",
        "DA_SteraksGage",
        "DA_SteraksGageRadiant",
        "DA_EdgeOfNight",
        "DA_EdgeOfNightRadiant",
        "DA_KrakensFury",
        "DA_KrakensFuryRadiant",
        "DA_RedBuff",
        "DA_RedBuffRadiant",
        "DA_Artifact_RapidFirecannon",
    }
)

_MAGIC_ITEM_IDS: frozenset[str] = frozenset(
    {
        "DA_RabadonsDeathcap",
        "DA_RabadonsDeathcapRadiant",
        "DA_JeweledGauntlet",
        "DA_JeweledGauntletRadiant",
        "DA_ArchangelsStaff",
        "DA_ArchangelsStaffRadiant",
        "DA_BlueBuff",
        "DA_BlueBuffRadiant",
        "DA_SpearOfShojin",
        "DA_SpearOfShojinRadiant",
        "DA_NashorsTooth",
        "DA_NashorsToothRadiant",
        "DA_Morellonomicon",
        "DA_MorellonomiconRadiant",
        "DA_VoidStaff",
        "DA_VoidStaffRadiant",
        "DA_IonicSpark",
        "DA_IonicSparkRadiant",
        "DA_AdaptiveHelm",
        "DA_AdaptiveHelmRadiant",
        "DA_Artifact_StatikkShiv",
    }
)

_HYBRID_OFFENSE_ITEM_IDS: frozenset[str] = frozenset(
    {
        "DA_GuinsoosRageblade",
        "DA_GuinsoosRagebladeRadiant",
        "DA_GiantSlayer",
        "DA_GiantSlayerRadiant",
        "DA_HandOfJustice",
        "DA_HandOfJusticeRadiant",
        "DA_StrikersFlail",
        "DA_StrikersFlailRadiant",
        "DA_TitansResolve",
        "DA_TitansResolveRadiant",
        "DA_HextechGunblade",
        "DA_HextechGunbladeRadiant",
    }
)

_SHRED_ITEM_IDS: frozenset[str] = frozenset(
    {
        "DA_IonicSpark",
        "DA_IonicSparkRadiant",
        "DA_VoidStaff",
        "DA_VoidStaffRadiant",
        "DA_Artifact_StatikkShiv",
    }
)

_SUNDER_ITEM_IDS: frozenset[str] = frozenset(
    {
        "DA_LastWhisper",
        "DA_LastWhisperRadiant",
        "DA_Evenshroud",
        "DA_EvenshroudRadiant",
    }
)

_WOUNDS_ITEM_IDS: frozenset[str] = frozenset(
    {
        "DA_SunfireCape",
        "DA_SunfireCape_Radiant",
        "DA_Morellonomicon",
        "DA_MorellonomiconRadiant",
        "DA_RedBuff",
        "DA_RedBuffRadiant",
    }
)

_SHRED_UNIT_IDS: frozenset[str] = frozenset(
    {"DA_Malzahar19", "DA_Leona19", "DA_Yuumi19", "DA_Wukong19"}
)
_SUNDER_UNIT_IDS: frozenset[str] = frozenset({"DA_Xayah19", "DA_Wukong19"})
_WOUNDS_UNIT_IDS: frozenset[str] = frozenset({"DA_Annie19"})
_BONUS_TRUE_DMG_UNIT_IDS: frozenset[str] = frozenset({"DA_Vayne19", "DA_LeeSin19", "DA_Thresh19"})

_GLOSSARY_LINE_RE = re.compile(
    r"(?:^|\n)\s*(?:Hiệu Ứng Bất Lợi|Cào Xé|Phân Tách|Thiêu Đốt|Vết Thương Sâu|Shred|Sunder|Burn|Wound)\s*:[^\n]*",
    flags=re.IGNORECASE,
)

_SHRED_DESC_RE = re.compile(
    r"cào xé|giảm\s+kháng\s+phép|đánh\s+cắp[^\n]*kháng\s+phép|\bshred(?:s|ding|ded)?\b|reduc(?:e|es|ing)[^\n]*magic\s+resist",
    flags=re.IGNORECASE,
)
_SUNDER_DESC_RE = re.compile(
    r"gây\s+phân\s+tách|phân\s+tách[^\n]*giáp|giảm[^\n]{0,16}giáp|đánh\s+cắp[^\n]*giáp|\bsunder(?:s|ing|ed)?\b|reduc(?:e|es|ing)[^\n]*armor",
    flags=re.IGNORECASE,
)
_WOUNDS_DESC_RE = re.compile(
    r"vết\s+thương\s+sâu|gây\s+vết\s+thương|giảm\s+hồi\s+máu|thiêu\s+đốt|\bwound(?:s|ing|ed)?\b|\bburn(?:s|ing|ed)?\b|reduc(?:e|es|ing)[^\n]*healing",
    flags=re.IGNORECASE,
)

_FRONT_STAGE_SLOTS: tuple[int, ...] = (3, 2, 4, 1, 5, 0, 6, 10, 9, 11, 8, 12, 7, 13)
_BACK_STAGE_SLOTS: tuple[int, ...] = (27, 21, 26, 22, 25, 23, 24, 20, 14, 19, 15, 18, 16, 17)


def _strip_glossary_lines(desc: str) -> str:
    if not desc:
        return ""
    return _GLOSSARY_LINE_RE.sub("", desc)


def _is_frontline_unit(champ: Any) -> bool:
    if champ is None:
        return True
    role_low = (getattr(champ, "role", "") or "").lower()
    rng = int(getattr(champ, "range", 1) or 1)
    if "tank" in role_low:
        return True
    return rng <= 2


def _is_tank_unit(champ: Any) -> bool:
    if champ is None:
        return False
    role_low = (getattr(champ, "role", "") or "").lower()
    rng = int(getattr(champ, "range", 1) or 1)
    return "tank" in role_low and rng <= 2


def _refresh_comp_traits(comp: Comp, catalog: Any) -> list[CompTraitSummary]:
    """Ensure comp.traits carries accurate canonical style, breakpoint_styles, and sorting."""
    native = catalog.compute_traits(comp.champions) if comp.champions else []
    native_by_id = {t.id: t for t in native}

    if not comp.traits:
        return native

    merged: dict[str, CompTraitSummary] = dict(native_by_id)
    for existing in comp.traits:
        trait = catalog.traits.get(existing.id)
        base = merged.get(existing.id)
        eff_count = max(existing.count, base.count if base is not None else 0)
        bps = list(trait.breakpoints) if trait is not None else list(existing.breakpoints)
        reached = [bp for bp in bps if eff_count >= bp]
        active_bp = reached[-1] if reached else None
        bp_styles = (
            dict(trait.breakpoint_styles)
            if (trait is not None and trait.breakpoint_styles)
            else (
                dict(existing.breakpoint_styles)
                if existing.breakpoint_styles
                else infer_trait_breakpoint_styles(bps, trait_id=existing.id)
            )
        )
        style = resolve_trait_style(trait, active_bp, breakpoint_styles=bp_styles, breakpoints=bps)
        merged[existing.id] = CompTraitSummary(
            id=existing.id,
            name=(trait.name if trait is not None else existing.name),
            count=eff_count,
            active_breakpoint=active_bp,
            breakpoints=bps,
            style=style,
            breakpoint_styles=bp_styles,
            icon_url=(trait.icon_url if trait is not None else existing.icon_url),
            online_icon_url=(trait.online_icon_url if trait is not None else existing.online_icon_url),
        )

    return sort_trait_summaries(list(merged.values()))


def _compute_damage_profile(
    comp: Comp,
    traits: list[CompTraitSummary],
    catalog: Any,
    hero_augment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute physical/magic/true percentage split summing to 100 plus ad/ap/hybrid tag."""
    p_sum = 0.0
    m_sum = 0.0
    t_sum = 0.0
    hero_cid = str(hero_augment.get("champion_id") or "") if isinstance(hero_augment, dict) else ""

    for cid in comp.champions:
        champ = catalog.champions.get(cid)
        if champ is None:
            continue
        items = comp.core_items.get(cid, [])
        is_hero_carry = bool(hero_cid and cid == hero_cid and getattr(champ, "hero_augment", None) is not None)
        is_tank = False if is_hero_carry else _is_tank_unit(champ)
        if not is_tank and items:
            weight = 3.5 + 0.8 * len(items)
        elif not is_tank:
            weight = 1.4 if champ.cost >= 4 else 0.9
        else:
            weight = 0.6 if items else 0.35

        if is_hero_carry:
            ha_obj = champ.hero_augment
            dmg_type = getattr(ha_obj, "damage_type", "magic") or "magic"
            skill_body = _strip_glossary_lines(getattr(ha_obj.skill, "desc", "") or "").lower()
        else:
            dmg_type = getattr(champ, "damage_type", "magic") or "magic"
            skill_body = _strip_glossary_lines(getattr(champ.skill, "desc", "") or "").lower()
        has_bonus_true = cid in _BONUS_TRUE_DMG_UNIT_IDS or (
            "sát thương chuẩn" in skill_body or "true damage" in skill_body
        )

        if dmg_type == "true":
            p_r, m_r, t_r = 0.15, 0.15, 0.70
        elif dmg_type == "physical":
            p_r, m_r, t_r = (0.72, 0.08, 0.20) if has_bonus_true else (0.88, 0.12, 0.0)
        elif dmg_type == "hybrid":
            p_r, m_r, t_r = (0.45, 0.45, 0.10) if has_bonus_true else (0.50, 0.50, 0.0)
        else:
            p_r, m_r, t_r = (0.08, 0.72, 0.20) if has_bonus_true else (0.12, 0.88, 0.0)

        p_sum += weight * p_r
        m_sum += weight * m_r
        t_sum += weight * t_r

        for raw_iid in items:
            item_obj = catalog.resolve_item(raw_iid)
            iid = item_obj.id if item_obj is not None else raw_iid
            if iid in _PHYSICAL_ITEM_IDS:
                p_sum += 0.95
            elif iid in _MAGIC_ITEM_IDS:
                m_sum += 0.95
            elif iid in _HYBRID_OFFENSE_ITEM_IDS:
                if dmg_type == "physical":
                    p_sum += 0.70
                    m_sum += 0.25
                elif dmg_type == "magic":
                    p_sum += 0.25
                    m_sum += 0.70
                else:
                    p_sum += 0.48
                    m_sum += 0.48

    for tr in traits:
        if tr.id == "DA_TrueDamage19" and tr.active_breakpoint is not None:
            factor = 0.25 if tr.active_breakpoint >= 5 else 0.16
            t_sum += factor * max(1.0, p_sum + m_sum)

    total = p_sum + m_sum + t_sum
    if total <= 0:
        return {"physical": 50, "magic": 50, "true": 0, "tag": "hybrid"}

    phys_pct = int(round(100.0 * p_sum / total))
    true_pct = int(round(100.0 * t_sum / total))
    if phys_pct + true_pct > 100:
        true_pct = max(0, 100 - phys_pct)
    magic_pct = 100 - phys_pct - true_pct
    if magic_pct < 0:
        magic_pct = 0
        phys_pct = max(0, 100 - true_pct)

    if phys_pct >= 60:
        tag = "ad"
    elif magic_pct >= 60:
        tag = "ap"
    else:
        tag = "hybrid"

    return {
        "physical": phys_pct,
        "magic": magic_pct,
        "true": true_pct,
        "tag": tag,
    }


def _infer_playstyle(comp: Comp, catalog: Any) -> str:
    """Classify comp into Fast 8, Fast 9, Reroll Lv5/6/7, or Tempo."""
    notes_text = " ".join(
        [
            comp.name,
            comp.early_game,
            *[f"{s.level} {s.stage} {s.gold_plan} {s.notes}" for s in comp.level_up_plan],
        ]
    )
    low = norm_text(notes_text)

    if "fast 9" in low or "len thang cap 9" in low or "cap 9 hoan thien khung 5 vang" in low:
        return "Fast 9"
    if "reroll" in low or "slow roll" in low:
        if any(k in low for k in ("cap 5", "lv5", "lv 5", "lv.5", "1 vang", "1-cost")):
            return "Reroll Lv5"
        if any(k in low for k in ("cap 6", "lv6", "lv 6", "lv.6", "2 vang", "2-cost")):
            return "Reroll Lv6"
        if any(k in low for k in ("cap 7", "lv7", "lv 7", "lv.7", "3 vang", "3-cost")):
            return "Reroll Lv7"
    if "fast 8" in low:
        return "Fast 8"

    carry_costs = [
        catalog.champions[cid].cost
        for cid, items in comp.core_items.items()
        if items and cid in catalog.champions and not _is_tank_unit(catalog.champions[cid])
    ]
    if not carry_costs:
        carry_costs = [
            catalog.champions[cid].cost
            for cid, items in comp.core_items.items()
            if items and cid in catalog.champions
        ]
    if not carry_costs:
        carry_costs = [
            catalog.champions[cid].cost
            for cid in comp.champions
            if cid in catalog.champions
        ]
    if not carry_costs:
        return "Fast 8"

    avg_cost = sum(carry_costs) / len(carry_costs)
    max_cost = max(carry_costs)
    five_cost_carries = sum(1 for c in carry_costs if c >= 5)
    five_cost_board = sum(
        1 for cid in comp.champions if cid in catalog.champions and catalog.champions[cid].cost >= 5
    )

    if avg_cost <= 1.6 and max_cost <= 2:
        return "Reroll Lv5"
    if avg_cost <= 2.4 and max_cost <= 3:
        return "Reroll Lv6"
    if avg_cost <= 3.3 and max_cost <= 3:
        return "Reroll Lv7"
    if five_cost_carries >= 2 or avg_cost >= 4.5 or five_cost_board >= 3:
        return "Fast 9"
    if max_cost >= 4:
        return "Fast 8"
    return "Tempo"


def _infer_difficulty(comp: Comp, playstyle: str, catalog: Any) -> str:
    """Rate comp piloting difficulty (Dễ, Trung bình, Khó)."""
    champs = [catalog.champions[cid] for cid in comp.champions if cid in catalog.champions]
    five_cost_cnt = sum(1 for c in champs if c.cost >= 5)
    unlock_cnt = sum(1 for c in champs if c.is_unlockable)
    early_set = set(comp.early_champions)
    final_set = set(comp.champions)
    overlap = len(early_set & final_set)

    score = 0
    if playstyle == "Fast 9":
        score += 2
    if five_cost_cnt >= 2:
        score += 1
    if unlock_cnt >= 2:
        score += 1
    if playstyle in ("Fast 8", "Tempo") and early_set and overlap <= 1:
        score += 1
    if playstyle in ("Reroll Lv5", "Reroll Lv6") and unlock_cnt == 0 and five_cost_cnt == 0:
        score -= 1

    if score >= 3:
        return "Khó"
    if score <= 0:
        return "Dễ"
    return "Trung bình"


def _compute_star_targets(comp: Comp, playstyle: str, catalog: Any) -> list[str]:
    """Identify 3-star priority champion IDs within the composition."""
    candidates: list[tuple[int, int, int, str]] = []
    if playstyle == "Reroll Lv5":
        max_target_cost = 2
        limit = 4
    elif playstyle == "Reroll Lv6":
        max_target_cost = 3
        limit = 3
    elif playstyle == "Reroll Lv7":
        max_target_cost = 3
        limit = 3
    else:
        max_target_cost = 3
        limit = 2

    is_reroll = playstyle.startswith("Reroll")
    for idx, cid in enumerate(comp.champions):
        champ = catalog.champions.get(cid)
        if champ is None or champ.cost > max_target_cost:
            continue
        item_cnt = len(comp.core_items.get(cid, []))
        if not is_reroll and item_cnt < 2:
            continue
        if playstyle == "Reroll Lv5" and champ.cost == 2 and item_cnt == 0:
            continue
        if playstyle == "Reroll Lv6" and champ.cost == 1 and item_cnt == 0:
            continue
        if playstyle == "Reroll Lv6" and champ.cost == 3 and item_cnt < 2:
            continue
        if playstyle == "Reroll Lv7" and champ.cost < 3 and item_cnt < 2:
            continue
        # Rank itemized carries highest, then matching reroll cost tier
        target_cost = 1 if playstyle == "Reroll Lv5" else (2 if playstyle == "Reroll Lv6" else 3)
        cost_dist = abs(champ.cost - target_cost)
        candidates.append((0 if item_cnt > 0 else 1, -item_cnt, cost_dist, idx, cid))

    candidates.sort()
    return dedupe_preserve_order(entry[-1] for entry in candidates)[:limit]


def _compute_comp_star_levels(
    comp: Comp,
    playstyle: str,
    star_targets: list[str],
    catalog: Any,
) -> dict[str, int]:
    """Compute realistic target star level (1, 2, or 3) for every champion in a composition."""
    star_set = set(star_targets)
    ps_low = (playstyle or "").lower()
    is_fast9 = "fast 9" in ps_low or "fast 10" in ps_low or len(comp.champions) >= 9
    levels: dict[str, int] = {}
    for cid in comp.champions:
        champ = catalog.champions.get(cid)
        cost = champ.cost if champ is not None else 1
        item_cnt = len(comp.core_items.get(cid, []))
        if cid in star_set:
            levels[cid] = 3
        elif cost >= 5:
            # 5-cost & 7-cost carries/tanks or Fast 9 cap units aim for 2★; unitemized splash 5-cost on Lv7-8 sits at 1★
            levels[cid] = 2 if (item_cnt >= 1 or is_fast9) else 1
        else:
            levels[cid] = 2
    return levels


def _build_stage_board(
    unit_ids: list[str],
    core_items: dict[str, list[str]],
    catalog: Any,
    anchor_positioning: dict[str, int] | None = None,
) -> dict[str, int]:
    """Place stage-board units on valid 0..27 hexes with frontline in rows 0-1 and ranged in rows 2-3."""
    clean_ids = dedupe_preserve_order(cid for cid in unit_ids if cid in catalog.champions)
    if not clean_ids:
        return {}

    anchor = anchor_positioning or {}
    front_units: list[tuple[int, int, str]] = []
    back_units: list[tuple[int, int, str]] = []
    for cid in clean_ids:
        champ = catalog.champions[cid]
        item_cnt = len(core_items.get(cid, []))
        if _is_frontline_unit(champ):
            front_units.append((-item_cnt, -champ.cost, cid))
        else:
            back_units.append((-item_cnt, -champ.cost, cid))

    front_units.sort()
    back_units.sort()

    board: dict[str, int] = {}
    used: set[int] = set()

    def _assign(cid: str, is_front: bool) -> None:
        preferred = _FRONT_STAGE_SLOTS if is_front else _BACK_STAGE_SLOTS
        fallback = _BACK_STAGE_SLOTS if is_front else _FRONT_STAGE_SLOTS
        anchored_cell = anchor.get(cid)
        if anchored_cell is not None and 0 <= anchored_cell <= 27 and anchored_cell not in used:
            in_zone = (anchored_cell <= 13) if is_front else (anchored_cell >= 14)
            if in_zone:
                board[cid] = anchored_cell
                used.add(anchored_cell)
                return
        for cell in preferred:
            if cell not in used:
                board[cid] = cell
                used.add(cell)
                return
        for cell in fallback:
            if cell not in used:
                board[cid] = cell
                used.add(cell)
                return

    for _, _, cid in front_units:
        _assign(cid, is_front=True)
    for _, _, cid in back_units:
        _assign(cid, is_front=False)
    return board


def _build_early_and_mid_boards(comp: Comp, catalog: Any) -> tuple[dict[str, int], dict[str, int]]:
    """Generate non-overlapping Stage 2 (Lv4-5) and Stage 3-2/4-1 (Lv6-7) hex boards."""
    valid_early = dedupe_preserve_order(cid for cid in comp.early_champions if cid in catalog.champions)
    valid_final = dedupe_preserve_order(cid for cid in comp.champions if cid in catalog.champions)

    # Early board (Lv4-5): prioritize early_champions, top up from cheapest comp units to 4-5 slots
    early_pool = list(valid_early[:5])
    if len(early_pool) < 4:
        cheapest_final = sorted(
            [cid for cid in valid_final if cid not in early_pool],
            key=lambda cid: (catalog.champions[cid].cost, -len(comp.core_items.get(cid, [])), cid),
        )
        target_early = min(4, len(early_pool) + len(cheapest_final))
        early_pool.extend(cheapest_final[: max(0, target_early - len(early_pool))])
    early_pool = early_pool[:5]

    # Ensure early board has at least one frontline unit when possible
    if early_pool and not any(_is_frontline_unit(catalog.champions[c]) for c in early_pool):
        front_cands = sorted(
            [cid for cid in valid_final if cid not in early_pool and _is_frontline_unit(catalog.champions[cid])],
            key=lambda cid: (catalog.champions[cid].cost, cid),
        )
        if front_cands:
            if len(early_pool) >= 5:
                early_pool[-1] = front_cands[0]
            else:
                early_pool.append(front_cands[0])

    # Mid board (Lv6-7): shared early+final -> cost <= 4 core/final -> remaining early bridge -> final
    early_set = set(early_pool)
    mid_target = min(7, max(6, len(valid_final) - 1)) if len(valid_final) >= 6 else len(valid_final)
    mid_ranked = sorted(
        valid_final,
        key=lambda cid: (
            0 if catalog.champions[cid].cost <= 4 else 1,
            0 if cid in early_set else 1,
            0 if comp.core_items.get(cid) else 1,
            catalog.champions[cid].cost,
            cid,
        ),
    )
    mid_pool: list[str] = [cid for cid in mid_ranked if catalog.champions[cid].cost <= 4][:mid_target]
    if len(mid_pool) < mid_target:
        for cid in early_pool:
            if cid not in mid_pool:
                mid_pool.append(cid)
            if len(mid_pool) >= mid_target:
                break
    if len(mid_pool) < mid_target:
        for cid in mid_ranked:
            if cid not in mid_pool:
                mid_pool.append(cid)
            if len(mid_pool) >= mid_target:
                break
    mid_pool = mid_pool[:7]

    early_board = _build_stage_board(early_pool, comp.core_items, catalog, anchor_positioning=None)
    mid_board = _build_stage_board(mid_pool, comp.core_items, catalog, anchor_positioning=comp.positioning)
    return early_board, mid_board


def _build_item_holders(
    comp: Comp,
    early_board: dict[str, int],
    playstyle: str,
    catalog: Any,
) -> list[dict[str, Any]]:
    """Map early-game item holders to final itemized carries and main tank."""
    itemized_targets: list[tuple[int, int, int, str, list[str]]] = []
    for cid, raw_items in comp.core_items.items():
        if not raw_items or cid not in catalog.champions:
            continue
        champ = catalog.champions[cid]
        is_tank = _is_tank_unit(champ)
        itemized_targets.append((1 if is_tank else 0, -len(raw_items), -champ.cost, cid, list(raw_items)[:3]))
    itemized_targets.sort()

    early_candidates = dedupe_preserve_order(
        [*early_board.keys(), *[cid for cid in comp.early_champions if cid in catalog.champions]]
    )
    if not early_candidates:
        early_candidates = sorted(
            [cid for cid in comp.champions if cid in catalog.champions],
            key=lambda cid: (catalog.champions[cid].cost, cid),
        )[:4]

    holders: list[dict[str, Any]] = []
    used_early: set[str] = set()
    roll_level = "9" if playstyle == "Fast 9" else ("7" if playstyle == "Reroll Lv7" else "8")

    for _, _, _, target_id, items in itemized_targets[:3]:
        target_champ = catalog.champions[target_id]
        target_front = _is_frontline_unit(target_champ)
        target_dmg = getattr(target_champ, "damage_type", "magic")
        target_traits = set(target_champ.traits)

        if target_id in early_candidates and target_champ.cost <= 3:
            holders.append(
                {
                    "early_champ": target_id,
                    "target_carry": target_id,
                    "items": items,
                    "note": f"Ghép trực tiếp cho {target_champ.name} từ Stage 2 và giữ xuyên suốt trận.",
                }
            )
            used_early.add(target_id)
            continue

        best_early: str | None = None
        best_score = -999
        for cand_id in early_candidates:
            cand = catalog.champions.get(cand_id)
            if cand is None:
                continue
            sc = 0
            if cand_id == target_id:
                sc += 6 if cand.cost <= 3 else -2
            if cand.cost <= target_champ.cost:
                sc += 4
            else:
                sc -= 6
            if _is_frontline_unit(cand) == target_front:
                sc += 5
            if (getattr(cand, "damage_type", "magic") == target_dmg) and not target_front:
                sc += 4
            if set(cand.traits) & target_traits:
                sc += 2
            if cand_id in used_early:
                sc -= 4
            if sc > best_score:
                best_score = sc
                best_early = cand_id

        if best_early is None:
            continue
        used_early.add(best_early)
        early_champ = catalog.champions[best_early]
        if best_early == target_id:
            note = f"Ưu tiên ghép sớm bộ đồ chuẩn ngay khi có {target_champ.name}."
        else:
            role_txt = "đồ chống chịu" if _is_tank_unit(target_champ) else (
                "đồ STVL" if target_dmg == "physical" else "đồ SMPT"
            )
            note = (
                f"{early_champ.name} cầm tạm {role_txt} giữ máu, "
                f"bán chuyển sang {target_champ.name} khi roll cấp {roll_level}."
            )
        holders.append(
            {
                "early_champ": best_early,
                "target_carry": target_id,
                "items": items,
                "note": note,
            }
        )

    return holders


def _compute_carousel_priority(comp: Comp, catalog: Any) -> list[str]:
    """Derive ordered component item IDs from core items' recipes (weighted toward carries)."""
    weights: dict[str, float] = {}
    for cid, items in comp.core_items.items():
        champ = catalog.champions.get(cid)
        slot_weight = 1.0 if _is_tank_unit(champ) else 2.0
        for raw_iid in items:
            item_obj = catalog.resolve_item(raw_iid)
            if item_obj is None:
                continue
            if item_obj.category == "component":
                weights[item_obj.id] = weights.get(item_obj.id, 0.0) + slot_weight
                continue
            for comp_ref in item_obj.components:
                comp_obj = catalog.resolve_item(comp_ref)
                comp_id = comp_obj.id if comp_obj is not None else comp_ref
                if comp_id in catalog.items:
                    weights[comp_id] = weights.get(comp_id, 0.0) + slot_weight

    ranked = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))
    return [cid for cid, _ in ranked[:5]]


def _compute_augment_priority(comp: Comp, playstyle: str) -> list[str]:
    """Return 3-pillar augment priority order from Kinh Tế, Trang Bị, Chiến Đấu."""
    total_core_items = sum(len(v) for v in comp.core_items.values())
    if playstyle == "Fast 9":
        return ["Kinh Tế", "Trang Bị", "Chiến Đấu"]
    if playstyle in ("Reroll Lv5", "Reroll Lv6"):
        return ["Kinh Tế", "Chiến Đấu", "Trang Bị"]
    if playstyle == "Reroll Lv7":
        return ["Kinh Tế", "Trang Bị", "Chiến Đấu"]
    if playstyle == "Fast 8":
        if total_core_items >= 9:
            return ["Trang Bị", "Kinh Tế", "Chiến Đấu"]
        return ["Kinh Tế", "Chiến Đấu", "Trang Bị"]
    return ["Chiến Đấu", "Trang Bị", "Kinh Tế"]


def _compute_utility_coverage(comp: Comp, catalog: Any) -> dict[str, Any]:
    """Detect Shred (Giảm Kháng Phép), Sunder (Giảm Giáp), and Wounds (Giảm Hồi Máu) sources."""
    shred_sources: list[str] = []
    sunder_sources: list[str] = []
    wounds_sources: list[str] = []

    def _add_unique(bucket: list[str], label: str) -> None:
        if label and label not in bucket:
            bucket.append(label)

    # 1. Core items
    for cid, raw_items in comp.core_items.items():
        champ = catalog.champions.get(cid)
        holder_name = champ.name if champ is not None else cid
        for raw_iid in raw_items:
            item_obj = catalog.resolve_item(raw_iid)
            iid = item_obj.id if item_obj is not None else raw_iid
            item_label = f"{item_obj.name} ({holder_name})" if item_obj is not None else f"{raw_iid} ({holder_name})"
            item_desc = _strip_glossary_lines(item_obj.desc if item_obj is not None else "")

            if iid in _SHRED_ITEM_IDS or (item_desc and _SHRED_DESC_RE.search(item_desc)):
                _add_unique(shred_sources, item_label)
            if iid in _SUNDER_ITEM_IDS or (item_desc and _SUNDER_DESC_RE.search(item_desc)):
                _add_unique(sunder_sources, item_label)
            if iid in _WOUNDS_ITEM_IDS or (item_desc and _WOUNDS_DESC_RE.search(item_desc)):
                _add_unique(wounds_sources, item_label)

    # 2. Champion abilities (excluding glossary lines to avoid false positives like Vladimir)
    for cid in comp.champions:
        champ = catalog.champions.get(cid)
        if champ is None:
            continue
        skill_body = _strip_glossary_lines(getattr(champ.skill, "desc", "") or "")
        unit_label = f"{champ.name} (Kỹ năng)"
        if cid in _SHRED_UNIT_IDS or (skill_body and _SHRED_DESC_RE.search(skill_body)):
            _add_unique(shred_sources, unit_label)
        if cid in _SUNDER_UNIT_IDS or (
            skill_body and cid != "DA_Lux19" and _SUNDER_DESC_RE.search(skill_body)
        ):
            _add_unique(sunder_sources, unit_label)
        if cid in _WOUNDS_UNIT_IDS or (skill_body and _WOUNDS_DESC_RE.search(skill_body)):
            _add_unique(wounds_sources, unit_label)

    return {
        "shred": bool(shred_sources),
        "sunder": bool(sunder_sources),
        "wounds": bool(wounds_sources),
        "shred_sources": shred_sources,
        "sunder_sources": sunder_sources,
        "wounds_sources": wounds_sources,
    }


def _match_kb_archetype(comp: Comp, traits: list[CompTraitSummary]) -> dict[str, Any] | None:
    """Match a composition against Set 19 Knowledge Base archetypes."""
    from app.knowledge_base import COMP_ARCHETYPES_RAW

    champ_set = set(comp.champions)
    trait_set = {t.id for t in traits if t.active_breakpoint is not None}
    name_norm = norm_text(comp.name)

    best_arch: dict[str, Any] | None = None
    best_score = 0
    for arch in COMP_ARCHETYPES_RAW:
        sc = 0
        key_champs = set(arch.get("key_champion_ids") or [])
        key_traits = set(arch.get("key_trait_ids") or [])
        sc += 2 * len(champ_set & key_champs)
        sc += 3 * len(trait_set & key_traits)
        if any(kw in name_norm for kw in (arch.get("keywords") or [])):
            sc += 3
        if sc > best_score:
            best_score = sc
            best_arch = arch
    return best_arch if best_score >= 4 else None


_TANK_OR_UTIL_ITEM_IDS: frozenset[str] = frozenset(
    {
        "DA_GargoyleStoneplate",
        "DA_Crownguard",
        "DA_SpiritVisage",
        "DA_WarmogsArmor",
        "DA_SunfireCape",
        "DA_SunfireCape_Radiant",
        "DA_ProtectorsVow",
        "DA_Evenshroud",
        "DA_SteadfastHeart",
        "DA_BrambleVest",
        "DA_DragonsClaw",
        "DA_IonicSpark",
        "DA_AdaptiveHelm",
        "DA_ThiefsGloves",
        "DA_ThiefsGlovesRadiant",
    }
)


def _detect_comp_hero_augment(
    comp: Comp,
    catalog: Any,
    star_targets: list[str],
) -> dict[str, Any] | None:
    """Detect if a comp genuinely requires a Set 19 champion's Hero Augment (zero false positives)."""
    champions_map = getattr(catalog, "champions", None) or {}
    if not champions_map:
        return None

    name_norm = norm_text(comp.name or "")
    aug_norm_pos: dict[str, int] = {}
    aug_id_pos: dict[str, int] = {}
    resolver = getattr(catalog, "resolve_augment_obj", None)
    for idx, raw_aug in enumerate(comp.augments_suggested or []):
        if not raw_aug:
            continue
        rn = norm_text(str(raw_aug))
        if rn and rn not in aug_norm_pos:
            aug_norm_pos[rn] = idx
        if callable(resolver):
            resolved = resolver(str(raw_aug))
            if resolved is not None:
                if resolved.id not in aug_id_pos:
                    aug_id_pos[resolved.id] = idx
                for variant in (resolved.name_vi or resolved.name, resolved.name_en or ""):
                    vn = norm_text(variant)
                    if vn and vn not in aug_norm_pos:
                        aug_norm_pos[vn] = idx

    star_target_set = set(star_targets)
    existing_stars = comp.star_levels or {}

    best: tuple[int, dict[str, Any]] | None = None
    for cid in comp.champions:
        champ = champions_map.get(cid)
        ha = getattr(champ, "hero_augment", None) if champ is not None else None
        if champ is None or ha is None:
            continue

        ha_id = ha.augment_id
        ha_vi_norm = norm_text(ha.name_vi or ha.name or "")
        ha_en_norm = norm_text(ha.name_en or "")
        champ_vi_norm = norm_text(champ.name_vi or champ.name or "")
        champ_en_norm = norm_text(champ.name_en or "")

        # 1. Explicit Hero Augment already in comp.augments_suggested (track rank index)
        explicit_positions = [
            pos
            for pos in (
                aug_id_pos.get(ha_id),
                aug_norm_pos.get(ha_vi_norm) if ha_vi_norm else None,
                aug_norm_pos.get(ha_en_norm) if ha_en_norm else None,
            )
            if pos is not None
        ]
        explicit_aug_idx = min(explicit_positions) if explicit_positions else None

        # 2. Comp title literally names the Hero Augment (e.g. "Lifeguard on Duty", "He's Electric Kennen")
        title_names_aug = bool(
            (ha_vi_norm and len(ha_vi_norm) >= 5 and ha_vi_norm in name_norm)
            or (ha_en_norm and len(ha_en_norm) >= 5 and ha_en_norm in name_norm)
        )

        # 3. Comp headline explicitly names this Hero Augment champion AND builds them as a 3-star damage carry
        title_names_champ = bool(
            (champ_vi_norm and re.search(rf"\b{re.escape(champ_vi_norm)}\b", name_norm))
            or (champ_en_norm and re.search(rf"\b{re.escape(champ_en_norm)}\b", name_norm))
        )
        raw_items = list((comp.core_items or {}).get(cid) or [])
        dmg_item_count = 0
        for raw_iid in raw_items:
            it_obj = catalog.resolve_item(raw_iid) if hasattr(catalog, "resolve_item") else None
            canon_iid = it_obj.id if it_obj is not None else str(raw_iid)
            cat = getattr(it_obj, "category", "") if it_obj is not None else ""
            if canon_iid in _TANK_OR_UTIL_ITEM_IDS or cat in ("component", "emblem"):
                continue
            if "component" in canon_iid.lower() or "emblem" in canon_iid.lower():
                continue
            dmg_item_count += 1
        is_3star_carry = (cid in star_target_set or existing_stars.get(cid, 0) >= 3) and dmg_item_count >= 2

        # Only accept an explicit Hero Augment suggestion when it is genuinely central to the comp
        # (top-2 augment suggestion, or paired with carry items on that champion, or named in the title).
        has_explicit_aug = explicit_aug_idx is not None and (
            explicit_aug_idx <= 1 or dmg_item_count >= 2 or title_names_champ or title_names_aug
        )

        score = 0
        if has_explicit_aug:
            score += 100
        if title_names_aug:
            score += 80
        if title_names_champ and is_3star_carry:
            score += 60
        if score <= 0:
            continue
        if is_3star_carry:
            score += 15
        if title_names_champ:
            score += 10

        payload = {
            "augment_id": ha.augment_id,
            "augment_name": ha.name_vi or ha.name,
            "augment_name_en": ha.name_en or ha.name,
            "tier": ha.tier or "Silver",
            "icon_url": ha.icon_url,
            "online_icon_url": ha.online_icon_url,
            "desc_vi": ha.desc_vi or ha.desc,
            "desc_rich": ha.desc_rich,
            "champion_id": champ.id,
            "champion_name": champ.name_vi or champ.name,
            "champion_icon_url": champ.icon_url,
            "champion_online_icon_url": champ.online_icon_url,
            "skill_name": ha.skill.name,
            "skill_icon_url": ha.skill.icon_url,
            "skill_online_icon_url": ha.skill.online_icon_url,
            "role": ha.role,
            "role_vi": ha.role_vi,
            "damage_type": ha.damage_type,
            "range": ha.range,
        }
        if best is None or score > best[0]:
            best = (score, payload)

    return best[1] if best is not None else None


def _build_when_to_play(
    comp: Comp,
    traits: list[CompTraitSummary],
    playstyle: str,
    star_targets: list[str],
    carousel_priority: list[str],
    early_board: dict[str, int],
    catalog: Any,
    hero_augment: dict[str, Any] | None = None,
) -> list[str]:
    """Synthesize 3-4 crisp Vietnamese win conditions from comp data and Set 19 KB."""
    bullets: list[str] = []

    if isinstance(hero_augment, dict) and hero_augment.get("augment_name"):
        tier_raw = str(hero_augment.get("tier") or "Silver").lower()
        tier_vi = "Vàng" if "gold" in tier_raw else ("Kim Cương" if "prism" in tier_raw else "Bạc")
        bullets.append(
            f"Bắt buộc có Lõi Anh Hùng {hero_augment['augment_name']} ({tier_vi}) ở vòng 2-1 để biến {hero_augment['champion_name']} thành {hero_augment.get('role_vi') or 'chủ lực'} 3★."
        )
    else:
        arch = _match_kb_archetype(comp, traits)
        if arch and arch.get("win_condition"):
            bullets.append(str(arch["win_condition"]).strip())

    # Primary carry + component opener bullet
    primary_carry_name = ""
    if isinstance(hero_augment, dict) and hero_augment.get("champion_name"):
        primary_carry_name = str(hero_augment["champion_name"])
    else:
        for cid, items in comp.core_items.items():
            if items and cid in catalog.champions and not _is_tank_unit(catalog.champions[cid]):
                primary_carry_name = catalog.champions[cid].name
                break
    if not primary_carry_name and comp.champions:
        c0 = catalog.champions.get(comp.champions[0])
        primary_carry_name = c0.name if c0 is not None else ""

    comp_names = [
        catalog.items[iid].name for iid in carousel_priority[:2] if iid in catalog.items
    ]
    if comp_names and primary_carry_name:
        bullets.append(
            f"Ra sớm mảnh {' + '.join(comp_names)} để ghép đồ chuẩn cho {primary_carry_name}."
        )
    elif comp_names:
        bullets.append(f"Mở vòng đầu có sẵn mảnh {' + '.join(comp_names)} giúp chốt đồ chủ lực mượt.")

    # Playstyle / tempo bullet
    if playstyle.startswith("Reroll") and star_targets:
        target_names = [
            catalog.champions[cid].name for cid in star_targets[:2] if cid in catalog.champions
        ]
        if target_names:
            bullets.append(
                f"Ra nhiều bản sao {' / '.join(target_names)} sớm ở Stage 2 và ít nhà tranh bài trong lobby."
            )
    elif playstyle == "Fast 9":
        bullets.append(
            "Giữ chuỗi thắng dài hoặc sở hữu Lõi Kinh Tế mạnh để đẩy thẳng cấp 9 xoay khung 5 vàng."
        )
    else:
        early_names = [
            catalog.champions[cid].name for cid in list(early_board.keys())[:3] if cid in catalog.champions
        ]
        if early_names:
            bullets.append(
                f"Có khung giữ máu tốt ({', '.join(early_names)}) và kinh tế ổn định để xả vàng cấp 8 tại 4-2."
            )
        else:
            bullets.append("Giữ kinh tế ổn định lên cấp 8 tại 4-2 tìm chủ lực 4 vàng 2★ và dàn chống chịu.")

    # Augment / unlock / synergy bullet
    if comp.augments_suggested:
        augs = [catalog.resolve_augment(a) or a for a in comp.augments_suggested[:2]]
        bullets.append(f"Gặp lõi nâng cấp cộng hưởng như {' hoặc '.join(augs)}.")
    else:
        unlocks = [
            catalog.champions[cid].name
            for cid in comp.champions
            if cid in catalog.champions and catalog.champions[cid].is_unlockable
        ]
        if unlocks:
            bullets.append(f"Có điều kiện mở khóa sớm {', '.join(unlocks[:2])} để chạm trần sức mạnh cuối trận.")

    deduped = dedupe_preserve_order(b for b in bullets if b)
    if len(deduped) < 3:
        top_traits = [t.name for t in traits if t.active_breakpoint is not None][:2]
        if top_traits:
            deduped.append(
                f"Kích sớm khung {' + '.join(top_traits)} hoặc nhận được Ấn liên quan để mở mốc cao."
            )
    if len(deduped) < 3 and primary_carry_name:
        deduped.append(
            f"Chốt đồ sớm cho {primary_carry_name} kết hợp dàn chống chịu 2★ để bảo toàn máu."
        )
    return dedupe_preserve_order(deduped)[:4]


_TRAIT_AUGMENT_FALLBACKS: dict[str, tuple[str, ...]] = {
    "DA_KDA19": ("DA_19_KDACrown", "DA_KDA19_StarPower", "DA_19_KDACirclet"),
    "DA_Pentakill19": ("DA_19_PentakillCrown", "DA_Pentakill19_GatheringStorm", "DA_19_PentakillCirclet"),
    "DA_IonicSpark19": (
        "DA_19_IonicSparkCrown",
        "DA_IonicSpark19_ForeverBurningBrighter",
        "DA_IonicSpark19_OurHeartsAligned",
        "DA_19_IonicSparkCirclet",
    ),
    "DA_Heartsteel19": ("DA_19_HeartsteelCrown", "DA_Augment19_Heartsteel_BigSolo", "DA_19_HeartsteelCirclet"),
    "DA_OceanSong19": ("DA_19_OceanSongCrown", "DA_Oceansong19_EconAugment", "DA_19_OceanSongCirclet"),
    "DA_Choreographer19": ("DA_19_ChoreographerCrown", "DA_Choreographer19_DanceParty", "DA_19_ChoreographerCirclet"),
    "DA_Virtuosos19": ("DA_19_VirtuososCrown", "DA_Classical19_CombatAugment", "DA_19_VirtuososCirclet"),
    "DA_DemonVision19": ("DA_19_DemonVisionCrown", "DA_DemonVision19_RockAllNite", "DA_19_DemonVisionCirclet"),
    "DA_TrueDamage19": ("DA_19_TrueDamageCrown", "DA_TrueDamage19_PainIntoPassion", "DA_19_TrueDamageCirclet"),
    "DA_Arcanist19": ("DA_19_ArcanistCrown", "DA_19_ArcanistCirclet", "DA_Staffsmith"),
    "DA_Mosher19": ("DA_19_MosherCrown", "DA_19_MosherCirclet", "DA_Swordsmith"),
    "DA_Renegade19": ("DA_19_RenegadeCrown", "DA_Renegade19_HighRolling", "DA_19_RenegadeCirclet"),
    "DA_Swiftstriker19": (
        "DA_19_SwiftstrikerCrown",
        "DA_Swiftstriker19_DeathByAThousandCuts",
        "DA_19_SwiftstrikerCirclet",
    ),
    "DA_Hitmaker19": ("DA_19_HitmakerCrown", "DA_19_HitmakerCirclet", "DA_MarksmanApprentice"),
    "DA_Illbeats19": ("DA_19_IllBeatsCrown", "DA_19_IllBeatsCirclet"),
    "DA_Jazz19": ("DA_19_JazzCrown", "DA_Jazz19_DigOnThis", "DA_19_JazzCirclet"),
    "DA_Manager19": ("DA_Augment19_Manager_ManagementTrack", "DA_Augment19_Manager_StakeholderMeeting"),
    "DA_GlitterBomb19": ("DA_Glitterbomb19_RerollExe",),
    "DA_Heavenscale19": ("DA_Heavenscale19_TheImmortalJourney",),
    "DA_Bodyguard19": ("DA_BodyguardTraining", "DA_SoloPlate", "DA_BoxingLessons"),
    "DA_Juggernaut19": ("DA_SoloPlate", "DA_BodyguardTraining", "DA_BoxingLessons"),
    "DA_Frontman19": ("DA_SoloPlate", "DA_HealingOrbsII", "DA_Ascension"),
    "DA_Prodigy19": ("DA_WovenMagic", "DA_CasterApprentice", "DA_CyberneticUplink_Gold"),
    "DA_Trickshot19": ("DA_MarksmanApprentice", "DA_FocusedFire", "DA_Swordsmith"),
    "DA_EDM19": ("DA_PortableForge", "DA_WovenMagic", "DA_StatsOnStatsII"),
    "DA_RnB19": ("DA_CasterApprentice", "DA_WovenMagic", "DA_Staffsmith"),
}

_PLAYSTYLE_AUGMENT_FALLBACKS: dict[str, tuple[str, ...]] = {
    "Fast 9": ("DA_HedgeFund", "DA_PatientStudy", "DA_Epoch", "DA_InvestedPlus", "DA_AllThatShimmers"),
    "Fast 8": ("DA_Epoch", "DA_PatientStudy", "DA_BigGrabBag", "DA_AllThatShimmers", "DA_InvestmentStrategyI"),
    "Reroll Lv5": ("DA_TradeSector", "DA_PrismaticTicket", "DA_EpicRolldown", "DA_PandorasBench", "DA_HeroicGrabBag"),
    "Reroll Lv6": ("DA_TradeSector", "DA_PrismaticTicket", "DA_EpicRolldown", "DA_HeroicGrabBag", "DA_PandorasBench"),
    "Reroll Lv7": ("DA_EpicRolldown", "DA_LegionOfThrees", "DA_TradeSector", "DA_PrismaticTicket", "DA_HeroicGrabBag"),
    "Tempo": ("DA_BigGrabBag", "DA_TradeSector", "DA_AllThatShimmers", "DA_BuriedTreasuresIII"),
}

_DAMAGE_AUGMENT_FALLBACKS: dict[str, tuple[str, ...]] = {
    "ad": (
        "DA_Swordsmith",
        "DA_SwordOverflow",
        "DA_CyberneticImplants_Gold",
        "DA_FocusedFire",
        "DA_JeweledLotus_I",
        "DA_GlassCannon_Gold",
        "DA_StatsOnStatsII",
    ),
    "ap": (
        "DA_Staffsmith",
        "DA_CyberneticUplink_Gold",
        "DA_JeweledLotus_I",
        "DA_WovenMagic",
        "DA_Ascension",
        "DA_CasterApprentice",
        "DA_StatsOnStatsII",
    ),
    "hybrid": (
        "DA_JeweledLotus_I",
        "DA_Ascension",
        "DA_StatsOnStatsII",
        "DA_PortableForge",
        "DA_SoloPlate",
        "DA_HealingOrbsII",
        "DA_BigGrabBag",
    ),
}

_CHAMP_SYNERGY_AUGMENTS: tuple[tuple[str, str], ...] = (
    ("DA_Jax19", "DA_PortableForge"),
    ("DA_Yone19", "DA_GlassCannon_Gold"),
    ("DA_BaronNashor19", "DA_JeweledLotus_I"),
    ("DA_Vayne19", "DA_HoldTheLine"),
    ("DA_Lucian19", "DA_HoldTheLine"),
    ("DA_Smeech19", "DA_PandorasItemsI"),
)


def _suggest_fallback_augments(
    comp: Comp,
    traits: list[CompTraitSummary],
    playstyle: str,
    damage_profile: dict[str, Any],
    catalog: Any,
) -> list[str]:
    """Synthesize 4-6 authentic Set 19 catalog augments when a comp lacks explicit suggestions."""
    augments_map = getattr(catalog, "augments", None) or {}
    if not augments_map:
        return []

    chosen: list[str] = []
    seen_ids: set[str] = set()
    target_count = 6

    def _try_add(aug_ref: str) -> bool:
        if len(chosen) >= target_count:
            return False
        resolver = getattr(catalog, "resolve_augment_obj", None)
        aug_obj = resolver(aug_ref) if callable(resolver) else augments_map.get(aug_ref)
        if aug_obj is None or aug_obj.id in seen_ids:
            return False
        seen_ids.add(aug_obj.id)
        chosen.append(aug_obj.name or aug_obj.name_vi or aug_obj.id)
        return True

    # 1. Active vertical / core trait augments (up to 2)
    trait_picks = 0
    for tr in traits:
        if tr.active_breakpoint is None or tr.style == 5:
            continue
        candidates = _TRAIT_AUGMENT_FALLBACKS.get(tr.id)
        if not candidates:
            continue
        for aid in candidates:
            if _try_add(aid):
                trait_picks += 1
                break
        if trait_picks >= 2:
            break

    # 2. Iconic Set 19 champion-specific synergy augment (up to 1)
    comp_champs = set(comp.champions)
    itemized_champs = {cid for cid, items in comp.core_items.items() if items}
    for cid, aid in _CHAMP_SYNERGY_AUGMENTS:
        if cid in itemized_champs or (cid in {"DA_BaronNashor19", "DA_Smeech19"} and cid in comp_champs):
            if _try_add(aid):
                break

    # 3. Playstyle econ / rolling augments (up to 2)
    style_picks = 0
    for aid in _PLAYSTYLE_AUGMENT_FALLBACKS.get(playstyle, _PLAYSTYLE_AUGMENT_FALLBACKS["Fast 8"]):
        if _try_add(aid):
            style_picks += 1
        if style_picks >= 2:
            break

    # 4. Damage profile combat augments (fill up to target_count)
    dmg_tag = str(damage_profile.get("tag") or "hybrid")
    for aid in _DAMAGE_AUGMENT_FALLBACKS.get(dmg_tag, _DAMAGE_AUGMENT_FALLBACKS["hybrid"]):
        _try_add(aid)
        if len(chosen) >= target_count:
            break

    # 5. Secondary trait or general catalog fallback if still below 4 (e.g. minimal synthetic catalog)
    if len(chosen) < 4:
        for tr in traits:
            if tr.active_breakpoint is None:
                continue
            for aid in _TRAIT_AUGMENT_FALLBACKS.get(tr.id, ()):
                _try_add(aid)
                if len(chosen) >= 4:
                    break
            if len(chosen) >= 4:
                break

    if len(chosen) < 4:
        for aid in sorted(augments_map.keys()):
            _try_add(aid)
            if len(chosen) >= min(4, len(augments_map)):
                break

    return chosen


def _pin_hero_augment_first(
    augments_suggested: list[str],
    hero_augment: dict[str, Any] | None,
    catalog: Any,
) -> list[str]:
    """Ensure a Hero Augment comp always lists its required Hero Augment first without duplicates."""
    if not isinstance(hero_augment, dict) or not hero_augment.get("augment_name"):
        return augments_suggested
    target_id = str(hero_augment.get("augment_id") or "")
    target_name = str(hero_augment["augment_name"])
    target_norm = norm_text(target_name)
    target_en_norm = norm_text(str(hero_augment.get("augment_name_en") or ""))
    resolver = getattr(catalog, "resolve_augment_obj", None)

    rest: list[str] = []
    for raw in augments_suggested:
        raw_str = str(raw or "").strip()
        if not raw_str:
            continue
        raw_norm = norm_text(raw_str)
        resolved = resolver(raw_str) if callable(resolver) else None
        is_same = (
            (resolved is not None and target_id and resolved.id == target_id)
            or raw_norm == target_norm
            or (bool(target_en_norm) and raw_norm == target_en_norm)
            or (bool(target_id) and raw_str == target_id)
        )
        if not is_same:
            rest.append(raw_str)
    return [target_name, *rest]


def enrich_comp(comp: Comp, catalog: Any) -> Comp:
    """Idempotently enrich a Comp with Wave 2 damage profile, prep boards, Hero Augment, and sorted trait styles."""
    traits = _refresh_comp_traits(comp, catalog)
    playstyle = _infer_playstyle(comp, catalog)
    difficulty = _infer_difficulty(comp, playstyle, catalog)
    star_targets = _compute_star_targets(comp, playstyle, catalog)
    hero_augment = _detect_comp_hero_augment(comp, catalog, star_targets)
    if isinstance(hero_augment, dict) and hero_augment.get("champion_id"):
        h_cid = str(hero_augment["champion_id"])
        if h_cid in comp.champions:
            star_targets = [h_cid, *[c for c in star_targets if c != h_cid]]
    star_levels = _compute_comp_star_levels(comp, playstyle, star_targets, catalog)
    if isinstance(hero_augment, dict) and hero_augment.get("champion_id"):
        h_cid = str(hero_augment["champion_id"])
        if h_cid in comp.champions:
            star_levels[h_cid] = 3
    damage_profile = _compute_damage_profile(comp, traits, catalog, hero_augment=hero_augment)
    early_board, mid_board = _build_early_and_mid_boards(comp, catalog)
    item_holders = _build_item_holders(comp, early_board, playstyle, catalog)
    carousel_priority = _compute_carousel_priority(comp, catalog)
    augment_priority = _compute_augment_priority(comp, playstyle)
    utility_coverage = _compute_utility_coverage(comp, catalog)
    augments_suggested = (
        list(comp.augments_suggested)
        if comp.augments_suggested
        else _suggest_fallback_augments(comp, traits, playstyle, damage_profile, catalog)
    )
    augments_suggested = _pin_hero_augment_first(augments_suggested, hero_augment, catalog)
    comp_for_plan = (
        comp
        if augments_suggested == comp.augments_suggested
        else comp.model_copy(update={"augments_suggested": augments_suggested})
    )
    when_to_play = _build_when_to_play(
        comp_for_plan,
        traits,
        playstyle,
        star_targets,
        carousel_priority,
        early_board,
        catalog,
        hero_augment=hero_augment,
    )
    return comp.model_copy(
        update={
            "traits": traits,
            "augments_suggested": augments_suggested,
            "damage_profile": damage_profile,
            "playstyle": playstyle,
            "difficulty": difficulty,
            "star_targets": star_targets,
            "star_levels": star_levels,
            "early_board": early_board,
            "mid_board": mid_board,
            "item_holders": item_holders,
            "carousel_priority": carousel_priority,
            "when_to_play": when_to_play,
            "augment_priority": augment_priority,
            "hero_augment": hero_augment,
            "utility_coverage": utility_coverage,
        }
    )


def enrich_comps(comps: list[Comp], catalog: Any) -> list[Comp]:
    """Idempotently enrich a list of compositions against the active catalog."""
    return [enrich_comp(c, catalog) for c in comps]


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
