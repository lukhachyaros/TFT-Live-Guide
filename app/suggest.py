"""Pure recommendation engine scoring TFT board states against Set 19 meta comps."""

from __future__ import annotations

import unicodedata
from collections import Counter
from typing import Any, Literal, Protocol

from .schemas import (
    Champion,
    Comp,
    CompTraitSummary,
    Item,
    SuggestedComp,
    SuggestRequest,
    SuggestResponse,
    Trait,
)

# Official TFT shop odds by player level: (1-cost, 2-cost, 3-cost, 4-cost, 5-cost+) %
TFT_SHOP_ODDS: dict[int, tuple[float, float, float, float, float]] = {
    1: (100.0, 0.0, 0.0, 0.0, 0.0),
    2: (100.0, 0.0, 0.0, 0.0, 0.0),
    3: (75.0, 25.0, 0.0, 0.0, 0.0),
    4: (55.0, 30.0, 15.0, 0.0, 0.0),
    5: (45.0, 33.0, 20.0, 2.0, 0.0),
    6: (30.0, 40.0, 25.0, 5.0, 0.0),
    7: (19.0, 30.0, 40.0, 10.0, 1.0),
    8: (17.0, 24.0, 32.0, 24.0, 3.0),
    9: (15.0, 18.0, 25.0, 30.0, 12.0),
    10: (5.0, 10.0, 20.0, 40.0, 25.0),
    11: (1.0, 2.0, 12.0, 50.0, 35.0),
}

# Practical roll-down odds benchmarks per cost bucket (index 0..4)
_TARGET_ODDS_BY_BUCKET: tuple[float, float, float, float, float] = (45.0, 33.0, 32.0, 24.0, 12.0)


class CatalogProtocol(Protocol):
    """Minimal catalog interface needed by the suggestion engine."""

    champions: dict[str, Champion]
    traits: dict[str, Trait]
    items: dict[str, Item]
    augments: dict[str, Any]

    def resolve_champion(self, ref: str) -> Champion | None: ...

    def resolve_item(self, ref: str) -> Item | None: ...

    def resolve_augment(self, ref: str) -> str: ...

    def compute_traits(self, champion_ids: list[str]) -> list[CompTraitSummary]: ...


def _norm_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value.strip().lower())
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "d")


def _resolve_champion_id(catalog: CatalogProtocol, ref: str) -> str | None:
    champ = catalog.resolve_champion(ref)
    if champ is not None:
        return champ.id
    return ref if ref in catalog.champions else None


def _resolve_board(catalog: CatalogProtocol, refs: list[str]) -> tuple[list[str], list[str]]:
    """Resolve user board references to (all_slot_ids, unique_champion_ids)."""
    slot_ids: list[str] = []
    unique_ids: list[str] = []
    seen: set[str] = set()
    for ref in refs:
        cid = _resolve_champion_id(catalog, ref)
        if not cid:
            continue
        slot_ids.append(cid)
        if cid not in seen:
            seen.add(cid)
            unique_ids.append(cid)
    return slot_ids, unique_ids


def _resolve_owned_items(catalog: CatalogProtocol, refs: list[str]) -> tuple[Counter[str], dict[str, str]]:
    """Return counter of canonical item IDs and display name lookup."""
    counts: Counter[str] = Counter()
    names: dict[str, str] = {}
    for ref in refs:
        item = catalog.resolve_item(ref)
        if item is not None:
            counts[item.id] += 1
            names[item.id] = item.name or item.name_vi or item.name_en or item.id
        elif ref.strip():
            key = _norm_text(ref)
            counts[key] += 1
            names[key] = ref.strip()
    return counts, names


def _resolve_owned_augments(catalog: CatalogProtocol, refs: list[str]) -> dict[str, str]:
    """Return normalized augment key -> display name."""
    out: dict[str, str] = {}
    for ref in refs:
        if not ref.strip():
            continue
        resolved = catalog.resolve_augment(ref) or ref.strip()
        out[_norm_text(resolved)] = resolved
    return out


