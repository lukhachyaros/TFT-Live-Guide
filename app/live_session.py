"""Real-time Live Telemetry Room manager, WebSocket fan-out, and Set 19 AI Live Coach."""

from __future__ import annotations

import asyncio
import hmac
import math
import secrets
import string
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import WebSocket

from .knowledge_base import (
    ANTI_HEAL_ITEM_IDS,
    KARTHUS_AVOID_ITEMS,
    SHRED_SUNDER_ITEM_IDS,
    SLAYER_EARLY_TRAP_ITEMS,
    SONA_AVOID_ITEMS,
    TANK_ITEM_IDS,
    get_champion_bis_for_player,
)
from .schemas import (
    Comp,
    LiveCoachAlert,
    LiveSessionCreateRequest,
    LiveSessionCreateResponse,
    LiveSessionPushRequest,
    LiveSessionState,
    LiveTelemetryAiSummary,
    LiveTelemetryAugment,
    LiveTelemetryBoardUnit,
    LiveTelemetryCompHint,
    LiveTelemetryItem,
    LiveTelemetryLobbyRow,
    LiveTelemetryRoundEntry,
    MatchTrait,
)
from .static_data import StaticCatalog

_VN_TZ = timezone(timedelta(hours=7))
_ROOM_ALPHABET = string.ascii_uppercase + string.digits
_MAX_ROOMS = 200
_ROOM_TTL_SECONDS = 4 * 3600  # 4 hours inactivity TTL

_PHASE_LABELS: dict[str, str] = {
    "offline": "Offline · Chưa mở game",
    "lobby": "Online · Đang ở sảnh chờ",
    "matchmaking": "Online · Đang tìm trận",
    "loading": "Online · Đang tải vào trận",
    "in_game": "LIVE · Đang trong trận",
    "spectating": "LIVE · Đang theo dõi trận",
    "end_of_game": "Vừa kết thúc trận",
}

_UNIT_GOLD_COST: dict[int, tuple[int, int, int, int]] = {
    1: (1, 3, 9, 27),
    2: (2, 6, 18, 54),
    3: (3, 9, 27, 81),
    4: (4, 12, 36, 108),
    5: (5, 15, 45, 135),
    7: (7, 21, 63, 189),
}

# Set 19 KB optimal hexes (0..27: row 0 = A1..A7, row 1 = B1..B7, row 2 = C1..C7, row 3 = D1..D7)
_KB_PREFERRED_HEXES: dict[str, tuple[set[int], str]] = {
    "alistar": ({1, 5}, "Alistar nên đứng ô A2 hoặc A6 cùng phía chủ lực địch để hất tung diện rộng."),
    "locke": ({2, 4}, "Locke nên đứng ô A3 hoặc A5 để lao thẳng vào góc ám sát chủ lực địch."),
    "janna": ({15, 19}, "Janna nên đứng ô C2 hoặc C6 để lốc xoáy hất tung trọn 3 ô góc hàng sau địch."),
}

_COMPONENT_HINTS = {
    "bfsword",
    "recurvebow",
    "needlesslylargerod",
    "tearofthegoddess",
    "chainvest",
    "negatroncloak",
    "giantsbelt",
    "sparringgloves",
    "spatula",
    "fryingpan",
}


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _format_vn_time(iso_or_ms: str | int | float | None) -> str:
    if not iso_or_ms:
        return ""
    try:
        if isinstance(iso_or_ms, (int, float)):
            sec = float(iso_or_ms) / 1000.0 if float(iso_or_ms) > 1e11 else float(iso_or_ms)
            dt = datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(_VN_TZ)
        else:
            raw = str(iso_or_ms).strip()
            if raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            dt = datetime.fromisoformat(raw).astimezone(_VN_TZ)
        return dt.strftime("%H:%M:%S · %d/%m")
    except Exception:
        return ""


def _format_mmss(seconds: int) -> str:
    sec = max(0, int(seconds or 0))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _parse_stage_num(stage_round: str) -> tuple[int, int]:
    parts = str(stage_round or "1-1").strip().split("-")
    try:
        s = int(parts[0])
        r = int(parts[1]) if len(parts) > 1 else 1
        return max(1, s), max(1, r)
    except Exception:
        return 1, 1


def _norm_key(raw: str) -> str:
    text = unicodedata.normalize("NFC", str(raw or ""))
    return "".join(ch.lower() for ch in text if ch.isalnum())


def _fold_ascii_key(raw: str) -> str:
    """Fold Vietnamese & Latin diacritics (including đ/Đ) to ASCII lowercase alphanumeric."""
    text = unicodedata.normalize("NFD", str(raw or "")).replace("đ", "d").replace("Đ", "d")
    stripped = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return "".join(ch.lower() for ch in stripped if ch.isalnum())


