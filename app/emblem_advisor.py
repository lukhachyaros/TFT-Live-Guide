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
    EmblemHolderAssignment,
    EmblemInfo,
    EmblemSwapPlan,
    EmblemTraitProgress,
    Item,
    Trait,
)
from .static_data import (
    infer_trait_breakpoint_styles,
    resolve_trait_style,
    sort_trait_summaries,
)
from .suggest import CatalogProtocol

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
    "DA_NunuWillump19",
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
) -> list[str]:
    """Select the strongest native champions for a trait while preserving native tanks & carries."""
    if count_needed <= 0:
        return []
    excl = exclude or set()
    pref = prefer_traits or set()
    pool = [
        c
        for c in catalog.champions.values()
        if trait_id in c.traits and c.id not in excl
    ]

    def _unit_rank(c: Champion) -> float:
        score = _champion_power_score(c, meta_freq)
        shared_pref = sum(1 for t in c.traits if t in pref and t != trait_id)
        score += shared_pref * 24.0
        if _is_true_tank(c) and c.id in _TOP_FLEX_TANKS:
            score += 8.0
        return score

    pool.sort(key=lambda c: (-_unit_rank(c), -c.cost, c.name))
    chosen = list(pool[:count_needed])
    chosen_ids = {c.id for c in chosen}

    # Preserve native true tank presence (up to 2 when available in the trait's pool)
    pool_tanks = [c for c in pool if _is_true_tank(c)]
    target_native_tanks = min(len(pool_tanks), 2 if count_needed >= 4 else 1)
    while sum(1 for c in chosen if _is_true_tank(c)) < target_native_tanks:
        next_tank = next((t for t in pool_tanks if t.id not in chosen_ids), None)
        if next_tank is None:
            break
        # Replace lowest-ranked non-tank in chosen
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
        next_carry = next((c for c in pool_carries if c.id not in chosen_ids), None)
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
    """Fill remaining slots with cohesive, role-balanced tanks & carries (never all-DPS or all-tank)."""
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
            # Never pick 7-cost conditional units as generic filler
            if champ.cost >= 7:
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
            # Only reward emblem fit strongly when we aren't urgently short on true tanks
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
                    # Still below minimum tank floor -> prioritize true tanks decisively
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
                    # Below minimum carry floor -> prioritize strong damage carries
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
                    # Already hit min true tanks; use the final slot for an on-role carry holder
                    score += 62.0 + (12.0 if is_bruiser else 0.0)
                elif need_ideal_tanks > 0:
                    # Aim for ideal_tanks (e.g. 3 tanks at Lv.8) while still leaving room for 1 on-role carry holder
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
                    # Prevent bloated 6+ tank boards unless emblem trait itself is a tank trait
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
    """Guarantee a playable tank/carry balance without breaking valid emblem holder capacity."""
    board = list(dict.fromkeys(cid for cid in champ_ids if cid in catalog.champions))
    if len(board) < 4:
        return board

    min_tanks, ideal_tanks, _, min_carries, _ = _role_quotas(max(target_level, len(board)))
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

    # 1) Ensure enough true tanks
    while sum(1 for cid in board if _is_true_tank(catalog.champions[cid])) < desired_tanks:
        cur_tanks = sum(1 for cid in board if _is_true_tank(catalog.champions[cid]))
        cur_bp_val = _emblem_bp_value(board)
        strict_no_bp_loss = cur_tanks >= min_tanks

        droppable = [cid for cid in board if not _is_true_tank(catalog.champions[cid])]
        if not droppable:
            break
        # Prefer dropping non-protected units first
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

    # 2) Ensure enough true carries (e.g. pure 6-Bodyguard / 6-Frontman boards still need real damage!)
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
    """Compute 0..100 fit score and effective tier rewarding depth AND real tank/carry balance."""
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

    # Prefer focused boards (1-5 core multi-unit traits) over scattered 6+ shallow flex traits
    if 1 <= len(active_multi) <= 4:
        purity_pts += 5.0
    elif len(active_multi) == 5:
        purity_pts += 3.5
    else:
        purity_pts += 1.0
    purity_pts = min(15.0, purity_pts)

    # 4. Real Tank / Carry balance evaluation (applies to BOTH synthesized & meta boards)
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

    # Hard tier caps: an all-DPS (0 tank) or all-tank (0 carry) board can NEVER earn S+/S/A
    if true_tanks == 0 or true_carries == 0:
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

        # Deduplicate reasons preserving order
        dedup_reasons = list(dict.fromkeys(reasons))[:5]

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
        # Ensure room for up to min(e_cnt, target_level) non-native emblem holders on the board
        effective_e_cnt = min(e_cnt, target_level)
        native_cap = max(0, min(pool_sz, target_level - effective_e_cnt))
        native_take = min(native_needed, native_cap)
        if native_take == 0 and pool_sz > 0 and target_level > effective_e_cnt:
            # Keep 1 strongest native carry/tank of the trait when player stacks many identical emblems
            native_take = min(1, target_level - effective_e_cnt)

        native_ids = _pick_best_native_units(tid, native_take, catalog, meta_freq)

        # Pick strongest secondary partner trait naturally shared by chosen native units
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

        # 2) Secondary focused variant (different focused partner trait, great for 3-4 cap traits like Quản Lý / Jazz / Illbeats / Hitmaker)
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
            chase_native = _pick_best_native_units(tid, min(pool_sz, chase_native_needed), catalog, meta_freq)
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
    # Build focused, role-balanced multi-emblem cores (guaranteed Tank frontline + Carry backline!)
    distinct_set = set(ordered_traits)
    min_tanks_q, ideal_tanks_q, _, min_carries_q, _ = _role_quotas(target_level)

    # Generate balanced orientations:
    # - Orientation 0: primary = trait 0, reserving ideal_tanks (e.g. 3 true tanks at Lv.8)
    # - Orientation 1: primary = trait 1, reserving min_tanks (e.g. 2 true tanks at Lv.8 for deeper dual breakpoints)
    # - Orientation 2: primary = trait 0, reserving min_tanks (if ideal_tanks > min_tanks, explores deeper primary + 2 tanks)
    plan_specs: list[tuple[list[str], int]] = [(ordered_traits, ideal_tanks_q)]
    if len(ordered_traits) >= 2:
        plan_specs.append(([ordered_traits[1], ordered_traits[0]] + ordered_traits[2:], min_tanks_q))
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

        # Step 1: Anchor bridge champions that natively share 2+ of the selected emblem traits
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
        # while always preserving reserved Tank & Carry slots!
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
                # Account for both secondary emblem traits AND reserved frontline tank slots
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
            )
            added = 0
            for cid in candidates:
                if added >= need or len(chosen) >= target_level:
                    break
                if _can_add_balanced(cid, chosen):
                    chosen.append(cid)
                    chosen_set.add(cid)
                    added += 1

        # Step 3: Fill remaining slots up to target_level cleanly (prioritizing Tanks + trait synergies + holders)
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

        # Step 4: Deterministic role-balance safeguard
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
    """Evaluate and upgrade live Patch 19.2 meta comps using the player's selected emblems."""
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

        # Compute base trait counts on this meta comp
        base_trait_counts: Counter[str] = Counter()
        for cid in comp_champs:
            for tid in catalog.champions[cid].traits:
                base_trait_counts[tid] += 1

        # Quick relevance check: comp must share at least 1 emblem trait natively OR
        # equipping the emblems directly activates a clean breakpoint (>=2 units total)
        relevant = False
        for tid, e_cnt in emblem_trait_counts.items():
            tr = catalog.traits.get(tid)
            if tr is None:
                continue
            native = base_trait_counts.get(tid, 0)
            if native >= 2:
                relevant = True
                break
            min_bp = min(tr.breakpoints) if tr.breakpoints else 2
            if native >= 1 and native + e_cnt >= min_bp:
                relevant = True
                break
        if not relevant:
            continue

        # Attempt clean board optimization (push next breakpoint OR cut weak trait-bot when capped)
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
            return True

        # 1) Check if an emblem trait is already at/above max breakpoint -> Cut weak 1-2 cost trait-bot & upgrade!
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

            # Case 1a: Already at same breakpoint even with emblem -> surplus native trait-bots can be upgraded!
            if cur_bp is not None and with_emb_bp == cur_bp and len(native_units) + e_cnt > cur_bp:
                surplus = (len(native_units) + e_cnt) - cur_bp
                removable = [
                    cid
                    for cid in native_units
                    if cid not in core_set and catalog.champions[cid].cost <= 3
                ]
                removable.sort(key=lambda cid: (catalog.champions[cid].cost, catalog.champions[cid].name))
                to_cut = removable[: min(surplus, 2)]
                if to_cut:
                    for cid in to_cut:
                        adapted_champs.remove(cid)
                        cut_ids.append(cid)
                    # Add high-value non-native upgrade units (4-5 cost) while maintaining tank/carry quotas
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
                    if add_ids:
                        cut_names = ", ".join(catalog.champions[c].name for c in to_cut)
                        add_names = ", ".join(catalog.champions[c].name for c in replacements)
                        swap_notes.append(
                            f"Cắt {cut_names} (giá thấp), thay bằng {add_names} cầm Ấn vẫn giữ đủ mốc {cur_bp} {tr.name_vi or tr.name}"
                        )
                        strategy_type = "cap_swap"
                        strategy_label = "Cắt Tướng Yếu · Nâng Cap"

            # Case 1b: 1 unit short of jumping to the next major breakpoint -> swap weakest non-core filler or add!
            else:
                next_bps = [bp for bp in bps if bp > (with_emb_bp or 0) and bp <= min(len(adapted_champs) + 1, target_level)]
                if next_bps:
                    nxt = next_bps[0]
                    gap = nxt - (len(native_units) + e_cnt)
                    if gap == 1:
                        missing_natives = _pick_best_native_units(
                            tid,
                            2,
                            catalog,
                            meta_freq,
                            exclude=set(adapted_champs),
                        )
                        if missing_natives:
                            add_cid = missing_natives[0]
                            if len(adapted_champs) < target_level:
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

        # Trim if board exceeds target_level by dropping weakest non-core filler while preserving frontline tanks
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

        # Protect tank/carry balance if swaps accidentally broke minimums
        cur_tanks_meta = sum(1 for cid in adapted_champs if _is_true_tank(catalog.champions[cid]))
        cur_carries_meta = sum(1 for cid in adapted_champs if _is_true_carry(catalog.champions[cid]))
        if cur_tanks_meta < min_keep_tanks or cur_carries_meta < min_keep_carries:
            adapted_champs = _rebalance_board_roles(
                adapted_champs,
                emblem_trait_counts,
                max(target_level, len(adapted_champs)),
                catalog,
                meta_freq,
                protected_ids=core_set,
                enforce_ideal_tanks=False,
            )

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
                target_level=max(target_level, len(adapted_champs)),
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
            if overlap >= 0.85 and cand.target_level == existing.target_level:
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


__all__ = [
    "list_emblem_infos",
    "recommend_emblem_comps",
    "resolve_emblem_ref",
    "resolve_emblem_trait",
]