def _score_champions(
    comp_champs: list[str],
    core_champ_set: set[str],
    owned_set: set[str],
) -> tuple[float, list[str], list[str], int]:
    """45% weight: core itemized units carry weight 2.0, others weight 1.0."""
    if not comp_champs:
        return 0.0, [], [], 0

    total_weight = 0.0
    matched_weight = 0.0
    owned: list[str] = []
    missing_pairs: list[tuple[int, int, str]] = []
    owned_core_count = 0

    for idx, cid in enumerate(comp_champs):
        is_core = cid in core_champ_set
        weight = 2.0 if is_core else 1.0
        total_weight += weight
        if cid in owned_set:
            matched_weight += weight
            owned.append(cid)
            if is_core:
                owned_core_count += 1
        else:
            missing_pairs.append((0 if is_core else 1, idx, cid))

    missing = [cid for _, _, cid in sorted(missing_pairs)]
    score = 45.0 * (matched_weight / total_weight) if total_weight > 0 else 0.0
    return score, owned, missing, owned_core_count


def _score_traits(
    board_traits: list[CompTraitSummary],
    comp: Comp,
    catalog: CatalogProtocol,
    comp_champs: list[str],
) -> tuple[float, list[str], list[str]]:
    """20% weight: overlap between player's board traits and comp's active traits."""
    comp_trait_list = comp.traits or catalog.compute_traits(comp_champs)
    comp_active = [t for t in comp_trait_list if t.active_breakpoint is not None]
    if not comp_active:
        comp_active = [t for t in comp_trait_list if t.count > 0]
    if not comp_active or not board_traits:
        return 0.0, [], []

    comp_active_map = {t.id: t for t in comp_active}
    matched_weight = 0.0
    activated_names: list[str] = []
    shared_names: list[str] = []

    for bt in board_traits:
        target = comp_active_map.get(bt.id)
        if target is None:
            continue
        target_count = max(1, target.count)
        if bt.active_breakpoint is not None:
            progress = min(1.0, bt.count / target_count)
            matched_weight += 0.7 + 0.3 * progress
            activated_names.append(bt.name)
            shared_names.append(bt.name)
        elif bt.count > 0:
            progress = min(1.0, bt.count / target_count)
            matched_weight += 0.35 * progress
            shared_names.append(bt.name)

    ratio = min(1.0, matched_weight / len(comp_active_map))
    return 20.0 * ratio, activated_names, shared_names


def _comp_tempo_profile(
    comp_champs: list[str],
    core_champ_set: set[str],
    catalog: CatalogProtocol,
) -> tuple[int, str, list[int]]:
    """Determine comp's ideal roll level, tier label in Vietnamese, and carry costs."""
    carry_costs = [
        catalog.champions[cid].cost
        for cid in core_champ_set
        if cid in catalog.champions
    ]
    if not carry_costs:
        carry_costs = [
            catalog.champions[cid].cost
            for cid in comp_champs
            if cid in catalog.champions
        ]
    if not carry_costs:
        return 8, "4", [4]

    avg_cost = sum(carry_costs) / len(carry_costs)
    high_five_count = sum(1 for c in carry_costs if c >= 5)
    max_cost = max(carry_costs)

    if avg_cost <= 1.6 and max_cost <= 2:
        return 5, "1–2", carry_costs
    if avg_cost <= 2.4 and max_cost <= 3:
        return 6, "2", carry_costs
    if avg_cost <= 3.3 and max_cost <= 3:
        return 7, "3", carry_costs
    if high_five_count >= 2 or avg_cost >= 4.5:
        return 9, "5", carry_costs
    if max_cost >= 4:
        return 8, "4", carry_costs
    return 7, "3", carry_costs


