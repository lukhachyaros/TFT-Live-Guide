"""Uniform adapter contracts and shared normalization helpers for Set 19 comp sources."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
import re
from typing import TYPE_CHECKING, Iterable
import unicodedata

from pydantic import BaseModel, Field

from app.schemas import LevelStep

if TYPE_CHECKING:
    from app.http_client import PoliteHttpClient
    from app.static_data import StaticCatalog


PATCH_DEFAULT = ""


def patch_sort_key(patch: str | None) -> tuple[int, int, str]:
    """Comparable sort key for TFT patch strings like '19.1c', '19.2', '19.10a'."""
    if not patch:
        return (0, 0, "")
    m = re.search(r"(\d+)\.(\d+)([a-z]*)", str(patch).strip().lower())
    if not m:
        return (0, 0, str(patch))
    return (int(m.group(1)), int(m.group(2)), m.group(3) or "")

_TIER_MAP = {
    "S+": "S+",
    "S": "S",
    "A": "A",
    "B": "B",
    "C": "C",
    "D": "C",
    "X": "A",
    "1": "S",
    "2": "A",
    "3": "B",
    "4": "C",
    "5": "C",
}


class RawComp(BaseModel):
    """Normalized intermediate composition returned by an upstream source adapter."""

    name: str
    tier: str
    win_rate: float | None = None
    top4_rate: float | None = None
    avg_placement: float | None = None
    pick_rate: float | None = None
    champions: list[str] = Field(default_factory=list)
    core_items: dict[str, list[str]] = Field(default_factory=dict)
    augments_suggested: list[str] = Field(default_factory=list)
    early_game: str = ""
    early_champions: list[str] = Field(default_factory=list)
    level_up_plan: list[LevelStep] = Field(default_factory=list)
    positioning: dict[str, int] = Field(default_factory=dict)
    patch: str = PATCH_DEFAULT
    source: str
    fetched_at: str


class AdapterResult(BaseModel):
    """Execution result and diagnostics from a single CompSourceAdapter."""

    source_name: str
    source_url: str
    ok: bool
    comps: list[RawComp] = Field(default_factory=list)
    patch: str = PATCH_DEFAULT
    fetched_at: str
    latency_ms: int
    error: str | None = None


class CompSourceAdapter(ABC):
    """Abstract interface implemented by all live TFT meta composition sources."""

    name: str
    source_url: str

    @abstractmethod
    async def fetch(self, client: PoliteHttpClient, catalog: StaticCatalog) -> AdapterResult:
        """Fetch live Set 19 comps from the upstream source."""
        ...


def utc_iso_now() -> str:
    """Return an ISO-8601 UTC timestamp with second precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_tier(raw_tier: str | int | None, avg_placement: float | None = None) -> str:
    """Normalize source-specific tier labels into canonical S+/S/A/B/C tiers."""
    if raw_tier is not None:
        key = str(raw_tier).strip().upper()
        if key in _TIER_MAP:
            return _TIER_MAP[key]
    if avg_placement is not None:
        if avg_placement <= 4.10:
            return "S"
        if avg_placement <= 4.40:
            return "A"
        if avg_placement <= 4.75:
            return "B"
        return "C"
    return "B"


