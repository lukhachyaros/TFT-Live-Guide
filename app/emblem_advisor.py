"""Emblem-driven optimal composition advisor for unlimited Set 19 emblems.

Recommends focused vertical, chase-breakpoint, multi-emblem core, and
emblem-upgraded live meta compositions without forcing multi-trait flex.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

from .schemas import (
    Champion,
    Comp,
    CompTraitSummary,
    EmblemAdvisorRequest,
    EmblemAdvisorResponse,
    EmblemCompRecommendation,
    EmblemEarlyDefense,
    EmblemHolderAssignment,
    EmblemInfo,
    EmblemSwapPlan,
    EmblemTraitProgress,
    Item,
    Trait,
    UnlockPlanCard,
    UnlockPlannerRequest,
    UnlockPlannerResponse,
)
from .static_data import (
    infer_trait_breakpoint_styles,
    resolve_trait_style,
    sort_trait_summaries,
)
from .suggest import CatalogProtocol
from .unlock_rules import (
    COMMIT_GROUP_LABELS_VI,
    SET19_SHOP_ODDS_VI,
    SET19_UNLOCK_RULES,
    UNLOCK_PLANNER_TARGETS,
    can_add_unit_unlock_safe,
    check_board_unlock_compatibility,
    count_active_non_unique_traits,
    get_hard_commit_groups,
    list_collab_groups,
    solve_collab_sona_boards,
    solve_creative_smeech_boards,
)

# Canonical overrides for emblem IDs whose prefix differs from their trait ID.
_EMBLEM_TO_TRAIT_OVERRIDES: dict[str, str] = {
    "da_oceansong19_emblem": "DA_OceanSong19",
    "da_illbeats19_emblem": "DA_Illbeats19",
    "tft_emblem_changeme": "DA_Prodigy19",
}

# Combat role affinity & concise Vietnamese holder rationale per emblem trait.
_EMBLEM_ROLE_PROFILES: dict[str, dict[str, Any]] = {
    "DA_Arcanist19": {
        "primary": ("Magic Caster", "Magic Fighter", "Magic Specialist"),
        "secondary": ("Magic Marksman", "Magic Assassin", "Magic Tank"),
        "reason": "Chủ lực phép nhận thêm SMPT & +10 năng lượng mỗi hạ gục",
    },
    "DA_Prodigy19": {
        "primary": ("Magic Caster", "Magic Tank", "Magic Fighter"),
        "secondary": ("Magic Specialist", "Attack Caster", "Hybrid Specialist"),
        "reason": "Tung chiêu đều cộng dồn Máu tối đa theo năng lượng tiêu hao",
    },
    "DA_Manager19": {
        "primary": ("Magic Caster", "Magic Specialist", "Attack Caster"),
        "secondary": ("Magic Tank", "Magic Fighter"),
        "reason": "Tung kỹ năng liên tục tiếp năng lượng cho đồng minh Ô Hào Quang",
    },
    "DA_Virtuosos19": {
        "primary": ("Magic Caster", "Attack Caster", "Magic Specialist"),
        "secondary": ("Magic Fighter", "Attack Marksman"),
        "reason": "Kỹ năng diện rộng gây Mê Hoặc, kích hiệu ứng thưởng Cổ Điển",
    },
    "DA_Bodyguard19": {
        "primary": ("Attack Tank", "Magic Tank", "Attack Fighter", "Magic Fighter"),
        "secondary": ("Attack Specialist", "Magic Specialist"),
        "reason": "Tuyến đầu chuyển hóa Giáp/Kháng Phép thành SMCK & SMPT giao tranh",
    },
    "DA_Juggernaut19": {
        "primary": ("Attack Tank", "Magic Tank", "Attack Fighter", "Magic Fighter"),
        "secondary": ("Magic Specialist", "Attack Specialist"),
        "reason": "Tuyến đầu Không Thể Cản Phá + khuếch đại sát thương theo Máu tối đa",
    },
    "DA_Frontman19": {
        "primary": ("Attack Tank", "Magic Tank", "Attack Fighter", "Magic Fighter"),
        "secondary": ("Magic Specialist", "Attack Specialist"),
        "reason": "Lượng Máu lớn tối ưu đòn đánh phép 12% Máu tối đa mỗi 5 giây",
    },
    "DA_Mosher19": {
        "primary": ("Attack Fighter", "Attack Assassin", "Magic Fighter", "Attack Marksman"),
        "secondary": ("Magic Assassin", "Attack Caster"),
        "reason": "Tướng dồn sát thương kết liễu, gây thêm tới 40% sát thương theo Máu mất",
    },
    "DA_Renegade19": {
        "primary": ("Attack Assassin", "Attack Marksman", "Attack Caster", "Magic Assassin"),
        "secondary": ("Attack Fighter", "Magic Caster", "Magic Fighter"),
        "reason": "Chủ lực chí mạng tận dụng +40% sát thương chí mạng Ngoại Đạo",
    },
    "DA_Swiftstriker19": {
        "primary": ("Attack Marksman", "Magic Marksman", "Attack Fighter"),
        "secondary": ("Attack Assassin", "Attack Caster"),
        "reason": "Đánh tay tốc độ cao liên tục kích sát thương chuẩn theo giai đoạn",
    },
    "DA_Hitmaker19": {
        "primary": ("Attack Marksman", "Attack Caster", "Magic Marksman"),
        "secondary": ("Magic Caster", "Hybrid Specialist", "Attack Specialist"),
        "reason": "Xạ thủ/chủ lực tuyến sau tận dụng tối đa sát thương Hitmaker",
    },
    "DA_Choreographer19": {
        "primary": ("Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Fighter"),
        "secondary": ("Attack Tank", "Magic Tank", "Attack Caster"),
        "reason": "Linh hoạt hàng trước (+25% hồi máu/lá chắn) hoặc hàng sau (+20% tốc đánh)",
    },
    "DA_Pentakill19": {
        "primary": ("Attack Fighter", "Magic Fighter", "Attack Marksman", "Magic Caster"),
        "secondary": ("Attack Assassin", "Attack Tank", "Magic Tank"),
        "reason": "Chủ lực nhận khuếch đại sát thương & giảm sát thương khi hạ gục",
    },
    "DA_KDA19": {
        "primary": ("Magic Caster", "Attack Marksman", "Magic Fighter", "Attack Fighter"),
        "secondary": ("Attack Caster", "Magic Tank", "Attack Tank"),
        "reason": "Đứng Ô Hào Quang K/DA nhận tối đa Máu, SMCK & SMPT",
    },
    "DA_IonicSpark19": {
        "primary": ("Magic Fighter", "Magic Caster", "Magic Tank", "Attack Marksman"),
        "secondary": ("Attack Fighter", "Attack Tank"),
        "reason": "Khai thác sát thương & nội tại xuyên tuyến của Ionic Spark",
    },
    "DA_Heartsteel19": {
        "primary": ("Attack Fighter", "Magic Caster", "Attack Marksman", "Magic Tank"),
        "secondary": ("Magic Fighter", "Attack Tank", "Attack Caster"),
        "reason": "Kích hoạt hiệu ứng Bias (+125% thưởng Heartsteel) trên chủ lực",
    },
    "DA_OceanSong19": {
        "primary": ("Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Tank"),
        "secondary": ("Magic Fighter", "Attack Tank", "Attack Caster"),
        "reason": "Tối ưu sát thương hoặc chống chịu trong đội hình Beach Pop",
    },
    "DA_DemonVision19": {
        "primary": ("Attack Fighter", "Attack Marksman", "Attack Assassin", "Magic Fighter"),
        "secondary": ("Magic Tank", "Attack Tank", "Magic Caster"),
        "reason": "Cầm Ấn Rock gia tăng sức mạnh giao tranh trực diện",
    },
    "DA_TrueDamage19": {
        "primary": ("Attack Marksman", "Magic Caster", "Attack Assassin", "Attack Fighter"),
        "secondary": ("Magic Fighter", "Attack Caster"),
        "reason": "Chủ lực hưởng sát thương chuẩn & hiệu ứng Bling True Damage",
    },
    "DA_GlitterBomb19": {
        "primary": ("Magic Caster", "Attack Caster", "Magic Specialist"),
        "secondary": ("Magic Marksman", "Magic Fighter"),
        "reason": "Tung chiêu nhanh truyền tốc đánh & năng lượng Hyperpop cho đồng minh",
    },
    "DA_Illbeats19": {
        "primary": ("Attack Fighter", "Attack Marksman", "Magic Fighter", "Magic Tank"),
        "secondary": ("Attack Tank", "Magic Caster"),
        "reason": "Tận dụng nhịp điệu Illbeats nâng sức mạnh giao tranh",
    },
    "DA_Jazz19": {
        "primary": ("Attack Marksman", "Magic Caster", "Attack Fighter", "Magic Tank"),
        "secondary": ("Magic Fighter", "Attack Caster", "Attack Tank"),
        "reason": "Chủ lực tận dụng chỉ số cộng thêm toàn diện từ mốc Jazz",
    },
}

# Set 19 reliable frontline & flex tank priorities (aligned with Patch 19.2 meta KB).
_TOP_FLEX_TANKS: set[str] = {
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
}

# Durable melee bruisers that support a frontline but NEVER replace true tanks.
_BRUISER_FRONTLINE_IDS: set[str] = {
    "DA_Vi19",
    "DA_Mordekaiser19",
    "DA_LeeSin19",
    "DA_Nunu19",
    "DA_Yone19",
    "DA_Yasuo19",
    "DA_Jax19",
    "DA_Smeech19",
    "DA_BaronNashor19",
}

# Primary Set 19 defensive frontline traits.
_TANK_TRAIT_IDS: set[str] = {
    "DA_Bodyguard19",
    "DA_Juggernaut19",
    "DA_Frontman19",
}

# Set 19 S-tier fallback BiS items when a champion lacks direct meta item votes.
_SET19_TANK_FALLBACK_ITEMS: tuple[str, ...] = (
    "DA_GargoyleStoneplate",
    "DA_SpiritVisage",
    "DA_Crownguard",
)
_SET19_AD_FALLBACK_ITEMS: tuple[str, ...] = (
    "DA_InfinityEdge",
    "DA_LastWhisper",
    "DA_SpearOfShojin",
)
_SET19_AP_FALLBACK_ITEMS: tuple[str, ...] = (
    "DA_BlueBuff",
    "DA_JeweledGauntlet",
    "DA_SpearOfShojin",
)

_TIER_BASE_RANK: dict[str, float] = {
    "S+": 1.0,
    "S": 0.92,
    "A": 0.78,
    "B": 0.62,
    "C": 0.45,
}


def _norm_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", str(value or "").strip().lower())
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "d")


def _slugify(value: str) -> str:
    norm = _norm_text(value)
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return slug or "emblem-comp"


def _is_emblem_item(item: Item) -> bool:
    return item.category == "emblem" or "emblem" in item.id.lower()


def _craft_type_for_item(item: Item) -> str:
    comps = [c.lower() for c in (item.components or [])]
    if any("spatula" in c for c in comps):
        return "spatula"
    if any("fryingpan" in c or "pan" in c for c in comps):
        return "pan"
    return "elusive"


def resolve_emblem_trait(item: Item, catalog: CatalogProtocol) -> Trait | None:
    """Resolve an emblem item to its canonical Set 19 Trait."""
    override_tid = _EMBLEM_TO_TRAIT_OVERRIDES.get(item.id.lower())
    if override_tid and override_tid in catalog.traits:
        return catalog.traits[override_tid]

    trait_by_lower = {tid.lower(): t for tid, t in catalog.traits.items()}
    base_id = re.sub(r"_emblem$", "", item.id, flags=re.IGNORECASE).lower()
    if base_id in trait_by_lower:
        return trait_by_lower[base_id]

    en_clean = _norm_text(re.sub(r"\s*emblem$", "", item.name_en or "", flags=re.IGNORECASE))
    vi_clean = _norm_text(re.sub(r"^(an|ấn)\s+", "", item.name_vi or item.name or "", flags=re.IGNORECASE))

    for trait in catalog.traits.values():
        if en_clean and _norm_text(trait.name_en) == en_clean:
            return trait
        if vi_clean and (_norm_text(trait.name_vi) == vi_clean or _norm_text(trait.name) == vi_clean):
            return trait
    return None


def list_emblem_infos(catalog: CatalogProtocol) -> list[EmblemInfo]:
    """Build sorted metadata list of all Set 19 emblems mapped to traits."""
    native_counts: Counter[str] = Counter()
    for champ in catalog.champions.values():
        for tid in champ.traits:
            native_counts[tid] += 1

    infos: list[EmblemInfo] = []
    for item in catalog.items.values():
        if not _is_emblem_item(item):
            continue
        trait = resolve_emblem_trait(item, catalog)
        if trait is None:
            continue
        infos.append(
            EmblemInfo(
                id=item.id,
                name=item.name or item.name_vi or item.name_en or item.id,
                name_en=item.name_en or "",
                name_vi=item.name_vi or item.name or "",
                icon_url=item.icon_url,
                online_icon_url=item.online_icon_url or "",
                components=list(item.components or []),
                craft_type=_craft_type_for_item(item),  # type: ignore[arg-type]
                desc=item.desc_vi or item.desc or item.desc_en or "",
                trait_id=trait.id,
                trait_name=trait.name_vi or trait.name or trait.name_en or trait.id,
                trait_icon_url=trait.icon_url,
                trait_online_icon_url=trait.online_icon_url or "",
                trait_breakpoints=list(trait.breakpoints or []),
                native_unit_count=native_counts.get(trait.id, 0),
            )
        )
    infos.sort(key=lambda e: (e.name_vi or e.name).lower())
    return infos


def resolve_emblem_ref(ref: str, emblem_infos: list[EmblemInfo]) -> EmblemInfo | None:
    """Resolve an emblem ID, trait ID, or localized name to an EmblemInfo."""
    raw = str(ref or "").strip()
    if not raw:
        return None
    norm = _norm_text(raw)
    stripped_prefix = re.sub(r"^an\s+", "", norm)
    stripped_suffix = re.sub(r"\s*emblem$", "", norm)

    for info in emblem_infos:
        if info.id.lower() == raw.lower() or info.trait_id.lower() == raw.lower():
            return info
    for info in emblem_infos:
        candidates = {
            _norm_text(info.name),
            _norm_text(info.name_vi),
            _norm_text(info.name_en),
            _norm_text(info.trait_name),
            re.sub(r"^an\s+", "", _norm_text(info.name_vi or info.name)),
            re.sub(r"\s*emblem$", "", _norm_text(info.name_en)),
        }
        if norm in candidates or stripped_prefix in candidates or stripped_suffix in candidates:
            return info
    return None


def _active_breakpoint(breakpoints: list[int], count: int) -> int | None:
    active: int | None = None
    for bp in sorted(breakpoints):
        if count >= bp:
            active = bp
    return active


def _practical_breakpoints(trait: Trait, pool_size: int, emblem_count: int, max_slots: int = 10) -> list[int]:
    """Breakpoints realistically reachable up to max_slots (e.g. filters 13/15/21 K/DA)."""
    bps = sorted(trait.breakpoints or [])
    cap = min(pool_size + max(emblem_count, 5), max(10, max_slots))
    valid = [bp for bp in bps if bp <= cap]
    return valid or bps[:1]


def _highest_reachable_bp(trait: Trait, pool_size: int, emblem_count: int, board_slots: int) -> int:
    """Highest trait breakpoint reachable on a board of size board_slots with emblem_count copies."""
    # Each unit contributes at most 1 to the trait (native OR 1 emblem copy).
    max_possible = min(pool_size + emblem_count, board_slots)
    bps = sorted(trait.breakpoints or [])
    best = bps[0] if bps else 1
    for bp in bps:
        if bp <= max_possible:
            best = bp
    return best


def _is_true_tank(champ: Champion) -> bool:
    """True frontline tank (only champions with Tank role — never squishy melee carries)."""
    return "tank" in (champ.role or "").lower()


def _is_bruiser_frontline(champ: Champion) -> bool:
    """Durable melee fighter/specialist that supports a frontline without replacing true tanks."""
    return not _is_true_tank(champ) and champ.id in _BRUISER_FRONTLINE_IDS


def _is_tank_or_frontline(champ: Champion) -> bool:
    """Strict true-tank predicate retained for compatibility."""
    return _is_true_tank(champ)


def _is_true_carry(champ: Champion) -> bool:
    """Damage-dealing carry/fighter/caster/marksman/assassin/specialist (never a pure tank)."""
    if _is_true_tank(champ):
        return False
    role = (champ.role or "").lower()
    return any(tok in role for tok in ("marksman", "caster", "assassin", "fighter", "specialist"))


def _is_carry_unit(champ: Champion) -> bool:
    return _is_true_carry(champ)


def _role_quotas(board_level: int) -> tuple[int, int, int, int, int]:
    """Return (min_tanks, ideal_tanks, max_tanks, min_carries, ideal_carries) for board_level."""
    lvl = max(4, int(board_level or 8))
    if lvl <= 6:
        return (2, 2, 4, 2, 3)
    if lvl == 7:
        return (2, 3, 4, 2, 3)
    if lvl == 8:
        return (2, 3, 5, 2, 4)
    return (3, 4, 5, 2, 4)


def _champion_power_score(champ: Champion, meta_freq: Counter[str]) -> float:
    """Estimate standalone reliability and late-game impact of a Set 19 champion."""
    cost_pts = {1: 12.0, 2: 20.0, 3: 32.0, 4: 50.0, 5: 62.0, 7: 26.0}.get(champ.cost, 25.0)
    # 7-cost units (Baron Nashor, Sona, Rakan, Smeech) are conditional unlockables;
    # prefer reliable 3-5 cost units unless all native units are needed for max cap.
    if champ.cost >= 7:
        cost_pts -= 12.0
    freq_bonus = min(14.0, meta_freq.get(champ.id, 0) * 0.9)
    return cost_pts + freq_bonus


def _emblem_holder_affinity(champ: Champion, trait_id: str, trait_name: str = "") -> tuple[float, str]:
    """Score how well a non-native champion utilizes a specific Set 19 emblem with honest rationale."""
    profile = _EMBLEM_ROLE_PROFILES.get(trait_id)
    role = champ.role or ""
    label = trait_name or trait_id
    if profile:
        if role in profile["primary"]:
            # For tank traits (Bodyguard/Juggernaut/Frontman), prefer true tanks/bruisers over squishy melee carries
            if trait_id in _TANK_TRAIT_IDS and not _is_true_tank(champ) and not _is_bruiser_frontline(champ):
                return 14.0, f"Đấu sĩ cận chiến cầm Ấn {label} gia tăng chống chịu và giữ mốc hệ"
            return 30.0, profile["reason"]
        if role in profile["secondary"]:
            return 18.0, profile["reason"]
        if _is_true_tank(champ):
            return (
                3.0,
                f"Tướng chống chịu cầm Ấn {label} giữ mốc tộc/hệ, nhường đủ 3 trang bị sát thương cho chủ lực",
            )
        return 3.0, f"Tướng chủ chốt cầm Ấn {label} hoàn thiện mốc tộc/hệ mục tiêu"
    if _is_true_tank(champ):
        return 10.0, f"Tướng chống chịu cầm Ấn {label} kích hoạt mốc tộc/hệ mục tiêu"
    return 12.0, f"Tướng chủ chốt cầm Ấn {label} hoàn thiện mốc tộc/hệ mục tiêu"


def _compute_traits_with_emblems(
    champ_ids: list[str],
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
) -> list[CompTraitSummary]:
    """Compute full board trait summaries including active emblem bonuses."""
    unique_ids: list[str] = []
    seen: set[str] = set()
    for cid in champ_ids:
        if cid in catalog.champions and cid not in seen:
            seen.add(cid)
            unique_ids.append(cid)

    counts: Counter[str] = Counter()
    for cid in unique_ids:
        for tid in catalog.champions[cid].traits:
            counts[tid] += 1

    # Add emblem counts capped by available valid non-native holders on board
    for tid, e_cnt in emblem_trait_counts.items():
        if e_cnt <= 0:
            continue
        non_native = sum(1 for cid in unique_ids if tid not in catalog.champions[cid].traits)
        effective_add = min(e_cnt, non_native)
        if effective_add > 0:
            counts[tid] += effective_add

    summaries: list[CompTraitSummary] = []
    for tid, cnt in counts.items():
        trait = catalog.traits.get(tid)
        if trait is None:
            continue
        bps = list(trait.breakpoints or [])
        active_bp = _active_breakpoint(bps, cnt)
        bp_styles = dict(trait.breakpoint_styles) if trait.breakpoint_styles else infer_trait_breakpoint_styles(
            bps, trait_id=tid
        )
        style = resolve_trait_style(trait, active_bp, breakpoint_styles=bp_styles, breakpoints=bps)
        summaries.append(
            CompTraitSummary(
                id=tid,
                name=trait.name_vi or trait.name or trait.name_en or tid,
                count=cnt,
                active_breakpoint=active_bp,
                breakpoints=bps,
                style=style,
                breakpoint_styles=bp_styles,
                icon_url=trait.icon_url,
                online_icon_url=trait.online_icon_url or "",
            )
        )

    return sort_trait_summaries(summaries)


def _assign_emblems_to_board(
    champ_ids: list[str],
    selected_emblems: list[EmblemInfo],
    catalog: CatalogProtocol,
    core_item_champs: set[str] | None = None,
    meta_freq: Counter[str] | None = None,
) -> tuple[list[EmblemHolderAssignment], int]:
    """Assign selected emblems to optimal valid non-native holders following TFT rules.

    Rules enforced:
      - Champion cannot hold an emblem of a trait they natively possess.
      - Champion cannot hold two identical copies of the same emblem.
      - Champion holds at most 3 emblems (preferring 1 emblem per unit so carry
        item slots stay open).
      - On-role affinity strongly dominates raw unit cost so ranged emblems stay on
        ranged carries and tank emblems stay on tanks/bruisers.
    Returns (assignments, placed_count).
    """
    core_set = core_item_champs or set()
    freq = meta_freq or Counter()
    valid_champs = [catalog.champions[cid] for cid in champ_ids if cid in catalog.champions]
    if not valid_champs or not selected_emblems:
        return [], 0

    # Assign emblems for traits with fewest valid holders first (most constrained first)
    emblem_order = sorted(
        selected_emblems,
        key=lambda e: (
            sum(1 for c in valid_champs if e.trait_id not in c.traits),
            e.trait_id,
        ),
    )

    assigned_by_champ: dict[str, list[EmblemInfo]] = defaultdict(list)
    reasons_by_champ: dict[str, list[str]] = defaultdict(list)
    placed = 0

    for emb in emblem_order:
        best_champ: Champion | None = None
        best_score = -1e9
        best_reason = ""
        trait_obj = catalog.traits.get(emb.trait_id)
        t_label = (trait_obj.name_vi or trait_obj.name) if trait_obj else emb.trait_name

        for champ in valid_champs:
            if emb.trait_id in champ.traits:
                continue
            current_embs = assigned_by_champ[champ.id]
            if len(current_embs) >= 3:
                continue
            if any(existing.trait_id == emb.trait_id for existing in current_embs):
                continue

            affinity, reason = _emblem_holder_affinity(champ, emb.trait_id, t_label)
            power = _champion_power_score(champ, freq) * 0.40

            # Tank emblems strongly prefer True Tanks & Bruisers over squishy backliners
            role_fit_bonus = 0.0
            if emb.trait_id in _TANK_TRAIT_IDS:
                if _is_true_tank(champ):
                    role_fit_bonus = 14.0
                elif _is_bruiser_frontline(champ):
                    role_fit_bonus = 6.0
                else:
                    role_fit_bonus = -14.0

            # Prefer giving carry emblems to carries and tank emblems to frontline/secondary units
            is_core_unit = champ.id in core_set
            core_bonus = 0.0
            if is_core_unit:
                if affinity >= 25.0:
                    core_bonus = 7.0
                else:
                    # Don't clog main carry/tank item slots with off-role emblems
                    core_bonus = -12.0
            elif champ.cost >= 4:
                core_bonus = 4.0

            # Spread emblems across different champions before stacking 2+ on one unit
            stack_penalty = len(current_embs) * 20.0
            score = (affinity * 1.40) + power + role_fit_bonus + core_bonus - stack_penalty
            if score > best_score:
                best_score = score
                best_champ = champ
                best_reason = reason

        if best_champ is not None:
            assigned_by_champ[best_champ.id].append(emb)
            if best_reason and best_reason not in reasons_by_champ[best_champ.id]:
                reasons_by_champ[best_champ.id].append(best_reason)
            placed += 1

    assignments: list[EmblemHolderAssignment] = []
    for cid in champ_ids:
        embs = assigned_by_champ.get(cid)
        if not embs:
            continue
        champ = catalog.champions[cid]
        assignments.append(
            EmblemHolderAssignment(
                champion_id=cid,
                champion_name=champ.name_vi or champ.name or cid,
                cost=champ.cost,
                emblem_ids=[e.id for e in embs],
                emblem_names=[e.name_vi or e.name for e in embs],
                reason="; ".join(reasons_by_champ[cid][:2]),
            )
        )
    assignments.sort(key=lambda h: (-len(h.emblem_ids), -h.cost, h.champion_name))
    return assignments, placed


def _auto_position_board(
    champ_ids: list[str],
    catalog: CatalogProtocol,
    core_champs: set[str] | None = None,
) -> dict[str, int]:
    """Generate clean 4x7 hex positioning (row 0 frontline -> row 3 backline)."""
    core_set = core_champs or set()
    frontline: list[Champion] = []
    midline: list[Champion] = []
    backline: list[Champion] = []

    for cid in champ_ids:
        champ = catalog.champions.get(cid)
        if champ is None:
            continue
        role = (champ.role or "").lower()
        if "tank" in role or (champ.range <= 1 and "assassin" not in role):
            frontline.append(champ)
        elif champ.range <= 2 or "assassin" in role:
            midline.append(champ)
        else:
            backline.append(champ)

    frontline.sort(key=lambda c: (-c.cost, c.name))
    midline.sort(key=lambda c: (-c.cost, c.name))
    backline.sort(key=lambda c: (0 if c.id in core_set else 1, -c.cost, c.name))

    pos: dict[str, int] = {}
    used: set[int] = set()

    def _place_list(units: list[Champion], preferred_slots: list[int]) -> None:
        for u in units:
            placed_slot = None
            for slot in preferred_slots:
                if slot not in used:
                    placed_slot = slot
                    break
            if placed_slot is None:
                for slot in range(28):
                    if slot not in used:
                        placed_slot = slot
                        break
            if placed_slot is not None:
                pos[u.id] = placed_slot
                used.add(placed_slot)

    # Frontline center-out in row 0, overflow to row 1
    _place_list(frontline, [3, 2, 4, 1, 5, 0, 6, 10, 9, 11, 8, 12])
    # Midline / melee carries in row 1 flanks & row 2
    _place_list(midline, [8, 12, 9, 11, 10, 7, 13, 15, 19, 16, 18])
    # Backline carries in protected corners of row 3, overflow to row 2
    _place_list(backline, [21, 27, 22, 26, 23, 25, 24, 14, 20, 17])
    return pos


def _build_champ_bis_map(comps: list[Comp], catalog: CatalogProtocol) -> tuple[dict[str, list[str]], Counter[str]]:
    """Extract proven Patch 19.2 non-emblem core items & popularity per champion."""
    item_votes: dict[str, Counter[str]] = defaultdict(Counter)
    champ_freq: Counter[str] = Counter()

    for comp in comps:
        tier_w = 3 if comp.tier in {"S+", "S"} else (2 if comp.tier == "A" else 1)
        for raw_cid in comp.champions:
            champ = catalog.resolve_champion(raw_cid)
            cid = champ.id if champ else raw_cid
            champ_freq[cid] += tier_w
        for raw_cid, raw_items in comp.core_items.items():
            champ = catalog.resolve_champion(raw_cid)
            cid = champ.id if champ else raw_cid
            for raw_item in raw_items:
                item = catalog.resolve_item(raw_item)
                if item is None or _is_emblem_item(item):
                    continue
                item_votes[cid][item.id] += tier_w

    bis_map: dict[str, list[str]] = {}
    for cid, counter in item_votes.items():
        bis_map[cid] = [iid for iid, _ in counter.most_common(3)]
    return bis_map, champ_freq


def _build_core_items_for_board(
    champ_ids: list[str],
    holders: list[EmblemHolderAssignment],
    bis_map: dict[str, list[str]],
    catalog: CatalogProtocol,
) -> dict[str, list[str]]:
    """Attach emblem(s) + proven Patch 19.2 BIS items to top carries & main tank(s)."""
    holder_map = {h.champion_id: list(h.emblem_ids) for h in holders}
    champs = [catalog.champions[cid] for cid in champ_ids if cid in catalog.champions]
    carries = sorted([c for c in champs if _is_true_carry(c)], key=lambda c: (-c.cost, c.name))
    tanks = sorted(
        [c for c in champs if _is_true_tank(c)],
        key=lambda c: (0 if c.id in _TOP_FLEX_TANKS else 1, -c.cost, c.name),
    )

    core: dict[str, list[str]] = {}
    featured: list[str] = []
    for c in carries[:2]:
        if c.id not in featured:
            featured.append(c.id)
    for t in tanks[:1]:
        if t.id not in featured:
            featured.append(t.id)
    for h in holders:
        if h.champion_id not in featured:
            featured.append(h.champion_id)

    for cid in featured:
        champ = catalog.champions.get(cid)
        items: list[str] = list(holder_map.get(cid, []))
        for iid in bis_map.get(cid, []):
            if len(items) >= 3:
                break
            if iid not in items:
                items.append(iid)
        # Fill missing BiS slots for featured main tank / carry with Set 19 S-tier fallback items
        if champ is not None and len(items) < 3 and (
            (tanks and cid == tanks[0].id) or (carries and cid == carries[0].id)
        ):
            role_low = (champ.role or "").lower()
            if _is_true_tank(champ):
                fallbacks = _SET19_TANK_FALLBACK_ITEMS
            elif "magic" in role_low:
                fallbacks = _SET19_AP_FALLBACK_ITEMS
            else:
                fallbacks = _SET19_AD_FALLBACK_ITEMS
            for fid in fallbacks:
                if len(items) >= 3:
                    break
                if fid in catalog.items and fid not in items:
                    items.append(fid)
        if items:
            core[cid] = items[:3]
    return core


def _build_early_defense_plan(
    final_champs: list[str],
    final_holders: list[EmblemHolderAssignment],
    final_core_items: dict[str, list[str]],
    final_level: int,
    selected_emblems: list[EmblemInfo],
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
    bis_map: dict[str, list[str]],
    meta_freq: Counter[str],
    meta_comp: Comp | None = None,
) -> EmblemEarlyDefense:
    """Build a realistic Stage 2-5 (Lv.5) early-game defense board using the selected emblems.

    Uses only non-unlockable 1-3 cost shop units (heavily favoring 1-2 cost), keeps
    unlock compatibility strict, aims to activate selected emblem breakpoints early
    with solid frontline/backline balance, and maps exact emblem transfers to the
    final Level 8-10 board.
    """
    early_level = 5
    emblem_tids = set(emblem_trait_counts.keys())
    selected_emblem_ids = {e.id for e in selected_emblems}
    final_set = set(final_champs)
    meta_early_set: set[str] = set()
    if meta_comp is not None:
        for raw_cid in getattr(meta_comp, "early_champions", None) or []:
            ch = catalog.resolve_champion(raw_cid)
            if ch is not None:
                meta_early_set.add(ch.id)

    # Strict base shop pool for Stage 2-3 defense: cost 1..3, not unlockable
    base_pool = [
        ch
        for ch in catalog.champions.values()
        if 1 <= ch.cost <= 3 and not ch.is_unlockable
    ]
    base_pool_ids = {ch.id for ch in base_pool}
    if not base_pool:
        return EmblemEarlyDefense(stage="2-5 · Cấp 5", target_level=early_level)

    def _trait_activation_stats(champ_ids: list[str]) -> tuple[int, int, int, int]:
        """Return (emb_active_count, emb_progress, sec_active_count, tank_sec_active)."""
        traits_now = _compute_traits_with_emblems(champ_ids, emblem_trait_counts, catalog)
        emb_active = 0
        emb_prog = 0
        sec_active = 0
        tank_sec_active = 0
        for t in traits_now:
            if t.id in emblem_tids:
                if t.active_breakpoint is not None:
                    emb_active += 1
                min_bp = min(t.breakpoints) if t.breakpoints else 2
                emb_prog += min(t.count, min_bp)
            elif t.active_breakpoint is not None:
                is_real_team_trait = t.style != 5 and (len(t.breakpoints) > 1 or (t.breakpoints and min(t.breakpoints) >= 2))
                if is_real_team_trait:
                    sec_active += 1
                    if t.id in _TANK_TRAIT_IDS:
                        tank_sec_active += 1
        return emb_active, emb_prog, sec_active, tank_sec_active

    def _role_score(ch: Champion, chosen_ids: list[str]) -> float:
        tanks_now = sum(1 for x in chosen_ids if _is_true_tank(catalog.champions[x]))
        front_now = sum(1 for x in chosen_ids if _is_tank_or_frontline(catalog.champions[x]))
        carries_now = sum(1 for x in chosen_ids if _is_true_carry(catalog.champions[x]))
        bonus = 0.0
        if _is_true_tank(ch):
            if tanks_now == 0:
                bonus += 42.0
            elif tanks_now == 1:
                bonus += 26.0
            elif tanks_now >= 3:
                bonus -= 18.0
        elif _is_bruiser_frontline(ch):
            if front_now < 2:
                bonus += 18.0
            elif front_now >= 3:
                bonus -= 8.0
        if _is_true_carry(ch):
            if carries_now == 0:
                bonus += 32.0
            elif carries_now == 1:
                bonus += 15.0
            elif carries_now >= 3:
                bonus -= 12.0
        return bonus

    def _holder_fit_bonus(ch: Champion) -> float:
        best = 0.0
        for tid in emblem_tids:
            if tid in ch.traits:
                continue
            aff, _ = _emblem_holder_affinity(ch, tid)
            if tid in _TANK_TRAIT_IDS and _is_true_tank(ch):
                aff += 10.0
            if aff > best:
                best = aff
        return best * 0.45

    def _seed_candidates() -> list[Champion]:
        """Prioritize cheap native/early units from the comp or emblem traits as anchors."""
        seeds: list[Champion] = []
        seen: set[str] = set()
        # 1) Valid cheap units from meta comp's early list or final board carrying emblem traits
        priority_ids = list(meta_early_set) + list(final_champs)
        for cid in priority_ids:
            if cid in base_pool_ids and cid not in seen:
                ch = catalog.champions[cid]
                if any(t in emblem_tids for t in ch.traits):
                    seeds.append(ch)
                    seen.add(cid)
        # 2) Valid cheap native emblem units from the full Set 19 shop pool
        if not seeds:
            natives = [ch for ch in base_pool if any(t in emblem_tids for t in ch.traits)]
            natives.sort(key=lambda c: (c.cost, -meta_freq.get(c.id, 0), c.name))
            for ch in natives[:3]:
                if ch.id not in seen:
                    seeds.append(ch)
                    seen.add(ch.id)
        # 3) Always keep a strong cheap tank seed available if none yet
        if not seeds:
            fallback_tanks = sorted(
                [ch for ch in base_pool if _is_true_tank(ch)],
                key=lambda c: (c.cost, -meta_freq.get(c.id, 0), c.name),
            )
            if fallback_tanks:
                seeds.append(fallback_tanks[0])
        seeds.sort(
            key=lambda c: (
                0 if c.cost <= 2 else 1,
                0 if c.id in meta_early_set else (1 if c.id in final_set else 2),
                0 if _is_true_tank(c) else 1,
                c.cost,
                -meta_freq.get(c.id, 0),
                c.name,
            )
        )
        return seeds[:1]

    chosen: list[str] = []
    for seed in _seed_candidates():
        if check_board_unlock_compatibility([seed.id], emblem_trait_counts, early_level, catalog)[0]:
            chosen.append(seed.id)

    while len(chosen) < early_level:
        cur_emb_act, cur_emb_prog, cur_sec_act, cur_tank_sec = _trait_activation_stats(chosen)
        cur_3cost = sum(1 for x in chosen if catalog.champions[x].cost == 3)
        best_cid: str | None = None
        best_score = -1e9

        for ch in base_pool:
            if ch.id in chosen:
                continue
            trial = chosen + [ch.id]
            if not check_board_unlock_compatibility(trial, emblem_trait_counts, early_level, catalog)[0]:
                continue

            new_emb_act, new_emb_prog, new_sec_act, new_tank_sec = _trait_activation_stats(trial)
            emb_act_gain = new_emb_act - cur_emb_act
            emb_prog_gain = new_emb_prog - cur_emb_prog
            sec_act_gain = new_sec_act - cur_sec_act
            tank_sec_gain = new_tank_sec - cur_tank_sec

            # Reward opening non-native holder slots for every selected emblem
            holder_slot_gain = 0.0
            for tid, e_cnt in emblem_trait_counts.items():
                nn_before = sum(1 for x in chosen if tid not in catalog.champions[x].traits)
                if nn_before < e_cnt and tid not in ch.traits:
                    holder_slot_gain += 24.0

            # Cheap progress toward a 2-unit secondary trait (good Stage 2 tempo)
            cur_counts = Counter(t for x in chosen for t in catalog.champions[x].traits)
            sec_prog_gain = 0.0
            for tid in ch.traits:
                if tid in emblem_tids:
                    continue
                tr = catalog.traits.get(tid)
                if tr is None or not tr.breakpoints:
                    continue
                min_bp = min(tr.breakpoints)
                if min_bp == 2 and cur_counts.get(tid, 0) == 1:
                    sec_prog_gain += 8.0
                elif min_bp == 2 and cur_counts.get(tid, 0) == 0:
                    sec_prog_gain += 3.5

            cost_score = 16.0 if ch.cost == 1 else (11.5 if ch.cost == 2 else 1.5)
            if ch.cost == 3 and cur_3cost >= 2:
                cost_score -= 16.0
            overlap_bonus = (16.0 if ch.id in meta_early_set else 0.0) + (11.0 if ch.id in final_set else 0.0)
            freq_bonus = min(6.0, meta_freq.get(ch.id, 0) * 0.4)
            role_bonus = _role_score(ch, chosen)
            holder_bonus = _holder_fit_bonus(ch) if any(t not in ch.traits for t in emblem_tids) else 0.0

            score = (
                emb_act_gain * 68.0
                + emb_prog_gain * 22.0
                + sec_act_gain * 28.0
                + tank_sec_gain * 14.0
                + sec_prog_gain
                + holder_slot_gain
                + role_bonus
                + overlap_bonus
                + cost_score
                + freq_bonus
                + holder_bonus
            )
            # Deterministic tie-breaker favoring cheaper cost & stable ID
            if score > best_score:
                best_score = score
                best_cid = ch.id

        if best_cid is None:
            break
        chosen.append(best_cid)

    # Order frontline first, then carries; assign emblems onto optimal valid early holders
    early_traits = _compute_traits_with_emblems(chosen, emblem_trait_counts, catalog)
    early_holders, early_placed = _assign_emblems_to_board(
        chosen,
        selected_emblems,
        catalog,
        core_item_champs=set(),
        meta_freq=meta_freq,
    )
    early_holder_ids = {h.champion_id: list(h.emblem_ids) for h in early_holders}

    # Attach early emblems + 1-2 slam-friendly items borrowed from the final board's main tank/carry
    early_core_items: dict[str, list[str]] = {
        cid: list(eids[:3]) for cid, eids in early_holder_ids.items() if eids
    }
    early_champs_obj = [catalog.champions[cid] for cid in chosen if cid in catalog.champions]
    early_tanks = sorted(
        [c for c in early_champs_obj if _is_true_tank(c)],
        key=lambda c: (0 if c.id in early_holder_ids else 1, c.cost, c.name),
    )
    if not early_tanks:
        early_tanks = sorted(
            [c for c in early_champs_obj if _is_tank_or_frontline(c)],
            key=lambda c: (0 if c.id in early_holder_ids else 1, c.cost, c.name),
        )
    early_carries = sorted(
        [c for c in early_champs_obj if _is_true_carry(c)],
        key=lambda c: (0 if c.id in early_holder_ids else 1, c.cost, c.name),
    )

    final_tank_slam: str | None = None
    final_carry_slam: str | None = None
    for fcid in final_champs:
        fch = catalog.champions.get(fcid)
        if fch is None:
            continue
        non_embs = [iid for iid in final_core_items.get(fcid, []) if iid not in selected_emblem_ids and iid in catalog.items]
        if not non_embs:
            continue
        if final_tank_slam is None and _is_true_tank(fch):
            final_tank_slam = non_embs[0]
        if final_carry_slam is None and _is_true_carry(fch):
            final_carry_slam = non_embs[0]
    if final_tank_slam is None:
        final_tank_slam = next((fid for fid in _SET19_TANK_FALLBACK_ITEMS if fid in catalog.items), None)

    if early_tanks and final_tank_slam:
        tid_holder = early_tanks[0].id
        cur_its = list(early_core_items.get(tid_holder, []))
        if len(cur_its) < 3 and final_tank_slam not in cur_its:
            cur_its.append(final_tank_slam)
            early_core_items[tid_holder] = cur_its

    if early_carries:
        cid_holder = early_carries[0].id
        if final_carry_slam is None:
            role_low = (early_carries[0].role or "").lower()
            cands = _SET19_AP_FALLBACK_ITEMS if "magic" in role_low else _SET19_AD_FALLBACK_ITEMS
            final_carry_slam = next((fid for fid in cands if fid in catalog.items), None)
        if final_carry_slam:
            cur_its = list(early_core_items.get(cid_holder, []))
            if len(cur_its) < 3 and final_carry_slam not in cur_its:
                cur_its.append(final_carry_slam)
                early_core_items[cid_holder] = cur_its
        elif cid_holder in bis_map:
            cur_its = list(early_core_items.get(cid_holder, []))
            for bid in bis_map[cid_holder]:
                if len(cur_its) < 3 and bid in catalog.items and bid not in cur_its:
                    cur_its.append(bid)
                    break
            if cur_its:
                early_core_items[cid_holder] = cur_its

    early_pos = _auto_position_board(chosen, catalog, set(early_core_items.keys()))
    total_gold = sum(catalog.champions[cid].cost for cid in chosen if cid in catalog.champions)

    # Realistic Stage 2-5 star levels (1g -> 2★, 2g holder/carry/tank -> 2★, 3g -> 1★)
    primary_early_ids = set(early_holder_ids.keys())
    if early_tanks:
        primary_early_ids.add(early_tanks[0].id)
    if early_carries:
        primary_early_ids.add(early_carries[0].id)
    early_stars: dict[str, int] = {}
    for cid in chosen:
        cost = catalog.champions[cid].cost
        if cost == 1:
            early_stars[cid] = 2
        elif cost == 2:
            early_stars[cid] = 2 if cid in primary_early_ids else 1
        else:
            early_stars[cid] = 1

    # Map exact emblem transfers from early holders to final holders
    final_slots: list[tuple[str, str, str, str]] = []
    for fh in final_holders:
        for idx, eid in enumerate(fh.emblem_ids):
            e_name = fh.emblem_names[idx] if idx < len(fh.emblem_names) else eid
            final_slots.append((eid, fh.champion_id, fh.champion_name, e_name))
    used_final_slots: set[int] = set()
    transfer_plan: list[dict[str, str]] = []
    for eh in early_holders:
        for idx, eid in enumerate(eh.emblem_ids):
            e_name = eh.emblem_names[idx] if idx < len(eh.emblem_names) else eid
            matched_idx: int | None = None
            # Prefer matching exact same champion first ("Giữ nguyên")
            for fi, (feid, fcid, _, _) in enumerate(final_slots):
                if fi not in used_final_slots and feid == eid and fcid == eh.champion_id:
                    matched_idx = fi
                    break
            if matched_idx is None:
                for fi, (feid, _, _, _) in enumerate(final_slots):
                    if fi not in used_final_slots and feid == eid:
                        matched_idx = fi
                        break
            if matched_idx is not None:
                used_final_slots.add(matched_idx)
                _, fcid, fname, _ = final_slots[matched_idx]
                transfer_plan.append(
                    {
                        "early_champ": eh.champion_id,
                        "early_name": eh.champion_name,
                        "target_champ": fcid,
                        "target_name": fname,
                        "emblem_id": eid,
                        "emblem_name": e_name,
                    }
                )
            else:
                transfer_plan.append(
                    {
                        "early_champ": eh.champion_id,
                        "early_name": eh.champion_name,
                        "target_champ": eh.champion_id,
                        "target_name": eh.champion_name,
                        "emblem_id": eid,
                        "emblem_name": e_name,
                    }
                )

    # Concise Vietnamese early-defense tips
    tips: list[str] = []
    active_emb_labels = [
        f"{t.active_breakpoint} {t.name}"
        for t in early_traits
        if t.id in emblem_tids and t.active_breakpoint is not None
    ]
    active_sec_labels = [
        f"{t.active_breakpoint} {t.name}"
        for t in early_traits
        if t.id not in emblem_tids
        and t.active_breakpoint is not None
        and t.style != 5
        and (len(t.breakpoints) > 1 or (t.breakpoints and min(t.breakpoints) >= 2))
    ]
    holder_pairs = [
        f"{eh.champion_name} ({', '.join(eh.emblem_names[:2])})"
        for eh in early_holders[:2]
    ]
    if active_emb_labels:
        combo_txt = " + ".join(active_emb_labels + active_sec_labels[:2])
        tips.append(
            f"Gắn {', '.join(holder_pairs)} ở Cấp 5 kích ngay {combo_txt}, giữ máu mượt và ép chuỗi thắng Stage 2."
        )
    elif early_holders:
        emb_trait_names = ", ".join(
            (catalog.traits[tid].name_vi or catalog.traits[tid].name)
            for tid in emblem_trait_counts
            if tid in catalog.traits
        )
        sec_txt = f" kết hợp {' + '.join(active_sec_labels[:2])}" if active_sec_labels else ""
        tips.append(
            f"Ở Cấp 5 chưa đủ tướng chạm mốc đầu của {emb_trait_names}; tạm cho {', '.join(holder_pairs)} cầm Ấn{sec_txt} để def máu chờ lên cấp."
        )

    front_names = [catalog.champions[c.id].name for c in early_tanks[:2]]
    back_names = [catalog.champions[c.id].name for c in early_carries[:1]]
    slam_parts: list[str] = []
    if final_tank_slam and final_tank_slam in catalog.items and early_tanks:
        it = catalog.items[final_tank_slam]
        slam_parts.append(f"{it.name_vi or it.name} ({early_tanks[0].name})")
    if final_carry_slam and final_carry_slam in catalog.items and early_carries:
        it = catalog.items[final_carry_slam]
        slam_parts.append(f"{it.name_vi or it.name} ({early_carries[0].name})")
    if front_names or back_names:
        pos_txt = f"Xếp {', '.join(front_names)} hàng trước" if front_names else "Giữ tuyến trước đủ chắc"
        if back_names:
            pos_txt += f", {', '.join(back_names)} góc sau"
        if slam_parts:
            pos_txt += f"; ưu tiên ghép sớm {', '.join(slam_parts)}"
        tips.append(pos_txt + ".")

    if transfer_plan:
        tr_parts: list[str] = []
        for tp in transfer_plan[:2]:
            if tp["early_champ"] == tp["target_champ"]:
                tr_parts.append(f"Giữ {tp['emblem_name']} trên {tp['early_name']}")
            else:
                tr_parts.append(f"{tp['early_name']} → {tp['target_name']} ({tp['emblem_name']})")
        tips.append(f"Lộ trình chuyển Ấn lên Cấp {final_level}: {' · '.join(tr_parts)}.")
    elif early_placed == 0:
        tips.append("Mọi tướng đầu game đều trùng tộc hệ của Ấn — giữ Ấn ở hàng chờ cho tới khi bắt được tướng cầm phù hợp.")

    return EmblemEarlyDefense(
        stage="2-5 · Cấp 5",
        target_level=early_level,
        champions=chosen,
        positioning=early_pos,
        core_items=early_core_items,
        traits=early_traits,
        emblem_holders=early_holders,
        star_levels=early_stars,
        transfer_plan=transfer_plan,
        total_gold_cost=total_gold,
        tips=tips[:3],
        team_planner_code=catalog.build_team_planner_code(chosen),
    )


def _build_trait_progress(
    champ_ids: list[str],
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
    target_level: int,
) -> list[EmblemTraitProgress]:
    """Compute before/after breakpoint impact for each emblem trait."""
    unique_ids = list(dict.fromkeys(cid for cid in champ_ids if cid in catalog.champions))
    native_counts: Counter[str] = Counter()
    for cid in unique_ids:
        for tid in catalog.champions[cid].traits:
            native_counts[tid] += 1

    pool_counts: Counter[str] = Counter()
    for champ in catalog.champions.values():
        for tid in champ.traits:
            pool_counts[tid] += 1

    progress_list: list[EmblemTraitProgress] = []
    for tid, e_cnt in emblem_trait_counts.most_common():
        trait = catalog.traits.get(tid)
        if trait is None:
            continue
        native = native_counts.get(tid, 0)
        non_native = sum(1 for cid in unique_ids if tid not in catalog.champions[cid].traits)
        effective_emblems = min(e_cnt, non_native)
        total = native + effective_emblems
        bps = _practical_breakpoints(trait, pool_counts.get(tid, 0), e_cnt, max_slots=max(10, target_level))
        base_bp = _active_breakpoint(bps, native)
        active_bp = _active_breakpoint(bps, total)
        max_bp = max(bps) if bps else 1
        pool_sz = pool_counts.get(tid, 0)
        is_max = active_bp is not None and active_bp >= max_bp
        is_prismatic = active_bp is not None and (
            active_bp >= 10 or (is_max and active_bp > pool_sz)
        )
        upgraded = active_bp is not None and (base_bp is None or active_bp > base_bp)

        progress_list.append(
            EmblemTraitProgress(
                trait_id=tid,
                trait_name=trait.name_vi or trait.name or tid,
                icon_url=trait.icon_url,
                online_icon_url=trait.online_icon_url or "",
                emblem_count=e_cnt,
                native_count=native,
                total_count=total,
                base_breakpoint=base_bp,
                active_breakpoint=active_bp,
                max_breakpoint=max_bp,
                breakpoints=bps,
                is_max=is_max,
                is_prismatic=is_prismatic,
                upgraded=upgraded,
            )
        )
    progress_list.sort(
        key=lambda p: (
            0 if p.is_prismatic else 1,
            0 if p.is_max else 1,
            0 if p.upgraded else 1,
            -(p.active_breakpoint or 0),
            -p.emblem_count,
            p.trait_name,
        )
    )
    return progress_list


def _pick_best_native_units(
    trait_id: str,
    count_needed: int,
    catalog: CatalogProtocol,
    meta_freq: Counter[str],
    exclude: set[str] | None = None,
    prefer_traits: set[str] | None = None,
    current_board: list[str] | None = None,
    emblem_trait_counts: Counter[str] | None = None,
    target_level: int = 8,
    allow_hard_commit: bool = True,
) -> list[str]:
    """Select the strongest unlock-legal native champions for a trait while preserving tanks & carries."""
    if count_needed <= 0:
        return []
    excl = exclude or set()
    pref = prefer_traits or set()
    base_board = list(current_board or [])
    emb_counts = emblem_trait_counts if emblem_trait_counts is not None else Counter({trait_id: 1})

    pool = []
    for c in catalog.champions.values():
        if trait_id not in c.traits or c.id in excl or c.cost >= 7:
            continue
        ul = SET19_UNLOCK_RULES.get(c.id)
        if ul and ul.get("is_hard_commit") and not allow_hard_commit:
            continue
        if not can_add_unit_unlock_safe(c.id, base_board, emb_counts, target_level, catalog):
            continue
        pool.append(c)

    def _unit_rank(c: Champion) -> float:
        score = _champion_power_score(c, meta_freq)
        shared_pref = sum(1 for t in c.traits if t in pref and t != trait_id)
        score += shared_pref * 24.0
        if _is_true_tank(c) and c.id in _TOP_FLEX_TANKS:
            score += 8.0
        # Gently prefer non-hard-commit units when another unit of same tier is equally strong
        ul = SET19_UNLOCK_RULES.get(c.id)
        if ul and ul.get("is_hard_commit") and trait_id not in emb_counts:
            score -= 10.0
        return score

    pool.sort(key=lambda c: (-_unit_rank(c), -c.cost, c.name))
    chosen: list[Champion] = []
    chosen_ids: set[str] = set()
    for c in pool:
        if len(chosen) >= count_needed:
            break
        if can_add_unit_unlock_safe(c.id, base_board + [x.id for x in chosen], emb_counts, target_level, catalog):
            chosen.append(c)
            chosen_ids.add(c.id)

    # Preserve native true tank presence (up to 2 when available in the trait's pool)
    pool_tanks = [c for c in pool if _is_true_tank(c)]
    target_native_tanks = min(len(pool_tanks), 2 if count_needed >= 4 else 1)
    while sum(1 for c in chosen if _is_true_tank(c)) < target_native_tanks:
        next_tank = next(
            (
                t
                for t in pool_tanks
                if t.id not in chosen_ids
                and can_add_unit_unlock_safe(t.id, base_board + [x.id for x in chosen], emb_counts, target_level, catalog)
            ),
            None,
        )
        if next_tank is None:
            break
        replace_idx = None
        for idx in range(len(chosen) - 1, -1, -1):
            if not _is_true_tank(chosen[idx]):
                replace_idx = idx
                break
        if replace_idx is None:
            break
        chosen_ids.discard(chosen[replace_idx].id)
        chosen[replace_idx] = next_tank
        chosen_ids.add(next_tank.id)

    # Likewise preserve at least 1 native carry if the trait pool has carries
    pool_carries = [c for c in pool if _is_true_carry(c)]
    if chosen and pool_carries and not any(_is_true_carry(c) for c in chosen):
        next_carry = next(
            (
                c
                for c in pool_carries
                if c.id not in chosen_ids
                and can_add_unit_unlock_safe(c.id, base_board + [x.id for x in chosen[:-1]], emb_counts, target_level, catalog)
            ),
            None,
        )
        if next_carry is not None:
            chosen[-1] = next_carry

    return [c.id for c in chosen]


def _pick_focused_non_native_holders(
    current_ids: list[str],
    slots_to_fill: int,
    required_holder_traits: Counter[str],
    catalog: CatalogProtocol,
    meta_freq: Counter[str],
    preferred_partner_trait: str | None = None,
) -> list[str]:
    """Fill remaining slots with cohesive, unlock-legal, role-balanced tanks & carries."""
    if slots_to_fill <= 0:
        return []
    chosen = list(current_ids)
    chosen_set = set(chosen)
    total_level = len(current_ids) + slots_to_fill
    min_tanks, ideal_tanks, max_tanks, min_carries, ideal_carries = _role_quotas(total_level)

    for step_idx in range(slots_to_fill):
        remaining_slots = slots_to_fill - step_idx
        board_trait_counts: Counter[str] = Counter()
        for cid in chosen:
            for tid in catalog.champions[cid].traits:
                board_trait_counts[tid] += 1

        true_tanks = sum(1 for cid in chosen if _is_true_tank(catalog.champions[cid]))
        true_carries = sum(1 for cid in chosen if _is_true_carry(catalog.champions[cid]))

        need_min_tanks = max(0, min_tanks - true_tanks)
        need_ideal_tanks = max(0, ideal_tanks - true_tanks)
        need_min_carries = max(0, min_carries - true_carries)
        need_ideal_carries = max(0, ideal_carries - true_carries)

        # Identify which emblem traits still urgently need non-native holders
        urgent_traits: list[str] = []
        for tid, e_cnt in required_holder_traits.items():
            current_non_native = sum(1 for cid in chosen if tid not in catalog.champions[cid].traits)
            if current_non_native < e_cnt:
                urgent_traits.append(tid)

        # Check if any offensive emblem currently lacks an on-role non-native holder on the board
        needs_on_role_carry_holder = False
        for tid in required_holder_traits:
            if tid in _TANK_TRAIT_IDS:
                continue
            has_good_holder = any(
                tid not in catalog.champions[cid].traits
                and _emblem_holder_affinity(catalog.champions[cid], tid)[0] >= 18.0
                for cid in chosen
            )
            if not has_good_holder:
                needs_on_role_carry_holder = True
                break

        must_pick_tank = remaining_slots <= need_min_tanks
        must_pick_carry = (not must_pick_tank) and (remaining_slots <= need_min_carries)

        best_cid: str | None = None
        best_score = -1e9

        for champ in catalog.champions.values():
            if champ.id in chosen_set:
                continue
            # Never pick 7-cost conditional units or Stage-2 Seraphine reroll as generic filler
            if champ.cost >= 7 or champ.id == "DA_Seraphine19_Indie":
                continue

            # Strictly block unlock-illegal units or conflicting hard early-game commit units!
            if not can_add_unit_unlock_safe(
                champ.id,
                chosen,
                required_holder_traits,
                total_level,
                catalog,
                strict_final=True,
            ):
                continue

            # If any emblem trait still lacks non-native holders, enforce non-native constraint
            if urgent_traits and any(tid in champ.traits for tid in urgent_traits):
                continue

            is_tank = _is_true_tank(champ)
            is_carry = _is_true_carry(champ)
            is_bruiser = _is_bruiser_frontline(champ)

            score = _champion_power_score(champ, meta_freq)

            # High bonus for strong emblem holder affinity on traits needing holders
            emblem_fit = 0.0
            for tid in (urgent_traits or list(required_holder_traits.keys())):
                if tid not in champ.traits:
                    aff, _ = _emblem_holder_affinity(champ, tid)
                    emblem_fit = max(emblem_fit, aff)
            score += emblem_fit * (0.45 if must_pick_tank else 1.05)

            # Focus on completing existing board traits (depth, NOT splashing 1/2 dead traits!)
            synergy_bonus = 0.0
            tank_trait_completed = False
            for tid in champ.traits:
                if tid == preferred_partner_trait:
                    synergy_bonus += 24.0
                trait = catalog.traits.get(tid)
                if trait is None or (len(trait.breakpoints) <= 1 and trait.breakpoints == [1]):
                    synergy_bonus += 3.0 if champ.cost >= 5 else 0.0
                    continue
                cur = board_trait_counts.get(tid, 0)
                if cur == 0:
                    continue
                old_bp = _active_breakpoint(trait.breakpoints, cur)
                new_bp = _active_breakpoint(trait.breakpoints, cur + 1)
                if new_bp is not None and (old_bp is None or new_bp > old_bp):
                    synergy_bonus += 24.0 + (new_bp * 2.5)
                    if tid in _TANK_TRAIT_IDS:
                        tank_trait_completed = True
                elif cur >= 1:
                    synergy_bonus += 6.0
            score += synergy_bonus

            # Strict Tank / Carry role balancing
            if must_pick_tank:
                if is_tank:
                    score += 200.0
                    if champ.id in _TOP_FLEX_TANKS:
                        score += 18.0
                    if champ.id == "DA_Shyvana19" and true_tanks == 0:
                        score -= 14.0
                    if tank_trait_completed:
                        score += 24.0
                else:
                    score -= 150.0
            elif must_pick_carry:
                if is_carry:
                    score += 200.0
                    if champ.cost >= 4:
                        score += 16.0
                else:
                    score -= 150.0
            else:
                if need_min_tanks > 0:
                    if is_tank:
                        score += 110.0
                        if champ.id in _TOP_FLEX_TANKS:
                            score += 16.0
                        if champ.id == "DA_Shyvana19" and true_tanks == 0:
                            score -= 14.0
                        if tank_trait_completed:
                            score += 22.0
                    else:
                        score -= 35.0
                elif need_min_carries > 0:
                    if is_carry:
                        score += 110.0
                        if champ.cost >= 4:
                            score += 14.0
                    else:
                        score -= 35.0
                elif (
                    remaining_slots == 1
                    and needs_on_role_carry_holder
                    and true_tanks >= min_tanks
                    and is_carry
                    and emblem_fit >= 18.0
                ):
                    score += 62.0 + (12.0 if is_bruiser else 0.0)
                elif need_ideal_tanks > 0:
                    if is_tank:
                        score += 64.0
                        if champ.id in _TOP_FLEX_TANKS:
                            score += 14.0
                        if tank_trait_completed:
                            score += 20.0
                    elif is_bruiser and emblem_fit >= 18.0:
                        score += 16.0
                elif need_ideal_carries > 0:
                    if is_carry and champ.cost >= 3:
                        score += 46.0
                elif true_tanks >= max_tanks and is_tank:
                    if not any(tid in _TANK_TRAIT_IDS for tid in required_holder_traits):
                        score -= 38.0

            if score > best_score:
                best_score = score
                best_cid = champ.id

        if best_cid is None:
            break
        chosen.append(best_cid)
        chosen_set.add(best_cid)

    return chosen[len(current_ids) :]


def _rebalance_board_roles(
    champ_ids: list[str],
    emblem_trait_counts: Counter[str],
    target_level: int,
    catalog: CatalogProtocol,
    meta_freq: Counter[str],
    protected_ids: set[str] | None = None,
    enforce_ideal_tanks: bool = False,
) -> list[str]:
    """Guarantee playable tank/carry balance AND 100% Set 19 unlock legality."""
    board = list(dict.fromkeys(cid for cid in champ_ids if cid in catalog.champions))
    if len(board) < 4:
        return board

    eff_lvl = max(target_level, len(board))
    min_tanks, ideal_tanks, _, min_carries, _ = _role_quotas(eff_lvl)
    desired_tanks = ideal_tanks if enforce_ideal_tanks else min_tanks
    prot = protected_ids or set()
    emblem_tids = set(emblem_trait_counts.keys())

    def _holders_valid(cand_board: list[str]) -> bool:
        for tid, e_cnt in emblem_trait_counts.items():
            req = min(e_cnt, len(cand_board))
            non_native = sum(1 for x in cand_board if tid not in catalog.champions[x].traits)
            if non_native < req:
                return False
        return True

    def _emblem_bp_value(cand_board: list[str]) -> tuple[int, int]:
        active_cnt = 0
        bp_sum = 0
        for tid, e_cnt in emblem_trait_counts.items():
            tr = catalog.traits.get(tid)
            if tr is None:
                continue
            native = sum(1 for x in cand_board if tid in catalog.champions[x].traits)
            non_native = len(cand_board) - native
            tot = native + min(e_cnt, non_native)
            bp = _active_breakpoint(tr.breakpoints, tot)
            if bp is not None:
                active_cnt += 1
                bp_sum += bp
        return active_cnt, bp_sum

    def _unit_synergy_on_board(cand: Champion, rest_board: list[str]) -> float:
        t_counts: Counter[str] = Counter()
        for cid in rest_board:
            for tid in catalog.champions[cid].traits:
                t_counts[tid] += 1
        score = _champion_power_score(cand, meta_freq)
        if _is_true_tank(cand):
            if cand.id in _TOP_FLEX_TANKS:
                score += 18.0
            if cand.id == "DA_Shyvana19" and not any(_is_true_tank(catalog.champions[x]) for x in rest_board):
                score -= 14.0
        for tid in cand.traits:
            tr = catalog.traits.get(tid)
            if tr is None:
                continue
            if tid in emblem_tids:
                score += 22.0
            cur = t_counts.get(tid, 0)
            if cur == 0:
                continue
            old_bp = _active_breakpoint(tr.breakpoints, cur)
            new_bp = _active_breakpoint(tr.breakpoints, cur + 1)
            if new_bp is not None and (old_bp is None or new_bp > old_bp):
                score += 28.0 + (18.0 if tid in _TANK_TRAIT_IDS else 0.0)
            else:
                score += 7.0
        return score

    # 0) First repair any unlock-illegal units (e.g. unsatisfied unlock prereqs or conflicting hard commits)
    for _ in range(len(board)):
        illegal_cids = [
            cid
            for cid in board
            if not can_add_unit_unlock_safe(
                cid,
                [x for x in board if x != cid],
                emblem_trait_counts,
                eff_lvl,
                catalog,
                strict_final=True,
            )
        ]
        if not illegal_cids:
            break
        # Prefer replacing non-protected illegal unit first
        drop_cid = next((c for c in illegal_cids if c not in prot), illegal_cids[0])
        drop_is_tank = _is_true_tank(catalog.champions[drop_cid])
        rest = [x for x in board if x != drop_cid]
        board_set = set(board)
        best_rep: str | None = None
        best_key_r: tuple[int, int, int, float] | None = None
        for cand in catalog.champions.values():
            if cand.id in board_set or cand.cost >= 7:
                continue
            if not can_add_unit_unlock_safe(cand.id, rest, emblem_trait_counts, eff_lvl, catalog, strict_final=True):
                continue
            cand_board = rest + [cand.id]
            if not _holders_valid(cand_board):
                continue
            same_role = 1 if (_is_true_tank(cand) == drop_is_tank) else 0
            bp_v = _emblem_bp_value(cand_board)
            syn = _unit_synergy_on_board(cand, rest)
            key_r = (same_role, bp_v[0], bp_v[1], syn)
            if best_key_r is None or key_r > best_key_r:
                best_key_r = key_r
                best_rep = cand.id
        if best_rep is None:
            break
        board[board.index(drop_cid)] = best_rep

    # 1) Ensure enough true tanks (strictly unlock-legal replacements!)
    while sum(1 for cid in board if _is_true_tank(catalog.champions[cid])) < desired_tanks:
        cur_tanks = sum(1 for cid in board if _is_true_tank(catalog.champions[cid]))
        cur_bp_val = _emblem_bp_value(board)
        strict_no_bp_loss = cur_tanks >= min_tanks

        droppable = [cid for cid in board if not _is_true_tank(catalog.champions[cid])]
        if not droppable:
            break
        non_prot_drop = [cid for cid in droppable if cid not in prot]
        if non_prot_drop:
            droppable = non_prot_drop

        board_set = set(board)
        tank_pool = [
            c
            for c in catalog.champions.values()
            if _is_true_tank(c) and c.cost < 7 and c.id not in board_set
        ]

        best_swap: tuple[str, str] | None = None
        best_key: tuple[int, int, float] | None = None

        for drop_cid in droppable:
            rest = [x for x in board if x != drop_cid]
            drop_power = _champion_power_score(catalog.champions[drop_cid], meta_freq)
            for tank in tank_pool:
                cand_board = rest + [tank.id]
                if not _holders_valid(cand_board):
                    continue
                if not can_add_unit_unlock_safe(tank.id, rest, emblem_trait_counts, eff_lvl, catalog, strict_final=True):
                    continue
                # Dropping drop_cid must not break another unit's unlock prerequisite (e.g. dropping Xayah breaks Janna!)
                if not check_board_unlock_compatibility(cand_board, emblem_trait_counts, eff_lvl, catalog)[0]:
                    continue
                new_bp = _emblem_bp_value(cand_board)
                if strict_no_bp_loss and new_bp < cur_bp_val:
                    continue
                syn = _unit_synergy_on_board(tank, rest) - (drop_power * 0.45)
                key = (new_bp[0], new_bp[1], syn)
                if best_key is None or key > best_key:
                    best_key = key
                    best_swap = (drop_cid, tank.id)

        if best_swap is None:
            break
        drop_cid, add_cid = best_swap
        board[board.index(drop_cid)] = add_cid

    # 2) Ensure enough true carries (strictly unlock-legal replacements!)
    while sum(1 for cid in board if _is_true_carry(catalog.champions[cid])) < min_carries:
        cur_bp_val = _emblem_bp_value(board)
        droppable = [cid for cid in board if _is_true_tank(catalog.champions[cid])]
        if not droppable:
            break
        non_prot_drop = [cid for cid in droppable if cid not in prot]
        if non_prot_drop:
            droppable = non_prot_drop

        board_set = set(board)
        carry_pool = [
            c
            for c in catalog.champions.values()
            if _is_true_carry(c) and 3 <= c.cost < 7 and c.id not in board_set
        ]

        best_swap = None
        best_key = None
        for drop_cid in droppable:
            rest = [x for x in board if x != drop_cid]
            drop_power = _champion_power_score(catalog.champions[drop_cid], meta_freq)
            for carry in carry_pool:
                cand_board = rest + [carry.id]
                if not _holders_valid(cand_board):
                    continue
                if not can_add_unit_unlock_safe(carry.id, rest, emblem_trait_counts, eff_lvl, catalog, strict_final=True):
                    continue
                if not check_board_unlock_compatibility(cand_board, emblem_trait_counts, eff_lvl, catalog)[0]:
                    continue
                new_bp = _emblem_bp_value(cand_board)
                if new_bp[0] == 0 and cur_bp_val[0] > 0:
                    continue
                aff_best = max(
                    (_emblem_holder_affinity(carry, tid)[0] for tid in emblem_tids if tid not in carry.traits),
                    default=0.0,
                )
                syn = _unit_synergy_on_board(carry, rest) + aff_best * 0.8 - (drop_power * 0.45)
                key = (new_bp[0], new_bp[1], syn)
                if best_key is None or key > best_key:
                    best_key = key
                    best_swap = (drop_cid, carry.id)

        if best_swap is None:
            break
        drop_cid, add_cid = best_swap
        board[board.index(drop_cid)] = add_cid

    return board


def _score_emblem_recommendation(
    progress_list: list[EmblemTraitProgress],
    traits_after: list[CompTraitSummary],
    placed_emblems: int,
    total_emblems: int,
    holders: list[EmblemHolderAssignment],
    champ_ids: list[str],
    catalog: CatalogProtocol,
    focus_mode: str,
    meta_comp: Comp | None = None,
    swaps_count: int = 0,
) -> tuple[float, str]:
    """Compute 0..100 fit score rewarding depth, tank/carry balance, AND real Set 19 unlock legality."""
    # 1. Breakpoint power & upgrade (max 38 pts)
    bp_pts = 0.0
    if progress_list:
        per_trait_scores: list[float] = []
        for prog in progress_list:
            t_score = 0.0
            if prog.active_breakpoint is not None:
                ratio = min(1.0, prog.active_breakpoint / max(1, prog.max_breakpoint))
                t_score += 20.0 * ratio
                if prog.is_prismatic:
                    t_score += 18.0
                elif prog.is_max:
                    t_score += 13.0
                elif prog.upgraded:
                    t_score += 9.0
                elif prog.active_breakpoint >= 4:
                    t_score += 6.0
            per_trait_scores.append(min(38.0, t_score))
        per_trait_scores.sort(reverse=True)
        bp_pts = sum(per_trait_scores) / len(per_trait_scores)
        if any(p.is_prismatic for p in progress_list):
            bp_pts = min(38.0, bp_pts + 5.0)
        elif any(p.is_max for p in progress_list):
            bp_pts = min(38.0, bp_pts + 3.0)

    # 2. Emblem utilization & holder quality (cost + on-role affinity, max 24 pts)
    util_ratio = placed_emblems / max(1, total_emblems)
    holder_quality = 0.0
    if holders:
        avg_cost = sum(min(h.cost, 5) for h in holders) / len(holders)
        aff_vals: list[float] = []
        for h in holders:
            ch = catalog.champions.get(h.champion_id)
            if ch is None:
                continue
            for eid in h.emblem_ids:
                item = catalog.items.get(eid)
                tr = resolve_emblem_trait(item, catalog) if item is not None else None
                if tr is not None:
                    aff_score, _ = _emblem_holder_affinity(ch, tr.id, tr.name_vi or tr.name)
                    aff_vals.append(min(1.0, aff_score / 30.0))
        avg_aff = (sum(aff_vals) / len(aff_vals)) if aff_vals else 0.7
        holder_quality = min(8.0, (avg_cost / 5.0) * 4.5 + avg_aff * 3.5)
    util_pts = 16.0 * util_ratio + holder_quality

    # 3. Focused synergy purity — rewards depth & cohesion, NOT wide multi-trait flex (max 15 pts)
    active_multi = [t for t in traits_after if t.active_breakpoint is not None and len(t.breakpoints) > 1]
    max_depth = max((t.active_breakpoint or 0 for t in active_multi), default=0)
    purity_pts = 0.0
    if max_depth >= 7:
        purity_pts += 10.0
    elif max_depth >= 5:
        purity_pts += 8.5
    elif max_depth >= 4:
        purity_pts += 7.0
    elif max_depth >= 3:
        purity_pts += 5.0

    if 1 <= len(active_multi) <= 4:
        purity_pts += 5.0
    elif len(active_multi) == 5:
        purity_pts += 3.5
    else:
        purity_pts += 1.0
    purity_pts = min(15.0, purity_pts)

    # 4. Real Tank / Carry balance & Set 19 Unlock Legality evaluation
    champs = [catalog.champions[cid] for cid in champ_ids if cid in catalog.champions]
    true_tanks = sum(1 for c in champs if _is_true_tank(c))
    bruisers = sum(1 for c in champs if _is_bruiser_frontline(c))
    true_carries = sum(1 for c in champs if _is_true_carry(c))
    has_active_tank_trait = any(
        t.id in _TANK_TRAIT_IDS and t.active_breakpoint is not None for t in traits_after
    )

    balance_delta = 0.0
    if true_tanks == 0:
        balance_delta = -18.0 if bruisers >= 2 else -28.0
    elif true_carries == 0:
        balance_delta = -28.0
    elif true_tanks == 1 and len(champs) >= 7:
        balance_delta = -4.5 if bruisers >= 1 else -11.0
    elif true_carries == 1 and len(champs) >= 7:
        balance_delta = -10.0
    elif true_tanks >= 3 and true_carries >= 2:
        balance_delta = 4.5 + (1.5 if has_active_tank_trait else 0.0)
    elif true_tanks >= 2 and true_carries >= 2:
        balance_delta = 2.0 + (1.5 if (has_active_tank_trait or bruisers >= 1) else 0.0)

    emb_counts_check = Counter({p.trait_id: p.emblem_count for p in progress_list})
    unlock_ok, _ = check_board_unlock_compatibility(
        champ_ids,
        emb_counts_check,
        max(len(champs), 8),
        catalog,
    )
    if not unlock_ok:
        balance_delta -= 32.0

    # Discourage forcing unrelated emblems onto a meta comp when only 1 of 3+ emblem traits truly fits
    if meta_comp is not None and len(progress_list) >= 3:
        deep_matches = sum(1 for p in progress_list if p.native_count >= 2 and p.active_breakpoint is not None)
        if deep_matches <= 1:
            balance_delta -= 7.0

    # 5. Meta strength or board unit quality (max 23 pts)
    if meta_comp is not None:
        tier_norm = _TIER_BASE_RANK.get(meta_comp.tier.upper(), 0.55)
        avg_norm = max(0.0, min(1.0, (5.8 - meta_comp.avg_placement) / 2.2))
        meta_pts = 13.0 * tier_norm + 10.0 * avg_norm
        if swaps_count == 0 and any(p.upgraded for p in progress_list):
            meta_pts = min(23.0, meta_pts + 2.0)
    else:
        avg_cost = sum(min(c.cost, 5) for c in champs) / max(1, len(champs))
        meta_pts = min(20.0, 8.5 + avg_cost * 2.5)

    # Mode preference weighting
    if focus_mode == "vertical":
        if meta_comp is None:
            bp_pts *= 1.12
            purity_pts *= 1.15
        elif any(p.is_max or p.is_prismatic for p in progress_list):
            bp_pts *= 1.08
    elif focus_mode == "meta":
        if meta_comp is not None:
            meta_pts *= 1.25
        else:
            meta_pts *= 0.88

    total = round(min(99.5, max(1.0, bp_pts + util_pts + purity_pts + meta_pts + balance_delta)), 1)

    if any(p.is_prismatic for p in progress_list) and total >= 82.0:
        eff_tier = "S+"
    elif total >= 82.0 or (meta_comp is not None and meta_comp.tier.upper() in {"S+", "S"} and total >= 74.0):
        eff_tier = "S"
    elif total >= 68.0:
        eff_tier = "A"
    elif total >= 54.0:
        eff_tier = "B"
    else:
        eff_tier = "C"

    # Hard tier caps: unlock-illegal boards -> C; 0-tank/0-carry boards -> B/C
    if not unlock_ok:
        eff_tier = "C"
    elif true_tanks == 0 or true_carries == 0:
        if eff_tier in {"S+", "S", "A"}:
            eff_tier = "B" if total >= 54.0 else "C"
    elif true_tanks == 1 and bruisers == 0 and len(champs) >= 7 and meta_comp is None:
        if eff_tier in {"S+", "S"}:
            eff_tier = "A"

    return total, eff_tier


def _build_synthesized_focused_comps(
    selected_emblems: list[EmblemInfo],
    emblem_trait_counts: Counter[str],
    target_level: int,
    focus_mode: str,
    catalog: CatalogProtocol,
    bis_map: dict[str, list[str]],
    meta_freq: Counter[str],
) -> list[EmblemCompRecommendation]:
    """Synthesize focused vertical, prismatic chase, and duo-vertical emblem boards."""
    results: list[EmblemCompRecommendation] = []
    pool_by_trait: dict[str, list[Champion]] = defaultdict(list)
    for champ in catalog.champions.values():
        for tid in champ.traits:
            pool_by_trait[tid].append(champ)

    ordered_traits = [tid for tid, _ in emblem_trait_counts.most_common()]

    def _finalize_synth(
        rec_id: str,
        name: str,
        strategy_type: str,
        strategy_label: str,
        champ_ids: list[str],
        board_level: int,
        extra_reasons: list[str],
        playstyle: str,
    ) -> EmblemCompRecommendation | None:
        unique_ids = list(dict.fromkeys(cid for cid in champ_ids if cid in catalog.champions))
        if not unique_ids:
            return None
        unlock_ok, _ = check_board_unlock_compatibility(unique_ids, emblem_trait_counts, board_level, catalog)
        if not unlock_ok:
            return None

        traits_after = _compute_traits_with_emblems(unique_ids, emblem_trait_counts, catalog)
        progress = _build_trait_progress(unique_ids, emblem_trait_counts, catalog, board_level)
        holders, placed = _assign_emblems_to_board(unique_ids, selected_emblems, catalog, meta_freq=meta_freq)
        core_items = _build_core_items_for_board(unique_ids, holders, bis_map, catalog)
        positioning = _auto_position_board(unique_ids, catalog, set(core_items.keys()))
        fit_score, tier = _score_emblem_recommendation(
            progress_list=progress,
            traits_after=traits_after,
            placed_emblems=placed,
            total_emblems=len(selected_emblems),
            holders=holders,
            champ_ids=unique_ids,
            catalog=catalog,
            focus_mode=focus_mode,
            meta_comp=None,
        )

        reasons: list[str] = list(extra_reasons)
        tank_names = [
            catalog.champions[cid].name
            for cid in unique_ids
            if _is_true_tank(catalog.champions[cid])
        ]
        carry_names = [
            catalog.champions[cid].name
            for cid in unique_ids
            if _is_true_carry(catalog.champions[cid])
        ]
        if len(tank_names) >= 2 and len(carry_names) >= 2:
            reasons.insert(
                0,
                f"Cân bằng công/thủ: {len(tank_names)} Tank tuyến trước ({', '.join(tank_names[:3])}) che chắn cho {len(carry_names)} chủ lực sát thương",
            )
        hard_groups = get_hard_commit_groups(unique_ids)
        if hard_groups:
            grp_desc = ", ".join(COMMIT_GROUP_LABELS_VI.get(g, g) for g in hard_groups)
            reasons.append(f"Lộ trình mở khóa đồng nhất: {grp_desc} (không xung đột điều kiện mở khóa đầu trận)")
        for prog in progress:
            if prog.is_prismatic:
                reasons.append(f"Chạm mốc tối thượng {prog.active_breakpoint} {prog.trait_name} (chỉ mở khóa hoặc tối ưu nhờ Ấn)")
            elif prog.is_max:
                reasons.append(f"Đạt mốc tối đa {prog.active_breakpoint}/{prog.max_breakpoint} {prog.trait_name} thuần hệ, không cần flex lan man")
            elif prog.active_breakpoint:
                reasons.append(f"Kích hoạt chắc chắn mốc {prog.active_breakpoint} {prog.trait_name} ({prog.native_count} tướng + {prog.emblem_count} Ấn)")
        if placed == len(selected_emblems):
            reasons.append(f"Tận dụng trọn vẹn {placed}/{len(selected_emblems)} Ấn trên tướng cầm ấn tối ưu")
        elif placed > 0:
            reasons.append(
                f"Gắn tối đa {placed}/{len(selected_emblems)} Ấn hợp lệ trên bàn cờ Cấp {board_level} "
                f"(tăng cấp hoặc dùng Vương Miện Chiến Thuật để gắn thêm Ấn dư)"
            )

        dedup_reasons = list(dict.fromkeys(reasons))[:5]

        star_levels: dict[str, int] = {}
        for cid in unique_ids:
            ch = catalog.champions.get(cid)
            cost = ch.cost if ch is not None else 1
            has_items = len(core_items.get(cid, [])) > 0
            if cost >= 5:
                star_levels[cid] = 2 if (has_items or board_level >= 9) else 1
            else:
                star_levels[cid] = 2

        early_def = _build_early_defense_plan(
            final_champs=unique_ids,
            final_holders=holders,
            final_core_items=core_items,
            final_level=board_level,
            selected_emblems=selected_emblems,
            emblem_trait_counts=emblem_trait_counts,
            catalog=catalog,
            bis_map=bis_map,
            meta_freq=meta_freq,
            meta_comp=None,
        )

        return EmblemCompRecommendation(
            id=rec_id,
            name=name,
            strategy_type=strategy_type,  # type: ignore[arg-type]
            strategy_label=strategy_label,
            tier=tier,
            fit_score=fit_score,
            based_on_comp_id=None,
            based_on_comp_name=None,
            avg_placement=None,
            win_rate=None,
            top4_rate=None,
            target_level=board_level,
            board_size=len(unique_ids),
            champions=unique_ids,
            core_items=core_items,
            traits=traits_after,
            emblem_holders=holders,
            emblem_trait_progress=progress,
            swaps=EmblemSwapPlan(),
            reasons=dedup_reasons,
            positioning=positioning,
            team_planner_code=catalog.build_team_planner_code(unique_ids),
            playstyle=playstyle,
            is_synthesized=True,
            star_levels=star_levels,
            early_defense=early_def,
        )

    # Case A: Single distinct emblem trait (any number of copies of the same emblem)
    if len(ordered_traits) == 1:
        tid = ordered_traits[0]
        e_cnt = emblem_trait_counts[tid]
        trait = catalog.traits.get(tid)
        if trait is None:
            return results
        t_name = trait.name_vi or trait.name or tid
        pool = pool_by_trait.get(tid, [])
        pool_sz = len(pool)

        # 1) Primary pure vertical board at target_level
        best_bp = _highest_reachable_bp(trait, pool_sz, e_cnt, target_level)
        native_needed = max(0, best_bp - e_cnt)
        effective_e_cnt = min(e_cnt, target_level)
        native_cap = max(0, min(pool_sz, target_level - effective_e_cnt))
        native_take = min(native_needed, native_cap)
        if native_take == 0 and pool_sz > 0 and target_level > effective_e_cnt:
            native_take = min(1, target_level - effective_e_cnt)

        native_ids = _pick_best_native_units(
            tid,
            native_take,
            catalog,
            meta_freq,
            emblem_trait_counts=emblem_trait_counts,
            target_level=target_level,
        )

        partner_counts: Counter[str] = Counter()
        for cid in native_ids:
            for stid in catalog.champions[cid].traits:
                if stid == tid:
                    continue
                st = catalog.traits.get(stid)
                if st and len(st.breakpoints) > 1:
                    partner_counts[stid] += 1
        top_partners = [ptid for ptid, _ in partner_counts.most_common(2)]
        primary_partner = top_partners[0] if top_partners else None

        fill_slots = max(0, target_level - len(native_ids))
        holders_and_support = _pick_focused_non_native_holders(
            native_ids,
            fill_slots,
            emblem_trait_counts,
            catalog,
            meta_freq,
            preferred_partner_trait=primary_partner,
        )
        board_1 = _rebalance_board_roles(
            native_ids + holders_and_support,
            emblem_trait_counts,
            target_level,
            catalog,
            meta_freq,
            enforce_ideal_tanks=True,
        )
        actual_bp_1 = _active_breakpoint(
            trait.breakpoints,
            sum(1 for cid in board_1 if tid in catalog.champions[cid].traits)
            + min(e_cnt, sum(1 for cid in board_1 if tid not in catalog.champions[cid].traits)),
        ) or best_bp

        dropped_count = max(0, min(pool_sz, actual_bp_1) - sum(1 for cid in board_1 if tid in catalog.champions[cid].traits))
        extra_1: list[str] = []
        if dropped_count > 0:
            extra_1.append(
                f"Bỏ {dropped_count} tướng {t_name} giá thấp, thay bằng tướng 4–5 vàng cầm Ấn vẫn giữ đủ mốc {actual_bp_1} {t_name}"
            )
        if e_cnt > actual_bp_1:
            extra_1.append(
                f"Sở hữu {e_cnt}× Ấn {t_name} vượt mốc tối đa ({actual_bp_1}), kết hợp dàn Tank + Chủ lực 4–5 vàng cực mạnh"
            )

        is_prism_now = actual_bp_1 >= 10 or actual_bp_1 > pool_sz
        strat_type = "prismatic" if is_prism_now else "vertical"
        strat_label = "Mốc Kim Cương" if is_prism_now else "Thuần Hệ Tối Đa"
        partner_suffix = ""
        if primary_partner and primary_partner in catalog.traits:
            partner_trait = catalog.traits[primary_partner]
            p_cnt = sum(1 for cid in board_1 if primary_partner in catalog.champions[cid].traits)
            p_bp = _active_breakpoint(partner_trait.breakpoints, p_cnt)
            if p_bp:
                partner_suffix = f" · {p_bp} {partner_trait.name_vi or partner_trait.name}"

        rec_1 = _finalize_synth(
            rec_id=f"synth-vertical-{_slugify(t_name)}-{e_cnt}e-lv{target_level}",
            name=f"{actual_bp_1} {t_name} Thuần Hệ{partner_suffix}",
            strategy_type=strat_type,
            strategy_label=strat_label,
            champ_ids=board_1,
            board_level=target_level,
            extra_reasons=extra_1,
            playstyle=f"Thuần {t_name} (Cấp {target_level})",
        )
        if rec_1:
            results.append(rec_1)

        # 2) Secondary focused variant
        if len(top_partners) >= 2 and fill_slots >= 2:
            alt_partner = top_partners[1]
            alt_fill = _pick_focused_non_native_holders(
                native_ids,
                fill_slots,
                emblem_trait_counts,
                catalog,
                meta_freq,
                preferred_partner_trait=alt_partner,
            )
            board_2 = _rebalance_board_roles(
                native_ids + alt_fill,
                emblem_trait_counts,
                target_level,
                catalog,
                meta_freq,
                enforce_ideal_tanks=True,
            )
            if set(board_2) != set(board_1):
                alt_tr = catalog.traits[alt_partner]
                alt_cnt = sum(1 for cid in board_2 if alt_partner in catalog.champions[cid].traits)
                alt_bp = _active_breakpoint(alt_tr.breakpoints, alt_cnt)
                actual_bp_2 = _active_breakpoint(
                    trait.breakpoints,
                    sum(1 for cid in board_2 if tid in catalog.champions[cid].traits)
                    + min(e_cnt, sum(1 for cid in board_2 if tid not in catalog.champions[cid].traits)),
                ) or best_bp
                alt_name = (
                    f"{actual_bp_2} {t_name} · {alt_bp} {alt_tr.name_vi or alt_tr.name}"
                    if alt_bp
                    else f"{actual_bp_2} {t_name} · Khung {alt_tr.name_vi or alt_tr.name}"
                )
                rec_2 = _finalize_synth(
                    rec_id=f"synth-vertical-alt-{_slugify(t_name)}-{_slugify(alt_tr.name)}-{e_cnt}e-lv{target_level}",
                    name=alt_name,
                    strategy_type="duo_vertical",
                    strategy_label="Cặp Hệ Trọng Tâm",
                    champ_ids=board_2,
                    board_level=target_level,
                    extra_reasons=[
                        f"Xoay quanh 2 trục chính {t_name} + {alt_tr.name_vi or alt_tr.name} gọn gàng, đầy đủ dàn chống chịu và chủ lực"
                    ],
                    playstyle=f"Trọng tâm Cấp {target_level}",
                )
                if rec_2:
                    results.append(rec_2)

        # 3) Prismatic Chase Cap variant at Level 10 if emblem count unlocks a 10+ breakpoint beyond target_level
        max_lv10_bp = _highest_reachable_bp(trait, pool_sz, e_cnt, 10)
        if max_lv10_bp > best_bp and max_lv10_bp >= 10:
            chase_native_needed = max(0, max_lv10_bp - e_cnt)
            chase_native = _pick_best_native_units(
                tid,
                min(pool_sz, chase_native_needed),
                catalog,
                meta_freq,
                emblem_trait_counts=emblem_trait_counts,
                target_level=10,
            )
            chase_fill = _pick_focused_non_native_holders(
                chase_native,
                max(0, 10 - len(chase_native)),
                emblem_trait_counts,
                catalog,
                meta_freq,
                preferred_partner_trait=primary_partner,
            )
            chase_board = _rebalance_board_roles(
                chase_native + chase_fill,
                emblem_trait_counts,
                10,
                catalog,
                meta_freq,
                enforce_ideal_tanks=False,
            )
            rec_chase = _finalize_synth(
                rec_id=f"synth-prismatic-{_slugify(t_name)}-{max_lv10_bp}-{e_cnt}e",
                name=f"{max_lv10_bp} {t_name} Kim Cương (Cấp 10)",
                strategy_type="prismatic",
                strategy_label="Mốc Kim Cương",
                champ_ids=chase_board,
                board_level=10,
                extra_reasons=[
                    f"Với {e_cnt}× Ấn {t_name}, lên Cấp 10 (hoặc +1 slot) mở khóa mốc Kim Cương {max_lv10_bp} {t_name} gần như thắng tuyệt đối"
                ],
                playstyle="Fast 10 Kim Cương",
            )
            if rec_chase:
                results.append(rec_chase)

        return results

    # Case B: Multiple distinct emblem traits (any number of emblems across >=2 traits)
    distinct_set = set(ordered_traits)
    min_tanks_q, ideal_tanks_q, _, min_carries_q, _ = _role_quotas(target_level)

    plan_specs: list[tuple[list[str], int]] = [(ordered_traits, ideal_tanks_q)]
    if len(ordered_traits) >= 2:
        plan_specs.append(([ordered_traits[1], ordered_traits[0]] + ordered_traits[2:], min_tanks_q))
    if len(ordered_traits) >= 3:
        plan_specs.append(([ordered_traits[2], ordered_traits[0], ordered_traits[1]] + ordered_traits[3:], ideal_tanks_q))
    if ideal_tanks_q > min_tanks_q:
        plan_specs.append((ordered_traits, min_tanks_q))

    for idx_orient, (trait_order, reserve_tanks) in enumerate(plan_specs):
        primary_tid = trait_order[0]
        primary_trait = catalog.traits.get(primary_tid)
        if primary_trait is None:
            continue

        chosen: list[str] = []
        chosen_set: set[str] = set()

        def _can_add_balanced(cid: str, current: list[str]) -> bool:
            cand_board = current + [cid]
            rem_slots = target_level - len(cand_board)
            # 0) Strictly obey Set 19 unlock compatibility & prevent hard-commit conflicts!
            if not can_add_unit_unlock_safe(cid, current, emblem_trait_counts, target_level, catalog):
                return False
            # 1) Never starve required non-native emblem holders
            for tid, e_cnt in emblem_trait_counts.items():
                non_native_now = sum(1 for x in cand_board if tid not in catalog.champions[x].traits)
                required_holders = min(e_cnt, target_level)
                if non_native_now + rem_slots < required_holders:
                    return False
            # 2) Never let carries consume reserved true-tank slots (or tanks starve carries)
            cand_champ = catalog.champions[cid]
            tanks_now = sum(1 for x in cand_board if _is_true_tank(catalog.champions[x]))
            carries_now = sum(1 for x in cand_board if _is_true_carry(catalog.champions[x]))
            if not _is_true_tank(cand_champ) and tanks_now + rem_slots < reserve_tanks:
                return False
            if not _is_true_carry(cand_champ) and carries_now + rem_slots < min_carries_q:
                return False
            return True

        # Step 1: Anchor unlock-safe bridge champions sharing 2+ selected emblem traits
        bridges = [
            c
            for c in catalog.champions.values()
            if c.cost < 7 and sum(1 for t in c.traits if t in distinct_set) >= 2
        ]
        bridges.sort(
            key=lambda c: (
                -sum(1 for t in c.traits if t in distinct_set),
                0 if _is_true_tank(c) else 1,
                0 if primary_tid in c.traits else 1,
                -_champion_power_score(c, meta_freq),
            )
        )

        for bchamp in bridges:
            if len(chosen) >= target_level:
                break
            if _can_add_balanced(bchamp.id, chosen):
                chosen.append(bchamp.id)
                chosen_set.add(bchamp.id)

        # Step 2: Push primary emblem trait to highest clean breakpoint, then secondary emblem traits
        for tid_idx, tid in enumerate(trait_order):
            tr = catalog.traits.get(tid)
            if tr is None:
                continue
            e_cnt = emblem_trait_counts[tid]
            pool_sz = len(pool_by_trait.get(tid, []))
            bps = _practical_breakpoints(tr, pool_sz, e_cnt, max_slots=target_level)
            cur_native = sum(1 for cid in chosen if tid in catalog.champions[cid].traits)
            cur_total = cur_native + e_cnt
            cur_tanks = sum(1 for cid in chosen if _is_true_tank(catalog.champions[cid]))
            tank_slots_still_needed = max(0, reserve_tanks - cur_tanks)

            if tid_idx == 0:
                reserve_sec = sum(
                    max(
                        0,
                        (min(catalog.traits[ot].breakpoints) if catalog.traits[ot].breakpoints else 2)
                        - emblem_trait_counts[ot]
                        - sum(1 for cid in chosen if ot in catalog.champions[cid].traits),
                    )
                    for ot in trait_order[1:]
                    if ot in catalog.traits
                )
                non_tank_budget = max(
                    0,
                    target_level - len(chosen) - tank_slots_still_needed - min(reserve_sec, max(0, target_level - len(chosen) - tank_slots_still_needed - 1)),
                )
                pool_has_tanks = sum(1 for c in pool_by_trait.get(tid, []) if _is_true_tank(c) and c.id not in chosen_set)
                avail_for_primary = non_tank_budget + min(pool_has_tanks, tank_slots_still_needed)
                target_bp = _highest_reachable_bp(tr, pool_sz, e_cnt, min(target_level, cur_native + avail_for_primary + e_cnt))
            else:
                min_bp = bps[0] if bps else 2
                target_bp = min_bp
                if cur_total >= min_bp:
                    pool_has_tanks = sum(1 for c in pool_by_trait.get(tid, []) if _is_true_tank(c) and c.id not in chosen_set)
                    eff_free = max(0, target_level - len(chosen) - max(0, tank_slots_still_needed - pool_has_tanks))
                    for bp in bps:
                        if bp <= cur_total + eff_free and bp <= 4:
                            target_bp = bp

            need = max(0, target_bp - cur_total)
            if need <= 0:
                continue

            candidates = _pick_best_native_units(
                tid,
                min(need + 4, pool_sz),
                catalog,
                meta_freq,
                exclude=chosen_set,
                prefer_traits=distinct_set,
                current_board=chosen,
                emblem_trait_counts=emblem_trait_counts,
                target_level=target_level,
            )
            added = 0
            for cid in candidates:
                if added >= need or len(chosen) >= target_level:
                    break
                if _can_add_balanced(cid, chosen):
                    chosen.append(cid)
                    chosen_set.add(cid)
                    added += 1

        # Step 3: Fill remaining slots up to target_level cleanly (unlock-legal Tanks + Carries)
        rem = max(0, target_level - len(chosen))
        if rem > 0:
            filler = _pick_focused_non_native_holders(
                chosen,
                rem,
                emblem_trait_counts,
                catalog,
                meta_freq,
                preferred_partner_trait=trait_order[1] if len(trait_order) > 1 else None,
            )
            chosen.extend(filler)

        # Step 4: Deterministic role-balance & unlock-legality safeguard
        chosen = _rebalance_board_roles(
            chosen,
            emblem_trait_counts,
            target_level,
            catalog,
            meta_freq,
            enforce_ideal_tanks=(reserve_tanks >= ideal_tanks_q),
        )

        # Build concise title showing active breakpoints of selected emblem traits
        title_parts: list[str] = []
        for tid in trait_order[:3]:
            tr = catalog.traits.get(tid)
            if tr is None:
                continue
            n_cnt = sum(1 for cid in chosen if tid in catalog.champions[cid].traits)
            non_n = len(chosen) - n_cnt
            tot = n_cnt + min(emblem_trait_counts[tid], non_n)
            bp = _active_breakpoint(tr.breakpoints, tot)
            if bp:
                title_parts.append(f"{bp} {tr.name_vi or tr.name}")
        board_name = " + ".join(title_parts) if title_parts else f"Đội Hình Trọng Tâm {primary_trait.name_vi or primary_trait.name}"

        bridge_names = [
            catalog.champions[cid].name
            for cid in chosen
            if sum(1 for t in catalog.champions[cid].traits if t in distinct_set) >= 2
        ]
        extra_reasons: list[str] = []
        if bridge_names:
            extra_reasons.append(
                f"Tướng cầu nối {', '.join(bridge_names[:3])} liên kết trực tiếp bộ Ấn, giữ khung đội hình gọn và sâu"
            )
        else:
            extra_reasons.append(
                "Tập trung tối đa vào đúng tộc/hệ của các Ấn đang có thay vì dàn trải nhiều hệ lẻ"
            )

        rec = _finalize_synth(
            rec_id=f"synth-duo-{idx_orient}-{'-'.join(_slugify(t) for t in trait_order[:3])}-lv{target_level}",
            name=board_name,
            strategy_type="duo_vertical",
            strategy_label="Cặp Hệ Trọng Tâm" if len(ordered_traits) == 2 else "Bộ Ấn Trọng Tâm",
            champ_ids=chosen,
            board_level=target_level,
            extra_reasons=extra_reasons,
            playstyle=f"Trọng tâm Ấn (Cấp {target_level})",
        )
        if rec:
            results.append(rec)

    return results


def _adapt_meta_comps_for_emblems(
    comps: list[Comp],
    selected_emblems: list[EmblemInfo],
    emblem_trait_counts: Counter[str],
    target_level: int,
    focus_mode: str,
    catalog: CatalogProtocol,
    bis_map: dict[str, list[str]],
    meta_freq: Counter[str],
) -> list[EmblemCompRecommendation]:
    """Evaluate and upgrade live Patch 19.2 meta comps while strictly respecting Set 19 unlock rules."""
    results: list[EmblemCompRecommendation] = []
    emblem_tids = set(emblem_trait_counts.keys())

    for comp in comps:
        comp_champs: list[str] = []
        for raw_cid in comp.champions:
            champ = catalog.resolve_champion(raw_cid)
            cid = champ.id if champ else raw_cid
            if cid in catalog.champions and cid not in comp_champs:
                comp_champs.append(cid)
        if not comp_champs:
            continue

        comp_core_items: dict[str, list[str]] = {}
        for raw_cid, raw_items in comp.core_items.items():
            champ = catalog.resolve_champion(raw_cid)
            cid = champ.id if champ else raw_cid
            if cid in comp_champs and raw_items:
                resolved_items: list[str] = []
                for ri in raw_items:
                    it = catalog.resolve_item(ri)
                    resolved_items.append(it.id if it else ri)
                comp_core_items[cid] = resolved_items
        core_set = set(comp_core_items.keys())

        orig_tanks = sum(1 for cid in comp_champs if _is_true_tank(catalog.champions[cid]))
        orig_carries = sum(1 for cid in comp_champs if _is_true_carry(catalog.champions[cid]))
        min_keep_tanks = min(2, orig_tanks)
        min_keep_carries = min(2, orig_carries)
        comp_hard_groups = get_hard_commit_groups(comp_champs)

        # Compute base trait counts on this meta comp
        base_trait_counts: Counter[str] = Counter()
        for cid in comp_champs:
            for tid in catalog.champions[cid].traits:
                base_trait_counts[tid] += 1

        # Real relevance check: comp must genuinely match selected emblem traits
        matched_emblem_traits = 0
        strong_native_match = False
        for tid, e_cnt in emblem_trait_counts.items():
            tr = catalog.traits.get(tid)
            if tr is None:
                continue
            native = base_trait_counts.get(tid, 0)
            min_bp = min(tr.breakpoints) if tr.breakpoints else 2
            if native >= 2:
                matched_emblem_traits += 1
                strong_native_match = True
            elif native >= 1 and native + e_cnt >= min_bp:
                matched_emblem_traits += 1
        if matched_emblem_traits == 0:
            continue
        # For 3+ distinct emblem traits, require genuine multi-trait overlap OR strong vertical core (>=2 native)
        if len(emblem_trait_counts) >= 3 and matched_emblem_traits < 2 and not strong_native_match:
            continue

        adapted_champs = list(comp_champs)
        cut_ids: list[str] = []
        add_ids: list[str] = []
        swap_notes: list[str] = []
        strategy_type = "meta_upgrade"
        strategy_label = "Nâng Cấp Bài Meta"

        def _safe_to_cut_role(cid: str, incoming_cid: str | None = None) -> bool:
            ch = catalog.champions[cid]
            inc = catalog.champions[incoming_cid] if incoming_cid and incoming_cid in catalog.champions else None
            if _is_true_tank(ch):
                tanks_now = sum(1 for x in adapted_champs if _is_true_tank(catalog.champions[x]))
                tanks_after = tanks_now - 1 + (1 if (inc and _is_true_tank(inc)) else 0)
                if tanks_after < min_keep_tanks:
                    return False
            if _is_true_carry(ch):
                carries_now = sum(1 for x in adapted_champs if _is_true_carry(catalog.champions[x]))
                carries_after = carries_now - 1 + (1 if (inc and _is_true_carry(inc)) else 0)
                if carries_after < min_keep_carries:
                    return False
            # Never break existing unlock prerequisites (e.g. cutting Karthus breaks Mordekaiser's 3 Pentakill,
            # cutting Xayah breaks Janna/LeeSin/Wukong, cutting Annie breaks Tibbers!)
            cand_after = [x for x in adapted_champs if x != cid] + ([incoming_cid] if incoming_cid else [])
            if not check_board_unlock_compatibility(
                cand_after,
                emblem_trait_counts,
                max(target_level, len(cand_after)),
                catalog,
            )[0]:
                return False
            return True

        # 1) Clean breakpoint upgrades — strictly unlock-legal (NEVER add conflicting early-commit unlocks!)
        for tid, e_cnt in emblem_trait_counts.most_common():
            tr = catalog.traits.get(tid)
            if tr is None:
                continue
            native_units = [cid for cid in adapted_champs if tid in catalog.champions[cid].traits]
            bps = sorted(tr.breakpoints or [])
            if not bps:
                continue
            cur_bp = _active_breakpoint(bps, len(native_units))
            with_emb_bp = _active_breakpoint(bps, len(native_units) + e_cnt)

            # Case 1a: Already at same breakpoint even with emblem -> upgrade weak trait-bot safely
            if cur_bp is not None and with_emb_bp == cur_bp and len(native_units) + e_cnt > cur_bp:
                surplus = (len(native_units) + e_cnt) - cur_bp
                removable = [
                    cid
                    for cid in native_units
                    if cid not in core_set
                    and catalog.champions[cid].cost <= 3
                    and cid not in {u for us in comp_hard_groups.values() for u in us}
                ]
                removable.sort(key=lambda cid: (catalog.champions[cid].cost, catalog.champions[cid].name))
                to_cut: list[str] = []
                for cid in removable[: min(surplus, 2)]:
                    # Only cut if remaining board keeps unlock legality
                    trial = [x for x in adapted_champs if x != cid and x not in to_cut]
                    if check_board_unlock_compatibility(trial, emblem_trait_counts, max(target_level, len(adapted_champs)), catalog)[0]:
                        to_cut.append(cid)
                if to_cut:
                    for cid in to_cut:
                        adapted_champs.remove(cid)
                        cut_ids.append(cid)
                    replacements = _pick_focused_non_native_holders(
                        adapted_champs,
                        len(to_cut),
                        emblem_trait_counts,
                        catalog,
                        meta_freq,
                    )
                    for rcid in replacements:
                        if rcid not in adapted_champs:
                            adapted_champs.append(rcid)
                            add_ids.append(rcid)
                    if replacements:
                        cut_names = ", ".join(catalog.champions[c].name for c in to_cut)
                        add_names = ", ".join(catalog.champions[c].name for c in replacements)
                        swap_notes.append(
                            f"Cắt {cut_names} (giá thấp), thay bằng {add_names} cầm Ấn vẫn giữ đủ mốc {cur_bp} {tr.name_vi or tr.name}"
                        )
                        strategy_type = "cap_swap"
                        strategy_label = "Cắt Tướng Yếu · Nâng Cap"

            # Case 1b: 1 unit short of jumping to the next major breakpoint -> ONLY add 100% unlock-legal units!
            else:
                # Never force-swap a meta comp unit just to create a fake 0-native splash of an unrelated trait!
                if len(native_units) == 0 and len(adapted_champs) >= target_level:
                    continue
                next_bps = [bp for bp in bps if bp > (with_emb_bp or 0) and bp <= min(len(adapted_champs) + 1, target_level)]
                if next_bps:
                    nxt = next_bps[0]
                    gap = nxt - (len(native_units) + e_cnt)
                    if gap == 1:
                        missing_natives = _pick_best_native_units(
                            tid,
                            3,
                            catalog,
                            meta_freq,
                            exclude=set(adapted_champs),
                            current_board=adapted_champs,
                            emblem_trait_counts=emblem_trait_counts,
                            target_level=max(target_level, len(adapted_champs)),
                            allow_hard_commit=(len(native_units) >= 2),
                        )
                        if missing_natives:
                            add_cid = missing_natives[0]
                            if len(adapted_champs) < target_level:
                                if check_board_unlock_compatibility(
                                    adapted_champs + [add_cid],
                                    emblem_trait_counts,
                                    target_level,
                                    catalog,
                                )[0]:
                                    adapted_champs.append(add_cid)
                                    add_ids.append(add_cid)
                                    swap_notes.append(
                                        f"Thêm {catalog.champions[add_cid].name} (Cấp {target_level}) kết hợp Ấn để bứt lên mốc {nxt} {tr.name_vi or tr.name}"
                                    )
                            else:
                                fillers = [
                                    cid
                                    for cid in adapted_champs
                                    if cid not in core_set
                                    and not any(t in emblem_tids for t in catalog.champions[cid].traits)
                                    and _safe_to_cut_role(cid, add_cid)
                                ]
                                fillers.sort(key=lambda cid: (catalog.champions[cid].cost, meta_freq.get(cid, 0)))
                                if fillers:
                                    cut_cid = fillers[0]
                                    adapted_champs.remove(cut_cid)
                                    adapted_champs.append(add_cid)
                                    cut_ids.append(cut_cid)
                                    add_ids.append(add_cid)
                                    swap_notes.append(
                                        f"Đổi {catalog.champions[cut_cid].name} → {catalog.champions[add_cid].name} + Ấn để bứt mốc {nxt} {tr.name_vi or tr.name}"
                                    )

        # Ensure every emblem has enough non-native holders on board
        for tid, e_cnt in emblem_trait_counts.items():
            non_native_now = sum(1 for cid in adapted_champs if tid not in catalog.champions[cid].traits)
            if non_native_now < e_cnt:
                shortfall = e_cnt - non_native_now
                natives = [
                    cid
                    for cid in adapted_champs
                    if tid in catalog.champions[cid].traits and cid not in core_set
                ]
                natives.sort(key=lambda cid: (catalog.champions[cid].cost, catalog.champions[cid].name))
                for cut_cid in natives[:shortfall]:
                    adapted_champs.remove(cut_cid)
                    cut_ids.append(cut_cid)
                new_holders = _pick_focused_non_native_holders(
                    adapted_champs,
                    min(shortfall, max(0, target_level - len(adapted_champs))),
                    emblem_trait_counts,
                    catalog,
                    meta_freq,
                )
                for nh in new_holders:
                    adapted_champs.append(nh)
                    add_ids.append(nh)

        # Trim if board exceeds target_level by dropping weakest non-core filler while preserving frontline tanks & unlocks
        while len(adapted_champs) > target_level:
            drop_cands = [
                cid
                for cid in adapted_champs
                if cid not in core_set and cid not in add_ids and _safe_to_cut_role(cid)
            ]
            if not drop_cands:
                drop_cands = [
                    cid
                    for cid in adapted_champs
                    if cid not in core_set and cid not in add_ids
                ]
            if not drop_cands:
                break
            drop_cands.sort(
                key=lambda cid: (
                    1 if any(t in emblem_tids for t in catalog.champions[cid].traits) else 0,
                    catalog.champions[cid].cost,
                )
            )
            adapted_champs.remove(drop_cands[0])

        # Protect tank/carry balance AND unlock legality after swaps
        cur_tanks_meta = sum(1 for cid in adapted_champs if _is_true_tank(catalog.champions[cid]))
        cur_carries_meta = sum(1 for cid in adapted_champs if _is_true_carry(catalog.champions[cid]))
        unlock_valid_meta, _ = check_board_unlock_compatibility(
            adapted_champs,
            emblem_trait_counts,
            max(target_level, len(adapted_champs)),
            catalog,
        )
        if cur_tanks_meta < min_keep_tanks or cur_carries_meta < min_keep_carries or not unlock_valid_meta:
            adapted_champs = _rebalance_board_roles(
                adapted_champs,
                emblem_trait_counts,
                max(target_level, len(adapted_champs)),
                catalog,
                meta_freq,
                protected_ids=core_set,
                enforce_ideal_tanks=False,
            )

        # Final hard unlock-legality gate: NEVER recommend an adapted meta board with impossible unlock conflicts!
        if not check_board_unlock_compatibility(
            adapted_champs,
            emblem_trait_counts,
            max(target_level, len(adapted_champs)),
            catalog,
        )[0]:
            continue

        traits_after = _compute_traits_with_emblems(adapted_champs, emblem_trait_counts, catalog)
        progress = _build_trait_progress(adapted_champs, emblem_trait_counts, catalog, target_level)

        # Skip meta comps where NO emblem trait reaches an active breakpoint
        if not any(p.active_breakpoint is not None for p in progress):
            continue

        holders, placed = _assign_emblems_to_board(
            adapted_champs,
            selected_emblems,
            catalog,
            core_item_champs=core_set,
            meta_freq=meta_freq,
        )
        if placed == 0:
            continue

        # Merge comp's real core items with emblem assignments
        merged_core: dict[str, list[str]] = {cid: list(its) for cid, its in comp_core_items.items() if cid in adapted_champs}
        for h in holders:
            existing = list(merged_core.get(h.champion_id, []))
            for eid in h.emblem_ids:
                if eid not in existing:
                    existing.insert(0, eid)
            merged_core[h.champion_id] = existing[:3]

        # Preserve comp's original positioning for unchanged units, auto-position added ones
        positioning: dict[str, int] = {}
        used_slots: set[int] = set()
        for raw_cid, slot in (comp.positioning or {}).items():
            champ = catalog.resolve_champion(raw_cid)
            cid = champ.id if champ else raw_cid
            if cid in adapted_champs and isinstance(slot, int) and 0 <= slot < 28 and slot not in used_slots:
                positioning[cid] = slot
                used_slots.add(slot)
        missing_pos = [cid for cid in adapted_champs if cid not in positioning]
        if missing_pos:
            auto_pos = _auto_position_board(adapted_champs, catalog, set(merged_core.keys()))
            for cid in missing_pos:
                slot = auto_pos.get(cid)
                if slot is not None and slot not in used_slots:
                    positioning[cid] = slot
                    used_slots.add(slot)
                else:
                    for s in range(28):
                        if s not in used_slots:
                            positioning[cid] = s
                            used_slots.add(s)
                            break

        if any(p.is_prismatic for p in progress):
            strategy_type = "prismatic"
            strategy_label = "Mốc Kim Cương · Meta"
        elif any(p.is_max and p.upgraded for p in progress):
            strategy_type = "vertical"
            strategy_label = "Bứt Mốc Tối Đa"
        elif any(p.upgraded for p in progress):
            strategy_type = "meta_upgrade"
            strategy_label = "Bứt Mốc Meta"

        fit_score, eff_tier = _score_emblem_recommendation(
            progress_list=progress,
            traits_after=traits_after,
            placed_emblems=placed,
            total_emblems=len(selected_emblems),
            holders=holders,
            champ_ids=adapted_champs,
            catalog=catalog,
            focus_mode=focus_mode,
            meta_comp=comp,
            swaps_count=len(cut_ids) + len(add_ids),
        )

        reasons: list[str] = []
        for prog in progress:
            if prog.is_prismatic:
                reasons.append(f"Mở khóa mốc tối thượng {prog.active_breakpoint} {prog.trait_name} trên nền bài meta {comp.tier}")
            elif prog.upgraded:
                prev_txt = str(prog.base_breakpoint or prog.native_count)
                reasons.append(f"Bứt mốc {prog.trait_name}: {prev_txt} → {prog.active_breakpoint} nhờ Ấn")
            elif prog.is_max:
                reasons.append(f"Giữ vững mốc tối đa {prog.active_breakpoint} {prog.trait_name} với đội hình chất lượng cao hơn")
        reasons.extend(swap_notes)
        if comp.avg_placement <= 4.45:
            reasons.append(f"Bài meta hạng {comp.tier} ổn định (Hạng TB {comp.avg_placement:.2f} · Top 4 {comp.top4_rate or 0:.1f}%)")
        if placed == len(selected_emblems) and len(selected_emblems) >= 2:
            reasons.append(f"Tận dụng đủ {placed}/{len(selected_emblems)} Ấn đang có")

        # Infer playstyle label
        max_core_cost = max((catalog.champions[c].cost for c in core_set if c in catalog.champions), default=4)
        playstyle = "Reroll" if max_core_cost <= 3 else ("Fast 9" if len(adapted_champs) >= 9 else "Fast 8")

        comp_star_map = getattr(comp, "star_levels", None) or {}
        comp_star_targets = set(getattr(comp, "star_targets", None) or [])
        rec_star_levels: dict[str, int] = {}
        eff_target_lvl = max(target_level, len(adapted_champs))
        for cid in adapted_champs:
            if cid in comp_star_map and comp_star_map[cid] in {1, 2, 3}:
                rec_star_levels[cid] = int(comp_star_map[cid])
            elif cid in comp_star_targets:
                rec_star_levels[cid] = 3
            else:
                ch = catalog.champions.get(cid)
                cost = ch.cost if ch is not None else 1
                if cost >= 5:
                    rec_star_levels[cid] = 2 if (cid in merged_core or eff_target_lvl >= 9) else 1
                else:
                    rec_star_levels[cid] = 2

        early_def = _build_early_defense_plan(
            final_champs=adapted_champs,
            final_holders=holders,
            final_core_items=merged_core,
            final_level=eff_target_lvl,
            selected_emblems=selected_emblems,
            emblem_trait_counts=emblem_trait_counts,
            catalog=catalog,
            bis_map=bis_map,
            meta_freq=meta_freq,
            meta_comp=comp,
        )

        results.append(
            EmblemCompRecommendation(
                id=f"meta-{comp.id}",
                name=comp.name,
                strategy_type=strategy_type,  # type: ignore[arg-type]
                strategy_label=strategy_label,
                tier=eff_tier,
                fit_score=fit_score,
                based_on_comp_id=comp.id,
                based_on_comp_name=comp.name,
                avg_placement=comp.avg_placement,
                win_rate=comp.win_rate,
                top4_rate=comp.top4_rate,
                target_level=eff_target_lvl,
                board_size=len(adapted_champs),
                champions=adapted_champs,
                core_items=merged_core,
                traits=traits_after,
                emblem_holders=holders,
                emblem_trait_progress=progress,
                swaps=EmblemSwapPlan(
                    cut=list(dict.fromkeys(cut_ids)),
                    add=list(dict.fromkeys(add_ids)),
                    summary=" · ".join(swap_notes),
                ),
                reasons=list(dict.fromkeys(reasons))[:5],
                positioning=positioning,
                team_planner_code=catalog.build_team_planner_code(adapted_champs),
                playstyle=playstyle,
                is_synthesized=False,
                star_levels=rec_star_levels,
                early_defense=early_def,
            )
        )

    return results


def _deduplicate_recommendations(
    candidates: list[EmblemCompRecommendation],
    max_results: int,
) -> list[EmblemCompRecommendation]:
    """Sort by fit score and deduplicate near-identical champion boards."""
    candidates.sort(
        key=lambda r: (
            -r.fit_score,
            0 if any(p.is_prismatic for p in r.emblem_trait_progress) else 1,
            0 if any(p.is_max for p in r.emblem_trait_progress) else 1,
            r.avg_placement if r.avg_placement is not None else 4.25,
            r.name,
        )
    )

    picked: list[EmblemCompRecommendation] = []
    for cand in candidates:
        cand_set = set(cand.champions)
        is_dup = False
        for existing in picked:
            ex_set = set(existing.champions)
            if not cand_set or not ex_set:
                continue
            overlap = len(cand_set & ex_set) / max(len(cand_set), len(ex_set))
            if (overlap >= 0.85 and cand.target_level == existing.target_level) or (
                cand.is_synthesized and existing.is_synthesized and cand.name == existing.name
            ):
                is_dup = True
                break
        if not is_dup:
            picked.append(cand)
        if len(picked) >= max_results:
            break
    return picked


def recommend_emblem_comps(
    req: EmblemAdvisorRequest,
    comps: list[Comp],
    catalog: CatalogProtocol,
    patch: str = "",
) -> EmblemAdvisorResponse:
    """Recommend optimal focused and meta-upgraded compositions for any number of emblems."""
    resolved_patch = patch or getattr(catalog, "patch", "") or (comps[0].patch if comps else "")
    all_emblems = list_emblem_infos(catalog)

    selected_emblems: list[EmblemInfo] = []
    for ref in req.emblems:
        info = resolve_emblem_ref(ref, all_emblems)
        if info is not None:
            selected_emblems.append(info)

    if not selected_emblems:
        raise ValueError("Không nhận diện được ấn tộc/hệ hợp lệ nào trong danh sách đã chọn.")

    emblem_trait_counts: Counter[str] = Counter(e.trait_id for e in selected_emblems)
    bis_map, meta_freq = _build_champ_bis_map(comps, catalog)

    synth_comps = _build_synthesized_focused_comps(
        selected_emblems=selected_emblems,
        emblem_trait_counts=emblem_trait_counts,
        target_level=req.target_level,
        focus_mode=req.focus_mode,
        catalog=catalog,
        bis_map=bis_map,
        meta_freq=meta_freq,
    )
    meta_comps = _adapt_meta_comps_for_emblems(
        comps=comps,
        selected_emblems=selected_emblems,
        emblem_trait_counts=emblem_trait_counts,
        target_level=req.target_level,
        focus_mode=req.focus_mode,
        catalog=catalog,
        bis_map=bis_map,
        meta_freq=meta_freq,
    )

    all_candidates = synth_comps + meta_comps
    results = _deduplicate_recommendations(all_candidates, req.max_results)

    # Compose concise Vietnamese headline & analysis summary
    parts = [
        f"{cnt}× {catalog.traits[tid].name_vi or catalog.traits[tid].name}"
        if cnt > 1
        else f"Ấn {catalog.traits[tid].name_vi or catalog.traits[tid].name}"
        for tid, cnt in emblem_trait_counts.most_common()
        if tid in catalog.traits
    ]
    emblem_label = " + ".join(parts)
    headline = f"Đội hình tối ưu cho {emblem_label} (Cấp {req.target_level})"

    if results:
        top = results[0]
        top_prog = ", ".join(
            f"{p.active_breakpoint} {p.trait_name}"
            for p in top.emblem_trait_progress
            if p.active_breakpoint
        )
        if any(p.is_prismatic for p in top.emblem_trait_progress):
            summary = (
                f"Ưu tiên đánh sâu {top_prog} ({top.strategy_label}) — tận dụng trọn vẹn "
                f"{len(selected_emblems)} Ấn mà không cần flex dàn trải nhiều hệ."
            )
        else:
            summary = (
                f"Tìm thấy {len(results)} đội hình tối ưu xoay quanh {emblem_label} "
                f"(mạnh nhất: {top.name} — {top_prog or top.strategy_label}), tập trung chiều sâu tộc/hệ thay vì flex nhiều hệ."
            )
    else:
        summary = f"Chưa có đội hình phù hợp cho {emblem_label}."

    return EmblemAdvisorResponse(
        patch=resolved_patch,
        target_level=req.target_level,
        focus_mode=req.focus_mode,
        selected_emblems=selected_emblems,
        headline=headline,
        summary=summary,
        total_candidates=len(all_candidates),
        results=results,
    )


# Curated, verified, balanced Set 19 blueprints for special unlock targets (beyond Smeech & Collab->Sona).
_CURATED_UNLOCK_BLUEPRINTS: dict[str, list[dict[str, Any]]] = {
    "baron": [
        {
            "id": "baron-5prodigy-ekko",
            "name": "5 Phi Thường Solo Tank Ekko → Baron Nashor (2 Slot)",
            "archetype": "5 Phi Thường · Malzahar 60k → Baron",
            "tier": "S",
            "target_level": 9,
            "phase_badge": "Cấp 9 · Baron chiếm 2 slot",
            "unlock_board": [
                "DA_Ekko19",
                "DA_Malzahar19",
                "DA_Alune19",
                "DA_Neeko19",
                "DA_Swain19",
                "DA_Amumu19",
                "DA_Mel19",
                "DA_KSante19",
            ],
            "final_board": [
                "DA_Ekko19",
                "DA_Malzahar19",
                "DA_Alune19",
                "DA_Neeko19",
                "DA_Swain19",
                "DA_Amumu19",
                "DA_Rell19",
                "DA_BaronNashor19",
            ],
            "unlock_star_levels": {
                "DA_Ekko19": 3,
                "DA_Malzahar19": 2,
                "DA_Alune19": 2,
                "DA_Neeko19": 2,
                "DA_Swain19": 2,
                "DA_Amumu19": 2,
                "DA_Mel19": 2,
                "DA_KSante19": 2,
            },
            "star_levels": {
                "DA_Ekko19": 3,
                "DA_Malzahar19": 3,
                "DA_Alune19": 2,
                "DA_Neeko19": 2,
                "DA_Swain19": 2,
                "DA_Amumu19": 2,
                "DA_Rell19": 2,
                "DA_BaronNashor19": 2,
            },
            "star_requirement_units": ["DA_Malzahar19", "DA_Ekko19"],
            "star_requirement_summary": "Ưu tiên cấp sao: Malzahar 2★–3★ (gây đủ 60.000 sát thương mở Baron) · Ekko 3★ solo tank",
            "swap_out": "DA_KSante19",
            "core_items": {
                "DA_BaronNashor19": ["DA_InfinityEdge", "DA_Deathblade", "DA_LastWhisper"],
                "DA_Malzahar19": ["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
                "DA_Ekko19": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_AdaptiveHelm"],
                "DA_Alune19": ["DA_BlueBuff", "DA_Morellonomicon", "DA_VoidStaff"],
            },
            "roadmap": [
                "Stage 2–3: Đánh khung 3–5 Phi Thường (Ekko solo tank hàng 1, Neeko, Malzahar), ghép sẵn đồ AP mạnh cho Malzahar để tích sớm 60.000 sát thương.",
                "Stage 3–4: Mua đủ 5 nhạc cụ/thành viên Baron trong cửa hàng (lưu ý không bỏ sót mảnh Baron khi roll) và kẹp Amumu + Swain giữ máu cực tốt.",
                "Cấp 9: Khi mở khóa Baron Nashor (chiếm 2 ô!), bỏ tướng kẹp thừa (K'Sante/Mel) để đưa Baron vào sân với Vô Cực + Kiếm Tử Thần + Cung Xanh (cướp chí mạng đối thủ).",
            ],
        },
        {
            "id": "baron-arcanist-flex",
            "name": "Pháp Sư Malzahar · Bọc Thép Rell/Dr. Mundo → Baron",
            "archetype": "Pháp Sư · Vệ Sĩ · Baron Nashor",
            "tier": "A",
            "target_level": 9,
            "phase_badge": "Cấp 9 · Dàn Tank 4–5 Vàng",
            "unlock_board": [
                "DA_Malzahar19",
                "DA_19_Ahri",
                "DA_Mel19",
                "DA_Swain19",
                "DA_Leona19",
                "DA_Amumu19",
                "DA_Garen19",
                "DA_Rell19",
            ],
            "final_board": [
                "DA_Malzahar19",
                "DA_19_Ahri",
                "DA_Swain19",
                "DA_Leona19",
                "DA_Amumu19",
                "DA_Garen19",
                "DA_Rell19",
                "DA_BaronNashor19",
            ],
            "unlock_star_levels": {
                "DA_Malzahar19": 2,
                "DA_19_Ahri": 2,
                "DA_Mel19": 2,
                "DA_Swain19": 2,
                "DA_Leona19": 2,
                "DA_Amumu19": 2,
                "DA_Garen19": 2,
                "DA_Rell19": 1,
            },
            "star_levels": {
                "DA_Malzahar19": 3,
                "DA_19_Ahri": 2,
                "DA_Swain19": 2,
                "DA_Leona19": 2,
                "DA_Amumu19": 2,
                "DA_Garen19": 2,
                "DA_Rell19": 2,
                "DA_BaronNashor19": 2,
            },
            "star_requirement_units": ["DA_Malzahar19"],
            "star_requirement_summary": "Ưu tiên cấp sao: Malzahar 2★ sớm (hướng 3★) cùng dàn Tank 2★ kéo giao tranh tích đủ 60.000 sát thương",
            "swap_out": "DA_Mel19",
            "core_items": {
                "DA_BaronNashor19": ["DA_InfinityEdge", "DA_Deathblade", "DA_LastWhisper"],
                "DA_Malzahar19": ["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
                "DA_Rell19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2–4: Dàn tank siêu cứng (Amumu, Swain, Leona, Garen) kéo dài giao tranh giúp Malzahar xả chiêu liên tục cán mốc 60.000 sát thương nhanh.",
                "Stage 4–5: Nhặt đủ 5 nhạc cụ Baron trong shop, chuẩn bị sẵn đồ chí mạng (Vô Cực + Cung Xanh / Găng Bảo Thạch) cho Baron.",
                "Cấp 9: Bỏ Mel lấy 2 slot thả Baron Nashor vào càn quét giao tranh cuối trận.",
            ],
        },
    ],
    "rakan": [
        {
            "id": "rakan-choreographer-boyband",
            "name": "Biên Đạo Boy Band Rakan · Nhân Bản Bàn Đấu",
            "archetype": "Biên Đạo · Pháp Sư · Boy Band",
            "tier": "S",
            "target_level": 9,
            "phase_badge": "Cấp 8+ · Chuỗi 4 Thắng / 3 Thua",
            "unlock_board": [
                "DA_Garen19",
                "DA_Leona19",
                "DA_Swain19",
                "DA_19_Ahri",
                "DA_Nidalee19",
                "DA_Mel19",
                "DA_Yuumi19",
                "DA_Galio19",
            ],
            "final_board": [
                "DA_Garen19",
                "DA_Leona19",
                "DA_Swain19",
                "DA_19_Ahri",
                "DA_Nidalee19",
                "DA_Mel19",
                "DA_Yuumi19",
                "DA_Rell19",
                "DA_Rakan19",
            ],
            "unlock_star_levels": {
                "DA_Garen19": 2,
                "DA_Leona19": 2,
                "DA_Swain19": 2,
                "DA_19_Ahri": 2,
                "DA_Nidalee19": 1,
                "DA_Mel19": 2,
                "DA_Yuumi19": 2,
                "DA_Galio19": 2,
            },
            "star_levels": {
                "DA_Garen19": 2,
                "DA_Leona19": 2,
                "DA_Swain19": 2,
                "DA_19_Ahri": 2,
                "DA_Nidalee19": 2,
                "DA_Mel19": 2,
                "DA_Yuumi19": 2,
                "DA_Rell19": 2,
                "DA_Rakan19": 2,
            },
            "star_requirement_units": [],
            "star_requirement_summary": "Mục tiêu cấp sao: Dàn 4 vàng 2★ ở Cấp 8 để giữ chuỗi 4 thắng mở Rakan → nâng Rakan 2★ cuối trận",
            "swap_out": "DA_Galio19",
            "core_items": {
                "DA_Rakan19": ["DA_ProtectorsVow", "DA_AdaptiveHelm", "DA_Morellonomicon"],
                "DA_19_Ahri": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_StrikersFlail"],
                "DA_Nidalee19": ["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
                "DA_Garen19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2–4: Giữ máu bằng khung Biên Đạo + Pháp Sư (Garen, Leona, Swain, Ahri) để lên Cấp 8 sớm ở 4.2.",
                "Cấp 8: Chủ động giữ chuỗi 4 thắng (bài khỏe roll 2★) HOẶC nếu đang thua chuỗi thì giữ nguyên 3 thua ở Cấp 8 để mở khóa Rakan 7 vàng.",
                "Khi có Rakan: Lắp Lời Thề Hộ Vệ + Mũ Thích Nghi + Quỷ Thư (hoặc Trượng Hư Vô) — bản sao Rakan tính là tướng độc lập hưởng mọi lõi giao tranh và sao chép trang bị thường (không sao chép Tạo Tác/Ánh Sáng).",
            ],
        },
        {
            "id": "rakan-fast9-exodia",
            "name": "Exodia Fast 9 Zeri + Rakan Boy Band",
            "archetype": "Fast 9 · Jazz · Rakan Flex",
            "tier": "S",
            "target_level": 9,
            "phase_badge": "Cấp 9 · Flex 5–7 Vàng",
            "unlock_board": [
                "DA_Rell19",
                "DA_DrMundo19",
                "DA_KSante19",
                "DA_Galio19",
                "DA_Zeri19",
                "DA_MissFortune19",
                "DA_Lucian19",
                "DA_Mel19",
                "DA_Pyke19",
            ],
            "final_board": [
                "DA_Rell19",
                "DA_DrMundo19",
                "DA_KSante19",
                "DA_Galio19",
                "DA_Zeri19",
                "DA_MissFortune19",
                "DA_Lucian19",
                "DA_Pyke19",
                "DA_Rakan19",
            ],
            "unlock_star_levels": {
                "DA_Rell19": 2,
                "DA_DrMundo19": 2,
                "DA_KSante19": 2,
                "DA_Galio19": 2,
                "DA_Zeri19": 2,
                "DA_MissFortune19": 1,
                "DA_Lucian19": 2,
                "DA_Mel19": 2,
                "DA_Pyke19": 1,
            },
            "star_levels": {
                "DA_Rell19": 2,
                "DA_DrMundo19": 2,
                "DA_KSante19": 2,
                "DA_Galio19": 2,
                "DA_Zeri19": 2,
                "DA_MissFortune19": 2,
                "DA_Lucian19": 2,
                "DA_Pyke19": 2,
                "DA_Rakan19": 2,
            },
            "star_requirement_units": [],
            "star_requirement_summary": "Mục tiêu cấp sao: Zeri 2★ + Rell 2★ giữ chuỗi thắng ở Cấp 8–9 → hoàn thiện khung Exodia 5–7 vàng 2★",
            "swap_out": "DA_Mel19",
            "core_items": {
                "DA_Rakan19": ["DA_ProtectorsVow", "DA_AdaptiveHelm", "DA_VoidStaff"],
                "DA_Zeri19": ["DA_SpearOfShojin", "DA_InfinityEdge", "DA_StrikersFlail"],
                "DA_Rell19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2–4: Eco tối đa lên thẳng Cấp 8–9, giữ chuỗi thắng 4 vòng ở Cấp 8+ để mở Rakan tự nhiên.",
                "Cấp 9: Đưa Rakan vào cạnh Rell + Dr. Mundo để tạo 2 Rakan tung khống chế & giảm kháng phép toàn đội hình địch cho Zeri + Pyke dứt điểm.",
            ],
        },
    ],
    "mordekaiser": [
        {
            "id": "mordekaiser-7pentakill-core",
            "name": "7 Pentakill Mordekaiser · Khung Mở Khóa Chuẩn (9★ Pentakill)",
            "archetype": "Pentakill · Đồ Tể · Hát Chính",
            "tier": "S",
            "target_level": 8,
            "phase_badge": "Cấp 8 · 9 Cấp Sao Pentakill",
            "unlock_board": [
                "DA_Yorick19",
                "DA_Olaf19",
                "DA_Gnar19",
                "DA_Karthus19",
                "DA_Viego19",
                "DA_Kayle19",
                "DA_Garen19",
                "DA_Swain19",
            ],
            "final_board": [
                "DA_Mordekaiser19",
                "DA_Yorick19",
                "DA_Olaf19",
                "DA_Gnar19",
                "DA_Karthus19",
                "DA_Viego19",
                "DA_Kayle19",
                "DA_Garen19",
            ],
            "unlock_star_levels": {
                "DA_Yorick19": 1,
                "DA_Olaf19": 2,
                "DA_Gnar19": 2,
                "DA_Karthus19": 2,
                "DA_Viego19": 2,
                "DA_Kayle19": 1,
                "DA_Garen19": 2,
                "DA_Swain19": 2,
            },
            "star_levels": {
                "DA_Mordekaiser19": 2,
                "DA_Yorick19": 2,
                "DA_Olaf19": 2,
                "DA_Gnar19": 2,
                "DA_Karthus19": 2,
                "DA_Viego19": 2,
                "DA_Kayle19": 2,
                "DA_Garen19": 2,
            },
            "star_requirement_units": [
                "DA_Olaf19",
                "DA_Gnar19",
                "DA_Karthus19",
                "DA_Viego19",
                "DA_Yorick19",
                "DA_Kayle19",
            ],
            "star_requirement_summary": "Tổng sao mở Mordekaiser: 10★ / 9★ Pentakill (Olaf 2★ + Gnar 2★ + Karthus 2★ + Viego 2★ + Yorick 1★ + Kayle 1★)",
            "swap_out": "DA_Swain19",
            "core_items": {
                "DA_Mordekaiser19": ["DA_EdgeOfNight", "DA_GuinsoosRageblade", "DA_RabadonsDeathcap"],
                "DA_Karthus19": ["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_Morellonomicon"],
                "DA_Yorick19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
                "DA_Viego19": ["DA_HandOfJustice", "DA_InfinityEdge", "DA_EdgeOfNight"],
            },
            "roadmap": [
                "Stage 2–3: Bắt buộc bắt Pentakill từ đầu (Olaf, Gnar, Karthus, Viego) và nâng lên 2★ để cộng dồn đủ 9 cấp sao Pentakill khác nhau.",
                "Stage 4 (Cấp 8): Thêm Yorick + Kayle (mở khi có 4 Pentakill/Tốc Kích) là đủ 9★ Pentakill (vd: Olaf 2★ + Gnar 2★ + Karthus 2★ + Viego 2★ + Yorick 1★ = 9★) để mở ngay Mordekaiser.",
                "Lưu ý: Tuyệt đối KHÔNG cố ép thêm Hyperpop/Teemo hay Ionic Spark/Gwen vào bài này vì khác lộ trình mở khóa từ đầu trận.",
            ],
        },
    ],
    "teemo": [
        {
            "id": "teemo-hyperpop-full",
            "name": "Hyperpop 900 Phấn Khích → Teemo · Biên Đạo Tank Cứng",
            "archetype": "Hyperpop · Biên Đạo · Pháp Sư",
            "tier": "S",
            "target_level": 8,
            "phase_badge": "Cấp 8 · 900 Phấn Khích Hyperpop",
            "unlock_board": [
                "DA_Ziggs19",
                "DA_Kobuko19",
                "DA_Lulu19",
                "DA_Tristana19",
                "DA_Garen19",
                "DA_Swain19",
                "DA_19_Ahri",
                "DA_Nidalee19",
            ],
            "final_board": [
                "DA_Teemo19",
                "DA_Lulu19",
                "DA_Kobuko19",
                "DA_Tristana19",
                "DA_Garen19",
                "DA_Swain19",
                "DA_19_Ahri",
                "DA_Nidalee19",
            ],
            "unlock_star_levels": {
                "DA_Ziggs19": 2,
                "DA_Kobuko19": 2,
                "DA_Lulu19": 2,
                "DA_Tristana19": 2,
                "DA_Garen19": 2,
                "DA_Swain19": 2,
                "DA_19_Ahri": 2,
                "DA_Nidalee19": 1,
            },
            "star_levels": {
                "DA_Teemo19": 2,
                "DA_Lulu19": 2,
                "DA_Kobuko19": 2,
                "DA_Tristana19": 2,
                "DA_Garen19": 2,
                "DA_Swain19": 2,
                "DA_19_Ahri": 2,
                "DA_Nidalee19": 2,
            },
            "star_requirement_units": ["DA_Ziggs19", "DA_Kobuko19", "DA_Lulu19", "DA_Tristana19"],
            "star_requirement_summary": "Mốc sao Hyperpop: Ziggs 2★ (+1 đồ) mở Kobuko · Lên sớm bộ Hyperpop 2★ để tích nhanh 900 Phấn Khích mở Teemo",
            "swap_out": "DA_Ziggs19",
            "core_items": {
                "DA_Teemo19": ["DA_SpearOfShojin", "DA_JeweledGauntlet", "DA_StrikersFlail"],
                "DA_Lulu19": ["DA_BlueBuff", "DA_Morellonomicon", "DA_VoidStaff"],
                "DA_Garen19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2: Lên Ziggs 2★ cầm 1 đồ sớm để mở Kobuko, sau đó kích 2 Hyperpop tung chiêu 10 lần mở Lulu & hạ gục 5 tướng mở Tristana.",
                "Stage 3: Chấp nhận xả vàng lên sao sớm cho các tướng Hyperpop vì cấp sao cao tích điểm Phấn Khích cực nhanh và quà Hyperpop sẽ bù lại kinh tế.",
                "Stage 4: Đạt 900 Phấn Khích mở Teemo — chuyển ngay đồ phép từ Ziggs sang Teemo 1★ (mạnh vượt trội Ziggs 3★) và giữ Lulu cầm Quỷ Thư + Trượng Hư Vô.",
            ],
        },
    ],
    "gwen": [
        {
            "id": "gwen-ionic-spark-7to5",
            "name": "Ionic Spark 250 Cổ Vũ → Gwen (Hạ Mốc 7 → 5 Cáp 5 Vàng)",
            "archetype": "Ionic Spark · Pháp Sư · Hitmaker",
            "tier": "S",
            "target_level": 8,
            "phase_badge": "Cấp 8 · 250 Lần Cổ Vũ",
            "unlock_board": [
                "DA_Elise19",
                "DA_Annie19",
                "DA_Tibbers19",
                "DA_Briar19",
                "DA_Jinx19",
                "DA_Aurora19",
                "DA_Shyvana19",
                "DA_Swain19",
            ],
            "final_board": [
                "DA_Gwen19",
                "DA_Aurora19",
                "DA_Shyvana19",
                "DA_Jinx19",
                "DA_Tibbers19",
                "DA_Annie19",
                "DA_Swain19",
                "DA_Rell19",
            ],
            "unlock_star_levels": {
                "DA_Elise19": 2,
                "DA_Annie19": 2,
                "DA_Tibbers19": 2,
                "DA_Briar19": 2,
                "DA_Jinx19": 2,
                "DA_Aurora19": 2,
                "DA_Shyvana19": 2,
                "DA_Swain19": 2,
            },
            "star_levels": {
                "DA_Gwen19": 2,
                "DA_Aurora19": 2,
                "DA_Shyvana19": 2,
                "DA_Jinx19": 2,
                "DA_Tibbers19": 2,
                "DA_Annie19": 2,
                "DA_Swain19": 2,
                "DA_Rell19": 2,
            },
            "star_requirement_units": ["DA_Annie19"],
            "star_requirement_summary": "Mốc sao phụ bắt buộc: Annie 2★ (+1 đồ) mở khóa Tibbers → kích đủ 7 Ionic Spark tích nhanh 250 cổ vũ",
            "swap_out": "DA_Elise19",
            "core_items": {
                "DA_Gwen19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
                "DA_Aurora19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_StrikersFlail"],
                "DA_Jinx19": ["DA_GuinsoosRageblade", "DA_InfinityEdge", "DA_LastWhisper"],
                "DA_Shyvana19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2–3: Kích sớm 3–5 Ionic Spark (Elise, Yunara, Annie 2★ mở Tibbers, Briar), ghép 3 đồ trên Yunara/Lux mở Jinx để đẩy nhanh tiến độ 250 lần cổ vũ.",
                "Stage 4: Đạt 7 Ionic Spark vài vòng để farm vàng + mở Gwen, sau đó hạ xuống 5 Ionic Spark và thay các tướng 1–2 vàng bằng Rell / Dr. Mundo / tướng 5 vàng chất lượng.",
            ],
        },
    ],
    "taliyah": [
        {
            "id": "taliyah-beachpop-flex",
            "name": "Beach Pop 1–5 Vàng Trên Ô Sóng → Taliyah + Zac",
            "archetype": "Beach Pop · Dũng Sĩ · Pháp Sư",
            "tier": "A",
            "target_level": 8,
            "phase_badge": "Cấp 8 · Đủ 1–2–3–4–5 Vàng Ô Sóng",
            "unlock_board": [
                "DA_Taric19",
                "DA_Renekton19",
                "DA_Zoe19",
                "DA_Ashe19",
                "DA_Syndra19",
                "DA_Zac19",
                "DA_Vladimir19",
                "DA_Amumu19",
            ],
            "final_board": [
                "DA_Taliyah19",
                "DA_Zac19",
                "DA_Taric19",
                "DA_Renekton19",
                "DA_Syndra19",
                "DA_Ashe19",
                "DA_Vladimir19",
                "DA_Amumu19",
            ],
            "unlock_star_levels": {
                "DA_Taric19": 2,
                "DA_Renekton19": 2,
                "DA_Zoe19": 2,
                "DA_Ashe19": 2,
                "DA_Syndra19": 2,
                "DA_Zac19": 2,
                "DA_Vladimir19": 1,
                "DA_Amumu19": 2,
            },
            "star_levels": {
                "DA_Taliyah19": 2,
                "DA_Zac19": 2,
                "DA_Taric19": 2,
                "DA_Renekton19": 2,
                "DA_Syndra19": 2,
                "DA_Ashe19": 2,
                "DA_Vladimir19": 2,
                "DA_Amumu19": 2,
            },
            "star_requirement_units": [],
            "star_requirement_summary": "Không yêu cầu cấp sao mở khóa: Chỉ cần đặt đủ 1–2–3–4–5 vàng lên Ô Sóng (Vladimir 1★ vẫn tính 5 vàng!)",
            "swap_out": "DA_Zoe19",
            "core_items": {
                "DA_Taliyah19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
                "DA_Syndra19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_StrikersFlail"],
                "DA_Zac19": ["DA_Crownguard", "DA_GargoyleStoneplate", "DA_SpiritVisage"],
            },
            "roadmap": [
                "Stage 2: Đặt 2 đồ lên Taric/Zoe để mở Ashe ngay vòng quái đầu, giữ khung 3–5 Beach Pop.",
                "Stage 4: Khi cần tướng 5 vàng đặt vào ô Beach Pop để mở Taliyah, chủ động mở Vladimir (solo 1 tank hàng đầu 1 vòng) hoặc Pyke (85 vàng) — không cần chờ roll hên xui!",
                "Mẹo xếp bài: Có thể đặt Taliyah ở hàng 2 hoặc hàng 3 trên ô Beach Pop vì lần tung chiêu thứ 3 Taliyah tự lướt sóng ra vị trí an toàn.",
            ],
        },
    ],
    "akali_kda": [
        {
            "id": "akali-kda-7vertical",
            "name": "7 K/DA · 12 Cấp Sao K/DA → Akali K/DA + Ahri",
            "archetype": "K/DA · Vệ Sĩ · Pháp Sư",
            "tier": "S",
            "target_level": 8,
            "phase_badge": "Cấp 8 · 12★ K/DA (Cấm Akali TD)",
            "unlock_board": [
                "DA_Lillia19",
                "DA_Neeko19",
                "DA_Gragas19",
                "DA_Evelynn19",
                "DA_Kaisa19",
                "DA_19_Ahri",
                "DA_Leona19",
                "DA_Garen19",
            ],
            "final_board": [
                "DA_AkaliKDA19",
                "DA_19_Ahri",
                "DA_Leona19",
                "DA_Evelynn19",
                "DA_Kaisa19",
                "DA_Gragas19",
                "DA_Neeko19",
                "DA_Garen19",
            ],
            "unlock_star_levels": {
                "DA_Lillia19": 2,
                "DA_Neeko19": 2,
                "DA_Gragas19": 2,
                "DA_Evelynn19": 2,
                "DA_Kaisa19": 2,
                "DA_19_Ahri": 2,
                "DA_Leona19": 1,
                "DA_Garen19": 2,
            },
            "star_levels": {
                "DA_AkaliKDA19": 2,
                "DA_19_Ahri": 2,
                "DA_Leona19": 2,
                "DA_Evelynn19": 2,
                "DA_Kaisa19": 2,
                "DA_Gragas19": 2,
                "DA_Neeko19": 2,
                "DA_Garen19": 2,
            },
            "star_requirement_units": [
                "DA_Lillia19",
                "DA_Neeko19",
                "DA_Gragas19",
                "DA_Evelynn19",
                "DA_Kaisa19",
                "DA_19_Ahri",
                "DA_Leona19",
            ],
            "star_requirement_summary": "Tổng sao mở Akali K/DA: 13★ / 12★ K/DA (Lillia 2★ + Neeko 2★ + Gragas 2★ + Evelynn 2★ + Kai'Sa 2★ + Ahri 2★ + Leona 1★)",
            "swap_out": "DA_Lillia19",
            "core_items": {
                "DA_AkaliKDA19": ["DA_EdgeOfNight", "DA_InfinityEdge", "DA_LastWhisper"],
                "DA_19_Ahri": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_StrikersFlail"],
                "DA_Leona19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2–3: Bắt sớm toàn bộ K/DA (Lillia, Neeko, Gragas, kẹp Samira mở nhanh Evelynn) và nâng 2★ đều để tích đủ 12 cấp sao K/DA khác nhau.",
                "Quan trọng: KHÔNG được kích True Damage để mở Akali True Damage trước — mở Akali True Damage sẽ KHÓA VĨNH VIỄN Akali K/DA trong ván đó!",
                "Stage 4: Lên 2★ Ahri + Leona + Kai'Sa chạm 12★ K/DA mở Akali K/DA, thay Lillia bằng Akali K/DA (lắp Áo Choàng Bóng Tối + Vô Cực + Cung Xanh/Bùa Đỏ).",
            ],
        },
    ],
    "akali_td": [
        {
            "id": "akali-td-320bling",
            "name": "True Damage Mặt B · 320 Hào Nhoáng → Akali True Damage",
            "archetype": "True Damage · Đồ Tể · Ngoại Đạo",
            "tier": "S",
            "target_level": 8,
            "phase_badge": "Cấp 8 · 320 Bling (Cấm Akali K/DA)",
            "unlock_board": [
                "DA_Kennen19",
                "DA_Qiyana19",
                "DA_Ekko19",
                "DA_Senna19",
                "DA_Yasuo19",
                "DA_KSante19",
                "DA_Alistar19",
                "DA_Graves19",
            ],
            "final_board": [
                "DA_Akali_TrueDamage19",
                "DA_Yasuo19",
                "DA_Senna19",
                "DA_Ekko19",
                "DA_Qiyana19",
                "DA_Kennen19",
                "DA_KSante19",
                "DA_Alistar19",
            ],
            "unlock_star_levels": {
                "DA_Kennen19": 2,
                "DA_Qiyana19": 2,
                "DA_Ekko19": 2,
                "DA_Senna19": 2,
                "DA_Yasuo19": 2,
                "DA_KSante19": 2,
                "DA_Alistar19": 2,
                "DA_Graves19": 2,
            },
            "star_levels": {
                "DA_Akali_TrueDamage19": 2,
                "DA_Yasuo19": 2,
                "DA_Senna19": 2,
                "DA_Ekko19": 2,
                "DA_Qiyana19": 2,
                "DA_Kennen19": 2,
                "DA_KSante19": 2,
                "DA_Alistar19": 2,
            },
            "star_requirement_units": ["DA_Kennen19", "DA_Qiyana19", "DA_Ekko19", "DA_Senna19"],
            "star_requirement_summary": "Mốc sao phụ mở Yasuo: 8★ / 6★ True Damage (Kennen 2★ + Qiyana 2★ + Ekko 2★ + Senna 2★) → tích đủ 320 Hào Nhoáng mở Akali TD",
            "swap_out": "DA_Graves19",
            "core_items": {
                "DA_Akali_TrueDamage19": ["DA_HandOfJustice", "DA_JeweledGauntlet", "DA_StrikersFlail"],
                "DA_Yasuo19": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
                "DA_Senna19": ["DA_SpearOfShojin", "DA_InfinityEdge", "DA_LastWhisper"],
                "DA_Ekko19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2–3: Kích sớm True Damage (Kennen, Qiyana cầm đồ sống sót/mana farm vàng, Ekko, Senna) để tích 320 điểm Hào Nhoáng (Bling). Lưu ý KHÔNG mở Akali K/DA trước!",
                "Mẹo True Damage Mặt B: Khi có Ấn True Damage, chỉ cần 2 True Damage + 1 tướng cầm Ấn ở Mặt B để chủ động kiểm soát chuỗi thua/hũ Bling.",
                "Stage 4: Mở Akali True Damage (tộc Freestyle vẫn hoạt động độc lập cực mạnh) kết hợp Yasuo + Ekko + Alistar tank.",
            ],
        },
    ],
    "gufeng": [
        {
            "id": "gufeng-xayah-trio",
            "name": "Cổ Phong Hoàn Chỉnh · Xayah → Ngộ Không / Janna / Lee Sin",
            "archetype": "Cổ Phong · Xạ Thuật Sư · Đấu Sĩ",
            "tier": "S",
            "target_level": 9,
            "phase_badge": "Cấp 8–9 · Xayah Mở 3 Tướng",
            "unlock_board": [
                "DA_Xayah19",
                "DA_Wukong19",
                "DA_Braum19",
                "DA_KSante19",
                "DA_Vi19",
                "DA_Samira19",
                "DA_Draven19",
                "DA_Alistar19",
            ],
            "final_board": [
                "DA_Xayah19",
                "DA_Wukong19",
                "DA_Janna19",
                "DA_LeeSin19",
                "DA_Braum19",
                "DA_KSante19",
                "DA_Vi19",
                "DA_Alistar19",
                "DA_Draven19",
            ],
            "unlock_star_levels": {
                "DA_Xayah19": 2,
                "DA_Wukong19": 2,
                "DA_Braum19": 2,
                "DA_KSante19": 2,
                "DA_Vi19": 1,
                "DA_Samira19": 2,
                "DA_Draven19": 2,
                "DA_Alistar19": 2,
            },
            "star_levels": {
                "DA_Xayah19": 2,
                "DA_Wukong19": 2,
                "DA_Janna19": 2,
                "DA_LeeSin19": 2,
                "DA_Braum19": 2,
                "DA_KSante19": 2,
                "DA_Vi19": 2,
                "DA_Alistar19": 2,
                "DA_Draven19": 2,
            },
            "star_requirement_units": ["DA_Xayah19"],
            "star_requirement_summary": "Ưu tiên cấp sao: Xayah 2★ sớm trên sân để thắng giao tranh → mở liên hoàn Ngộ Không → Janna → Lee Sin",
            "swap_out": "DA_Samira19",
            "core_items": {
                "DA_Xayah19": ["DA_BlueBuff", "DA_InfinityEdge", "DA_LastWhisper"],
                "DA_LeeSin19": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
                "DA_Janna19": ["DA_Morellonomicon", "DA_VoidStaff", "DA_SpearOfShojin"],
                "DA_Wukong19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Bước 1 (Stage 3–4): Lên Cấp 7/8 roll kiếm Xayah sớm nhất có thể và lắp ngay Bùa Xanh + Vô Cực + Cung Xanh. Khi có Xayah trên sân, cả đội gây 25.000 sát thương sẽ mở Ngộ Không đầu tiên.",
                "Bước 2 (Stage 4): Giữ mốc 50+ vàng lợi tức cùng Xayah trên sân để kiếm đủ 25 vàng lợi tức → mở khóa Janna (đặt ô C2 hoặc C6 hất tung cả 3 ô góc hàng sau địch!).",
                "Bước 3 (Stage 4–5): Với dàn tank Ngộ Không + Braum + Alistar + Janna thắng chuỗi giao tranh gây đủ 40 sát thương lên Linh Thú địch → mở khóa Lee Sin hoàn thiện trọn bộ Cổ Phong.",
            ],
        },
    ],
    "thresh": [
        {
            "id": "thresh-classical-jhin-vlad",
            "name": "Cổ Điển 275s Mê Hoặc → Thresh + Jhin + Vladimir",
            "archetype": "Cổ Điển · Pháp Sư · Vệ Sĩ",
            "tier": "A",
            "target_level": 8,
            "phase_badge": "Cấp 8 · 275 Giây Mê Hoặc",
            "unlock_board": [
                "DA_Nasus19",
                "DA_Katarina19",
                "DA_RenataGlasc19",
                "DA_Samira19",
                "DA_Jhin19",
                "DA_Vladimir19",
                "DA_KSante19",
                "DA_Mel19",
            ],
            "final_board": [
                "DA_Thresh19",
                "DA_Jhin19",
                "DA_Vladimir19",
                "DA_Nasus19",
                "DA_RenataGlasc19",
                "DA_Samira19",
                "DA_KSante19",
                "DA_Mel19",
            ],
            "unlock_star_levels": {
                "DA_Nasus19": 2,
                "DA_Katarina19": 2,
                "DA_RenataGlasc19": 2,
                "DA_Samira19": 2,
                "DA_Jhin19": 2,
                "DA_Vladimir19": 1,
                "DA_KSante19": 2,
                "DA_Mel19": 2,
            },
            "star_levels": {
                "DA_Thresh19": 2,
                "DA_Jhin19": 2,
                "DA_Vladimir19": 2,
                "DA_Nasus19": 2,
                "DA_RenataGlasc19": 2,
                "DA_Samira19": 2,
                "DA_KSante19": 2,
                "DA_Mel19": 2,
            },
            "star_requirement_units": [],
            "star_requirement_summary": "Mục tiêu cấp sao: Lên 2★ khung 4 Cổ Điển (Nasus, Renata, Samira, Jhin) kéo dài giao tranh tích 275s Mê Hoặc",
            "swap_out": "DA_Katarina19",
            "core_items": {
                "DA_Jhin19": ["DA_InfinityEdge", "DA_LastWhisper", "DA_Deathblade"],
                "DA_Vladimir19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
                "DA_Thresh19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2–3: Kích sớm 4 Cổ Điển (Katarina, Nasus, Renata Glasc, Samira) để tích thời gian Mê Hoặc lên đủ 275 giây.",
                "Stage 3–4: Xếp solo 1 tank hàng trên 1 vòng để mở thêm Vladimir; lên Cấp 8 chốt Thresh + Jhin + Vladimir.",
                "Mẹo Meta: Có thể kích tạm 6 Cổ Điển vài vòng hack tài nguyên rồi hạ về 4 Cổ Điển kẹp thêm 5 vàng cuối trận.",
            ],
        },
    ],
    "aphelios": [
        {
            "id": "aphelios-heartsteel-yone",
            "name": "Heartsteel Alune/Yone 2★ → Aphelios + K'Sante",
            "archetype": "Heartsteel · Phi Thường · Tốc Kích",
            "tier": "A",
            "target_level": 8,
            "phase_badge": "Cấp 8 · Alune 2★ hoặc Yone 2★",
            "unlock_board": [
                "DA_KSante19",
                "DA_Sett19",
                "DA_Kayn19",
                "DA_Ezreal19",
                "DA_Yone19",
                "DA_Alune19",
                "DA_Amumu19",
                "DA_Rell19",
            ],
            "final_board": [
                "DA_Aphelios19",
                "DA_Yone19",
                "DA_Alune19",
                "DA_KSante19",
                "DA_Sett19",
                "DA_Ezreal19",
                "DA_Amumu19",
                "DA_Rell19",
            ],
            "unlock_star_levels": {
                "DA_KSante19": 2,
                "DA_Sett19": 2,
                "DA_Kayn19": 2,
                "DA_Ezreal19": 2,
                "DA_Yone19": 2,
                "DA_Alune19": 2,
                "DA_Amumu19": 2,
                "DA_Rell19": 1,
            },
            "star_levels": {
                "DA_Aphelios19": 2,
                "DA_Yone19": 2,
                "DA_Alune19": 2,
                "DA_KSante19": 2,
                "DA_Sett19": 2,
                "DA_Ezreal19": 2,
                "DA_Amumu19": 2,
                "DA_Rell19": 2,
            },
            "star_requirement_units": ["DA_Yone19", "DA_Alune19"],
            "star_requirement_summary": "Điều kiện cấp sao bắt buộc: Sở hữu Yone 2★ HOẶC Alune 2★ trên sân để mở khóa Aphelios 5 vàng",
            "swap_out": "DA_Kayn19",
            "core_items": {
                "DA_Aphelios19": ["DA_GuinsoosRageblade", "DA_Deathblade", "DA_KrakensFury"],
                "DA_Yone19": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
                "DA_KSante19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            },
            "roadmap": [
                "Stage 2–3: Đánh khung Heartsteel (Sett, Kayn, Ezreal, K'Sante), tận dụng lõi Lấy Công Bù Thủ cực mạnh với Yone.",
                "Stage 4: Roll mạnh ở Cấp 8 để lên Yone 2★ hoặc Alune 2★ — ngay lập tức mở khóa Aphelios 5 vàng!",
                "Chuyển đồ tốc đánh/AD (Cuồng Đao + Kiếm Tử Thần + Thịnh Nộ Thủy Quái) cho Aphelios gánh tuyến sau cùng dàn tank K'Sante + Rell + Amumu.",
            ],
        },
    ],
    "seraphine": [
        {
            "id": "seraphine-indie-1cost-reroll",
            "name": "Seraphine Indie Reroll · Hack 4 Tướng 1 Vàng 3★",
            "archetype": "Indie · Vệ Sĩ · Reroll 1 Vàng",
            "tier": "S",
            "target_level": 7,
            "phase_badge": "Stage 2 · Roll 4 Lần Trước Đi Chợ",
            "unlock_board": [
                "DA_Seraphine19_Indie",
                "DA_Kennen19",
                "DA_Lillia19",
                "DA_Neeko19",
                "DA_Nasus19",
                "DA_Jax19",
                "DA_Leona19",
            ],
            "final_board": [
                "DA_Seraphine19_Indie",
                "DA_Kennen19",
                "DA_Lillia19",
                "DA_Neeko19",
                "DA_Nasus19",
                "DA_Jax19",
                "DA_Leona19",
                "DA_Vi19",
            ],
            "unlock_star_levels": {
                "DA_Seraphine19_Indie": 3,
                "DA_Kennen19": 3,
                "DA_Lillia19": 3,
                "DA_Neeko19": 3,
                "DA_Nasus19": 2,
                "DA_Jax19": 2,
                "DA_Leona19": 2,
            },
            "star_levels": {
                "DA_Seraphine19_Indie": 3,
                "DA_Kennen19": 3,
                "DA_Lillia19": 3,
                "DA_Neeko19": 3,
                "DA_Nasus19": 2,
                "DA_Jax19": 2,
                "DA_Leona19": 2,
                "DA_Vi19": 2,
            },
            "star_requirement_units": [
                "DA_Seraphine19_Indie",
                "DA_Kennen19",
                "DA_Lillia19",
                "DA_Neeko19",
            ],
            "star_requirement_summary": "Mốc nâng cấp Seraphine: Đạt 4 tướng 3★ (Seraphine, Kennen, Lillia, Neeko) → kỹ năng đánh toàn bản đồ!",
            "swap_out": None,
            "core_items": {
                "DA_Seraphine19_Indie": ["DA_Morellonomicon", "DA_VoidStaff", "DA_BlueBuff"],
                "DA_Neeko19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_StrikersFlail"],
                "DA_Kennen19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
                "DA_Lillia19": ["DA_WarmogsArmor", "DA_ProtectorsVow", "DA_IonicSpark"],
            },
            "roadmap": [
                "Stage 2 (Bắt buộc): Đổi lại cửa hàng đúng 4 lần TRƯỚC vòng đi chợ Stage 2 để mở khóa Seraphine ngay lập tức (không áp dụng cho bài Fast 8/9!).",
                "Stage 3 (Từ 3.2): Cơ chế ngân hàng Seraphine ưu tiên trả bản sao tướng bạn đã triển khai vòng trước — roll sẵn 5–6 bản sao các tướng 1 vàng (Kennen, Lillia, Neeko) rồi xả xuống 30–40 vàng khi có 7–8 bản sao để chốt mốc 1 và 4 tướng 3★ sớm.",
                "Mốc 4 tướng 3★: Chiêu Seraphine đánh toàn bản đồ — lắp Quỷ Thư Morello + Trượng Hư Vô lên Seraphine để đốt máu + giảm kháng phép cả đội địch!",
            ],
        },
    ],
}

_CONFLICT_WARNINGS_VI: dict[str, str] = {
    "smeech": "Lưu ý: Chỉ các tộc/hệ KHÔNG PHẢI duy nhất (≥2 tướng, cộng R&B và Heartsteel kích ở 1) mới tính vào mốc 9 tộc/hệ của Smeech — tộc 1-tướng độc nhất (Indie, Boy Band, Superstar...) KHÔNG được tính!",
    "sona_collab": "Mẹo đồ & Nhà Sản Xuất: Sona KHÔNG đánh thường (TRÁNH Shojin / Nanh Nashor — ưu tiên Bùa Xanh + Mũ Thích Nghi + SMPT) và chỉ chọn được 5 ban nhạc: K/DA, Heartsteel, Pentakill, True Damage, Ionic Spark.",
    "baron": "Lưu ý: Baron Nashor chiếm 2 ô đội hình và cần Malzahar gây đủ 60.000 sát thương + mua đủ 5 nhạc cụ — không ghép chung với các bài mở khóa dọc khác (Pentakill/Hyperpop/Ionic).",
    "rakan": "Lưu ý: Phân thân Rakan không sao chép Tạo Tác hoặc trang bị Ánh Sáng — hãy lắp đồ thường giá trị cao (Lời Thề Hộ Vệ, Mũ Thích Nghi, Quỷ Thư, Trượng Hư Vô).",
    "mordekaiser": "Xung đột mở khóa: Phải chơi Pentakill từ đầu–giữa trận để đạt 9 cấp sao — KHÔNG thể ghép chung với Teemo/Hyperpop, Gwen/Ionic Spark hay Akali K/DA.",
    "teemo": "Xung đột mở khóa: Phải chơi Hyperpop từ Stage 2 để tích 900 Phấn Khích — KHÔNG thể ghép chung với Mordekaiser/Pentakill, Gwen/Ionic Spark hay Thresh/Cổ Điển.",
    "gwen": "Xung đột mở khóa: Cần kích Ionic Spark từ sớm đạt 250 lần cổ vũ — không ghép chung lộ trình dọc khác như Pentakill hay Hyperpop.",
    "taliyah": "Mẹo tránh thiếu 5 vàng: Đừng chờ roll hên xui tướng 5 vàng ở Cấp 7/8 — hãy mở nhanh Vladimir (solo 1 tank hàng đầu) hoặc Pyke (85 vàng) để đặt lên ô Beach Pop.",
    "akali_kda": "Loại trừ tuyệt đối: Nếu bạn mở khóa Akali True Damage trước, Akali K/DA sẽ bị KHÓA VĨNH VIỄN trong ván đấu đó!",
    "akali_td": "Loại trừ tuyệt đối: Nếu bạn mở khóa Akali K/DA trước, Akali True Damage sẽ bị KHÓA VĨNH VIỄN trong ván đấu đó!",
    "gufeng": "Điều kiện bắt buộc: Cả Ngộ Không, Janna và Lee Sin đều BẮT BUỘC phải có Xayah trên sân mới tính tiến độ mở khóa!",
    "thresh": "Xung đột mở khóa: Cần chơi Cổ Điển từ sớm–giữa trận tích 275 giây Mê Hoặc — không nên ghép chung với Hyperpop/Teemo hay Pentakill/Mordekaiser.",
    "aphelios": "Điều kiện bắt buộc: Cần Alune 2★ hoặc Yone 2★ trên bàn đấu (dễ nhất trong Heartsteel hoặc 5 Phi Thường).",
    "seraphine": "Xung đột lộ trình: Bắt buộc xả 4 lần roll TRƯỚC đi chợ Stage 2 — chỉ chơi bài Reroll 1–2 vàng, không kẹp vào đội hình Fast 8/9.",
}


def _apply_emblems_to_unlock_board(
    board: list[str],
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
    target_champ_id: str,
    target_level: int,
    collab_set: set[str] | None = None,
) -> tuple[list[str], list[EmblemHolderAssignment], list[str]]:
    """Compute emblem holders & helpful notes when the user adds emblems to an unlock plan."""
    clean = list(dict.fromkeys(c for c in board if c in catalog.champions))
    if not emblem_trait_counts:
        return clean, [], []
    all_embs = list_emblem_infos(catalog)
    emb_by_trait: dict[str, EmblemInfo] = {e.trait_id: e for e in all_embs}
    selected_embs: list[EmblemInfo] = []
    for tid, cnt in emblem_trait_counts.items():
        if tid in emb_by_trait:
            selected_embs.extend([emb_by_trait[tid]] * cnt)
    holders, _ = _assign_emblems_to_board(clean, selected_embs, catalog)
    notes: list[str] = []
    if holders:
        h_parts = [f"{h.champion_name} cầm {', '.join(h.emblem_names)}" for h in holders[:3]]
        notes.append("Phân bổ Ấn: " + " · ".join(h_parts))
    return clean, holders, notes


def _infer_unlock_plan_stars(
    *,
    u_board: list[str],
    f_board: list[str],
    swap_out: str | None,
    core_items: dict[str, list[str]],
    target_champ_id: str,
    target_level: int,
    catalog: CatalogProtocol,
    unlock_stars_override: dict[str, int] | None = None,
    final_stars_override: dict[str, int] | None = None,
    star_req_units_override: list[str] | None = None,
    star_req_summary_override: str = "",
) -> tuple[dict[str, int], dict[str, int], list[str], str]:
    """Compute mathematically verified unlock & final per-champion star levels and summary."""
    u_stars: dict[str, int] = {}
    f_stars: dict[str, int] = {}

    for cid in f_board:
        if final_stars_override and cid in final_stars_override:
            f_stars[cid] = max(1, min(3, int(final_stars_override[cid])))
        else:
            ch = catalog.champions.get(cid)
            cost = ch.cost if ch is not None else 1
            if cost >= 5:
                f_stars[cid] = 2 if (cid in core_items or target_level >= 9 or cid == target_champ_id) else 1
            else:
                f_stars[cid] = 2

    for cid in u_board:
        if unlock_stars_override and cid in unlock_stars_override:
            u_stars[cid] = max(1, min(3, int(unlock_stars_override[cid])))
        elif target_champ_id == "DA_Smeech19":
            ch = catalog.champions.get(cid)
            cost = ch.cost if ch is not None else 1
            if cid == swap_out or (cid not in core_items and cost <= 2):
                u_stars[cid] = 1
            elif cost >= 5 and cid not in core_items:
                u_stars[cid] = 1
            else:
                u_stars[cid] = 2
        else:
            ch = catalog.champions.get(cid)
            cost = ch.cost if ch is not None else 1
            if cid in f_stars:
                u_stars[cid] = 1 if (cost >= 5 and cid not in core_items) else f_stars[cid]
            else:
                u_stars[cid] = 1 if cost >= 5 else 2

    req_units = [c for c in (star_req_units_override or []) if c in u_board or c in f_board]
    summary = star_req_summary_override or ""

    # Auto-verify star-sum quests when dynamically building from a live meta comp or custom board
    if target_champ_id == "DA_Mordekaiser19" and not summary:
        pk_units = [
            cid
            for cid in u_board
            if cid != "DA_Mordekaiser19" and "DA_Pentakill19" in (catalog.champions[cid].traits or [])
        ]
        # Ensure Pentakill star sum meets >= 9★ when possible
        for cid in sorted(pk_units, key=lambda x: catalog.champions[x].cost):
            if sum(u_stars.get(u, 1) for u in pk_units) >= 9:
                break
            if u_stars.get(cid, 1) < 2:
                u_stars[cid] = 2
        for cid in sorted(pk_units, key=lambda x: catalog.champions[x].cost):
            if sum(u_stars.get(u, 1) for u in pk_units) >= 9:
                break
            if u_stars.get(cid, 1) < 3 and catalog.champions[cid].cost <= 3:
                u_stars[cid] = 3
        total_pk = sum(u_stars.get(u, 1) for u in pk_units)
        if pk_units:
            req_units = req_units or pk_units
            parts = " + ".join(f"{catalog.champions[u].name} {u_stars.get(u, 1)}★" for u in pk_units)
            summary = f"Tổng sao mở Mordekaiser: {total_pk}★ / 9★ Pentakill ({parts})"

    elif target_champ_id == "DA_AkaliKDA19" and not summary:
        kda_units = [
            cid
            for cid in u_board
            if cid != "DA_AkaliKDA19" and "DA_KDA19" in (catalog.champions[cid].traits or [])
        ]
        for cid in sorted(kda_units, key=lambda x: catalog.champions[x].cost):
            if sum(u_stars.get(u, 1) for u in kda_units) >= 12:
                break
            if u_stars.get(cid, 1) < 2:
                u_stars[cid] = 2
        for cid in sorted(kda_units, key=lambda x: catalog.champions[x].cost):
            if sum(u_stars.get(u, 1) for u in kda_units) >= 12:
                break
            if u_stars.get(cid, 1) < 3 and catalog.champions[cid].cost <= 3:
                u_stars[cid] = 3
        total_kda = sum(u_stars.get(u, 1) for u in kda_units)
        if kda_units:
            req_units = req_units or kda_units
            parts = " + ".join(f"{catalog.champions[u].name} {u_stars.get(u, 1)}★" for u in kda_units)
            summary = f"Tổng sao mở Akali K/DA: {total_kda}★ / 12★ K/DA ({parts})"

    elif target_champ_id == "DA_Aphelios19" and not summary:
        gates = [c for c in ("DA_Yone19", "DA_Alune19") if c in u_board or c in f_board]
        for g in gates:
            if g in u_stars:
                u_stars[g] = max(2, u_stars[g])
            if g in f_stars:
                f_stars[g] = max(2, f_stars[g])
        req_units = req_units or gates
        summary = "Điều kiện cấp sao bắt buộc: Sở hữu Yone 2★ hoặc Alune 2★ để mở khóa Aphelios"

    elif target_champ_id == "DA_Smeech19" and not summary:
        summary = "Không yêu cầu cấp sao mở khóa: Chỉ cần đủ 9/9 tộc/hệ không duy nhất ở Cấp 9 (tướng kẹp 1★ vẫn mở Smeech!)"

    elif target_champ_id == "DA_Sona19" and not summary:
        summary = "Mục tiêu cấp sao: Dàn 5 Collab + Tank 2★ ở Cấp 8 để sống lâu farm 20 Cảm Hứng → lên Cấp 10 chốt Sona 2★"

    return u_stars, f_stars, req_units, summary


def _build_unlock_plan_card(
    *,
    plan_id: str,
    name: str,
    archetype: str,
    tier: str,
    target_level: int,
    phase_badge: str,
    unlock_board: list[str],
    final_board: list[str],
    swap_out: str | None,
    collab_champions: list[str],
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
    bis_map: dict[str, list[str]],
    core_items_override: dict[str, list[str]] | None = None,
    unlock_star_levels_override: dict[str, int] | None = None,
    star_levels_override: dict[str, int] | None = None,
    star_requirement_units_override: list[str] | None = None,
    star_requirement_summary_override: str = "",
    producer_tip: str = "",
    roadmap: list[str] | None = None,
    notes: list[str] | None = None,
    target_champ_id: str = "",
    shop_odds_badge: str = "",
    unlock_phase_label: str = "",
    final_phase_label: str = "",
    swap_summary_override: str = "",
    jazz_tier: int = 0,
    jazz_count: int = 0,
    jazz_bonus: dict[str, Any] | None = None,
    total_gold_cost: int | None = None,
    meta_overlap_max: int = 0,
    creative_web_label: str = "",
    novelty_badge: str = "",
) -> UnlockPlanCard:
    """Assemble a fully populated UnlockPlanCard with traits, items, stars, positioning & Team Planner codes."""
    u_board = list(dict.fromkeys(c for c in unlock_board if c in catalog.champions))
    f_board = list(dict.fromkeys(c for c in final_board if c in catalog.champions))
    collab_set = {c for c in collab_champions if c in catalog.champions}

    # For Smeech, non-unique trait count is measured on the UNLOCK board (the board that opens Smeech in shop!)
    eval_nu_board = u_board if target_champ_id == "DA_Smeech19" else f_board
    nu_traits = count_active_non_unique_traits(eval_nu_board, emblem_trait_counts, catalog, collab_set)

    # Active traits on the final board (including full lobby Collab count — replacing Sona's native 1-count!)
    traits_final = _compute_traits_with_emblems(f_board, emblem_trait_counts, catalog)
    if collab_set and "DA_Collab19" in catalog.traits:
        collab_on_board = sum(
            1 for cid in f_board if cid in collab_set or cid == "DA_Sona19"
        )
        if collab_on_board > 0:
            traits_final = [t for t in traits_final if t.id != "DA_Collab19"]
            tr_c = catalog.traits["DA_Collab19"]
            bp_c = _active_breakpoint(tr_c.breakpoints or [3, 5], collab_on_board)
            bp_styles_c = infer_trait_breakpoint_styles(tr_c)
            traits_final.insert(
                0,
                CompTraitSummary(
                    id="DA_Collab19",
                    name=tr_c.name_vi or tr_c.name or "Collab",
                    count=collab_on_board,
                    active_breakpoint=bp_c,
                    breakpoints=list(tr_c.breakpoints or [3, 5]),
                    style=resolve_trait_style(tr_c, collab_on_board, bp_styles_c),
                    breakpoint_styles=bp_styles_c,
                    icon_url=tr_c.icon_url,
                    online_icon_url=tr_c.online_icon_url or "",
                ),
            )

    _, holders, holder_notes = _apply_emblems_to_unlock_board(
        f_board, emblem_trait_counts, catalog, target_champ_id, target_level, collab_set
    )

    if core_items_override:
        core_items = {
            cid: [iid for iid in items if iid in catalog.items][:3]
            for cid, items in core_items_override.items()
            if cid in f_board or cid in u_board
        }
        # Merge emblem items onto their assigned holders
        for h in holders:
            cur = list(core_items.get(h.champion_id, []))
            for eid in h.emblem_ids:
                if eid not in cur:
                    cur.insert(0, eid)
            core_items[h.champion_id] = cur[:3]
    else:
        core_items = _build_core_items_for_board(f_board, holders, bis_map, catalog)
        # Also populate top carry & tank items for alternate toggle board if distinct
        if u_board and u_board != f_board:
            alt_items = _build_core_items_for_board(u_board, [], bis_map, catalog)
            for cid, its in alt_items.items():
                if cid not in core_items:
                    core_items[cid] = its

    # Always enforce accurate Set 19 BiS items for 7-costs (Sona NEVER uses Shojin or Nashor!)
    if "DA_Sona19" in f_board or "DA_Sona19" in u_board:
        sona_banned = {"DA_SpearOfShojin", "DA_NashorsTooth"}
        existing_sona = [i for i in core_items.get("DA_Sona19", []) if i not in sona_banned]
        sona_bis = [i for i in ("DA_BlueBuff", "DA_AdaptiveHelm", "DA_ArchangelsStaff", "DA_RabadonsDeathcap", "DA_JeweledGauntlet") if i in catalog.items]
        for iid in sona_bis:
            if len(existing_sona) >= 3:
                break
            if iid not in existing_sona:
                existing_sona.append(iid)
        core_items["DA_Sona19"] = existing_sona[:3]
    if ("DA_Smeech19" in f_board or "DA_Smeech19" in u_board) and "DA_Smeech19" not in core_items:
        core_items["DA_Smeech19"] = [
            i for i in ("DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage") if i in catalog.items
        ]
    if ("DA_BaronNashor19" in f_board or "DA_BaronNashor19" in u_board) and "DA_BaronNashor19" not in core_items:
        core_items["DA_BaronNashor19"] = [
            i for i in ("DA_InfinityEdge", "DA_Deathblade", "DA_LastWhisper") if i in catalog.items
        ]
    if ("DA_DrMundo19" in f_board or "DA_DrMundo19" in u_board) and "DA_DrMundo19" not in core_items:
        core_items["DA_DrMundo19"] = [
            i for i in ("DA_GargoyleStoneplate", "DA_WarmogsArmor", "DA_SpiritVisage") if i in catalog.items
        ]

    u_stars, f_stars, star_req_units, star_req_summary = _infer_unlock_plan_stars(
        u_board=u_board,
        f_board=f_board,
        swap_out=swap_out,
        core_items=core_items,
        target_champ_id=target_champ_id,
        target_level=target_level,
        catalog=catalog,
        unlock_stars_override=unlock_star_levels_override,
        final_stars_override=star_levels_override,
        star_req_units_override=star_requirement_units_override,
        star_req_summary_override=star_requirement_summary_override,
    )

    positioning = _auto_position_board(f_board, catalog, set(core_items.keys()))
    swap_out_name = catalog.champions[swap_out].name if swap_out and swap_out in catalog.champions else ""
    tgt_name = catalog.champions[target_champ_id].name if target_champ_id in catalog.champions else ""
    swap_summary = swap_summary_override or ""
    if not swap_summary and swap_out_name and tgt_name and target_champ_id in f_board and swap_out in u_board and swap_out not in f_board:
        swap_summary = f"Sau khi mở khóa: Thay {swap_out_name} → {tgt_name}"

    tanks = sum(1 for c in f_board if _is_true_tank(catalog.champions[c]))
    carries = sum(1 for c in f_board if not _is_true_tank(catalog.champions[c]))
    resolved_gold_cost = (
        int(total_gold_cost)
        if total_gold_cost is not None
        else sum(catalog.champions[c].cost for c in u_board if c in catalog.champions)
    )

    combined_notes = list(dict.fromkeys([*(notes or []), *holder_notes]))
    return UnlockPlanCard(
        id=plan_id,
        name=name,
        archetype=archetype,
        tier=tier,
        target_level=target_level,
        phase_badge=phase_badge,
        shop_odds_badge=shop_odds_badge,
        unlock_phase_label=unlock_phase_label,
        final_phase_label=final_phase_label,
        unlock_board=u_board,
        final_board=f_board,
        unlock_star_levels=u_stars,
        star_levels=f_stars,
        star_requirement_units=star_req_units,
        star_requirement_summary=star_req_summary,
        swap_out=swap_out,
        swap_out_name=swap_out_name,
        swap_summary=swap_summary,
        collab_champions=list(collab_champions),
        non_unique_traits=nu_traits,
        non_unique_count=len(nu_traits),
        traits=traits_final,
        core_items=core_items,
        emblem_holders=holders,
        positioning=positioning,
        team_planner_code=catalog.build_team_planner_code(f_board),
        unlock_planner_code=catalog.build_team_planner_code(u_board),
        producer_tip=producer_tip,
        roadmap=list(roadmap or []),
        notes=combined_notes,
        tank_count=tanks,
        carry_count=carries,
        jazz_tier=int(jazz_tier or 0),
        jazz_count=int(jazz_count or 0),
        jazz_bonus=dict(jazz_bonus or {}),
        total_gold_cost=resolved_gold_cost,
        meta_overlap_max=int(meta_overlap_max or 0),
        creative_web_label=str(creative_web_label or ""),
        novelty_badge=str(novelty_badge or ""),
    )


def _build_collab_sona_plan_cards(
    *,
    id_prefix: str,
    group_label: str,
    shared_traits: list[str],
    solved: dict[str, Any],
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
    bis_map: dict[str, list[str]],
) -> list[UnlockPlanCard]:
    """Build 3 crisp, level- & shop-odds-aware Collab -> Exodia Sona Lv.10 Flex cards."""
    early_def = solved["early_def_lv6"]
    early_print = solved["early_print_lv7"]
    mid_lv8 = solved["mid_lv8_board"]
    mid_lv9 = solved["mid_lv9_board"]
    primary_lv10 = solved["primary_lv10"]
    secondary_lv10 = solved["secondary_lv10"]
    collab_list = solved["collab_champions"]
    collab_on_def = sum(1 for c in early_def if c in set(collab_list))
    collab_on_print = solved["early_print_collab_count"]
    keep2_names = solved.get("keep2_names") or []
    keep2_str = " + ".join(keep2_names) if keep2_names else "2 Collab cao nhất"
    natural_3c = bool(solved.get("natural_3collab_in_exodia"))
    rec_3c = bool(solved.get("recommend_3collab_late"))
    shared_arch = " · ".join(shared_traits[:3]) if shared_traits else "Collab Tempo Flex"

    # Card 1: Stage 2-3 Early Def (Lv.6 3-Collab default, toggle Lv.7 4-5 Collab Print!)
    card_early = _build_unlock_plan_card(
        plan_id=f"{id_prefix}-early-def",
        name=f"Giai Đoạn 1 (Cấp 6) · Form Def Đầu Game — {group_label}",
        archetype=f"{shared_arch} · Chỉ Tướng 1–3 Vàng",
        tier=solved.get("tempo_rating") or "S",
        target_level=6,
        phase_badge=f"Stage 2–3 · {collab_on_def} Collab Giữ Chuỗi Thắng",
        shop_odds_badge=SET19_SHOP_ODDS_VI[6],
        unlock_phase_label=f"Cấp 7 · {collab_on_print} Collab In Tướng",
        final_phase_label=f"Cấp 6 · {collab_on_def} Collab Def",
        swap_summary_override="Mặc định: Cấp 6 Def giữ chuỗi (100% tướng 1–3 vàng) · Bật biến thể Cấp 7 nếu bài khỏe muốn in thêm bản sao Collab",
        unlock_board=early_print,
        final_board=early_def,
        swap_out=None,
        collab_champions=collab_list,
        emblem_trait_counts=emblem_trait_counts,
        catalog=catalog,
        bis_map=bis_map,
        producer_tip="",
        roadmap=[
            solved["early_note_vi"],
            "Cơ chế in tướng: Mỗi 7 lần Truyền Cảm Hứng trong giao tranh người chơi sẽ tặng bản sao tướng Collab miễn phí → ưu tiên lắp đồ sớm (Bùa Xanh, Mũ Thích Nghi, Quỷ Thư, Thú Tượng) lên tướng 2★ cầm hộ đồ Sona/Tank để thắng chuỗi giữ máu.",
        ],
        target_champ_id="DA_Sona19",
    )

    # Card 2: Stage 4-5 Stabilize & Fast-10 Bridge (Lv.8 Finish 20 Inspirations <-> Lv.9 Drop Weak Collab & Push 10!)
    card_bridge = _build_unlock_plan_card(
        plan_id=f"{id_prefix}-fast10-bridge",
        name="Giai Đoạn 2 (Cấp 8–9) · Xả Collab Nhỏ & Cầu Nối Fast 10",
        archetype="Giữ Máu · Bỏ Collab 1–2 Vàng Sau 20 Cảm Hứng",
        tier="S",
        target_level=9,
        phase_badge="Stage 4–5 · Chốt 20 Cảm Hứng → Đẩy Cấp 10",
        shop_odds_badge=SET19_SHOP_ODDS_VI[9],
        unlock_phase_label="Cấp 8 · Chốt 20 Cảm Hứng",
        final_phase_label="Cấp 9 · Cầu Nối Exodia",
        swap_summary_override="Cấp 8 (30% 4v · 3% 5v): giữ 3 Collab chốt 20 Cảm Hứng · Cấp 9 (15% 5v): XẢ Collab nhỏ, xoay khung Exodia giữ máu lên 10",
        unlock_board=mid_lv8,
        final_board=mid_lv9,
        swap_out=None,
        collab_champions=collab_list,
        emblem_trait_counts=emblem_trait_counts,
        catalog=catalog,
        bis_map=bis_map,
        producer_tip="",
        roadmap=[
            "Đủ 20/20 Truyền Cảm Hứng là KHÔNG cần giữ 5 Collab (hay thậm chí 3 Collab 1–2 vàng) nữa — bán ngay tướng Collab yếu để thay bằng khung 4–5 vàng giữ máu.",
            "Ưu tiên lõi Kinh Tế / XP (Thăng Cấp, Quỹ Phòng Hộ, Chuyên Gia Cuối Trận, Tải Kiến Thức) và kỳ ngộ nhiều tài nguyên để roll nhẹ ở Cấp 9 (rate 15% 5 vàng) rồi up thẳng Cấp 10 (68 XP).",
            "Mẹo mở Smeech sớm: giữ bộ K'Sante + Galio + Swain + Leona + Garen + Mel + Ahri + Lucian để lên 10 kẹp K/DA Sona là đủ 9/9 tộc/hệ mở luôn Smeech!",
        ],
        target_champ_id="DA_Sona19",
    )

    # Card 3: Stage 5-6+ Endgame Exodia Sona Lv.10 Flex (Full Flex vs 3 Collab Optional!)
    if natural_3c:
        lv10_title = f"Giai Đoạn 3 (Cấp 10) · Exodia Sona Flex + 3 Collab Tự Nhiên ({keep2_str})"
        lv10_badge = "Cấp 10 · Exodia + 3 Collab Miễn Phí"
        lv10_final_lbl = "Exodia + 3 Collab"
        lv10_unlock_lbl = "Exodia + Rakan 7v"
        lv10_swap_txt = f"Nhóm này trùng sẵn khung Exodia ({keep2_str}) → 3 Collab MIỄN PHÍ! Chuyển nút để xem biến thể Max Cap kẹp Rakan 7 vàng"
    elif rec_3c:
        lv10_title = f"Giai Đoạn 3 (Cấp 10) · Exodia Sona Flex (3 Collab Tùy Chọn: {keep2_str})"
        lv10_badge = "Cấp 10 · Exodia Flex + 3 Collab"
        lv10_final_lbl = "Exodia + 3 Collab"
        lv10_unlock_lbl = "Exodia Full Flex (0 Collab)"
        lv10_swap_txt = f"3 Collab Tùy Chọn ({keep2_str}) rất mạnh cuối trận · Hoặc chuyển sang Exodia Full Flex (Sona + Smeech 7v) nếu roll nhiều 5 vàng"
    else:
        lv10_title = "Giai Đoạn 3 (Cấp 10) · Exodia Sona Lv.10 Flex (3 Collab Tùy Chọn)"
        lv10_badge = "Cấp 10 · Exodia Full Flex (Khuyên Dùng)"
        lv10_final_lbl = "Exodia Full Flex"
        lv10_unlock_lbl = f"3 Collab Tùy Chọn ({keep2_str})"
        lv10_swap_txt = f"Khuyên dùng Exodia Full Flex (bán sạch Collab nhỏ, kẹp Sona + Smeech 7v) · Bấm nút bên phải nếu muốn giữ 3 Collab ({keep2_str})"

    card_exodia = _build_unlock_plan_card(
        plan_id=f"{id_prefix}-lv10-exodia",
        name=lv10_title,
        archetype="Exodia Sona 7v · Smeech 7v · 5 Vàng Flex",
        tier="S",
        target_level=10,
        phase_badge=lv10_badge,
        shop_odds_badge=SET19_SHOP_ODDS_VI[10],
        unlock_phase_label=lv10_unlock_lbl,
        final_phase_label=lv10_final_lbl,
        swap_summary_override=lv10_swap_txt,
        unlock_board=secondary_lv10,
        final_board=primary_lv10,
        swap_out=None,
        collab_champions=collab_list,
        emblem_trait_counts=emblem_trait_counts,
        catalog=catalog,
        bis_map=bis_map,
        producer_tip=solved["producer_tip"],
        roadmap=[
            solved["exodia_note_vi"],
            "Đồ chuẩn Sona (2 Năng Lượng + 1 SMPT): Bùa Xanh + Mũ Thích Nghi + Quyền Trượng Thiên Thần / Mũ Phù Thủy / Găng Bảo Thạch (Sona KHÔNG đánh thường → TUYỆT ĐỐI TRÁNH Shojin và Nanh Nashor!).",
            "Linh hoạt cuối trận: Nếu mở được Rakan 7 vàng (thắng 4 / thua 3 ở Cấp 8+), thay thẳng Ahri → Rakan 7v; dàn Tank tuyến trước (Dr. Mundo, Leona, Garen) giúp Sona tung 2–3 đợt sóng âm quét sạch bàn.",
        ],
        target_champ_id="DA_Sona19",
    )

    return [card_early, card_bridge, card_exodia]


def build_unlock_planner_response(
    req: UnlockPlannerRequest,
    comps: list[Comp],
    catalog: CatalogProtocol,
    patch: str = "",
) -> UnlockPlannerResponse:
    """Build actionable, balanced, 100% unlock-legal comps for Smeech, Collab->Sona, Baron, Rakan & all Set 19 unlocks."""
    resolved_patch = patch or getattr(catalog, "patch", "") or (comps[0].patch if comps else "")
    target_key = (req.target or "smeech").strip().lower()
    target_meta = next((t for t in UNLOCK_PLANNER_TARGETS if t["id"] == target_key), UNLOCK_PLANNER_TARGETS[0])
    target_key = target_meta["id"]
    champ_id = target_meta["champion_id"]
    champ = catalog.champions.get(champ_id)
    rule = SET19_UNLOCK_RULES.get(champ_id, {})

    all_emblems = list_emblem_infos(catalog)
    selected_emblems: list[EmblemInfo] = []
    for ref in req.emblems:
        info = resolve_emblem_ref(ref, all_emblems)
        if info is not None:
            selected_emblems.append(info)
    emblem_trait_counts: Counter[str] = Counter(e.trait_id for e in selected_emblems)
    bis_map, _ = _build_champ_bis_map(comps, catalog)

    plans: list[UnlockPlanCard] = []
    collab_group_id: int | None = req.collab_group_id
    collab_group_label = ""
    collab_champions_out: list[str] = []

    if target_key == "smeech":
        lvl = max(5, min(10, int(req.target_level or 9)))
        safe_jazz_mode = req.jazz_mode if req.jazz_mode in ("any", "none", "prefer", "jazz2", "jazz3", "jazz4") else "any"
        safe_goal = req.goal if req.goal in ("balanced", "cheap", "max_traits", "no_5cost_no_unlock") else "balanced"

        resolved_anchors: list[str] = []
        for ref in req.anchor_champions:
            ch_ref = catalog.resolve_champion(ref)
            cid = ch_ref.id if ch_ref is not None else (ref if ref in catalog.champions else None)
            if cid and cid not in resolved_anchors:
                resolved_anchors.append(cid)

        resolved_excludes: list[str] = []
        for ref in req.exclude_champions:
            ch_ref = catalog.resolve_champion(ref)
            cid = ch_ref.id if ch_ref is not None else (ref if ref in catalog.champions else None)
            if cid and cid not in resolved_excludes:
                resolved_excludes.append(cid)

        # Use comps ONLY for novelty overlap penalty — NEVER copy preset comps or static blueprints.
        meta_comp_sets: list[frozenset[str]] = [
            frozenset(
                (ch_m.id if (ch_m := catalog.resolve_champion(raw_c)) is not None else raw_c)
                for raw_c in comp.champions
            )
            for comp in comps
            if comp.champions
        ]

        solved_list = solve_creative_smeech_boards(
            emblem_trait_counts=emblem_trait_counts,
            catalog=catalog,
            target_level=lvl,
            jazz_mode=safe_jazz_mode,
            goal=safe_goal,
            anchor_champions=resolved_anchors,
            exclude_champions=resolved_excludes,
            meta_comp_sets=meta_comp_sets,
            avoid_meta_comps=bool(req.avoid_meta_comps),
            diverse_variants=bool(req.diverse_variants),
            max_plans=max(1, min(6, int(req.max_plans or 4))),
            variant_seed=max(0, min(999, int(req.variant_seed or 0))),
        )
        if not solved_list and req.avoid_meta_comps:
            solved_list = solve_creative_smeech_boards(
                emblem_trait_counts=emblem_trait_counts,
                catalog=catalog,
                target_level=lvl,
                jazz_mode=safe_jazz_mode,
                goal=safe_goal,
                anchor_champions=resolved_anchors,
                exclude_champions=resolved_excludes,
                meta_comp_sets=meta_comp_sets,
                avoid_meta_comps=False,
                diverse_variants=bool(req.diverse_variants),
                max_plans=max(1, min(6, int(req.max_plans or 4))),
                variant_seed=max(0, min(999, int(req.variant_seed or 0))),
            )

        emb_names = [
            catalog.traits[tid].name_vi or catalog.traits[tid].name
            for tid in emblem_trait_counts
            if tid in catalog.traits
        ]
        emb_suffix = f" + Ấn {' & '.join(emb_names[:2])}" if emb_names else ""
        goal_labels_vi = {
            "balanced": "Cân bằng",
            "cheap": "Tiết kiệm vàng",
            "max_traits": "Max Tộc/Hệ",
            "no_5cost_no_unlock": "Không 5v & Không Unlock",
        }
        jazz_labels_vi = {
            "any": "Jazz Tự do",
            "none": "Thuần Không Jazz",
            "prefer": "Ưu tiên Jazz",
            "jazz2": "Kèm Jazz 2",
            "jazz3": "Kèm Jazz 3",
            "jazz4": "Kèm Jazz 4",
        }

        for idx, sol in enumerate(solved_list):
            plan_id = (
                "smeech-dynamic-custom"
                if (idx == 0 and selected_emblems)
                else f"smeech-creative-{idx + 1}-{sol['web_id']}-lv{lvl}"
            )
            u_bonus = sol["jazz_bonus"]["unlock"]
            f_bonus = sol["jazz_bonus"]["final"]
            swap_out_id = sol["swap_out"]
            swap_out_name = (
                catalog.champions[swap_out_id].name
                if swap_out_id and swap_out_id in catalog.champions
                else ""
            )
            f_mosher = bool(sol.get("mosher_active_final"))
            bridges = [
                catalog.champions[cid]
                for cid in (sol.get("bridge_suggestions") or [])
                if cid in catalog.champions
            ]
            bridge_text = " · ".join(f"{b.name} ({b.cost}v)" for b in bridges)

            roadmap: list[str] = []
            if lvl >= 9:
                title = f"Biến Thể #{idx + 1}: {sol['creative_web_label']} ({sol['non_unique_count']}/9 Tộc/Hệ{emb_suffix})"
                phase_badge = f"Cấp {lvl} · {sol['non_unique_count']}/9 Tộc/Hệ"
                unlock_phase_label = f"Khung Mở Khóa (Cấp {lvl} · {sol['non_unique_count']}/9)"
                final_phase_label = (
                    f"Khung Chốt (+ Smeech · {f_bonus['tier']} Jazz)"
                    if f_bonus["tier"] >= 2
                    else f"Khung Chốt (+ Smeech · {sol['final_non_unique_count']} Hệ)"
                )
                swap_summary_override = (
                    f"Sau khi mở Smeech ở Cấp {lvl}: Thay {swap_out_name} → Smeech"
                    f"{' (đạt mốc 4 Jazz!)' if f_bonus['tier'] >= 4 else ''}"
                    f"{' + kích 2 Đồ Tể' if f_mosher else ''}"
                    if swap_out_name
                    else f"Hoàn tất mở Smeech ở Cấp {lvl}"
                )
                star_req_summary = (
                    "Không yêu cầu cấp sao mở khóa: Chỉ cần đủ 9/9 tộc/hệ không duy nhất ở Cấp 9 (tướng kẹp 1★ vẫn mở Smeech!)"
                )
                roadmap.append(
                    f"Nhánh sáng tạo {sol['web_label']} (tổng giá khung mở {sol['total_gold_cost']} vàng · {sol['tank_count']} Tank tuyến trước) — "
                    f"{f_bonus['label_vi'] if f_bonus['tier'] >= 2 else u_bonus['label_vi']}."
                )
                if swap_out_name:
                    roadmap.append(
                        f"Đánh 1 vòng với Khung Mở Khóa ở Cấp {lvl} ({sol['non_unique_count']}/9 tộc/hệ) để Smeech mở trong shop, "
                        f"sau đó thay {swap_out_name} → Smeech{' (kích luôn 2 Đồ Tể)' if f_mosher else ''}."
                    )
                roadmap.append(
                    "Trang bị chuẩn Smeech: Huyết Kiếm + Quyền Năng Khổng Lồ + Móng Vuốt Sterak "
                    "(tướng Jazz được hưởng thêm +50% hiệu ứng tại mốc 4 Jazz)."
                )
            elif lvl == 8:
                title = f"Chuẩn Bị Cấp 8 · {sol['creative_web_label']} ({sol['non_unique_count']}/9 Tộc/Hệ{emb_suffix})"
                phase_badge = f"Chuẩn Bị Cấp 8 · {sol['non_unique_count']}/9 Tộc/Hệ"
                unlock_phase_label = f"Khung Cấp 8 ({sol['non_unique_count']}/9 Hệ)"
                final_phase_label = (
                    f"Dự Kiến Cấp 9 (+ Smeech · {f_bonus['tier']} Jazz)"
                    if f_bonus["tier"] >= 2
                    else "Dự Kiến Cấp 9 (+ Smeech)"
                )
                swap_summary_override = (
                    "Cấp 8 đã gom đủ 9/9 tộc/hệ — bấm F lên Cấp 9 là kích hoạt mở Smeech ngay, sau đó thêm Smeech vào bàn!"
                    if sol["non_unique_count"] >= 9
                    else f"Cấp 8 đã gom {sol['non_unique_count']}/9 tộc/hệ — lên Cấp 9 kẹp thêm 1 tướng cầu nối là đủ 9/9 mở Smeech!"
                )
                star_req_summary = (
                    "Cấp 8 là khung chuẩn bị (Smeech chỉ mở từ Cấp 9 trở lên) — giữ máu tốt rồi up Cấp 9 mở Smeech ngay!"
                )
                roadmap.append(
                    f"Khung chuẩn bị Cấp 8 ({sol['total_gold_cost']} vàng · {sol['tank_count']} Tank) đạt "
                    f"{sol['non_unique_count']}/9 tộc/hệ không duy nhất — {u_bonus['label_vi']}."
                )
                if bridge_text:
                    roadmap.append(f"Cầu nối khi lên Cấp 9 gợi ý kẹp thêm: {bridge_text}.")
                roadmap.append(
                    f"Khi lên Cấp 9 mở được Smeech: {f_bonus['label_vi']}. "
                    "Lắp Huyết Kiếm + Quyền Năng Khổng Lồ + Móng Vuốt Sterak cho Smeech."
                )
            else:
                shop_cap = 3 if lvl <= 6 else 4
                title = f"Tempo Cấp {lvl} · {sol['creative_web_label']} ({sol['non_unique_count']} Tộc/Hệ{emb_suffix})"
                phase_badge = f"Cấp {lvl} Giữ Máu · {sol['non_unique_count']} Tộc/Hệ"
                unlock_phase_label = f"Khung Cấp {lvl}"
                final_phase_label = f"Khung Cấp {lvl}"
                swap_summary_override = ""
                star_req_summary = (
                    f"Giai đoạn giữ máu Cấp {lvl} (chỉ dùng tướng ≤{shop_cap} vàng theo tỉ lệ shop) — "
                    "nâng 2★ giữ chuỗi thắng hướng lên Cấp 9 mở Smeech."
                )
                roadmap.append(
                    f"Form giữ máu Cấp {lvl} ({sol['total_gold_cost']} vàng · {sol['tank_count']} Tank) "
                    f"kích {sol['non_unique_count']} tộc/hệ sớm — {u_bonus['label_vi']}."
                )
                if bridge_text:
                    roadmap.append(f"Tướng cầu nối lên Cấp {lvl + 1}–9 gợi ý mua sẵn trên hàng chờ: {bridge_text}.")
                if safe_jazz_mode == "jazz4" and u_bonus["tier"] < 4:
                    roadmap.append(
                        "Mốc 4 Jazz cần Smeech ở Cấp 9 (hoặc 1 Ấn Jazz) — khung này giữ sẵn 3 Jazz (Lucian + Bard + Galio) "
                        "để lên 9 thêm Smeech kích ngay 4 Jazz!"
                    )
                else:
                    roadmap.append(
                        "Ưu tiên ghép sớm đồ cầm hộ Smeech (Huyết Kiếm, Quyền Năng Khổng Lồ, Móng Vuốt Sterak) "
                        "hoặc đồ Tank để giữ chuỗi thắng lên Cấp 9."
                    )

            tier_rank = (
                "S"
                if (
                    (lvl >= 9 and sol["non_unique_count"] >= 10)
                    or f_bonus["tier"] >= 4
                    or (lvl == 8 and sol["non_unique_count"] >= 9)
                )
                else "A"
            )
            plan_notes = (
                [
                    "Ấn tộc/hệ không duy nhất bạn chọn giúp bứt mốc dễ dàng hơn và mở thêm nhiều nhánh sáng tạo khác meta."
                ]
                if selected_emblems
                else []
            )

            plans.append(
                _build_unlock_plan_card(
                    plan_id=plan_id,
                    name=title,
                    archetype=f"{sol['web_label']} · {goal_labels_vi.get(safe_goal, 'Cân bằng')} · {jazz_labels_vi.get(safe_jazz_mode, 'Jazz Tự do')}",
                    tier=tier_rank,
                    target_level=lvl,
                    phase_badge=phase_badge,
                    shop_odds_badge=SET19_SHOP_ODDS_VI.get(lvl, ""),
                    unlock_phase_label=unlock_phase_label,
                    final_phase_label=final_phase_label,
                    swap_summary_override=swap_summary_override,
                    unlock_board=sol["unlock_board"],
                    final_board=sol["final_board"],
                    swap_out=swap_out_id,
                    collab_champions=[],
                    emblem_trait_counts=emblem_trait_counts,
                    catalog=catalog,
                    bis_map=bis_map,
                    star_requirement_summary_override=star_req_summary,
                    roadmap=roadmap,
                    notes=plan_notes,
                    target_champ_id="DA_Smeech19",
                    jazz_tier=sol["jazz_tier"],
                    jazz_count=sol["jazz_count"],
                    jazz_bonus=sol["jazz_bonus"],
                    total_gold_cost=sol["total_gold_cost"],
                    meta_overlap_max=sol["meta_overlap_max"],
                    creative_web_label=sol["creative_web_label"],
                    novelty_badge=sol["novelty_badge"],
                )
            )

    elif target_key == "sona_collab":
        all_groups = list_collab_groups(catalog)
        custom_collab = [c for c in req.collab_champions if c in catalog.champions and c != "DA_Sona19"]
        selected_group = next((g for g in all_groups if g["id"] == req.collab_group_id), None)

        if custom_collab and len(custom_collab) >= 3:
            collab_group_id = None
            collab_group_label = f"Nhóm Collab Tùy Chọn ({len(custom_collab)} tướng)"
            collab_champions_out = custom_collab[:6]
            solved = solve_collab_sona_boards(collab_champions_out, emblem_trait_counts, catalog, collab_group_label)
            plans.extend(
                _build_collab_sona_plan_cards(
                    id_prefix="collab-custom",
                    group_label=collab_group_label,
                    shared_traits=[],
                    solved=solved,
                    emblem_trait_counts=emblem_trait_counts,
                    catalog=catalog,
                    bis_map=bis_map,
                )
            )
        elif selected_group is not None:
            collab_group_id = selected_group["id"]
            collab_group_label = selected_group["label"]
            collab_champions_out = list(selected_group["champions"])
            solved = solve_collab_sona_boards(collab_champions_out, emblem_trait_counts, catalog, collab_group_label)
            plans.extend(
                _build_collab_sona_plan_cards(
                    id_prefix=f"collab-g{collab_group_id}",
                    group_label=collab_group_label,
                    shared_traits=list(selected_group.get("shared_traits") or []),
                    solved=solved,
                    emblem_trait_counts=emblem_trait_counts,
                    catalog=catalog,
                    bis_map=bis_map,
                )
            )
        else:
            # Show 4 strongest Exodia-synergy Collab groups (#33 Mel/K'Sante, #36 Mundo/Galio, #19 Zeri/Jinx, #15 Rell/K'Sante)
            featured_ids = [33, 36, 19, 15]
            for gid in featured_ids:
                grp = next((g for g in all_groups if g["id"] == gid), None)
                if grp is None:
                    continue
                solved = solve_collab_sona_boards(grp["champions"], emblem_trait_counts, catalog, grp["label"])
                plans.append(
                    _build_unlock_plan_card(
                        plan_id=f"collab-featured-g{gid}",
                        name=f"{grp['label']} → Exodia Sona Cấp 10 Flex",
                        archetype=f"{grp.get('cost_summary', '')} · " + (" · ".join(grp["shared_traits"][:2]) or "Collab → Exodia Sona"),
                        tier=grp.get("tempo_rating") or "S",
                        target_level=10,
                        phase_badge=f"Nhóm #{gid} · Cấp 6 Def → Cấp 10 Exodia Sona",
                        shop_odds_badge=SET19_SHOP_ODDS_VI[10],
                        unlock_phase_label="Cấp 6 · 3 Collab Def",
                        final_phase_label="Cấp 10 · Exodia Sona",
                        swap_summary_override="Bấm nút để xem Form Def Cấp 6 (chỉ tướng 1–3v) ↔ Form Chốt Exodia Sona Cấp 10 (3 Collab tùy chọn)",
                        unlock_board=solved["early_def_lv6"],
                        final_board=solved["primary_lv10"],
                        swap_out=None,
                        collab_champions=solved["collab_champions"],
                        emblem_trait_counts=emblem_trait_counts,
                        catalog=catalog,
                        bis_map=bis_map,
                        producer_tip=solved["producer_tip"],
                        roadmap=[
                            solved["early_note_vi"],
                            solved["exodia_note_vi"],
                            "Đồ chuẩn Sona: Bùa Xanh + Mũ Thích Nghi + Quyền Trượng / Mũ Phù Thủy (KHÔNG ghép Shojin hay Nanh Nashor).",
                        ],
                        target_champ_id="DA_Sona19",
                    )
                )

    else:
        # 1. Include curated verified blueprints first for this target
        for bp in _CURATED_UNLOCK_BLUEPRINTS.get(target_key, []):
            plans.append(
                _build_unlock_plan_card(
                    plan_id=bp["id"],
                    name=bp["name"],
                    archetype=bp["archetype"],
                    tier=bp.get("tier", "S"),
                    target_level=bp.get("target_level", 8),
                    phase_badge=bp.get("phase_badge", "Khung Mở Khóa Chuẩn"),
                    unlock_board=bp["unlock_board"],
                    final_board=bp["final_board"],
                    swap_out=bp.get("swap_out"),
                    collab_champions=[],
                    emblem_trait_counts=emblem_trait_counts,
                    catalog=catalog,
                    bis_map=bis_map,
                    core_items_override=bp.get("core_items"),
                    unlock_star_levels_override=bp.get("unlock_star_levels"),
                    star_levels_override=bp.get("star_levels"),
                    star_requirement_units_override=bp.get("star_requirement_units"),
                    star_requirement_summary_override=bp.get("star_requirement_summary", ""),
                    roadmap=bp.get("roadmap"),
                    target_champ_id=champ_id,
                )
            )

        # 2. Also surface matching unlock-legal live meta comps that feature this target champion
        seen_sets = [set(p.final_board) for p in plans]
        for comp in sorted(comps, key=lambda c: (c.avg_placement, -c.win_rate)):
            comp_champs = list(comp.champions)
            if target_key == "gufeng":
                if "DA_Xayah19" not in comp_champs:
                    continue
            elif champ_id not in comp_champs:
                continue

            ok, _ = check_board_unlock_compatibility(
                comp_champs,
                emblem_trait_counts,
                max(8, len(comp_champs)),
                catalog,
                allow_targets={champ_id},
            )
            if not ok:
                continue
            cset = set(comp_champs)
            if any(len(cset & s) / max(len(cset), len(s), 1) >= 0.85 for s in seen_sets):
                continue
            seen_sets.append(cset)
            plans.append(
                _build_unlock_plan_card(
                    plan_id=f"unlock-meta-{target_key}-{comp.id}",
                    name=f"{comp.name} (Bài Meta {comp.tier})",
                    archetype=comp.playstyle or "Bài Meta Chuẩn",
                    tier=comp.tier or "A",
                    target_level=max(7, len(comp_champs)),
                    phase_badge=f"Meta Patch {resolved_patch or '19.2'} · Hạng TB {comp.avg_placement:.2f}",
                    unlock_board=comp_champs,
                    final_board=comp_champs,
                    swap_out=None,
                    collab_champions=[],
                    emblem_trait_counts=emblem_trait_counts,
                    catalog=catalog,
                    bis_map=bis_map,
                    core_items_override=comp.core_items,
                    star_levels_override=getattr(comp, "star_levels", None) or None,
                    roadmap=[
                        comp.early_game or f"Xây khung sớm hướng tới {comp.name} để mở khóa {champ.name if champ else target_key} tự nhiên.",
                        f"Đánh giá Meta hiện tại: Hạng TB {comp.avg_placement:.2f} · Top 4 {comp.top4_rate or 50:.1f}% · Tỉ lệ thắng {comp.win_rate:.1f}%.",
                    ],
                    target_champ_id=champ_id,
                )
            )
            if len(plans) >= 4:
                break

    return UnlockPlannerResponse(
        patch=resolved_patch,
        target=target_key,
        target_name=target_meta["name"],
        champion_id=champ_id,
        champion_name=champ.name if champ else champ_id,
        champion_cost=champ.cost if champ else 5,
        champion_icon_url=champ.icon_url if champ else "",
        champion_online_icon_url=champ.online_icon_url if champ else "",
        condition_vi=str(rule.get("condition_vi") or target_meta.get("condition_vi") or ""),
        tip_vi=str(rule.get("tip_vi") or ""),
        conflict_warning=_CONFLICT_WARNINGS_VI.get(target_key, ""),
        selected_emblems=selected_emblems,
        collab_group_id=collab_group_id,
        collab_group_label=collab_group_label,
        collab_champions=collab_champions_out,
        plans=plans,
    )


def export_full_unlock_bundle(catalog: CatalogProtocol) -> dict[str, Any]:
    """Export complete Unlock & Collab data bundle for GET /api/unlocks and web/data/unlocks.json."""
    from .unlock_rules import export_unlock_catalog

    base = export_unlock_catalog(catalog)
    base["curated_blueprints"] = _CURATED_UNLOCK_BLUEPRINTS
    base["conflict_warnings"] = _CONFLICT_WARNINGS_VI
    return base


__all__ = [
    "build_unlock_planner_response",
    "export_full_unlock_bundle",
    "list_emblem_infos",
    "recommend_emblem_comps",
    "resolve_emblem_ref",
    "resolve_emblem_trait",
]