def _score_level_fit(
    level: int,
    comp_champs: list[str],
    core_champ_set: set[str],
    catalog: CatalogProtocol,
) -> tuple[float, int, str]:
    """15% weight: match player level against official TFT shop odds & comp carry cost tier."""
    ideal_level, tier_label, carry_costs = _comp_tempo_profile(comp_champs, core_champ_set, catalog)
    odds = TFT_SHOP_ODDS.get(level, TFT_SHOP_ODDS[7])

    odds_ratios: list[float] = []
    for cost in carry_costs:
        bucket = min(max(cost, 1), 5) - 1
        target = _TARGET_ODDS_BY_BUCKET[bucket]
        odds_ratios.append(min(1.0, odds[bucket] / target))
    avg_odds_ratio = sum(odds_ratios) / len(odds_ratios) if odds_ratios else 0.5

    if ideal_level <= 7:
        diff = abs(level - ideal_level)
        tempo_factor = max(0.15, 1.0 - 0.20 * diff)
        fit = 0.5 * avg_odds_ratio + 0.5 * tempo_factor
    else:
        if level >= ideal_level:
            tempo_factor = 1.0
        else:
            tempo_factor = max(0.0, 1.0 - 0.25 * (ideal_level - level))
        fit = 0.6 * avg_odds_ratio + 0.4 * tempo_factor

    return 15.0 * min(1.0, max(0.0, fit)), ideal_level, tier_label


def _score_items_augments_pivot(
    comp: Comp,
    comp_core_items: dict[str, list[str]],
    owned_items: Counter[str],
    owned_item_names: dict[str, str],
    owned_augments: dict[str, str],
    owned_set: set[str],
    core_champ_set: set[str],
    shared_traits_count: int,
    catalog: CatalogProtocol,
) -> tuple[float, list[str], list[str], list[str], list[str], bool]:
    """20% weight: item/component fit (10), augment fit (5), and pivot ease (5)."""
    # 1. Item & component overlap (max 10.0)
    required_items: list[str] = []
    for item_list in comp_core_items.values():
        for raw_item in item_list:
            item_obj = catalog.resolve_item(raw_item)
            required_items.append(item_obj.id if item_obj is not None else raw_item)

    remaining_owned = owned_items.copy()
    matched_items: list[str] = []
    matched_components: list[str] = []
    item_credits = 0.0

    # Exact completed item matches first
    unmatched_required: list[str] = []
    for req_id in required_items:
        if remaining_owned.get(req_id, 0) > 0:
            remaining_owned[req_id] -= 1
            item_credits += 1.0
            item_obj = catalog.items.get(req_id)
            label = (item_obj.name if item_obj else owned_item_names.get(req_id, req_id))
            if label not in matched_items:
                matched_items.append(label)
        else:
            norm_req = _norm_text(req_id)
            if remaining_owned.get(norm_req, 0) > 0:
                remaining_owned[norm_req] -= 1
                item_credits += 1.0
                label = owned_item_names.get(norm_req, req_id)
                if label not in matched_items:
                    matched_items.append(label)
            else:
                unmatched_required.append(req_id)

    # Partial component matches for remaining required core items
    for req_id in unmatched_required:
        item_obj = catalog.items.get(req_id)
        if not item_obj or not item_obj.components:
            continue
        comp_hits = 0
        for comp_ref in item_obj.components:
            comp_obj = catalog.resolve_item(comp_ref)
            comp_id = comp_obj.id if comp_obj is not None else comp_ref
            if remaining_owned.get(comp_id, 0) > 0:
                remaining_owned[comp_id] -= 1
                comp_hits += 1
                comp_label = comp_obj.name if comp_obj else owned_item_names.get(comp_id, comp_id)
                if comp_label not in matched_components:
                    matched_components.append(comp_label)
        if comp_hits > 0:
            item_credits += min(0.9, 0.45 * comp_hits)

    item_denom = max(1, min(len(required_items), 6))
    item_score = 10.0 * min(1.0, item_credits / item_denom) if required_items and owned_items else 0.0

    # 2. Augment overlap (max 5.0)
    matched_augments: list[str] = []
    if comp.augments_suggested and owned_augments:
        comp_aug_map: dict[str, str] = {}
        for aug in comp.augments_suggested:
            resolved_aug = catalog.resolve_augment(aug) or aug
            comp_aug_map[_norm_text(resolved_aug)] = resolved_aug
        for norm_aug, display_aug in owned_augments.items():
            if norm_aug in comp_aug_map:
                matched_augments.append(comp_aug_map[norm_aug])
            elif len(norm_aug) >= 4 and any(
                len(cand) >= 4 and (norm_aug in cand or cand in norm_aug)
                for cand in comp_aug_map
            ):
                matched_augments.append(display_aug)
    aug_denom = max(1, min(len(owned_augments), 3))
    augment_score = 5.0 * min(1.0, len(matched_augments) / aug_denom) if matched_augments else 0.0

    # 3. Pivot compatibility (max 5.0)
    missing_core = [cid for cid in core_champ_set if cid not in owned_set]
    missing_core_costs = [
        catalog.champions[cid].cost
        for cid in missing_core
        if cid in catalog.champions
    ]
    low_cost_pivot = False
    pivot_score = 0.0
    if not missing_core and owned_set:
        pivot_score += 2.5
    elif missing_core_costs:
        avg_missing_cost = sum(missing_core_costs) / len(missing_core_costs)
        if all(c <= 2 for c in missing_core_costs):
            pivot_score += 2.5
            low_cost_pivot = True
        elif avg_missing_cost <= 3.0:
            pivot_score += 1.25

    if shared_traits_count > 0:
        pivot_score += 2.5 * min(1.0, shared_traits_count / 2.0)

    early_matches: list[str] = []
    for raw_early in comp.early_champions:
        early_id = _resolve_champion_id(catalog, raw_early)
        if early_id and early_id in owned_set:
            champ = catalog.champions.get(early_id)
            early_matches.append(champ.name if champ else early_id)
    if early_matches:
        pivot_score += min(1.5, 0.75 * len(early_matches))

    pivot_score = min(5.0, pivot_score)
    total_compat = min(20.0, item_score + augment_score + pivot_score)
    return total_compat, matched_items, matched_components, matched_augments, early_matches, low_cost_pivot


