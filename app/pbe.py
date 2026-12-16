"""Patch notes scraper + DDragon prev->latest diff + Live-vs-PBE 1:1 diff engine for TFT Set 19."""

from __future__ import annotations

import asyncio
import html as html_lib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal

import httpx

from .http_client import make_async_transport
from .schemas import (
    ChangeEntry,
    DiffField,
    PatchNotesSection,
    PbeChangesResponse,
    PbeDiffSection,
)
from .static_data import (
    DDRAGON_CDN_BASE,
    METATFT_CDN_BASE,
    MT_LIVE_EN_URL,
    MT_LIVE_VI_URL,
    MT_PBE_EN_URL,
    MT_PBE_VI_URL,
    StaticCatalog,
    TFT_SET,
    TFT_SET_NAME,
    clean_tft_text,
    compact_key,
    ddragon_img_url,
    discover_ddragon_versions,
    get_static_catalog,
    norm_text,
    parse_release_version,
    resolve_icon_url,
    safe_asset_id,
)

log = logging.getLogger("tft.pbe")

RIOT_PATCH_INDEX_TMPL = "https://teamfighttactics.leagueoflegends.com/{locale}/news/tags/patch-notes/"
RIOT_BASE_URL = "https://teamfighttactics.leagueoflegends.com"

_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)
_PATCH_SLUG_RE = re.compile(r"/news/game-updates/teamfight-tactics-patch-(\d+)-(\d+)([a-z]?)/?")
_ARROW_RE = re.compile(r"\s*(?:→|->|⇒)\s*")
_NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")

_LOWER_IS_BETTER_KEYWORDS = (
    "mana",
    "năng lượng",
    "nang luong",
    "cooldown",
    "hồi chiêu",
    "hoi chieu",
    "casts",
    "số lần",
    "so lan",
    "delay",
    "trễ",
    "cost",
    "giá",
    "minimum health",
    "máu tối thiểu",
    "mau toi thieu",
    "tối thiểu để",
    "required",
    "cần thiết",
    "can thiet",
    "threshold",
)