def dedupe_preserve_order(items: Iterable[str]) -> list[str]:
    """Deduplicate string IDs while preserving first-seen order."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def slugify(text: str) -> str:
    """Create a deterministic URL-safe ASCII identifier slug."""
    normalized = unicodedata.normalize("NFD", text).replace("đ", "d").replace("Đ", "d")
    ascii_text = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return cleaned or "comp"


def build_level_plan_from_style(style: str, carry_cost: int = 4) -> tuple[list[LevelStep], str]:
    """Generate stage-by-stage Vietnamese leveling steps and early-game summary."""
    key = (style or "").strip().lower()
    if "5" in key or "1-cost" in key or "1 cost" in key:
        steps = [
            LevelStep(level="4", stage="2-1", gold_plan="Không lên cấp", notes="Giữ máu, tích 50 vàng và gom tướng 1 vàng chủ lực."),
            LevelStep(level="5", stage="3-1", gold_plan="Slow roll >50 vàng", notes="Roll lợi tức ở cấp 5 để nâng 3 sao các tướng 1 vàng nòng cốt."),
            LevelStep(level="6", stage="4-1", gold_plan="Lên cấp 6 sau khi 3 sao", notes="Bổ sung thêm kích hệ tuyến trước/hỗ trợ."),
            LevelStep(level="7", stage="4-5", gold_plan="Giữ 30-50 vàng", notes="Hoàn thiện khung tộc hệ phụ."),
            LevelStep(level="8", stage="5-2", gold_plan="Lên cấp hoàn thiện đội hình", notes="Kẹp thêm tướng 4-5 vàng tăng trần sức mạnh."),
        ]
        summary = "Reroll cấp 5 (1 vàng): Không mua EXP vòng 2, giữ chuỗi tích 50 vàng rồi slow roll ở 3-1."
        return steps, summary

    if "6" in key or "2-cost" in key or "2 cost" in key:
        steps = [
            LevelStep(level="4", stage="2-1", gold_plan="Lên cấp nếu giữ chuỗi thắng", notes="Ghép đồ sớm cho tướng giữ hộ 1-2 vàng."),
            LevelStep(level="5", stage="2-5", gold_plan="Tích 30-50 vàng", notes="Giữ khung đội hình cơ bản, ưu tiên kinh tế."),
            LevelStep(level="6", stage="3-2", gold_plan="Slow roll >50 vàng", notes="Roll ở cấp 6 để nâng 3 sao chủ lực 2 vàng và tanker."),
            LevelStep(level="7", stage="4-2", gold_plan="Lên cấp sau khi ổn định", notes="Bổ sung tướng 3-4 vàng kích thêm hệ."),
            LevelStep(level="8", stage="5-1", gold_plan="Hoàn thiện đội hình 8 tướng", notes="Tối ưu vị trí và kẹp tướng 5 vàng đa dụng."),
        ]
        summary = "Reroll cấp 6 (2 vàng): Tích 50 vàng lên cấp 6 tại 3-2, slow roll tìm chủ lực 2 vàng 3 sao."
        return steps, summary

    if "7" in key or "3-cost" in key or "3 cost" in key:
        steps = [
            LevelStep(level="4", stage="2-1", gold_plan="Lên cấp chuẩn", notes="Giữ máu đầu trận với cặp đấu sĩ/xạ thủ."),
            LevelStep(level="5", stage="2-5", gold_plan="Giữ lợi tức", notes="Ghép sớm đồ chuẩn cho chủ lực."),
            LevelStep(level="6", stage="3-2", gold_plan="30+ vàng", notes="Ổn định bàn 6 tướng, giữ các bản sao tướng 3 vàng."),
            LevelStep(level="7", stage="3-5 / 4-1", gold_plan="Slow roll >50 vàng", notes="Roll lợi tức ở cấp 7 tìm chủ lực 3 vàng 3 sao."),
            LevelStep(level="8", stage="5-1", gold_plan="Lên cấp hoàn chỉnh", notes="Kẹp tướng 4-5 vàng hoàn thiện mốc tộc hệ."),
        ]
        summary = "Reroll cấp 7 (3 vàng): Giữ máu vòng 2-3, lên cấp 7 tại 3-5/4-1 và slow roll tướng 3 vàng 3 sao."
        return steps, summary

    if "9" in key or "fast 9" in key or carry_cost >= 5:
        steps = [
            LevelStep(level="4", stage="2-1", gold_plan="Lên cấp sớm", notes="Đánh chuỗi thắng hoặc kẹp lõi kinh tế mạnh."),
            LevelStep(level="5", stage="2-5", gold_plan="Giữ chuỗi thắng", notes="Ưu tiên tướng cầm đồ hộ khỏe đầu trận."),
            LevelStep(level="6", stage="3-2", gold_plan="30-50 vàng", notes="Giữ máu cao, không roll sâu ở vòng 3."),
            LevelStep(level="7", stage="3-5", gold_plan="40+ vàng", notes="Lên nhanh cấp 7, giữ bộ khung kích hệ rẻ."),
            LevelStep(level="8", stage="4-2", gold_plan="Roll nhẹ ổn định bàn", notes="Nâng cấp tạm thời để giữ máu hướng tới cấp 9."),
            LevelStep(level="9", stage="5-1 / 5-2", gold_plan="All-in hoàn thiện khung 5 vàng", notes="Đổi sang chủ lực 5 vàng 2 sao để đạt trần sức mạnh."),
        ]
        summary = "Fast 9: Ưu tiên kinh tế và chuỗi thắng, chỉ roll giữ máu ở cấp 8 rồi đẩy cấp 9 hoàn thiện khung 5 vàng."
        return steps, summary

    # Default: Fast 8 / Standard tempo
    steps = [
        LevelStep(level="4", stage="2-1", gold_plan="Lên cấp sớm", notes="Đưa vào tướng cầm đồ hộ hợp hệ với chủ lực."),
        LevelStep(level="5", stage="2-5", gold_plan="20-30 vàng", notes="Bảo toàn máu và ghép các trang bị đa dụng."),
        LevelStep(level="6", stage="3-2", gold_plan="30-50 vàng", notes="Bổ sung hàng trước, tránh roll cạn tiền."),
        LevelStep(level="7", stage="3-5 / 4-1", gold_plan="30+ vàng", notes="Giữ form chuẩn bị xả tiền ở cấp 8."),
        LevelStep(level="8", stage="4-2", gold_plan="Roll xuống 10-20 vàng", notes="Tìm chủ lực 4 vàng 2 sao và tuyến trước cứng."),
        LevelStep(level="9", stage="5-5", gold_plan="Lên cấp khi đã 2 sao đủ khung", notes="Bổ sung tướng 5 vàng kích thêm tộc hệ."),
    ]
    summary = "Fast 8 chuẩn nhịp: Giữ kinh tế lên cấp 8 tại 4-2, roll hoàn thiện chủ lực 4 vàng 2 sao."
    return steps, summary


def derive_positioning(
    champion_ids: list[str],
    core_items: dict[str, list[str]],
    catalog: StaticCatalog,
) -> dict[str, int]:
    """Assign non-overlapping 4x7 TFT hex slots (0..27) using range and item carry priority."""
    front_slots = [3, 4, 2, 5, 1, 6, 0, 10, 11, 9, 12, 8, 13, 7]
    back_slots = [27, 21, 26, 22, 25, 23, 24, 20, 14, 19, 15, 18, 16, 17]

    front_units: list[tuple[int, int, str]] = []
    back_units: list[tuple[int, int, str]] = []
    for cid in dedupe_preserve_order(champion_ids):
        champ = catalog.champions.get(cid)
        item_count = len(core_items.get(cid, []))
        unit_range = champ.range if champ else 1
        unit_cost = champ.cost if champ else 1
        if unit_range <= 2:
            front_units.append((-item_count, -unit_cost, cid))
        else:
            back_units.append((-item_count, -unit_cost, cid))

    front_units.sort()
    back_units.sort()

    used: set[int] = set()
    positions: dict[str, int] = {}

    def _place(unit_id: str, preferred_pool: list[int], fallback_pool: list[int]) -> None:
        for cell in preferred_pool:
            if cell not in used:
                used.add(cell)
                positions[unit_id] = cell
                return
        for cell in fallback_pool:
            if cell not in used:
                used.add(cell)
                positions[unit_id] = cell
                return

    for _, _, cid in front_units:
        _place(cid, front_slots, back_slots)
    for _, _, cid in back_units:
        _place(cid, back_slots, front_slots)

    return positions