def _classify_match(score: float) -> Literal["high", "medium", "low", "none"]:
    if score >= 55.0:
        return "high"
    if score >= 25.0:
        return "medium"
    if score > 0.0:
        return "low"
    return "none"


def _build_reasons(
    owned_count: int,
    total_count: int,
    owned_core_count: int,
    activated_traits: list[str],
    shared_traits: list[str],
    matched_items: list[str],
    matched_components: list[str],
    matched_augments: list[str],
    early_matches: list[str],
    low_cost_pivot: bool,
    level: int,
    ideal_level: int,
    tier_label: str,
    level_score: float,
) -> list[str]:
    reasons: list[str] = []
    if owned_count > 0:
        if owned_core_count > 0:
            reasons.append(f"Đã có {owned_count}/{total_count} tướng ({owned_core_count} chủ lực cốt lõi)")
        else:
            reasons.append(f"Đã có {owned_count}/{total_count} tướng trong đội hình")

    if activated_traits:
        reasons.append(f"Kích hoạt trùng tộc hệ {', '.join(activated_traits[:4])}")
    elif shared_traits:
        reasons.append(f"Có sẵn tộc hệ chuyển bài: {', '.join(shared_traits[:4])}")

    if matched_items:
        reasons.append(f"Khớp đồ chủ lực: {', '.join(matched_items[:3])}")
    elif matched_components:
        reasons.append(f"Có mảnh ghép đồ chủ lực: {', '.join(matched_components[:3])}")

    if matched_augments:
        reasons.append(f"Trùng lõi nâng cấp gợi ý: {', '.join(matched_augments[:2])}")

    if level_score >= 11.0:
        reasons.append(f"Phù hợp cấp {level} (tỷ lệ tướng {tier_label} vàng tối ưu)")
    elif level_score < 6.0 and ideal_level > level:
        reasons.append(f"Đội hình hướng cấp {ideal_level} (cần lên cấp roll tướng {tier_label} vàng)")

    if early_matches:
        reasons.append(f"Có tướng giữ máu đầu trận: {', '.join(early_matches[:3])}")
    elif low_cost_pivot and owned_count > 0:
        reasons.append("Dễ xoay bài (tướng cốt lõi còn thiếu giá ≤ 2 vàng)")

    return reasons