def _is_slayer_champion(ch: Any, catalog: StaticCatalog) -> bool:
    """Return True if champion has Set 19 Slayer (Đồ Tể / DA_Mosher19) via raw IDs or localized names."""
    if not ch:
        return False
    for tid in getattr(ch, "traits", None) or ():
        folded = _fold_ascii_key(tid)
        if tid == "DA_Mosher19" or "mosher" in folded or "slayer" in folded or "dote" in folded:
            return True
        tr = catalog.traits.get(tid)
        if tr:
            for tr_name in (tr.name, tr.name_vi, tr.name_en):
                tf = _fold_ascii_key(tr_name)
                if "slayer" in tf or "dote" in tf or "mosher" in tf:
                    return True
    for tn in getattr(ch, "trait_names", None) or ():
        tf = _fold_ascii_key(tn)
        if "slayer" in tf or "dote" in tf or "mosher" in tf:
            return True
    return False


def _resolve_unit(raw: LiveTelemetryBoardUnit, catalog: StaticCatalog) -> LiveTelemetryBoardUnit:
    ch = catalog.resolve_champion(raw.champion_id) or catalog.resolve_champion(raw.name)
    resolved_items: list[str] = []
    item_names: list[str] = []
    item_icons: list[str] = []
    item_online_icons: list[str] = []
    for raw_item in raw.items[:3]:
        it = catalog.resolve_item(raw_item)
        if it:
            resolved_items.append(it.id)
            item_names.append(it.name_vi or it.name)
            item_icons.append(it.icon_url)
            item_online_icons.append(it.online_icon_url)
        elif raw_item:
            resolved_items.append(raw_item)
            item_names.append(raw_item)
            item_icons.append("")
            item_online_icons.append("")

    if ch:
        return LiveTelemetryBoardUnit(
            champion_id=ch.id,
            name=ch.name_vi or ch.name,
            cost=ch.cost,
            star=raw.star,
            hex_index=raw.hex_index,
            icon_url=ch.icon_url,
            online_icon_url=ch.online_icon_url,
            items=resolved_items,
            item_names=item_names,
            item_icons=item_icons,
            item_online_icons=item_online_icons,
        )
    return raw.model_copy(
        update={
            "items": resolved_items,
            "item_names": item_names,
            "item_icons": item_icons,
            "item_online_icons": item_online_icons,
        }
    )


def _resolve_augment(raw: LiveTelemetryAugment, catalog: StaticCatalog) -> LiveTelemetryAugment:
    aug = catalog.augments.get(raw.id)
    if not aug and (raw.id or raw.name):
        target = _norm_key(raw.id or raw.name)
        for cand in catalog.augments.values():
            if target in {
                _norm_key(cand.id),
                _norm_key(cand.name),
                _norm_key(cand.name_vi),
                _norm_key(cand.name_en),
            }:
                aug = cand
                break
    if aug:
        return LiveTelemetryAugment(
            id=aug.id,
            name=aug.name_vi or aug.name,
            tier=raw.tier or aug.tier,
            stage=raw.stage,
            icon_url=aug.icon_url,
            online_icon_url=aug.online_icon_url,
            desc=aug.desc,
        )
    return raw


_STAR_COUNT_TRAIT_IDS: frozenset[str] = frozenset({"DA_KDA19"})
_NON_COMPONENT_CATEGORIES: frozenset[str] = frozenset(
    {"consumable", "craftable", "radiant", "artifact", "emblem", "support", "special"}
)


def _is_true_component_item(raw: LiveTelemetryItem, catalog: StaticCatalog) -> bool:
    """Return True only for actual craftable item components (never consumables like Reforger/Duplicator)."""
    it = catalog.items.get(raw.id) or catalog.resolve_item(raw.id) or catalog.resolve_item(raw.name)
    if it is not None:
        if it.category == "component":
            return True
        if it.category in _NON_COMPONENT_CATEGORIES:
            return False
        return bool(raw.is_component or (not it.components and _norm_key(it.name_en or it.id) in _COMPONENT_HINTS))
    return bool(raw.is_component or _norm_key(raw.id) in _COMPONENT_HINTS or _norm_key(raw.name) in _COMPONENT_HINTS)


def _resolve_bench_item(raw: LiveTelemetryItem, catalog: StaticCatalog) -> LiveTelemetryItem:
    it = catalog.resolve_item(raw.id) or catalog.resolve_item(raw.name)
    if it:
        is_comp = _is_true_component_item(
            LiveTelemetryItem(id=it.id, name=it.name_vi or it.name, is_component=raw.is_component),
            catalog,
        )
        return LiveTelemetryItem(
            id=it.id,
            name=it.name_vi or it.name,
            icon_url=it.icon_url,
            online_icon_url=it.online_icon_url,
            is_component=is_comp,
        )
    return raw