_STAT_LABELS: dict[str, tuple[str, bool]] = {
    # field -> (Vietnamese/English label, lower_is_better)
    "hp": ("Máu (HP)", False),
    "armor": ("Giáp (Armor)", False),
    "magicResist": ("Kháng Phép (MR)", False),
    "damage": ("SMCK (AD)", False),
    "attackSpeed": ("Tốc Độ Đánh (AS)", False),
    "mana": ("Năng Lượng Tối Đa (Max Mana)", True),
    "initialMana": ("Năng Lượng Khởi Đầu (Start Mana)", False),
    "range": ("Tầm Đánh (Range)", False),
    "cost": ("Giá Vàng (Cost)", True),
    "critChance": ("Tỉ Lệ Chí Mạng", False),
    "critMultiplier": ("Sát Thương Chí Mạng", False),
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_plain(raw: str) -> str:
    text = html_lib.unescape(raw or "")
    text = text.replace("\xa0", " ").replace("\u200b", "").replace("’", "'").replace("‘", "'")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _slug_id(prefix: str, text: str) -> str:
    key = compact_key(text)[:48] or "entry"
    return f"{prefix}_{key}"


@dataclass
class _ListNode:
    text_parts: list[str] = field(default_factory=list)
    children: list[_ListNode] = field(default_factory=list)

    @property
    def text(self) -> str:
        return _clean_plain(" ".join(self.text_parts))


class _NestedListParser(HTMLParser):
    """Parse nested <ul>/<li> HTML fragments from Riot patch notes into a tree."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.roots: list[_ListNode] = []
        self._stack: list[_ListNode] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "li":
            node = _ListNode()
            if self._stack:
                self._stack[-1].children.append(node)
            else:
                self.roots.append(node)
            self._stack.append(node)
        elif t == "br" and self._stack:
            self._stack[-1].text_parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "li" and self._stack:
            self._stack.pop()

    def handle_data(self, data: str) -> None:
        if self._stack and data:
            self._stack[-1].text_parts.append(data)


def _parse_html_list_tree(body_html: str) -> list[_ListNode]:
    parser = _NestedListParser()
    parser.feed(body_html or "")
    return parser.roots


def _flatten_leaf_lines(nodes: list[_ListNode], prefix: str = "") -> list[str]:
    """Flatten nested bullet children into concise readable lines."""
    lines: list[str] = []
    for node in nodes:
        txt = node.text
        if node.children:
            sub_prefix = f"{prefix}{txt}: " if txt else prefix
            sub_lines = _flatten_leaf_lines(node.children, prefix=sub_prefix)
            if sub_lines:
                lines.extend(sub_lines)
            elif txt:
                lines.append(f"{prefix}{txt}".strip())
        elif txt:
            lines.append(f"{prefix}{txt}".strip())
    return lines


def _parse_numeric_series(text: str) -> list[float]:
    nums: list[float] = []
    for raw in _NUM_RE.findall(text):
        # Handle Vietnamese thousands dots like "1.000" vs decimal comma "4,5"
        cleaned = raw
        if "." in cleaned and "," not in cleaned:
            parts = cleaned.split(".")
            if len(parts[-1]) == 3 and len(parts[0]) <= 2 and int(parts[0]) >= 1:
                cleaned = cleaned.replace(".", "")
        elif "," in cleaned and "." not in cleaned:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
        try:
            nums.append(float(cleaned))
        except ValueError:
            continue
    return nums


def _compare_numeric_direction(
    label: str,
    before_text: str,
    after_text: str,
    *,
    lower_is_better: bool | None = None,
) -> Literal["buff", "nerf", "changed"]:
    b_nums = _parse_numeric_series(before_text)
    a_nums = _parse_numeric_series(after_text)
    if not b_nums or not a_nums:
        return "changed"

    # Special case: Riot mana "30/70 -> 30/65" -> compare max mana (2nd number)
    lbl_low = norm_text(label)
    if ("mana" in lbl_low or "nang luong" in lbl_low) and len(b_nums) == 2 and len(a_nums) == 2:
        # Compare max mana first (lower is buff); if equal, compare start mana (higher is buff)
        if abs(a_nums[1] - b_nums[1]) > 1e-6:
            return "buff" if a_nums[1] < b_nums[1] else "nerf"
        if abs(a_nums[0] - b_nums[0]) > 1e-6:
            return "buff" if a_nums[0] > b_nums[0] else "nerf"
        return "changed"

    b_avg = sum(b_nums) / len(b_nums)
    a_avg = sum(a_nums) / len(a_nums)
    if abs(a_avg - b_avg) < 1e-6:
        return "changed"

    if lower_is_better is None:
        lower_is_better = any(kw in lbl_low for kw in _LOWER_IS_BETTER_KEYWORDS)

    if lower_is_better:
        return "buff" if a_avg < b_avg else "nerf"
    return "buff" if a_avg > b_avg else "nerf"


def _extract_diffs_from_lines(lines: list[str]) -> list[DiffField]:
    """Extract structured before -> after DiffFields from Riot patch note bullet lines."""
    diffs: list[DiffField] = []
    for idx, line in enumerate(lines):
        if "→" not in line and "->" not in line:
            continue
        # Split "Label: before → after"
        if ":" in line:
            label_part, rest = line.split(":", 1)
            label = label_part.strip()
        else:
            label = f"Thay đổi {idx + 1}"
            rest = line
        parts = _ARROW_RE.split(rest.strip(), maxsplit=1)
        if len(parts) != 2:
            continue
        before_val = parts[0].strip()
        after_val = parts[1].strip()
        if not before_val or not after_val:
            continue
        direction = _compare_numeric_direction(label, before_val, after_val)
        diffs.append(
            DiffField(
                field=compact_key(label) or f"line_{idx}",
                label=label,
                before=before_val,
                after=after_val,
                direction=direction,
            )
        )
    return diffs


def _infer_change_type(
    diffs: list[DiffField],
    lines: list[str],
    *,
    hint: Literal["added", "removed", "buffed", "nerfed", "adjusted"] | None = None,
) -> Literal["added", "removed", "buffed", "nerfed", "adjusted"]:
    if hint in ("added", "removed"):
        return hint
    joined = norm_text(" ".join(lines))
    if any(k in joined for k in ("da loai bo", "removed", "disabled", "vo hieu hoa")) and not diffs:
        return "removed"
    if any(k in joined for k in ("nang cap moi", "new augment")) and not diffs:
        return "added"

    buffs = sum(1 for d in diffs if d.direction == "buff")
    nerfs = sum(1 for d in diffs if d.direction == "nerf")
    if buffs > 0 and nerfs == 0:
        return "buffed"
    if nerfs > 0 and buffs == 0:
        return "nerfed"
    if buffs > 0 and nerfs > 0:
        return "adjusted"
    return hint or "adjusted"


def _classify_blade_category(blade_title: str, sub_title: str) -> str | None:
    """Map Riot patch blade & subtitle titles (EN or VI) to our canonical category."""
    bt = norm_text(blade_title)
    st = norm_text(sub_title)

    # Ignore non-gameplay cosmetic/highlight blades
    if any(k in bt for k in ("cosmetic", "vat pham trang tri", "highlight", "tieu diem")):
        return None
    if any(k in bt for k in ("bug fix", "sua loi")):
        return None

    if any(k in bt for k in ("system", "he thong", "double up", "cap doi hoan hao")):
        return "systems"
    if any(k in bt for k in ("artifact", "tao tac")):
        return "artifacts"
    if any(k in bt for k in ("item", "trang bi")):
        return "items"
    if any(k in bt for k in ("augment", "nang cap")):
        return "augments"
    if any(k in bt for k in ("small change", "thay doi nho")):
        return "small_mixed"

    # Large changes / Thay doi lon -> inspect sub_title
    if any(k in st for k in ("trait", "toc/he", "toc he")):
        return "traits"
    if any(k in st for k in ("unit", "champion", "tuong", "cost", "vang")):
        return "champions"
    if any(k in st for k in ("augment", "nang cap")):
        return "augments"
    if any(k in st for k in ("artifact", "tao tac")):
        return "artifacts"
    if any(k in st for k in ("item", "trang bi")):
        return "items"
    if st:
        return "systems"
    return None


def _classify_subgroup_header(text: str) -> tuple[str | None, Literal["added", "removed"] | None]:
    """Identify grouping headers inside Small Changes or Augments blades."""
    low = norm_text(text)
    if low in ("augments", "nang cap", "loi cong nghe"):
        return "augments", None
    if low in ("new augment", "new augments", "nang cap moi"):
        return "augments", "added"
    if low in ("removed augment", "removed augments", "nang cap bi xoa", "disabled augments"):
        return "augments", "removed"
    if low in ("prismatic quests", "nhiem vu kim cuong", "gold", "silver", "prismatic", "bac", "vang", "kim cuong"):
        return "augments", None
    if low in ("traits", "toc/he", "toc he"):
        return "traits", None
    if low in ("units", "champions", "tuong"):
        return "champions", None
    if low in ("items", "trang bi", "core items", "radiant items", "trang bi anh sang"):
        return "items", None
    if low in ("artifacts", "tao tac", "co vat"):
        return "artifacts", None
    return None, None


_PATCH_BLOG_ALIASES: dict[str, dict[str, str]] = {
    "champions": {
        "vladmir": "DA_Vladimir19",
    },
    "items": {
        "indomitable": "DA_Artifact_TheIndomitable",
        "theindomitable": "DA_Artifact_TheIndomitable",
        "songkiemtaiuong": "DA_Artifact_LichBane",
        "kiemtaiuong": "DA_Artifact_LichBane",
    },
    "artifacts": {
        "indomitable": "DA_Artifact_TheIndomitable",
        "theindomitable": "DA_Artifact_TheIndomitable",
        "songkiemtaiuong": "DA_Artifact_LichBane",
        "kiemtaiuong": "DA_Artifact_LichBane",
    },
    "augments": {
        "tramphantramlamanapdao": "DA_19_HundredPercentChanceOfSlay",
        "100chanceofslay": "DA_19_HundredPercentChanceOfSlay",
        "1000cuts": "DA_Swiftstriker19_DeathByAThousandCuts",
        "1000nhatcat": "DA_Swiftstriker19_DeathByAThousandCuts",
        "giaptuchei": "DA_MakeshiftArmorI",
        "makeshiftarmori": "DA_MakeshiftArmorI",
        "hoppandora": "DA_PandorasBox",
        "pandorasbox": "DA_PandorasBox",
        "khuyenmaikinhnghiem": "DA_LevelUp",
        "levelup": "DA_LevelUp",
    },
}


def _resolve_entity(
    catalog: StaticCatalog,
    category: str,
    raw_name: str,
) -> tuple[str, str, str, str, str, str, int | None, str | None] | None:
    """Resolve a scraped patch entity name against catalog -> (id, cat, name, en, vi, icon, cost, tier)."""
    cleaned = _clean_plain(raw_name)
    if not cleaned:
        return None
    ckey = compact_key(cleaned)

    if category == "champions":
        alias_id = _PATCH_BLOG_ALIASES["champions"].get(ckey)
        c = catalog.champions.get(alias_id) if alias_id else catalog.resolve_champion(cleaned)
        if c:
            return (c.id, "champions", c.name, c.name_en, c.name_vi, c.icon_url, c.cost, None)
    elif category == "traits":
        t = catalog.resolve_trait(cleaned)
        if t:
            return (t.id, "traits", t.name, t.name_en, t.name_vi, t.icon_url, None, None)
    elif category in ("items", "artifacts"):
        alias_id = _PATCH_BLOG_ALIASES.get(category, {}).get(ckey)
        it = catalog.items.get(alias_id) if alias_id else catalog.resolve_item(cleaned)
        if it is None and cleaned.lower().startswith("the "):
            it = catalog.resolve_item(cleaned[4:])
        if it is None:
            it = catalog.resolve_item(f"The {cleaned}")
        if it:
            eff_cat = "artifacts" if it.category == "artifact" or category == "artifacts" else "items"
            return (it.id, eff_cat, it.name, it.name_en, it.name_vi, it.icon_url, None, it.category)
    elif category == "augments":
        alias_id = _PATCH_BLOG_ALIASES["augments"].get(ckey)
        aug = catalog.augments.get(alias_id) if alias_id else catalog.resolve_augment_obj(cleaned)
        if aug is None and re.search(r"\s+I$", cleaned):
            aug = catalog.resolve_augment_obj(re.sub(r"\s+I$", "", cleaned))
        if aug:
            return (aug.id, "augments", aug.name, aug.name_en, aug.name_vi, aug.icon_url, None, aug.tier or None)
    return None


def _lookup_online_icon(catalog: StaticCatalog, category: str, entity_id: str) -> str:
    if category == "champions" and entity_id in catalog.champions:
        return catalog.champions[entity_id].online_icon_url
    if category == "traits" and entity_id in catalog.traits:
        return catalog.traits[entity_id].online_icon_url
    if category in ("items", "artifacts") and entity_id in catalog.items:
        return catalog.items[entity_id].online_icon_url
    if category == "augments" and entity_id in catalog.augments:
        return catalog.augments[entity_id].online_icon_url
    return ""


async def _fetch_latest_riot_patch_page(
    client: httpx.AsyncClient,
    locale: str,
) -> dict[str, Any] | None:
    """Discover and fetch the latest Riot official TFT patch notes __NEXT_DATA__ page."""
    index_url = RIOT_PATCH_INDEX_TMPL.format(locale=locale)
    idx_resp = await client.get(index_url)
    idx_resp.raise_for_status()
    m = _NEXT_DATA_RE.search(idx_resp.text)
    if not m:
        return None
    idx_text = m.group(1)
    matches = _PATCH_SLUG_RE.findall(idx_text)
    if not matches:
        return None

    # Sort by (major, minor, suffix) descending to find latest patch (e.g. 19.2)
    best = max(matches, key=lambda t: (int(t[0]), int(t[1]), t[2]))
    major, minor, suffix = best
    slug = f"/news/game-updates/teamfight-tactics-patch-{major}-{minor}{suffix}"
    article_url = f"{RIOT_BASE_URL}/{locale}{slug}"
    art_resp = await client.get(article_url)
    art_resp.raise_for_status()
    m2 = _NEXT_DATA_RE.search(art_resp.text)
    if not m2:
        return None
    data = json.loads(m2.group(1))
    page = data.get("props", {}).get("pageProps", {}).get("page") or {}
    return {
        "patch": f"{major}.{minor}{suffix}",
        "url": article_url,
        "title": _clean_plain(str(page.get("title") or "")),
        "published_at": str(page.get("publishedAt") or ""),
        "blades": page.get("blades") or [],
    }


def _extract_entries_from_page(
    page_data: dict[str, Any],
    catalog: StaticCatalog,
    lang: Literal["vi", "en"],
) -> list[tuple[str, str, dict[str, Any]]]:
    """Parse all structured entity entries from a single locale's patch notes page."""
    extracted: list[tuple[str, str, dict[str, Any]]] = []

    def _emit_entity(
        cat: str,
        raw_name: str,
        lines: list[str],
        hint: Literal["added", "removed"] | None = None,
    ) -> None:
        if not raw_name or not lines:
            return
        resolved = _resolve_entity(catalog, cat, raw_name)
        if resolved is not None:
            eid, eff_cat, name, name_en, name_vi, icon_url, cost, tier = resolved
            online_url = _lookup_online_icon(catalog, eff_cat, eid)
            extracted.append(
                (
                    eff_cat,
                    eid,
                    {
                        "id": eid,
                        "category": eff_cat,
                        "name": name,
                        "name_en": name_en,
                        "name_vi": name_vi,
                        "icon_url": icon_url,
                        "online_icon_url": online_url,
                        "cost": cost,
                        "tier": tier,
                        "lines": lines,
                        "hint": hint,
                        "lang": lang,
                    },
                )
            )
        else:
            # Keep unresolved systems or general notes under systems/augments cleanly without fake icons
            eff_cat = "systems" if cat == "systems" else cat
            sid = _slug_id(eff_cat, raw_name)
            extracted.append(
                (
                    eff_cat,
                    sid,
                    {
                        "id": sid,
                        "category": eff_cat,
                        "name": raw_name,
                        "name_en": raw_name if lang == "en" else "",
                        "name_vi": raw_name if lang == "vi" else "",
                        "icon_url": "",
                        "online_icon_url": "",
                        "cost": None,
                        "tier": None,
                        "lines": lines,
                        "hint": hint,
                        "lang": lang,
                    },
                )
            )

    def _walk_nodes(
        nodes: list[_ListNode],
        cat: str,
        hint: Literal["added", "removed"] | None = None,
    ) -> None:
        for node in nodes:
            title = node.text
            if not title:
                continue

            if cat == "small_mixed":
                sub_cat, sub_hint = _classify_subgroup_header(title)
                if sub_cat and node.children:
                    _walk_nodes(node.children, sub_cat, hint=sub_hint or hint)
                    continue
                # Fallback: try resolving directly across categories
                for probe_cat in ("augments", "champions", "traits", "artifacts", "items"):
                    if _resolve_entity(catalog, probe_cat, title) is not None:
                        lines = _flatten_leaf_lines(node.children) if node.children else [title]
                        _emit_entity(probe_cat, title, lines, hint=hint)
                        break
                continue

            if cat == "systems":
                if node.children:
                    lines = _flatten_leaf_lines(node.children)
                    _emit_entity("systems", title, lines, hint=hint)
                else:
                    _emit_entity("systems", title, [title], hint=hint)
                continue

            # Check if this node is a category/rarity/quest grouping header (e.g., "New Augment", "Prismatic Quests")
            sub_cat, sub_hint = _classify_subgroup_header(title)
            if sub_cat and node.children and _resolve_entity(catalog, cat, title) is None:
                _walk_nodes(node.children, sub_cat, hint=sub_hint or hint)
                continue

            # If this node does not resolve directly, check if its children are entities (two-level group)
            if node.children and _resolve_entity(catalog, cat, title) is None:
                children_resolve = any(
                    _resolve_entity(catalog, cat, ch.text) is not None for ch in node.children if ch.text
                )
                if children_resolve:
                    _walk_nodes(node.children, cat, hint=hint)
                    continue

            if node.children:
                lines = _flatten_leaf_lines(node.children)
                _emit_entity(cat, title, lines, hint=hint)
            else:
                # Single bullet rule inside Augments/Items (e.g. "Emblem and Crown Augments now drop...")
                if cat in ("augments", "items", "artifacts", "traits"):
                    _emit_entity("systems", f"{cat.title()} Update" if lang == "en" else "Thay đổi chung", [title], hint=hint)

    for blade in page_data.get("blades") or []:
        if blade.get("type") != "characterChanges":
            continue
        blade_title = _clean_plain(str(blade.get("title") or ""))
        for ch_block in blade.get("characters") or []:
            for change in ch_block.get("changes") or []:
                sub_title = _clean_plain(str(change.get("title") or ""))
                cat = _classify_blade_category(blade_title, sub_title)
                if not cat:
                    continue
                body = (change.get("description") or {}).get("body") or ""
                nodes = _parse_html_list_tree(body)
                if not nodes:
                    continue
                if cat == "systems" and sub_title:
                    # Group under sub_title if top-level items are flat bullets
                    has_nested = any(n.children for n in nodes)
                    if has_nested:
                        _walk_nodes(nodes, "systems")
                    else:
                        lines = [n.text for n in nodes if n.text]
                        if lines:
                            _emit_entity("systems", sub_title, lines)
                else:
                    _walk_nodes(nodes, cat)

    return extracted


async def _compute_ddragon_prev_to_latest_diff(
    client: httpx.AsyncClient,
    dd_prev: str,
    dd_latest: str,
    catalog: StaticCatalog,
) -> dict[str, dict[str, ChangeEntry]]:
    """Diff Riot DDragon previous -> latest patch for champions, traits, items, augments."""
    out: dict[str, dict[str, ChangeEntry]] = {
        "champions": {},
        "traits": {},
        "items": {},
        "artifacts": {},
        "augments": {},
    }
    if not dd_prev or not dd_latest or dd_prev == dd_latest:
        return out

    endpoints = {
        "prev_champ_en": f"{DDRAGON_CDN_BASE}/{dd_prev}/data/en_US/tft-champion.json",
        "prev_champ_vi": f"{DDRAGON_CDN_BASE}/{dd_prev}/data/vi_VN/tft-champion.json",
        "curr_champ_en": f"{DDRAGON_CDN_BASE}/{dd_latest}/data/en_US/tft-champion.json",
        "curr_champ_vi": f"{DDRAGON_CDN_BASE}/{dd_latest}/data/vi_VN/tft-champion.json",
        "prev_item_en": f"{DDRAGON_CDN_BASE}/{dd_prev}/data/en_US/tft-item.json",
        "prev_item_vi": f"{DDRAGON_CDN_BASE}/{dd_prev}/data/vi_VN/tft-item.json",
        "curr_item_en": f"{DDRAGON_CDN_BASE}/{dd_latest}/data/en_US/tft-item.json",
        "curr_item_vi": f"{DDRAGON_CDN_BASE}/{dd_latest}/data/vi_VN/tft-item.json",
        "prev_aug_en": f"{DDRAGON_CDN_BASE}/{dd_prev}/data/en_US/tft-augments.json",
        "prev_aug_vi": f"{DDRAGON_CDN_BASE}/{dd_prev}/data/vi_VN/tft-augments.json",
        "curr_aug_en": f"{DDRAGON_CDN_BASE}/{dd_latest}/data/en_US/tft-augments.json",
        "curr_aug_vi": f"{DDRAGON_CDN_BASE}/{dd_latest}/data/vi_VN/tft-augments.json",
    }

    sem = asyncio.Semaphore(4)

    async def _fetch(key: str, url: str) -> tuple[str, dict[str, Any]]:
        last_exc: Exception | None = None
        async with sem:
            for attempt in range(2):
                try:
                    r = await client.get(url)
                    r.raise_for_status()
                    return key, (r.json().get("data") or {})
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_exc = exc
                    if attempt == 0:
                        await asyncio.sleep(0.4)
        raise RuntimeError(f"Failed fetching {url}: {last_exc}")

    results = await asyncio.gather(*[_fetch(k, u) for k, u in endpoints.items()], return_exceptions=True)
    data: dict[str, dict[str, Any]] = {}
    for res in results:
        if isinstance(res, Exception):
            log.warning("DDragon prev->latest fetch partial error: %s", res)
            return out
        k, payload = res
        data[k] = payload

    # 1. Champions added/removed/cost changed
    for cid in sorted(set(data["prev_champ_en"]) | set(data["curr_champ_en"])):
        p_en = data["prev_champ_en"].get(cid)
        c_en = data["curr_champ_en"].get(cid)
        c_vi = data["curr_champ_vi"].get(cid) or {}
        p_vi = data["prev_champ_vi"].get(cid) or {}
        cat_obj = catalog.champions.get(cid)
        if p_en is None and c_en is not None:
            name_en = str(c_en.get("name") or cid)
            name_vi = str(c_vi.get("name") or name_en)
            img = (c_en.get("image") or {}).get("icon") or (c_en.get("image") or {}).get("full") or f"{cid}.png"
            online = cat_obj.online_icon_url if cat_obj else ddragon_img_url(dd_latest, "tft-champion", img)
            icon = cat_obj.icon_url if cat_obj else resolve_icon_url("champions", safe_asset_id(cid), online)
            out["champions"][cid] = ChangeEntry(
                id=cid, category="champions", name=name_vi, name_en=name_en, name_vi=name_vi,
                icon_url=icon, online_icon_url=online, change_type="added",
                cost=int(c_en.get("cost") or 1),
                notes_vi=[f"Tướng mới ra mắt trong bản {dd_latest}"],
                notes_en=[f"New champion added in {dd_latest}"],
                diffs=[DiffField(field="status", label="Trạng thái", before=None, after="Added", direction="added")],
            )
        elif c_en is None and p_en is not None:
            name_en = str(p_en.get("name") or cid)
            name_vi = str(p_vi.get("name") or name_en)
            img = (p_en.get("image") or {}).get("icon") or (p_en.get("image") or {}).get("full") or f"{cid}.png"
            online = ddragon_img_url(dd_prev, "tft-champion", img)
            out["champions"][cid] = ChangeEntry(
                id=cid, category="champions", name=name_vi, name_en=name_en, name_vi=name_vi,
                icon_url=online, online_icon_url=online, change_type="removed",
                cost=int(p_en.get("cost") or 1),
                notes_vi=["Đã bị loại bỏ khỏi bản cập nhật"],
                notes_en=["Removed in this patch"],
                diffs=[DiffField(field="status", label="Trạng thái", before="Active", after=None, direction="removed")],
            )

    # 2. Items / Artifacts added, removed, renamed
    for iid in sorted(set(data["prev_item_en"]) | set(data["curr_item_en"])):
        p_en = data["prev_item_en"].get(iid)
        c_en = data["curr_item_en"].get(iid)
        p_vi = data["prev_item_vi"].get(iid) or {}
        c_vi = data["curr_item_vi"].get(iid) or {}
        cat_obj = catalog.items.get(iid)
        eff_cat: Literal["items", "artifacts"] = (
            "artifacts"
            if (cat_obj and cat_obj.category == "artifact") or "artifact" in iid.lower()
            else "items"
        )
        if p_en is None and c_en is not None:
            name_en = str(c_en.get("name") or iid)
            name_vi = str(c_vi.get("name") or name_en)
            img = (c_en.get("image") or {}).get("full") or f"{iid}.png"
            online = cat_obj.online_icon_url if cat_obj else ddragon_img_url(dd_latest, "tft-item", img)
            icon = cat_obj.icon_url if cat_obj else resolve_icon_url("items", safe_asset_id(iid), online)
            out[eff_cat][iid] = ChangeEntry(
                id=iid, category=eff_cat, name=name_vi, name_en=name_en, name_vi=name_vi,
                icon_url=icon, online_icon_url=online, change_type="added",
                tier=cat_obj.category if cat_obj else None,
                notes_vi=["Trang bị mới được thêm vào dữ liệu game"],
                notes_en=["Added in game data"],
                diffs=[DiffField(field="status", label="Trạng thái", before=None, after="Added", direction="added")],
            )
        elif c_en is None and p_en is not None:
            name_en = str(p_en.get("name") or iid)
            name_vi = str(p_vi.get("name") or name_en)
            img = (p_en.get("image") or {}).get("full") or f"{iid}.png"
            online = cat_obj.online_icon_url if cat_obj else ddragon_img_url(dd_prev, "tft-item", img)
            icon = cat_obj.icon_url if cat_obj else resolve_icon_url("items", safe_asset_id(iid), online)
            out[eff_cat][iid] = ChangeEntry(
                id=iid, category=eff_cat, name=name_vi, name_en=name_en, name_vi=name_vi,
                icon_url=icon, online_icon_url=online, change_type="removed",
                tier=cat_obj.category if cat_obj else None,
                notes_vi=[f"Đã bị loại bỏ khỏi DDragon {dd_latest}"],
                notes_en=[f"Removed in DDragon {dd_latest}"],
                diffs=[DiffField(field="status", label="Trạng thái", before=name_vi, after=None, direction="removed")],
            )
        elif p_en is not None and c_en is not None:
            old_en = str(p_en.get("name") or "")
            new_en = str(c_en.get("name") or "")
            old_vi = str(p_vi.get("name") or old_en)
            new_vi = str(c_vi.get("name") or new_en)
            if old_en != new_en or old_vi != new_vi:
                img = (c_en.get("image") or {}).get("full") or f"{iid}.png"
                online = cat_obj.online_icon_url if cat_obj else ddragon_img_url(dd_latest, "tft-item", img)
                icon = cat_obj.icon_url if cat_obj else resolve_icon_url("items", safe_asset_id(iid), online)
                out[eff_cat][iid] = ChangeEntry(
                    id=iid, category=eff_cat, name=new_vi, name_en=new_en, name_vi=new_vi,
                    icon_url=icon, online_icon_url=online, change_type="adjusted",
                    tier=cat_obj.category if cat_obj else None,
                    notes_vi=[f"Đổi tên: {old_vi} → {new_vi}"],
                    notes_en=[f"Renamed: {old_en} → {new_en}"],
                    diffs=[DiffField(field="name", label="Tên trang bị", before=old_vi, after=new_vi, direction="changed")],
                )

    # 3. Augments added, removed, or description/value changed
    for aid in sorted(set(data["prev_aug_en"]) | set(data["curr_aug_en"])):
        p_en = data["prev_aug_en"].get(aid)
        c_en = data["curr_aug_en"].get(aid)
        p_vi = data["prev_aug_vi"].get(aid) or {}
        c_vi = data["curr_aug_vi"].get(aid) or {}
        cat_aug = catalog.augments.get(aid)

        if p_en is None and c_en is not None:
            name_en = str(c_en.get("name") or aid)
            name_vi = str(c_vi.get("name") or name_en)
            desc_vi = clean_tft_text(c_vi.get("description") or "")
            desc_en = clean_tft_text(c_en.get("description") or "")
            img = (c_en.get("image") or {}).get("full") or f"{aid}.png"
            online = cat_aug.online_icon_url if cat_aug else ddragon_img_url(dd_latest, "tft-augment", img)
            icon = cat_aug.icon_url if cat_aug else resolve_icon_url("augments", safe_asset_id(aid), online)
            out["augments"][aid] = ChangeEntry(
                id=aid, category="augments", name=name_vi, name_en=name_en, name_vi=name_vi,
                icon_url=icon, online_icon_url=online, change_type="added",
                tier=(cat_aug.tier or None) if cat_aug else None,
                notes_vi=[f"Nâng cấp mới: {desc_vi}"] if desc_vi else ["Nâng cấp mới"],
                notes_en=[f"New Augment: {desc_en}"] if desc_en else ["New Augment"],
                diffs=[DiffField(field="status", label="Trạng thái", before=None, after="Added", direction="added")],
            )
        elif c_en is None and p_en is not None:
            name_en = str(p_en.get("name") or aid)
            name_vi = str(p_vi.get("name") or name_en)
            img = (p_en.get("image") or {}).get("full") or f"{aid}.png"
            online = ddragon_img_url(dd_prev, "tft-augment", img)
            out["augments"][aid] = ChangeEntry(
                id=aid, category="augments", name=name_vi, name_en=name_en, name_vi=name_vi,
                icon_url=online, online_icon_url=online, change_type="removed",
                tier=(cat_aug.tier or None) if cat_aug else None,
                notes_vi=["Đã bị loại bỏ khỏi bản cập nhật"],
                notes_en=["Removed in this patch"],
                diffs=[DiffField(field="status", label="Trạng thái", before="Active", after=None, direction="removed")],
            )
        elif p_en is not None and c_en is not None:
            old_en_desc = clean_tft_text(p_en.get("description") or "")
            new_en_desc = clean_tft_text(c_en.get("description") or "")
            old_vi_desc = clean_tft_text(p_vi.get("description") or "")
            new_vi_desc = clean_tft_text(c_vi.get("description") or "")
            if old_en_desc != new_en_desc or old_vi_desc != new_vi_desc:
                name_en = str(c_en.get("name") or aid)
                name_vi = str(c_vi.get("name") or name_en)
                img = (c_en.get("image") or {}).get("full") or f"{aid}.png"
                online = cat_aug.online_icon_url if cat_aug else ddragon_img_url(dd_latest, "tft-augment", img)
                icon = cat_aug.icon_url if cat_aug else resolve_icon_url("augments", safe_asset_id(aid), online)
                # Detect numeric change direction when only numbers shifted
                old_nums = _parse_numeric_series(old_en_desc)
                new_nums = _parse_numeric_series(new_en_desc)
                direction: Literal["buff", "nerf", "changed"] = "changed"
                if old_nums and new_nums and len(old_nums) == len(new_nums) and old_nums != new_nums:
                    deltas = [n - o for o, n in zip(old_nums, new_nums) if abs(n - o) > 1e-6]
                    if deltas and all(d > 0 for d in deltas):
                        direction = "buff"
                    elif deltas and all(d < 0 for d in deltas):
                        direction = "nerf"
                ct: Literal["buffed", "nerfed", "adjusted"] = (
                    "buffed" if direction == "buff" else ("nerfed" if direction == "nerf" else "adjusted")
                )
                out["augments"][aid] = ChangeEntry(
                    id=aid, category="augments", name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type=ct,
                    tier=(cat_aug.tier or None) if cat_aug else None,
                    notes_vi=[f"Mô tả mới: {new_vi_desc or new_en_desc}"],
                    notes_en=[f"Updated: {new_en_desc}"],
                    diffs=[
                        DiffField(
                            field="description",
                            label="Mô tả / Chỉ số",
                            before=old_vi_desc or old_en_desc,
                            after=new_vi_desc or new_en_desc,
                            direction=direction,
                        )
                    ],
                )

    return out


def _format_curve_map(raw_map: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize curveTable / curveValues into comparable {row_name: value_or_list}."""
    if not isinstance(raw_map, dict):
        return {}
    out: dict[str, Any] = {}
    for row, pairs in raw_map.items():
        if isinstance(pairs, list) and pairs:
            vals = [p[1] for p in pairs if isinstance(p, (list, tuple)) and len(p) >= 2]
            if vals:
                out[str(row)] = vals[0] if len(set(vals)) == 1 else vals
        elif pairs is not None:
            out[str(row)] = pairs
    return out


def _fmt_val(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, list):
        return "/".join(str(int(x) if isinstance(x, float) and x.is_integer() else round(x, 3) if isinstance(x, float) else x) for x in v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else str(round(v, 3))
    return str(v)


def _diff_numeric_or_series(before: Any, after: Any, *, lower_is_better: bool = False) -> Literal["buff", "nerf", "added", "removed", "changed"]:
    if before is None and after is not None:
        return "added"
    if before is not None and after is None:
        return "removed"
    return _compare_numeric_direction("", _fmt_val(before), _fmt_val(after), lower_is_better=lower_is_better)


def _compute_live_vs_pbe_diff(
    mt_live_en: dict[str, Any],
    mt_live_vi: dict[str, Any],
    mt_pbe_en: dict[str, Any],
    mt_pbe_vi: dict[str, Any],
    live_catalog: StaticCatalog,
) -> PbeDiffSection:
    """Compute automated 1:1 diff between MetaTFT Set 19 Live and PBE lookups."""
    live_release = str((mt_live_en.get("_metadata") or {}).get("release") or live_catalog.live_release or "")
    pbe_release = str((mt_pbe_en.get("_metadata") or {}).get("release") or live_catalog.pbe_release or "")
    live_version, _ = parse_release_version(live_release)
    pbe_version, _ = parse_release_version(pbe_release)

    champ_changes: list[ChangeEntry] = []
    trait_changes: list[ChangeEntry] = []
    item_changes: list[ChangeEntry] = []
    artifact_changes: list[ChangeEntry] = []
    augment_changes: list[ChangeEntry] = []

    # --- 1. Champions (shop units + catalog champions) ---
    live_u_en = {u["apiName"]: u for u in mt_live_en.get("units", []) if u.get("apiName")}
    live_u_vi = {u["apiName"]: u for u in mt_live_vi.get("units", []) if u.get("apiName")}
    pbe_u_en = {u["apiName"]: u for u in mt_pbe_en.get("units", []) if u.get("apiName")}
    pbe_u_vi = {u["apiName"]: u for u in mt_pbe_vi.get("units", []) if u.get("apiName")}

    shop_or_catalog_ids = sorted(
        cid
        for cid in (set(live_u_en) | set(pbe_u_en))
        if (
            cid in live_catalog.champions
            or (live_u_en.get(cid) or {}).get("shopUnit") is True
            or (pbe_u_en.get(cid) or {}).get("shopUnit") is True
        )
    )

    for cid in shop_or_catalog_ids:
        lu = live_u_en.get(cid)
        pu = pbe_u_en.get(cid)
        lvi = live_u_vi.get(cid) or {}
        pvi = pbe_u_vi.get(cid) or {}
        cat_c = live_catalog.champions.get(cid)
        online = cat_c.online_icon_url if cat_c else f"{METATFT_CDN_BASE}/champions/{cid.lower()}.png"
        icon = cat_c.icon_url if cat_c else resolve_icon_url("champions", safe_asset_id(cid), online)

        if lu is None and pu is not None:
            name_en = str(pu.get("name") or cid)
            name_vi = str(pvi.get("name") or name_en)
            champ_changes.append(
                ChangeEntry(
                    id=cid, category="champions", name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type="added",
                    cost=int(pu.get("cost") or 1),
                    notes_vi=[f"Tướng mới trên PBE {pbe_version}"],
                    notes_en=[f"New champion added on PBE {pbe_version}"],
                    diffs=[DiffField(field="status", label="Trạng thái", before=None, after="Added", direction="added")],
                )
            )
            continue
        if pu is None and lu is not None:
            name_en = cat_c.name_en if cat_c else str(lu.get("name") or cid)
            name_vi = cat_c.name_vi if cat_c else str(lvi.get("name") or name_en)
            champ_changes.append(
                ChangeEntry(
                    id=cid, category="champions", name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type="removed",
                    cost=int(lu.get("cost") or 1),
                    notes_vi=[f"Đã xóa trên PBE {pbe_version}"],
                    notes_en=[f"Removed on PBE {pbe_version}"],
                    diffs=[DiffField(field="status", label="Trạng thái", before="Active", after=None, direction="removed")],
                )
            )
            continue

        assert lu is not None and pu is not None
        diffs: list[DiffField] = []
        notes_vi: list[str] = []
        notes_en: list[str] = []

        # Compare base stats + cost
        l_stats = lu.get("stats") or {}
        p_stats = pu.get("stats") or {}
        if lu.get("cost") != pu.get("cost"):
            lbl, lib = _STAT_LABELS["cost"]
            d = _diff_numeric_or_series(lu.get("cost"), pu.get("cost"), lower_is_better=lib)
            diffs.append(DiffField(field="cost", label=lbl, before=lu.get("cost"), after=pu.get("cost"), direction=d))
            notes_vi.append(f"{lbl}: {lu.get('cost')} → {pu.get('cost')}")
            notes_en.append(f"Cost: {lu.get('cost')} → {pu.get('cost')}")

        for sk in ("hp", "armor", "magicResist", "damage", "attackSpeed", "mana", "initialMana", "range"):
            lv = l_stats.get(sk)
            pv = p_stats.get(sk)
            if lv != pv:
                lbl, lib = _STAT_LABELS[sk]
                d = _diff_numeric_or_series(lv, pv, lower_is_better=lib)
                diffs.append(DiffField(field=f"stats.{sk}", label=lbl, before=_fmt_val(lv), after=_fmt_val(pv), direction=d))
                notes_vi.append(f"{lbl}: {_fmt_val(lv)} → {_fmt_val(pv)}")
                notes_en.append(f"{sk}: {_fmt_val(lv)} → {_fmt_val(pv)}")

        # Compare traits
        l_traits = list(lu.get("traitApiNames") or [])
        p_traits = list(pu.get("traitApiNames") or [])
        if l_traits != p_traits:
            diffs.append(DiffField(field="traits", label="Tộc / Hệ", before=l_traits, after=p_traits, direction="changed"))
            notes_vi.append(f"Tộc/Hệ: {', '.join(l_traits)} → {', '.join(p_traits)}")
            notes_en.append(f"Traits: {', '.join(l_traits)} → {', '.join(p_traits)}")

        # Compare ability curveTable / curveValues / attributeValues / attributeCalcs
        l_curves = _format_curve_map(lu.get("curveTable") or lu.get("curveValues"))
        p_curves = _format_curve_map(pu.get("curveTable") or pu.get("curveValues"))
        for row in sorted(set(l_curves) | set(p_curves)):
            lv = l_curves.get(row)
            pv = p_curves.get(row)
            if lv != pv:
                d = _diff_numeric_or_series(lv, pv)
                diffs.append(
                    DiffField(
                        field=f"ability.curve.{row}",
                        label=f"Kỹ năng · {row}",
                        before=_fmt_val(lv) if lv is not None else None,
                        after=_fmt_val(pv) if pv is not None else None,
                        direction=d,
                    )
                )
                if lv is None:
                    notes_vi.append(f"Thêm thông số kỹ năng {row}: {_fmt_val(pv)}")
                    notes_en.append(f"Added ability param {row}: {_fmt_val(pv)}")
                elif pv is None:
                    notes_vi.append(f"Bỏ thông số kỹ năng {row} (cũ: {_fmt_val(lv)})")
                    notes_en.append(f"Removed ability param {row} (was {_fmt_val(lv)})")
                else:
                    notes_vi.append(f"Kỹ năng {row}: {_fmt_val(lv)} → {_fmt_val(pv)}")
                    notes_en.append(f"Ability {row}: {_fmt_val(lv)} → {_fmt_val(pv)}")

        l_attrs = (lu.get("ability") or {}).get("attributeValues") or lu.get("attributeValues") or {}
        p_attrs = (pu.get("ability") or {}).get("attributeValues") or pu.get("attributeValues") or {}
        for ak in sorted(set(l_attrs) | set(p_attrs)):
            lv = l_attrs.get(ak)
            pv = p_attrs.get(ak)
            if lv != pv:
                d = _diff_numeric_or_series(lv, pv)
                diffs.append(
                    DiffField(
                        field=f"ability.attr.{ak}",
                        label=f"Chỉ số kỹ năng · {ak}",
                        before=_fmt_val(lv) if lv is not None else None,
                        after=_fmt_val(pv) if pv is not None else None,
                        direction=d,
                    )
                )
                if lv is None:
                    notes_vi.append(f"Thêm chỉ số kỹ năng {ak}: {_fmt_val(pv)}")
                    notes_en.append(f"Added ability calc {ak}: {_fmt_val(pv)}")
                elif pv is None:
                    notes_vi.append(f"Bỏ chỉ số kỹ năng {ak}")
                    notes_en.append(f"Removed ability calc {ak}")
                else:
                    notes_vi.append(f"Chỉ số kỹ năng {ak}: {_fmt_val(lv)} → {_fmt_val(pv)}")
                    notes_en.append(f"Ability calc {ak}: {_fmt_val(lv)} → {_fmt_val(pv)}")

        # Compare cleaned ability descriptions
        l_desc_en = clean_tft_text(
            (lu.get("ability") or {}).get("desc") or "",
            curve_table=lu.get("curveTable"),
            curve_values=lu.get("curveValues"),
            attr_values=l_attrs,
        )
        p_desc_en = clean_tft_text(
            (pu.get("ability") or {}).get("desc") or "",
            curve_table=pu.get("curveTable"),
            curve_values=pu.get("curveValues"),
            attr_values=p_attrs,
        )
        l_desc_vi = clean_tft_text(
            (lvi.get("ability") or {}).get("desc") or "",
            curve_table=lvi.get("curveTable") or lu.get("curveTable"),
            curve_values=lvi.get("curveValues") or lu.get("curveValues"),
            attr_values=(lvi.get("ability") or {}).get("attributeValues") or l_attrs,
        )
        p_desc_vi = clean_tft_text(
            (pvi.get("ability") or {}).get("desc") or "",
            curve_table=pvi.get("curveTable") or pu.get("curveTable"),
            curve_values=pvi.get("curveValues") or pu.get("curveValues"),
            attr_values=(pvi.get("ability") or {}).get("attributeValues") or p_attrs,
        )
        if (l_desc_en != p_desc_en or l_desc_vi != p_desc_vi) and not diffs:
            diffs.append(
                DiffField(
                    field="ability.desc",
                    label="Mô tả kỹ năng",
                    before=l_desc_vi or l_desc_en,
                    after=p_desc_vi or p_desc_en,
                    direction="changed",
                )
            )
            notes_vi.append("Cập nhật mô tả kỹ năng")
            notes_en.append("Ability tooltip updated")

        if diffs:
            name_en = cat_c.name_en if cat_c else str(pu.get("name") or cid)
            name_vi = cat_c.name_vi if cat_c else str(pvi.get("name") or name_en)
            champ_changes.append(
                ChangeEntry(
                    id=cid,
                    category="champions",
                    name=name_vi,
                    name_en=name_en,
                    name_vi=name_vi,
                    icon_url=icon,
                    online_icon_url=online,
                    change_type=_infer_change_type(diffs, notes_vi),
                    cost=int(pu.get("cost") or (cat_c.cost if cat_c else 1)),
                    notes_vi=notes_vi,
                    notes_en=notes_en,
                    diffs=diffs,
                )
            )

    # --- 2. Traits ---
    live_t_en = {t["apiName"]: t for t in mt_live_en.get("traits", []) if t.get("apiName")}
    live_t_vi = {t["apiName"]: t for t in mt_live_vi.get("traits", []) if t.get("apiName")}
    pbe_t_en = {t["apiName"]: t for t in mt_pbe_en.get("traits", []) if t.get("apiName")}
    pbe_t_vi = {t["apiName"]: t for t in mt_pbe_vi.get("traits", []) if t.get("apiName")}

    for tid in sorted(set(live_t_en) | set(pbe_t_en)):
        lt = live_t_en.get(tid)
        pt = pbe_t_en.get(tid)
        lvi = live_t_vi.get(tid) or {}
        pvi = pbe_t_vi.get(tid) or {}
        cat_t = live_catalog.traits.get(tid)
        online = cat_t.online_icon_url if cat_t else f"{METATFT_CDN_BASE}/traits/{tid.lower()}.png"
        icon = cat_t.icon_url if cat_t else resolve_icon_url("traits", safe_asset_id(tid), online)

        if lt is None and pt is not None:
            name_en = str(pt.get("name") or tid)
            name_vi = str(pvi.get("name") or name_en)
            trait_changes.append(
                ChangeEntry(
                    id=tid, category="traits", name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type="added",
                    notes_vi=[f"Tộc/Hệ mới trên PBE {pbe_version}"],
                    notes_en=[f"New trait on PBE {pbe_version}"],
                    diffs=[DiffField(field="status", label="Trạng thái", before=None, after="Added", direction="added")],
                )
            )
            continue
        if pt is None and lt is not None:
            name_en = cat_t.name_en if cat_t else str(lt.get("name") or tid)
            name_vi = cat_t.name_vi if cat_t else str(lvi.get("name") or name_en)
            trait_changes.append(
                ChangeEntry(
                    id=tid, category="traits", name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type="removed",
                    notes_vi=[f"Đã xóa trên PBE {pbe_version}"],
                    notes_en=[f"Removed on PBE {pbe_version}"],
                    diffs=[DiffField(field="status", label="Trạng thái", before="Active", after=None, direction="removed")],
                )
            )
            continue

        assert lt is not None and pt is not None
        diffs = []
        notes_vi = []
        notes_en = []

        l_bps = sorted({int(e["minUnits"]) for e in (lt.get("effects") or []) if isinstance(e, dict) and int(e.get("minUnits") or 0) > 0})
        p_bps = sorted({int(e["minUnits"]) for e in (pt.get("effects") or []) if isinstance(e, dict) and int(e.get("minUnits") or 0) > 0})
        if l_bps != p_bps:
            diffs.append(DiffField(field="breakpoints", label="Mốc kích hoạt", before=_fmt_val(l_bps), after=_fmt_val(p_bps), direction="changed"))
            notes_vi.append(f"Mốc kích hoạt: {_fmt_val(l_bps)} → {_fmt_val(p_bps)}")
            notes_en.append(f"Breakpoints: {_fmt_val(l_bps)} → {_fmt_val(p_bps)}")

        l_curves = _format_curve_map(lt.get("curveTable") or lt.get("curveValues"))
        p_curves = _format_curve_map(pt.get("curveTable") or pt.get("curveValues"))
        for row in sorted(set(l_curves) | set(p_curves)):
            if l_curves.get(row) != p_curves.get(row):
                lv, pv = l_curves.get(row), p_curves.get(row)
                d = _diff_numeric_or_series(lv, pv)
                diffs.append(DiffField(field=f"curve.{row}", label=row, before=_fmt_val(lv) if lv is not None else None, after=_fmt_val(pv) if pv is not None else None, direction=d))
                notes_vi.append(f"{row}: {_fmt_val(lv)} → {_fmt_val(pv)}")
                notes_en.append(f"{row}: {_fmt_val(lv)} → {_fmt_val(pv)}")

        l_desc_en = clean_tft_text(lt.get("desc") or "", curve_table=lt.get("curveTable"), curve_values=lt.get("curveValues"))
        p_desc_en = clean_tft_text(pt.get("desc") or "", curve_table=pt.get("curveTable"), curve_values=pt.get("curveValues"))
        if l_desc_en != p_desc_en and not diffs:
            l_desc_vi = clean_tft_text(lvi.get("desc") or "", curve_table=lvi.get("curveTable") or lt.get("curveTable"), curve_values=lvi.get("curveValues") or lt.get("curveValues"))
            p_desc_vi = clean_tft_text(pvi.get("desc") or "", curve_table=pvi.get("curveTable") or pt.get("curveTable"), curve_values=pvi.get("curveValues") or pt.get("curveValues"))
            diffs.append(DiffField(field="desc", label="Mô tả tộc/hệ", before=l_desc_vi or l_desc_en, after=p_desc_vi or p_desc_en, direction="changed"))
            notes_vi.append("Cập nhật mô tả tộc/hệ")
            notes_en.append("Trait tooltip updated")

        if diffs:
            name_en = cat_t.name_en if cat_t else str(pt.get("name") or tid)
            name_vi = cat_t.name_vi if cat_t else str(pvi.get("name") or name_en)
            trait_changes.append(
                ChangeEntry(
                    id=tid, category="traits", name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online,
                    change_type=_infer_change_type(diffs, notes_vi),
                    notes_vi=notes_vi, notes_en=notes_en, diffs=diffs,
                )
            )

    # --- 3. Items & Artifacts ---
    live_i_en = {i["apiName"]: i for i in mt_live_en.get("items", []) if i.get("apiName")}
    live_i_vi = {i["apiName"]: i for i in mt_live_vi.get("items", []) if i.get("apiName")}
    pbe_i_en = {i["apiName"]: i for i in mt_pbe_en.get("items", []) if i.get("apiName")}
    pbe_i_vi = {i["apiName"]: i for i in mt_pbe_vi.get("items", []) if i.get("apiName")}

    for iid in sorted(set(live_i_en) | set(pbe_i_en)):
        li = live_i_en.get(iid)
        pi = pbe_i_en.get(iid)
        lvi = live_i_vi.get(iid) or {}
        pvi = pbe_i_vi.get(iid) or {}
        cat_i = live_catalog.items.get(iid)
        is_art = (cat_i is not None and cat_i.category == "artifact") or "artifact" in iid.lower()
        eff_cat: Literal["items", "artifacts"] = "artifacts" if is_art else "items"
        target_list = artifact_changes if is_art else item_changes
        online = cat_i.online_icon_url if cat_i else f"{METATFT_CDN_BASE}/items/{iid.lower()}.png"
        icon = cat_i.icon_url if cat_i else resolve_icon_url("items", safe_asset_id(iid), online)

        if li is None and pi is not None:
            name_en = str(pi.get("name") or iid)
            name_vi = str(pvi.get("name") or name_en)
            target_list.append(
                ChangeEntry(
                    id=iid, category=eff_cat, name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type="added",
                    tier=cat_i.category if cat_i else ("artifact" if is_art else None),
                    notes_vi=[f"Trang bị mới trên PBE {pbe_version}"],
                    notes_en=[f"New item on PBE {pbe_version}"],
                    diffs=[DiffField(field="status", label="Trạng thái", before=None, after="Added", direction="added")],
                )
            )
            continue
        if pi is None and li is not None:
            name_en = cat_i.name_en if cat_i else str(li.get("name") or iid)
            name_vi = cat_i.name_vi if cat_i else str(lvi.get("name") or name_en)
            target_list.append(
                ChangeEntry(
                    id=iid, category=eff_cat, name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type="removed",
                    tier=cat_i.category if cat_i else ("artifact" if is_art else None),
                    notes_vi=[f"Đã xóa trên PBE {pbe_version}"],
                    notes_en=[f"Removed on PBE {pbe_version}"],
                    diffs=[DiffField(field="status", label="Trạng thái", before="Active", after=None, direction="removed")],
                )
            )
            continue

        assert li is not None and pi is not None
        diffs = []
        notes_vi = []
        notes_en = []

        l_eff = li.get("effects") or {}
        p_eff = pi.get("effects") or {}
        for ek in sorted(set(l_eff) | set(p_eff)):
            if l_eff.get(ek) != p_eff.get(ek):
                lv, pv = l_eff.get(ek), p_eff.get(ek)
                d = _diff_numeric_or_series(lv, pv)
                diffs.append(DiffField(field=f"effects.{ek}", label=ek, before=_fmt_val(lv) if lv is not None else None, after=_fmt_val(pv) if pv is not None else None, direction=d))
                notes_vi.append(f"{ek}: {_fmt_val(lv)} → {_fmt_val(pv)}")
                notes_en.append(f"{ek}: {_fmt_val(lv)} → {_fmt_val(pv)}")

        l_curves = _format_curve_map(li.get("curveTable") or li.get("curveValues"))
        p_curves = _format_curve_map(pi.get("curveTable") or pi.get("curveValues"))
        for row in sorted(set(l_curves) | set(p_curves)):
            if l_curves.get(row) != p_curves.get(row):
                lv, pv = l_curves.get(row), p_curves.get(row)
                d = _diff_numeric_or_series(lv, pv)
                diffs.append(DiffField(field=f"curve.{row}", label=row, before=_fmt_val(lv) if lv is not None else None, after=_fmt_val(pv) if pv is not None else None, direction=d))
                notes_vi.append(f"{row}: {_fmt_val(lv)} → {_fmt_val(pv)}")
                notes_en.append(f"{row}: {_fmt_val(lv)} → {_fmt_val(pv)}")

        l_desc_en = clean_tft_text(li.get("desc") or "", curve_table=li.get("curveTable"), curve_values=li.get("curveValues"))
        p_desc_en = clean_tft_text(pi.get("desc") or "", curve_table=pi.get("curveTable"), curve_values=pi.get("curveValues"))
        l_desc_vi = clean_tft_text(lvi.get("desc") or "", curve_table=lvi.get("curveTable") or li.get("curveTable"), curve_values=lvi.get("curveValues") or li.get("curveValues"))
        p_desc_vi = clean_tft_text(pvi.get("desc") or "", curve_table=pvi.get("curveTable") or pi.get("curveTable"), curve_values=pvi.get("curveValues") or pi.get("curveValues"))
        if (l_desc_en != p_desc_en or l_desc_vi != p_desc_vi) and not diffs:
            diffs.append(DiffField(field="desc", label="Mô tả trang bị", before=l_desc_vi or l_desc_en, after=p_desc_vi or p_desc_en, direction="changed"))
            notes_vi.append("Cập nhật mô tả trang bị")
            notes_en.append("Item tooltip updated")

        if diffs:
            name_en = cat_i.name_en if cat_i else str(pi.get("name") or iid)
            name_vi = cat_i.name_vi if cat_i else str(pvi.get("name") or name_en)
            target_list.append(
                ChangeEntry(
                    id=iid, category=eff_cat, name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online,
                    change_type=_infer_change_type(diffs, notes_vi),
                    tier=cat_i.category if cat_i else ("artifact" if is_art else None),
                    notes_vi=notes_vi, notes_en=notes_en, diffs=diffs,
                )
            )

    # --- 4. Augments ---
    def _group_augs(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        out_map: dict[str, dict[str, Any]] = {}
        for r in rows:
            aid = r.get("apiName")
            if not aid:
                continue
            key = str(aid)
            if key not in out_map:
                out_map[key] = r
            else:
                # Merge rounds if duplicate apiName
                merged = dict(out_map[key])
                merged["rounds"] = sorted(set(merged.get("rounds") or []) | set(r.get("rounds") or []))
                out_map[key] = merged
        return out_map

    live_a_en = _group_augs(mt_live_en.get("augments", []))
    live_a_vi = _group_augs(mt_live_vi.get("augments", []))
    pbe_a_en = _group_augs(mt_pbe_en.get("augments", []))
    pbe_a_vi = _group_augs(mt_pbe_vi.get("augments", []))

    for aid in sorted(set(live_a_en) | set(pbe_a_en)):
        la = live_a_en.get(aid)
        pa = pbe_a_en.get(aid)
        lvi = live_a_vi.get(aid) or {}
        pvi = pbe_a_vi.get(aid) or {}
        cat_a = live_catalog.augments.get(aid)
        online = cat_a.online_icon_url if cat_a else f"{METATFT_CDN_BASE}/augments/{aid.lower()}.png"
        icon = cat_a.icon_url if cat_a else resolve_icon_url("augments", safe_asset_id(aid), online)

        if la is None and pa is not None:
            name_en = str(pa.get("name") or aid)
            name_vi = str(pvi.get("name") or name_en)
            augment_changes.append(
                ChangeEntry(
                    id=aid, category="augments", name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type="added",
                    tier=str(pa.get("rarity") or "") or None,
                    notes_vi=[f"Nâng cấp mới trên PBE {pbe_version}"],
                    notes_en=[f"New augment on PBE {pbe_version}"],
                    diffs=[DiffField(field="status", label="Trạng thái", before=None, after="Added", direction="added")],
                )
            )
            continue
        if pa is None and la is not None:
            name_en = cat_a.name_en if cat_a else str(la.get("name") or aid)
            name_vi = cat_a.name_vi if cat_a else str(lvi.get("name") or name_en)
            augment_changes.append(
                ChangeEntry(
                    id=aid, category="augments", name=name_vi, name_en=name_en, name_vi=name_vi,
                    icon_url=icon, online_icon_url=online, change_type="removed",
                    tier=str(la.get("rarity") or "") or None,
                    notes_vi=[f"Đã xóa trên PBE {pbe_version}"],
                    notes_en=[f"Removed on PBE {pbe_version}"],
                    diffs=[DiffField(field="status", label="Trạng thái", before="Active", after=None, direction="removed")],
                )
            )
            continue

        assert la is not None and pa is not None
        diffs = []
        notes_vi = []
        notes_en = []

        if la.get("rarity") != pa.get("rarity"):
            diffs.append(DiffField(field="rarity", label="Bậc lõi", before=la.get("rarity"), after=pa.get("rarity"), direction="changed"))
            notes_vi.append(f"Bậc lõi: {la.get('rarity')} → {pa.get('rarity')}")
            notes_en.append(f"Tier: {la.get('rarity')} → {pa.get('rarity')}")

        l_rounds = sorted(set(str(r) for r in (la.get("rounds") or [])))
        p_rounds = sorted(set(str(r) for r in (pa.get("rounds") or [])))
        if l_rounds != p_rounds:
            d: Literal["added", "removed", "changed"] = (
                "added" if (not l_rounds and p_rounds) else ("removed" if (l_rounds and not p_rounds) else "changed")
            )
            diffs.append(DiffField(field="rounds", label="Vòng xuất hiện", before=", ".join(l_rounds) or "Đã tắt", after=", ".join(p_rounds) or "Đã tắt", direction=d))
            if not l_rounds and p_rounds:
                notes_vi.append(f"Mở lại lõi ở vòng {', '.join(p_rounds)}")
                notes_en.append(f"Re-enabled at stage {', '.join(p_rounds)}")
            elif l_rounds and not p_rounds:
                notes_vi.append(f"Tạm tắt (cũ: {', '.join(l_rounds)})")
                notes_en.append(f"Disabled (was {', '.join(l_rounds)})")
            else:
                notes_vi.append(f"Vòng xuất hiện: {', '.join(l_rounds)} → {', '.join(p_rounds)}")
                notes_en.append(f"Rounds: {', '.join(l_rounds)} → {', '.join(p_rounds)}")

        l_curves = _format_curve_map(la.get("curveTable") or la.get("curveValues"))
        p_curves = _format_curve_map(pa.get("curveTable") or pa.get("curveValues"))
        for row in sorted(set(l_curves) | set(p_curves)):
            if l_curves.get(row) != p_curves.get(row):
                lv, pv = l_curves.get(row), p_curves.get(row)
                d_val = _diff_numeric_or_series(lv, pv)
                diffs.append(DiffField(field=f"curve.{row}", label=row, before=_fmt_val(lv) if lv is not None else None, after=_fmt_val(pv) if pv is not None else None, direction=d_val))
                if lv is None:
                    notes_vi.append(f"Thêm giới hạn / thông số {row}: {_fmt_val(pv)}")
                    notes_en.append(f"Added {row}: {_fmt_val(pv)}")
                elif pv is None:
                    notes_vi.append(f"Xóa thông số {row}")
                    notes_en.append(f"Removed {row}")
                else:
                    notes_vi.append(f"{row}: {_fmt_val(lv)} → {_fmt_val(pv)}")
                    notes_en.append(f"{row}: {_fmt_val(lv)} → {_fmt_val(pv)}")

        l_tags = sorted(set(str(t) for t in (la.get("tags") or [])))
        p_tags = sorted(set(str(t) for t in (pa.get("tags") or [])))
        if l_tags != p_tags:
            added_tags = sorted(set(p_tags) - set(l_tags))
            removed_tags = sorted(set(l_tags) - set(p_tags))
            if added_tags:
                diffs.append(DiffField(field="tags", label="Quy tắc / Tag", before=None, after=", ".join(added_tags), direction="added"))
                notes_vi.append(f"Thêm quy tắc: {', '.join(added_tags)}")
                notes_en.append(f"Added tag: {', '.join(added_tags)}")
            if removed_tags:
                diffs.append(DiffField(field="tags", label="Quy tắc / Tag", before=", ".join(removed_tags), after=None, direction="removed"))
                notes_vi.append(f"Bỏ quy tắc: {', '.join(removed_tags)}")
                notes_en.append(f"Removed tag: {', '.join(removed_tags)}")

        l_desc_en = clean_tft_text(la.get("desc") or "", curve_table=la.get("curveTable"), curve_values=la.get("curveValues"))
        p_desc_en = clean_tft_text(pa.get("desc") or "", curve_table=pa.get("curveTable"), curve_values=pa.get("curveValues"))
        l_desc_vi = clean_tft_text(lvi.get("desc") or "", curve_table=lvi.get("curveTable") or la.get("curveTable"), curve_values=lvi.get("curveValues") or la.get("curveValues"))
        p_desc_vi = clean_tft_text(pvi.get("desc") or "", curve_table=pvi.get("curveTable") or pa.get("curveTable"), curve_values=pvi.get("curveValues") or pa.get("curveValues"))
        if (l_desc_en != p_desc_en or l_desc_vi != p_desc_vi) and not diffs:
            diffs.append(DiffField(field="desc", label="Mô tả lõi", before=l_desc_vi or l_desc_en, after=p_desc_vi or p_desc_en, direction="changed"))
            notes_vi.append("Cập nhật mô tả lõi công nghệ")
            notes_en.append("Augment tooltip updated")

        if diffs:
            name_en = cat_a.name_en if cat_a else str(pa.get("name") or aid)
            name_vi = cat_a.name_vi if cat_a else str(pvi.get("name") or name_en)
            augment_changes.append(
                ChangeEntry(
                    id=aid,
                    category="augments",
                    name=name_vi,
                    name_en=name_en,
                    name_vi=name_vi,
                    icon_url=icon,
                    online_icon_url=online,
                    change_type=_infer_change_type(diffs, notes_vi),
                    tier=str(pa.get("rarity") or (cat_a.tier if cat_a else "")) or None,
                    notes_vi=notes_vi,
                    notes_en=notes_en,
                    diffs=diffs,
                )
            )

    summary = {
        "champions": len(champ_changes),
        "traits": len(trait_changes),
        "items": len(item_changes),
        "artifacts": len(artifact_changes),
        "augments": len(augment_changes),
        "total": len(champ_changes) + len(trait_changes) + len(item_changes) + len(artifact_changes) + len(augment_changes),
    }

    return PbeDiffSection(
        live_version=live_version or live_catalog.live_version,
        pbe_version=pbe_version or live_catalog.pbe_version,
        live_release=live_release,
        pbe_release=pbe_release,
        summary=summary,
        champions=champ_changes,
        traits=trait_changes,
        items=item_changes,
        artifacts=artifact_changes,
        augments=augment_changes,
    )


def _merge_patch_notes_entries(
    vi_entries: list[tuple[str, str, dict[str, Any]]],
    en_entries: list[tuple[str, str, dict[str, Any]]],
    dd_diffs: dict[str, dict[str, ChangeEntry]],
) -> dict[str, list[ChangeEntry]]:
    """Merge VI Riot patch notes, EN Riot patch notes, and DDragon prev->latest diffs cleanly."""
    buckets: dict[str, dict[str, dict[str, Any]]] = {
        "champions": {},
        "traits": {},
        "items": {},
        "artifacts": {},
        "augments": {},
        "systems": {},
    }

    for entry_list in (vi_entries, en_entries):
        for cat, eid, rec in entry_list:
            bucket = buckets.setdefault(cat, {})
            existing = bucket.get(eid)
            if existing is None:
                bucket[eid] = {
                    "id": rec["id"],
                    "category": cat,
                    "name": rec["name"],
                    "name_en": rec["name_en"],
                    "name_vi": rec["name_vi"],
                    "icon_url": rec["icon_url"],
                    "online_icon_url": rec["online_icon_url"],
                    "cost": rec["cost"],
                    "tier": rec["tier"],
                    "notes_vi": list(rec["lines"]) if rec["lang"] == "vi" else [],
                    "notes_en": list(rec["lines"]) if rec["lang"] == "en" else [],
                    "hint": rec["hint"],
                }
            else:
                if rec["lang"] == "vi":
                    existing["notes_vi"].extend(x for x in rec["lines"] if x not in existing["notes_vi"])
                    if rec["name_vi"]:
                        existing["name_vi"] = rec["name_vi"]
                        existing["name"] = rec["name_vi"]
                else:
                    existing["notes_en"].extend(x for x in rec["lines"] if x not in existing["notes_en"])
                    if rec["name_en"]:
                        existing["name_en"] = rec["name_en"]
                        if not existing["name"]:
                            existing["name"] = rec["name_en"]
                if rec["hint"] and not existing["hint"]:
                    existing["hint"] = rec["hint"]

    final: dict[str, list[ChangeEntry]] = {k: [] for k in buckets}
    for cat, items_map in buckets.items():
        dd_cat_map = dd_diffs.get(cat, {})
        seen_ids: set[str] = set()

        for eid, rec in items_map.items():
            seen_ids.add(eid)
            primary_lines = rec["notes_vi"] or rec["notes_en"]
            diffs = _extract_diffs_from_lines(primary_lines)
            if not diffs and rec["notes_en"] and primary_lines is not rec["notes_en"]:
                diffs = _extract_diffs_from_lines(rec["notes_en"])

            # Enrich with DDragon diff if present and diffs are still empty
            dd_entry = dd_cat_map.get(eid)
            if dd_entry is not None and not diffs:
                diffs = list(dd_entry.diffs)

            change_type = _infer_change_type(diffs, rec["notes_vi"] + rec["notes_en"], hint=rec["hint"])
            if dd_entry is not None and dd_entry.change_type in ("added", "removed"):
                change_type = dd_entry.change_type

            final[cat].append(
                ChangeEntry(
                    id=rec["id"],
                    category=cat,  # type: ignore[arg-type]
                    name=rec["name"] or rec["name_vi"] or rec["name_en"] or eid,
                    name_en=rec["name_en"] or rec["name"],
                    name_vi=rec["name_vi"] or rec["name"],
                    icon_url=rec["icon_url"],
                    online_icon_url=rec["online_icon_url"],
                    change_type=change_type,
                    cost=rec["cost"],
                    tier=rec["tier"],
                    notes_vi=rec["notes_vi"],
                    notes_en=rec["notes_en"],
                    diffs=diffs,
                )
            )

        # Append DDragon-only entries (e.g. removed DA_Manager19_Emblem or stealth augment balance changes)
        for eid, dd_entry in dd_cat_map.items():
            if eid not in seen_ids:
                final[cat].append(dd_entry)

    # Stable ordering: champions by cost then name; others by change_type priority then name
    ct_order = {"added": 0, "removed": 1, "buffed": 2, "nerfed": 3, "adjusted": 4}
    final["champions"].sort(key=lambda e: (e.cost or 99, ct_order.get(e.change_type, 9), e.name))
    for cat in ("traits", "items", "artifacts", "augments", "systems"):
        final[cat].sort(key=lambda e: (ct_order.get(e.change_type, 9), e.name))

    return final


def get_pbe_changes_snapshot_path() -> Path:
    raw_dir = os.getenv("SNAPSHOT_DIR", "").strip()
    if raw_dir:
        base = Path(raw_dir)
        if not base.is_absolute():
            base = Path(__file__).resolve().parent.parent / base
        return base / "pbe_changes_set19.json"
    return Path(__file__).resolve().parent.parent / "data" / "snapshots" / "pbe_changes_set19.json"


async def build_pbe_changes(
    catalog: StaticCatalog | None = None,
    *,
    timeout_seconds: float = 25.0,
) -> PbeChangesResponse:
    """Build combined latest official Patch Notes + DDragon diff + Live-vs-PBE diff payload."""
    active_catalog = catalog or await get_static_catalog(force_refresh=False)
    headers = {"User-Agent": os.getenv("USER_AGENT", "TFT-Live-Guide/2.0 (+local-analytics)")}

    async with httpx.AsyncClient(
        timeout=timeout_seconds,
        headers=headers,
        follow_redirects=True,
        transport=make_async_transport(),
    ) as client:
        dd_latest = active_catalog.ddragon_version
        dd_prev = active_catalog.ddragon_prev_version
        if not dd_latest or not dd_prev:
            try:
                dd_latest, dd_prev = await discover_ddragon_versions(client=client, timeout_seconds=15.0)
            except Exception as exc:
                log.warning("DDragon version discovery failed during build_pbe_changes: %s", exc)

        async def _get_json(url: str) -> dict[str, Any]:
            r = await client.get(url)
            r.raise_for_status()
            return r.json()

        results = await asyncio.gather(
            _fetch_latest_riot_patch_page(client, "vi-vn"),
            _fetch_latest_riot_patch_page(client, "en-us"),
            _compute_ddragon_prev_to_latest_diff(client, dd_prev, dd_latest, active_catalog),
            _get_json(MT_LIVE_EN_URL),
            _get_json(MT_LIVE_VI_URL),
            _get_json(MT_PBE_EN_URL),
            _get_json(MT_PBE_VI_URL),
            return_exceptions=True,
        )

    vi_page = results[0] if not isinstance(results[0], Exception) else None
    en_page = results[1] if not isinstance(results[1], Exception) else None
    dd_diffs = results[2] if not isinstance(results[2], Exception) else {}

    if isinstance(results[0], Exception):
        log.warning("Riot VI patch notes scrape failed: %s", results[0])
    if isinstance(results[1], Exception):
        log.warning("Riot EN patch notes scrape failed: %s", results[1])

    vi_entries = _extract_entries_from_page(vi_page, active_catalog, "vi") if vi_page else []
    en_entries = _extract_entries_from_page(en_page, active_catalog, "en") if en_page else []
    merged_pn = _merge_patch_notes_entries(vi_entries, en_entries, dd_diffs)

    pn_summary = {
        "champions": len(merged_pn["champions"]),
        "traits": len(merged_pn["traits"]),
        "items": len(merged_pn["items"]),
        "artifacts": len(merged_pn["artifacts"]),
        "augments": len(merged_pn["augments"]),
        "systems": len(merged_pn["systems"]),
    }
    pn_summary["total"] = sum(pn_summary.values())

    pn_patch = (
        (vi_page or {}).get("patch")
        or (en_page or {}).get("patch")
        or active_catalog.patch
        or ""
    )
    patch_notes = PatchNotesSection(
        patch=pn_patch,
        title_vi=str((vi_page or {}).get("title") or f"Đấu Trường Chân Lý - Bản Cập Nhật {pn_patch}"),
        title_en=str((en_page or {}).get("title") or f"Teamfight Tactics patch {pn_patch}"),
        url_vi=str((vi_page or {}).get("url") or ""),
        url_en=str((en_page or {}).get("url") or ""),
        published_at=str((en_page or {}).get("published_at") or (vi_page or {}).get("published_at") or ""),
        ddragon_from=dd_prev,
        ddragon_to=dd_latest,
        summary=pn_summary,
        champions=merged_pn["champions"],
        traits=merged_pn["traits"],
        items=merged_pn["items"],
        artifacts=merged_pn["artifacts"],
        augments=merged_pn["augments"],
        systems=merged_pn["systems"],
    )

    # Live vs PBE automated diff
    if not any(isinstance(r, Exception) for r in results[3:7]):
        pbe_diff = _compute_live_vs_pbe_diff(
            results[3],  # type: ignore[arg-type]
            results[4],  # type: ignore[arg-type]
            results[5],  # type: ignore[arg-type]
            results[6],  # type: ignore[arg-type]
            active_catalog,
        )
    else:
        log.warning("Live-vs-PBE lookup fetch partially failed; returning empty pbe_diff")
        pbe_diff = PbeDiffSection(
            live_version=active_catalog.live_version,
            pbe_version=active_catalog.pbe_version,
            live_release=active_catalog.live_release,
            pbe_release=active_catalog.pbe_release,
            summary={"champions": 0, "traits": 0, "items": 0, "artifacts": 0, "augments": 0, "total": 0},
        )

    return PbeChangesResponse(
        set=TFT_SET,
        set_name=TFT_SET_NAME,
        live_patch=active_catalog.patch or pn_patch,
        live_version=pbe_diff.live_version or active_catalog.live_version,
        pbe_version=pbe_diff.pbe_version or active_catalog.pbe_version,
        ddragon_version=dd_latest,
        ddragon_prev_version=dd_prev,
        updated_at=_utc_now_iso(),
        patch_notes=patch_notes,
        pbe_diff=pbe_diff,
    )


def save_pbe_changes_snapshot(payload: PbeChangesResponse, path: Path | None = None) -> Path:
    target = path or get_pbe_changes_snapshot_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


def load_pbe_changes_snapshot(path: Path | None = None) -> PbeChangesResponse | None:
    target = path or get_pbe_changes_snapshot_path()
    if not target.is_file():
        return None
    try:
        return PbeChangesResponse.model_validate_json(target.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("failed to read PBE changes snapshot %s: %s", target, exc)
        return None


__all__ = [
    "build_pbe_changes",
    "get_pbe_changes_snapshot_path",
    "load_pbe_changes_snapshot",
    "save_pbe_changes_snapshot",
]