def score_comp(
    comp: Comp,
    req: SuggestRequest,
    catalog: CatalogProtocol,
    unique_board_ids: list[str],
    board_traits: list[CompTraitSummary],
    owned_items: Counter[str],
    owned_item_names: dict[str, str],
    owned_augments: dict[str, str],
) -> SuggestedComp:
    """Evaluate a single meta composition against the current board state."""
    comp_champs: list[str] = []
    for raw_cid in comp.champions:
        cid = _resolve_champion_id(catalog, raw_cid) or raw_cid
        if cid not in comp_champs:
            comp_champs.append(cid)

    comp_core_items: dict[str, list[str]] = {}
    for raw_cid, items in comp.core_items.items():
        cid = _resolve_champion_id(catalog, raw_cid) or raw_cid
        if items:
            comp_core_items[cid] = list(items)
    core_champ_set = set(comp_core_items.keys())
    owned_set = set(unique_board_ids)

    champ_score, owned_champions, missing_champions, owned_core_count = _score_champions(
        comp_champs, core_champ_set, owned_set
    )
    trait_score, activated_traits, shared_traits = _score_traits(
        board_traits, comp, catalog, comp_champs
    )
    level_score, ideal_level, tier_label = _score_level_fit(
        req.level, comp_champs, core_champ_set, catalog
    )
    (
        compat_score,
        matched_items,
        matched_components,
        matched_augments,
        early_matches,
        low_cost_pivot,
    ) = _score_items_augments_pivot(
        comp=comp,
        comp_core_items=comp_core_items,
        owned_items=owned_items,
        owned_item_names=owned_item_names,
        owned_augments=owned_augments,
        owned_set=owned_set,
        core_champ_set=core_champ_set,
        shared_traits_count=len(shared_traits),
        catalog=catalog,
    )

    has_overlap = bool(
        owned_champions
        or shared_traits
        or matched_items
        or matched_components
        or matched_augments
        or early_matches
    )

    if not has_overlap:
        breakdown = {
            "champions": 0.0,
            "traits": 0.0,
            "level_fit": 0.0,
            "items_augments_pivot": 0.0,
        }
        total_score = 0.0
        reasons: list[str] = []
    else:
        b_champ = round(champ_score, 1)
        b_trait = round(trait_score, 1)
        b_level = round(level_score, 1)
        b_compat = round(compat_score, 1)
        raw_sum = champ_score + trait_score + level_score + compat_score
        total_score = round(min(100.0, max(0.1 if raw_sum > 0 else 0.0, raw_sum)), 1)
        breakdown = {
            "champions": b_champ,
            "traits": b_trait,
            "level_fit": b_level,
            "items_augments_pivot": b_compat,
        }
        reasons = _build_reasons(
            owned_count=len(owned_champions),
            total_count=len(comp_champs),
            owned_core_count=owned_core_count,
            activated_traits=activated_traits,
            shared_traits=shared_traits,
            matched_items=matched_items,
            matched_components=matched_components,
            matched_augments=matched_augments,
            early_matches=early_matches,
            low_cost_pivot=low_cost_pivot,
            level=req.level,
            ideal_level=ideal_level,
            tier_label=tier_label,
            level_score=level_score,
        )

    match_level = _classify_match(total_score)

    return SuggestedComp(
        **comp.model_dump(),
        match_score=total_score,
        match_level=match_level,
        match_breakdown=breakdown,
        reasons=reasons,
        owned_champions=owned_champions,
        missing_champions=missing_champions,
    )