def _compute_active_traits(board_units: list[LiveTelemetryBoardUnit], catalog: StaticCatalog) -> list[MatchTrait]:
    unique_champs: dict[str, tuple[Any, int]] = {}
    for u in board_units:
        ch = catalog.champions.get(u.champion_id)
        if not ch:
            continue
        u_star = max(1, int(u.star or 1))
        prev = unique_champs.get(ch.id)
        if prev is None or u_star > prev[1]:
            unique_champs[ch.id] = (ch, u_star)

    trait_counts: Counter[str] = Counter()
    for ch, max_star in unique_champs.values():
        for tid in ch.traits:
            trait_counts[tid] += max_star if tid in _STAR_COUNT_TRAIT_IDS else 1

    # Include equipped emblem items (star-level traits like K/DA add holder's star level)
    for u in board_units:
        holder = catalog.champions.get(u.champion_id)
        holder_native = set(holder.traits) if holder else set()
        u_star = max(1, int(u.star or 1))
        for iid in u.items:
            it = catalog.items.get(iid)
            if not it or (it.category != "emblem" and not it.associated_traits):
                continue
            granted_tids: list[str] = []
            if it.associated_traits:
                granted_tids = [tid for tid in it.associated_traits if tid in catalog.traits]
            else:
                low = _norm_key(it.id.replace("Emblem", "").replace("DA_", "").replace("19", ""))
                for tr in catalog.traits.values():
                    if low and low in {_norm_key(tr.id), _norm_key(tr.name_en), _norm_key(tr.name)}:
                        granted_tids = [tr.id]
                        break
            for tid in granted_tids:
                if tid in _STAR_COUNT_TRAIT_IDS:
                    if tid not in holder_native:
                        trait_counts[tid] += u_star
                else:
                    trait_counts[tid] += 1

    traits_out: list[MatchTrait] = []
    for tid, count in trait_counts.items():
        tr = catalog.traits.get(tid)
        if not tr:
            continue
        bps = sorted(tr.breakpoints or [])
        bp_styles = tr.breakpoint_styles or {}
        style = 0
        for idx, bp in enumerate(bps):
            if count >= bp:
                raw_st = bp_styles.get(str(bp))
                if raw_st is not None:
                    style = int(raw_st)
                else:
                    style = 5 if tr.is_unique else min(4, idx + 1)
        traits_out.append(
            MatchTrait(
                id=tr.id,
                name=tr.name_vi or tr.name,
                count=count,
                style=style,
                icon_url=tr.icon_url,
                online_icon_url=tr.online_icon_url,
            )
        )
    traits_out.sort(key=lambda t: (-t.style, -t.count, t.name))
    return traits_out