def _merge_emblem_traits(
    base_traits: list[CompTraitSummary],
    unique_board_ids: list[str],
    owned_items: Counter[str],
    catalog: CatalogProtocol,
) -> list[CompTraitSummary]:
    """Fold owned emblem items into active trait summaries without mutating base list."""
    from .emblem_advisor import resolve_emblem_trait
    from .static_data import infer_trait_breakpoint_styles, resolve_trait_style, sort_trait_summaries

    emblem_additions: Counter[str] = Counter()
    for item_id, qty in owned_items.items():
        if qty <= 0:
            continue
        item_obj = catalog.items.get(item_id)
        if item_obj is None:
            continue
        if item_obj.category != "emblem" and "emblem" not in item_obj.id.lower():
            continue
        trait = resolve_emblem_trait(item_obj, catalog)
        if trait is not None:
            emblem_additions[trait.id] += qty

    if not emblem_additions:
        return sort_trait_summaries(base_traits)

    by_id: dict[str, CompTraitSummary] = {t.id: t.model_copy() for t in base_traits}
    for tid, qty in emblem_additions.items():
        trait = catalog.traits.get(tid)
        if trait is None:
            continue
        if unique_board_ids:
            non_native = sum(
                1 for cid in unique_board_ids if cid in catalog.champions and tid not in catalog.champions[cid].traits
            )
            add_cnt = min(qty, max(1, non_native)) if non_native > 0 else 0
        else:
            add_cnt = qty
        if add_cnt <= 0:
            continue
        existing = by_id.get(tid)
        new_count = (existing.count if existing else 0) + add_cnt
        bps = list(trait.breakpoints or [])
        active_bp = None
        for bp in sorted(bps):
            if new_count >= bp:
                active_bp = bp
        bp_styles = dict(trait.breakpoint_styles) if trait.breakpoint_styles else infer_trait_breakpoint_styles(
            bps, trait_id=tid
        )
        style = resolve_trait_style(trait, active_bp, breakpoint_styles=bp_styles, breakpoints=bps)
        by_id[tid] = CompTraitSummary(
            id=tid,
            name=trait.name_vi or trait.name or trait.name_en or tid,
            count=new_count,
            active_breakpoint=active_bp,
            breakpoints=bps,
            style=style,
            breakpoint_styles=bp_styles,
            icon_url=trait.icon_url,
            online_icon_url=trait.online_icon_url or "",
        )

    return sort_trait_summaries(list(by_id.values()))


def suggest_comps(
    req: SuggestRequest,
    comps: list[Comp],
    catalog: CatalogProtocol,
    patch: str = "",
) -> SuggestResponse:
    """Score, filter, and sort meta compositions by win_rate descending."""
    from .merger import enrich_comp

    resolved_patch = patch or getattr(catalog, "patch", "") or (comps[0].patch if comps else "")
    slot_ids, unique_board_ids = _resolve_board(catalog, req.champions)
    base_traits = catalog.compute_traits(unique_board_ids) if unique_board_ids else []
    owned_items, owned_item_names = _resolve_owned_items(catalog, req.items)
    active_traits = _merge_emblem_traits(base_traits, unique_board_ids, owned_items, catalog)
    owned_augments = _resolve_owned_augments(catalog, req.augments)

    scored = [
        score_comp(
            comp=enrich_comp(comp, catalog),
            req=req,
            catalog=catalog,
            unique_board_ids=unique_board_ids,
            board_traits=active_traits,
            owned_items=owned_items,
            owned_item_names=owned_item_names,
            owned_augments=owned_augments,
        )
        for comp in comps
    ]

    filtered = [item for item in scored if item.match_score >= req.min_match_score]
    filtered.sort(key=lambda r: (-r.win_rate, -r.match_score, r.avg_placement))

    from .knowledge_base import analyze_board_with_kb

    board_count = len(slot_ids)
    kb_board_insights = analyze_board_with_kb(
        unique_ids=unique_board_ids,
        owned_items=owned_items,
        owned_augments=owned_augments,
        active_traits=active_traits,
        top_comps=filtered[:3],
        catalog=catalog,
    )
    return SuggestResponse(
        patch=resolved_patch,
        level=req.level,
        board_count=board_count,
        over_level_limit=board_count > req.level,
        active_traits=active_traits,
        total_candidates=len(scored),
        results=filtered,
        kb_board_insights=kb_board_insights,
    )


__all__ = ["TFT_SHOP_ODDS", "score_comp", "suggest_comps"]