def analyze_live_telemetry_state(
    state: LiveSessionState,
    comps: list[Comp],
    catalog: StaticCatalog,
) -> LiveTelemetryAiSummary:
    """Run real-time Set 19 KB mistake detection, board-power scoring, and pivot hints."""
    stage_num, round_num = _parse_stage_num(state.stage_round)
    board = state.board_units
    active_traits = _compute_active_traits(board, catalog)

    # 1. Compute real board gold value + completed item counts
    board_gold = 0
    completed_items: list[str] = []
    total_star_score = 0.0
    frontline_count = 0
    for u in board:
        cost_table = _UNIT_GOLD_COST.get(u.cost, _UNIT_GOLD_COST[1])
        star_idx = max(0, min(3, u.star - 1))
        board_gold += cost_table[star_idx]
        total_star_score += (u.cost * 1.4) * (1.0 + 0.65 * (u.star - 1))
        if u.hex_index is not None and u.hex_index < 14:
            frontline_count += 1
        for iid in u.items:
            it = catalog.items.get(iid)
            if it is None or it.components or it.category in {"emblem", "artifact", "radiant", "support"}:
                completed_items.append(iid)

    # 1b. Neutral pre-game / lobby scoring (avoid alarming fake 14.5% Top 4 before combat begins)
    is_pregame = (
        state.client_phase in ("offline", "lobby", "matchmaking", "loading", "champ_select")
        or (len(board) == 0 and stage_num == 1 and round_num <= 2)
    )
    if is_pregame:
        return LiveTelemetryAiSummary(
            is_pregame=True,
            board_power=0,
            econ_grade="A",
            win_rate_est=12.5,
            top4_rate_est=50.0,
            board_value_gold=board_gold,
            item_tier_summary="Chờ vào trận · Chưa có dữ liệu bàn cờ",
            active_traits=active_traits,
            alerts=[
                LiveCoachAlert(
                    severity="tip",
                    category="Chờ trận",
                    title="Chờ vào trận — chưa chấm điểm sức mạnh đội hình",
                    detail=(
                        "Phòng Live đang ở sảnh chờ / tải trận hoặc chưa có quân cờ ở Stage 1-1/1-2. "
                        "Chỉ số Top 4 (50%) và Top 1 (12.5%) giữ mức trung tính cho đến khi trận đấu bắt đầu."
                    ),
                    action="Kết nối PC Companion hoặc chuyển trạng thái sang 'Đang trong trận' và cập nhật tướng/vàng để AI chấm lỗi từng vòng.",
                )
            ],
            suggested_comps=[],
        )

    # 2. Expected level / board power curve by stage
    expected_level = {1: 3, 2: 4, 3: 6, 4: 8, 5: 8, 6: 9}.get(stage_num, 9)
    expected_gold_board = {1: 4, 2: 12, 3: 24, 4: 48, 5: 68, 6: 85}.get(stage_num, 90)
    expected_items = {1: 0, 2: 1, 3: 3, 4: 5, 5: 7, 6: 9}.get(stage_num, 9)

    power_raw = 35.0
    power_raw += min(28.0, (board_gold / max(1.0, expected_gold_board)) * 22.0)
    power_raw += min(16.0, (len(completed_items) / max(1.0, expected_items)) * 12.0)
    trait_power = sum(
        (2.0 if t.style == 5 else t.style * 2.2)
        for t in active_traits
        if t.style > 0
    )
    power_raw += min(14.0, trait_power)
    power_raw += max(-10.0, min(10.0, (state.level - expected_level) * 5.0))
    if state.streak >= 3:
        power_raw += min(6.0, state.streak * 1.2)
    elif state.streak <= -3:
        power_raw -= min(6.0, abs(state.streak) * 1.0)
    board_power = int(max(12, min(99, round(power_raw))))

    # 3. Economy grade
    econ_score = 70.0
    if stage_num >= 2 and state.hp >= 40:
        if state.gold >= 50:
            econ_score += 22.0
        elif state.gold >= 30:
            econ_score += 10.0
        elif state.gold < 10 and stage_num <= 3:
            econ_score -= 22.0
    if state.hp < 30 and state.gold >= 40:
        econ_score -= 24.0  # Greeding gold while bleeding out
    if state.gold in (9, 19, 29, 39, 49) and stage_num >= 2:
        econ_score -= 8.0
    if econ_score >= 86:
        econ_grade = "S"
    elif econ_score >= 74:
        econ_grade = "A"
    elif econ_score >= 60:
        econ_grade = "B"
    elif econ_score >= 45:
        econ_grade = "C"
    else:
        econ_grade = "D"

    # 4. Real-time Top-4 and Top-1 win probability estimation
    alive_hp_vals = [r.hp for r in state.lobby_players if not r.eliminated and r.hp is not None]
    avg_lobby_hp = (
        sum(alive_hp_vals) / len(alive_hp_vals)
        if alive_hp_vals
        else max(25.0, 100.0 - (stage_num - 1) * 15.0)
    )
    hp_edge = (state.hp - avg_lobby_hp) / 35.0
    power_edge = (board_power - 58.0) / 24.0
    econ_edge = (min(state.gold, 60) - 25.0) / 45.0 if state.hp > 25 else 0.0
    logit = 0.9 * hp_edge + 1.15 * power_edge + 0.35 * econ_edge
    top4_prob = 100.0 / (1.0 + math.exp(-logit))
    win_prob = 100.0 / (1.0 + math.exp(-(logit - 1.55)))
    if state.hp <= 0:
        top4_prob = 0.0
        win_prob = 0.0
    top4_rate_est = round(max(2.0, min(96.0, top4_prob)), 1) if state.hp > 0 else 0.0
    win_rate_est = round(max(1.0, min(78.0, win_prob)), 1) if state.hp > 0 else 0.0

    # 5. Live Mistake Detection & Set 19 KB Coaching Alerts
    alerts: list[LiveCoachAlert] = []
    if state.gold in (9, 19, 29, 39, 49) and stage_num >= 2:
        next_cap = state.gold + 1
        alerts.append(
            LiveCoachAlert(
                severity="warning",
                category="Kinh tế",
                title=f"Thiếu đúng 1 vàng chạm mốc lợi tức {next_cap}g",
                detail=f"Hiện đang cầm {state.gold}g ở vòng {state.stage_round} — mất 1 vàng tiền lãi vòng này nếu không bán bớt 1 tướng thừa trên hàng chờ.",
                action=f"Bán 1 quân cờ không cần thiết trên hàng chờ trước khi hết giờ để chốt lợi tức {next_cap}g.",
            )
        )
    if state.hp <= 30 and state.gold >= 30 and stage_num >= 4:
        alerts.append(
            LiveCoachAlert(
                severity="critical",
                category="Nhịp độ",
                title=f"Máu đỏ ({state.hp} HP) nhưng vẫn ôm {state.gold}g",
                detail="Ở ngưỡng máu <= 30 HP cuối trận, giữ lợi tức dễ bay màu sớm ngay vòng kế tiếp.",
                action="Xả vàng nâng cấp 2★ dàn chống chịu/chủ lực hoặc lên cấp kẹp 5 vàng ngay vòng này.",
            )
        )
    elif stage_num == 3 and state.gold < 10 and state.hp >= 65 and state.streak <= 1:
        alerts.append(
            LiveCoachAlert(
                severity="warning",
                category="Kinh tế",
                title="Xả cạn vàng sớm ở Stage 3 khi máu còn cao",
                detail=f"Đang ở {state.stage_round} với {state.hp} HP nhưng chỉ còn {state.gold}g và không giữ chuỗi thắng — dễ thọt nhịp lên cấp 8 ở 4-2.",
                action="Ngừng roll, tích lại mốc 30–50g để kịp nhịp roll 4 vàng ở 4-1 / 4-2.",
            )
        )

    # Item bench slam check (count only true craftable components, never consumables like Reforger)
    uncombined_count = sum(1 for it in state.item_bench if _is_true_component_item(it, catalog))
    if uncombined_count >= 4 and stage_num >= 2:
        alerts.append(
            LiveCoachAlert(
                severity="critical" if stage_num >= 3 else "warning",
                category="Trang bị",
                title=f"Đang ôm {uncombined_count} mảnh đồ chưa ghép ở {state.stage_round}",
                detail="Theo Tư Duy Mùa 19, ôm nhiều mảnh đồ khiến mất máu oan đầu–giữa trận. Luôn ưu tiên ghép đồ hiệu ứng (Quỷ Thư Morello, Cung Xanh, Nỏ Sét, Thú Tượng) để giữ máu và xoay bài linh hoạt.",
                action="Ghép ngay 1–2 món đồ hiệu ứng hoặc đồ thủ đa dụng (Thú Tượng, Vương Miện Hoàng Gia, Giáp Tâm Linh).",
            )
        )

    equipped_set = set(completed_items)
    if stage_num >= 3 and board and not (equipped_set & ANTI_HEAL_ITEM_IDS):
        alerts.append(
            LiveCoachAlert(
                severity="warning",
                category="Trang bị",
                title="Chưa có trang bị Giảm Hồi Máu",
                detail="Meta Mùa 19 dàn tank hồi phục + Vương Miện Hoàng Gia (+25% hồi máu/khiên) cực trâu — thiếu Quỷ Thư Morello / Giáp Lửa / Bùa Đỏ rất khó hạ hàng trước.",
                action="Ưu tiên ghép Quỷ Thư Morello (hoặc Bùa Đỏ / Giáp Lửa) trên tướng tung chiêu diện rộng.",
            )
        )
    if stage_num >= 4 and board and not (equipped_set & SHRED_SUNDER_ITEM_IDS):
        alerts.append(
            LiveCoachAlert(
                severity="tip",
                category="Trang bị",
                title="Thiếu Giảm Giáp / Giảm Kháng Phép",
                detail="Stage 4+ tank 4 vàng có chỉ số chống chịu cao. Mùa 19 ưu tiên Cung Xanh (cho bài AD) và Nỏ Sét / Trượng Hư Vô (cho bài AP).",
                action="Bổ sung Cung Xanh cho carry AD hoặc Nỏ Sét / Trượng Hư Vô cho đội hình phép.",
            )
        )

    # Set 19 KB specific champion-item trap checks
    for u in board:
        uk = _norm_key(u.name or u.champion_id)
        u_items = set(u.items)
        if "sona" in uk and (u_items & SONA_AVOID_ITEMS):
            alerts.append(
                LiveCoachAlert(
                    severity="critical",
                    category="Trang bị",
                    title="Lỗi ghép đồ Sona (7 vàng): tránh Shojin / Nanh Nashor",
                    detail="Sona Mùa 19 không đánh thường mà chuyển SMCK/Tốc đánh sang SMPT — Shojin và Nanh Nashor không kích hiệu quả tối đa.",
                    action="Chuyển sang Bùa Xanh + Mũ Thích Nghi + Găng Bảo Thạch / Vô Cực cho Sona.",
                )
            )
        if "karthus" in uk and (u_items & KARTHUS_AVOID_ITEMS):
            alerts.append(
                LiveCoachAlert(
                    severity="warning",
                    category="Trang bị",
                    title="Karthus ưu tiên dồn SMPT thay vì Shojin/Bùa Xanh",
                    detail="Hoạt ảnh chiêu của Karthus rất dài nên đồ dồn sát thương (Găng Bảo Thạch + Mũ Phù Thủy) hiệu quả hơn hồi năng lượng.",
                    action="Ưu tiên chuyển Bùa Xanh/Shojin sang đồng minh khác nếu có nam châm.",
                )
            )
        ch = catalog.champions.get(u.champion_id)
        if ch and stage_num <= 3 and _is_slayer_champion(ch, catalog):
            if u_items & SLAYER_EARLY_TRAP_ITEMS:
                alerts.append(
                    LiveCoachAlert(
                        severity="warning",
                        category="Trang bị",
                        title=f"Bẫy tốc đánh đầu trận trên {u.name}",
                        detail="Tộc Đồ Tể đã có sẵn tốc độ đánh — cầm Cuồng Đao hoặc Bùa Đỏ thủ máu đầu trận rất yếu.",
                        action="Ưu tiên đồ sát thương trực tiếp (Vô Cực, Huyết Kiếm, Quyền Năng) hoặc chuyển sang Xạ Thủ cầm hộ.",
                    )
                )

    # Positioning checks from Set 19 KB
    if board:
        if len(board) >= 4 and frontline_count == 0 and any(u.hex_index is not None for u in board):
            alerts.append(
                LiveCoachAlert(
                    severity="critical",
                    category="Xếp bài",
                    title="Đang thiếu tướng dàn chắn ở hàng 1–2",
                    detail="Tất cả tướng đang xếp ở hàng sau sẽ khiến chủ lực bị áp sát ngay lập tức.",
                    action="Đẩy ít nhất 2 tướng chống chịu lên hàng 1 (ưu tiên Amumu, K'Sante, Garen, Alistar, Rell).",
                )
            )
        for u in board:
            if u.hex_index is None:
                continue
            uk = _norm_key(u.name or u.champion_id)
            for kb_key, (good_hexes, msg) in _KB_PREFERRED_HEXES.items():
                if kb_key in uk and u.hex_index not in good_hexes:
                    alerts.append(
                        LiveCoachAlert(
                            severity="tip",
                            category="Xếp bài",
                            title=f"Tối ưu vị trí {u.name}",
                            detail=msg,
                            action=f"Di chuyển {u.name} sang đúng ô chiến thuật trước khi giao tranh.",
                        )
                    )
                    break

    # Augment check at key stages
    expected_augs = 0 if stage_num < 2 else (1 if (stage_num == 2 or (stage_num == 3 and round_num < 2)) else (2 if (stage_num == 3 or (stage_num == 4 and round_num < 2)) else 3))
    if expected_augs > len(state.augments) and state.client_phase in ("in_game", "spectating"):
        alerts.append(
            LiveCoachAlert(
                severity="tip",
                category="Lõi Công Nghệ",
                title=f"Cập nhật Lõi #{len(state.augments) + 1} (mốc {state.stage_round})",
                detail="Ghi nhận đủ 3 Lõi Công Nghệ đang chọn để AI phân tích chuẩn hướng xoay bài (Kinh tế / Đánh nhau / Ấn Tộc Hệ).",
                action="Thêm Lõi vừa chọn vào bảng Live để AI gợi ý khung đội hình tương thích.",
            )
        )

    if not alerts and board:
        alerts.append(
            LiveCoachAlert(
                severity="strength",
                category="Tổng quan",
                title="Nhịp độ & trang bị đang rất ổn định",
                detail=f"Bàn cờ trị giá {board_gold}g với {len(completed_items)} trang bị hoàn chỉnh ở {state.stage_round}. Duy trì lợi tức và scout vị trí chủ lực đối thủ.",
                action="Giữ mốc lợi tức và kiểm tra góc xếp bài khắc chế Viego/Locke/Janna ở cuối trận.",
            )
        )

    # 6. Top 3 Live Comp Pivot Suggestions from current board + items
    board_ids = {u.champion_id for u in board}
    bench_ids = {u.champion_id for u in state.bench_units}
    all_owned = board_ids | bench_ids
    suggested_comps: list[LiveTelemetryCompHint] = []
    if all_owned and comps:
        scored: list[tuple[float, int, Comp, list[str]]] = []
        tier_bonus = {"S+": 16.0, "S": 14.0, "A": 9.0, "B": 4.0, "C": 0.0}
        for c in comps:
            c_ids = [
                catalog.resolve_champion(cid).id if catalog.resolve_champion(cid) else cid
                for cid in c.champions
            ]
            c_set = set(c_ids)
            ov_board = len(board_ids & c_set)
            ov_all = len(all_owned & c_set)
            if ov_all == 0:
                continue
            item_hits = sum(1 for cid, items in (c.core_items or {}).items() for iid in items if iid in equipped_set)
            score = ov_board * 18.0 + (ov_all - ov_board) * 7.0 + item_hits * 6.0 + tier_bonus.get(c.tier, 0.0)
            missing_names = [
                (catalog.champions[cid].name_vi or catalog.champions[cid].name)
                for cid in c_ids
                if cid not in all_owned and cid in catalog.champions
            ][:4]
            scored.append((score, ov_all, c, missing_names))
        scored.sort(key=lambda row: (-row[0], -row[1], row[2].name))
        for score, ov, c, missing_names in scored[:3]:
            suggested_comps.append(
                LiveTelemetryCompHint(
                    comp_id=c.id,
                    comp_name=c.name,
                    tier=c.tier,
                    overlap_units=ov,
                    match_score=round(min(99.0, score), 1),
                    missing_core=missing_names,
                    reason=(
                        f"Khớp sẵn {ov} tướng trong khung {c.name} (Tier {c.tier}). "
                        + (f"Cần tìm thêm: {', '.join(missing_names)}." if missing_names else "Đã đủ khung tướng cốt lõi!")
                    ),
                )
            )

    # Item tier summary line
    has_tank = bool(equipped_set & TANK_ITEM_IDS)
    has_anti = bool(equipped_set & ANTI_HEAL_ITEM_IDS)
    has_shred = bool(equipped_set & SHRED_SUNDER_ITEM_IDS)
    item_tags: list[str] = []
    if has_tank:
        item_tags.append("Đã có đồ Tank")
    if has_anti:
        item_tags.append("Đã có Giảm hồi máu")
    if has_shred:
        item_tags.append("Đã có Giảm giáp/kháng phép")
    if not item_tags:
        item_tags.append("Chưa có đồ hoàn chỉnh")

    return LiveTelemetryAiSummary(
        board_power=board_power,
        econ_grade=econ_grade,
        win_rate_est=win_rate_est,
        top4_rate_est=top4_rate_est,
        board_value_gold=board_gold,
        item_tier_summary=" · ".join(item_tags),
        active_traits=active_traits,
        alerts=alerts[:6],
        suggested_comps=suggested_comps,
    )


@dataclass
class _RoomRecord:
    room_code: str
    host_token: str
    state: LiveSessionState
    last_activity_mono: float = field(default_factory=time.monotonic)
    viewers: set[WebSocket] = field(default_factory=set)


class LiveSessionManager:
    """In-memory real-time Live Telemetry Room hub with WebSocket fan-out."""

    def __init__(self) -> None:
        self._rooms: dict[str, _RoomRecord] = {}
        self._lock = asyncio.Lock()

    def _evict_expired(self, now_mono: float) -> None:
        expired = [
            code
            for code, rec in self._rooms.items()
            if (now_mono - rec.last_activity_mono) > _ROOM_TTL_SECONDS and not rec.viewers
        ]
        for code in expired:
            self._rooms.pop(code, None)
        while len(self._rooms) >= _MAX_ROOMS:
            oldest = min(self._rooms, key=lambda k: self._rooms[k].last_activity_mono)
            self._rooms.pop(oldest, None)

    def _generate_code(self) -> str:
        for _ in range(20):
            suffix = "".join(secrets.choice(_ROOM_ALPHABET) for _ in range(4))
            code = f"TFT-{suffix}"
            if code not in self._rooms:
                return code
        return f"TFT-{secrets.token_hex(3).upper()}"

    async def create_room(
        self,
        req: LiveSessionCreateRequest,
        comps: list[Comp],
        catalog: StaticCatalog,
    ) -> LiveSessionCreateResponse:
        now_iso = _utc_iso_now()
        now_mono = time.monotonic()
        async with self._lock:
            self._evict_expired(now_mono)
            code = self._generate_code()
            host_token = secrets.token_urlsafe(24)
            state = LiveSessionState(
                room_code=code,
                riot_id=unicodedata.normalize("NFC", req.riot_id.strip()),
                region=req.region.strip().lower() or "vn",
                queue_name=req.queue_name.strip() or "Xếp hạng",
                is_public=req.is_public,
                created_at=now_iso,
                updated_at=now_iso,
                client_phase="lobby",
                phase_label=_PHASE_LABELS["lobby"],
                started_at_vn=_format_vn_time(now_iso),
            )
            state.ai_summary = analyze_live_telemetry_state(state, comps, catalog)
            self._rooms[code] = _RoomRecord(
                room_code=code,
                host_token=host_token,
                state=state,
                last_activity_mono=now_mono,
            )
        return LiveSessionCreateResponse(
            room_code=code,
            host_token=host_token,
            viewer_path=f"/live/{code}",
            riot_id=state.riot_id,
            region=state.region,
            created_at=now_iso,
        )

    async def get_room(self, code: str) -> LiveSessionState | None:
        clean = (code or "").strip().upper()
        async with self._lock:
            rec = self._rooms.get(clean)
            if not rec:
                return None
            rec.state.viewers_count = len(rec.viewers)
            return rec.state.model_copy(deep=True)

    async def find_by_riot_id(
        self,
        riot_id: str,
        *,
        verified_only: bool = False,
    ) -> LiveSessionState | None:
        raw_query = unicodedata.normalize("NFC", str(riot_id or "")).strip()
        target = _norm_key(raw_query)
        if not target:
            return None
        query_has_tag = "#" in raw_query
        target_name = _norm_key(raw_query.split("#", 1)[0])
        now_mono = time.monotonic()
        async with self._lock:
            self._evict_expired(now_mono)
            best: _RoomRecord | None = None
            best_rank: tuple[int, float] = (-1, -1.0)
            for rec in self._rooms.values():
                if not rec.state.is_public:
                    continue
                if verified_only and not rec.state.companion_connected:
                    continue
                room_rid = unicodedata.normalize("NFC", str(rec.state.riot_id or "")).strip()
                room_has_tag = "#" in room_rid
                rk = _norm_key(room_rid)
                rk_name = _norm_key(room_rid.split("#", 1)[0])
                exact_match = rk == target
                # Only fall back to game-name-only matching if at least one side omits #Tag
                name_match = (
                    (not query_has_tag or not room_has_tag)
                    and bool(target_name)
                    and rk_name == target_name
                )
                if exact_match or name_match:
                    rank = (1 if rec.state.companion_connected else 0, rec.last_activity_mono)
                    if best is None or rank > best_rank:
                        best = rec
                        best_rank = rank
            if not best:
                return None
            best.state.viewers_count = len(best.viewers)
            return best.state.model_copy(deep=True)

    async def list_public_rooms(self, limit: int = 20) -> list[LiveSessionState]:
        now_mono = time.monotonic()
        async with self._lock:
            self._evict_expired(now_mono)
            recs = [r for r in self._rooms.values() if r.state.is_public]
            recs.sort(key=lambda r: -r.last_activity_mono)
            out: list[LiveSessionState] = []
            for r in recs[:limit]:
                r.state.viewers_count = len(r.viewers)
                out.append(r.state.model_copy(deep=True))
            return out

    async def push_update(
        self,
        code: str,
        host_token: str,
        req: LiveSessionPushRequest,
        comps: list[Comp],
        catalog: StaticCatalog,
    ) -> LiveSessionState:
        clean = (code or "").strip().upper()
        now_iso = _utc_iso_now()
        now_mono = time.monotonic()
        sockets_snapshot: list[WebSocket] = []

        async with self._lock:
            rec = self._rooms.get(clean)
            if not rec:
                raise KeyError(f"Không tìm thấy phòng Live '{clean}'.")
            if not host_token or not hmac.compare_digest(rec.host_token, host_token.strip()):
                raise PermissionError("Mã host_token không hợp lệ.")

            s = rec.state
            if req.client_phase is not None:
                s.client_phase = req.client_phase
                s.phase_label = _PHASE_LABELS.get(req.client_phase, req.client_phase)
                if req.client_phase in ("in_game", "spectating") and not s.match_started_at:
                    s.match_started_at = now_iso
                    s.started_at_vn = _format_vn_time(now_iso)
            if req.riot_id is not None and req.riot_id.strip():
                s.riot_id = unicodedata.normalize("NFC", req.riot_id.strip())
            if req.region is not None and req.region.strip():
                s.region = req.region.strip().lower()
            if req.queue_name is not None and req.queue_name.strip():
                s.queue_name = req.queue_name.strip()
            if req.match_started_at is not None:
                s.match_started_at = req.match_started_at
                s.started_at_vn = _format_vn_time(req.match_started_at)
            if req.elapsed_seconds is not None:
                s.elapsed_seconds = req.elapsed_seconds
                s.elapsed_label = _format_mmss(req.elapsed_seconds)
            if req.stage_round is not None and req.stage_round.strip():
                s.stage_round = req.stage_round.strip()
            if req.hp is not None:
                s.hp = req.hp
            if req.gold is not None:
                s.gold = req.gold
            if req.level is not None:
                s.level = req.level
            if req.xp is not None:
                s.xp = req.xp
            if req.xp_to_next is not None:
                s.xp_to_next = req.xp_to_next
            if req.streak is not None:
                s.streak = req.streak
            if req.rerolls_this_round is not None:
                s.rerolls_this_round = req.rerolls_this_round
            if req.companion_connected is not None:
                s.companion_connected = req.companion_connected
            if req.companion_source is not None:
                s.companion_source = req.companion_source
            if req.augments is not None:
                s.augments = [_resolve_augment(a, catalog) for a in req.augments[:3]]
            if req.item_bench is not None:
                s.item_bench = [_resolve_bench_item(it, catalog) for it in req.item_bench[:16]]
            if req.board_units is not None:
                s.board_units = [_resolve_unit(u, catalog) for u in req.board_units[:14]]
            if req.bench_units is not None:
                s.bench_units = [_resolve_unit(u, catalog) for u in req.bench_units[:10]]
            if req.lobby_players is not None:
                s.lobby_players = list(req.lobby_players[:8])
            if req.rounds is not None:
                s.rounds = list(req.rounds[-50:])
            elif req.round_entry is not None:
                entry = req.round_entry.model_copy(
                    update={"timestamp": req.round_entry.timestamp or now_iso}
                )
                # Update existing round if same stage_round, otherwise append
                replaced = False
                for idx, existing in enumerate(s.rounds):
                    if existing.stage_round == entry.stage_round:
                        s.rounds[idx] = entry
                        replaced = True
                        break
                if not replaced:
                    s.rounds.append(entry)
                    s.rounds = s.rounds[-50:]

            s.updated_at = now_iso
            s.viewers_count = len(rec.viewers)
            s.ai_summary = analyze_live_telemetry_state(s, comps, catalog)
            rec.last_activity_mono = now_mono
            payload = s.model_copy(deep=True)
            sockets_snapshot = list(rec.viewers)

        await self._broadcast(clean, payload, sockets_snapshot)
        return payload

    async def delete_room(self, code: str, host_token: str) -> None:
        clean = (code or "").strip().upper()
        sockets: list[WebSocket] = []
        async with self._lock:
            rec = self._rooms.get(clean)
            if not rec:
                raise KeyError(f"Không tìm thấy phòng Live '{clean}'.")
            if not host_token or not hmac.compare_digest(rec.host_token, host_token.strip()):
                raise PermissionError("Mã host_token không hợp lệ.")
            sockets = list(rec.viewers)
            self._rooms.pop(clean, None)

        for ws in sockets:
            try:
                await ws.send_json({"type": "closed", "room_code": clean})
                await ws.close(code=1000)
            except Exception:
                pass

    async def register_viewer(self, code: str, ws: WebSocket) -> LiveSessionState | None:
        clean = (code or "").strip().upper()
        async with self._lock:
            rec = self._rooms.get(clean)
            if not rec:
                return None
            rec.viewers.add(ws)
            rec.state.viewers_count = len(rec.viewers)
            return rec.state.model_copy(deep=True)

    async def unregister_viewer(self, code: str, ws: WebSocket) -> None:
        clean = (code or "").strip().upper()
        async with self._lock:
            rec = self._rooms.get(clean)
            if not rec:
                return
            rec.viewers.discard(ws)
            rec.state.viewers_count = len(rec.viewers)

    async def _broadcast(
        self,
        code: str,
        state: LiveSessionState,
        sockets: list[WebSocket],
    ) -> None:
        if not sockets:
            return
        msg = {"type": "state", "data": state.model_dump(mode="json")}
        dead: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_json(msg)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                rec = self._rooms.get(code)
                if rec:
                    for ws in dead:
                        rec.viewers.discard(ws)
                    rec.state.viewers_count = len(rec.viewers)


live_session_manager = LiveSessionManager()

__all__ = [
    "LiveSessionManager",
    "analyze_live_telemetry_state",
    "live_session_manager",
]
