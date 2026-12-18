"""Static catalog loader, dynamic version discovery, normalizer, and entity resolver for TFT Set 19."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import httpx

from .http_client import make_async_transport
from .schemas import (
    Augment,
    Champion,
    ChampionHeroAugment,
    ChampionSkill,
    CompTraitSummary,
    Item,
    Trait,
    TraitEffect,
    TraitMemberBonus,
)

log = logging.getLogger("tft.static_data")

ROOT = Path(__file__).resolve().parent.parent
TFT_SET = 19
TFT_SET_NAME = "Prismatic Tour"

DDRAGON_VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json"
DDRAGON_CDN_BASE = "https://ddragon.leagueoflegends.com/cdn"
METATFT_CDN_BASE = "https://cdn.metatft.com/file/metatft"

MT_LIVE_EN_URL = "https://data.metatft.com/lookups/TFTSet19_latest_en_us.json"
MT_LIVE_VI_URL = "https://data.metatft.com/lookups/TFTSet19_latest_vi_vn.json"
MT_PBE_EN_URL = "https://data.metatft.com/lookups/TFTSet19_pbe_en_us.json"
MT_PBE_VI_URL = "https://data.metatft.com/lookups/TFTSet19_pbe_vi_vn.json"

# Backward-compatible aliases
MT_EN_URL = MT_LIVE_EN_URL
MT_VI_URL = MT_LIVE_VI_URL

TRUSTED_ICON_PREFIXES: tuple[str, ...] = (
    "/static/assets/",
    "https://ddragon.leagueoflegends.com/",
    "https://cdn.metatft.com/",
)

# Riot's TFTSet19_latest trait JSON carries a sentinel minUnits=0 for Beach Pop;
# live Set 19 activates Beach Pop at 3 / 5 / 7 units.
TRAIT_BREAKPOINT_OVERRIDES: dict[str, list[int]] = {
    "DA_OceanSong19": [3, 5, 7],
}

# Legacy and cross-source aliases that cannot be matched by prefix stripping alone.
TRAIT_ALIASES: dict[str, str] = {
    "mosher": "DA_Mosher19",
    "slayer": "DA_Mosher19",
    "dote": "DA_Mosher19",
    "glitterbomb": "DA_GlitterBomb19",
    "hyperpop": "DA_GlitterBomb19",
    "demonvision": "DA_DemonVision19",
    "rock": "DA_DemonVision19",
    "heavenscale": "DA_Heavenscale19",
    "gufeng": "DA_Heavenscale19",
    "cophong": "DA_Heavenscale19",
    "oceansong": "DA_OceanSong19",
    "beachpop": "DA_OceanSong19",
    "popbaibien": "DA_OceanSong19",
    "virtuosos": "DA_Virtuosos19",
    "virtuoso": "DA_Virtuosos19",
    "classical": "DA_Virtuosos19",
    "codien": "DA_Virtuosos19",
    "ionicspark": "DA_IonicSpark19",
    "noset": "DA_IonicSpark19",
    "rnb": "DA_RnB19",
    "r&b": "DA_RnB19",
    "8bit": "DA_MissFortune19_UniqueTrait",
    "eightbit": "DA_MissFortune19_UniqueTrait",
}

ITEM_ALIASES: dict[str, str] = {
    "prodigyemblem": "TFT_Emblem_CHANGEME",
    "daprodigy19emblem": "TFT_Emblem_CHANGEME",
    "anthanđong": "TFT_Emblem_CHANGEME",
    "anthandong": "TFT_Emblem_CHANGEME",
    "hyperpopemblem": "DA_GlitterBomb19_Emblem",
    "daglitterbomb19emblem": "DA_GlitterBomb19_Emblem",
    "dahyperpop19emblem": "DA_GlitterBomb19_Emblem",
    "slayeremblem": "DA_Mosher19_Emblem",
    "damosher19emblem": "DA_Mosher19_Emblem",
    "daslayer19emblem": "DA_Mosher19_Emblem",
    "rockemblem": "DA_DemonVision19_Emblem",
    "dademonvision19emblem": "DA_DemonVision19_Emblem",
    "classicalemblem": "DA_Virtuosos19_Emblem",
    "davirtuosos19emblem": "DA_Virtuosos19_Emblem",
    "beachpopemblem": "DA_Oceansong19_Emblem",
    "daoceansong19emblem": "DA_Oceansong19_Emblem",
    "tftitemmadredsbloodrazor": "DA_GiantSlayer",
    "madredsbloodrazor": "DA_GiantSlayer",
    "tftitemguardianangel": "DA_EdgeOfNight",
    "guardianangel": "DA_EdgeOfNight",
    "tftitemfrozenheart": "DA_ProtectorsVow",
    "frozenheart": "DA_ProtectorsVow",
    "tftitemseraphsembrace": "DA_BlueBuff",
    "seraphsembrace": "DA_BlueBuff",
    "tftitemunstableconcoction": "DA_HandOfJustice",
    "unstableconcoction": "DA_HandOfJustice",
    "tftitemleviathan": "DA_NashorsTooth",
    "leviathan": "DA_NashorsTooth",
    "tftitemspectralgauntlet": "DA_Evenshroud",
    "spectralgauntlet": "DA_Evenshroud",
    "tftitempowergauntlet": "DA_StrikersFlail",
    "powergauntlet": "DA_StrikersFlail",
    "tftitemrunaanshurricane": "DA_KrakensFury",
    "runaanshurricane": "DA_KrakensFury",
    "tftitemredemption": "DA_SpiritVisage",
    "redemption": "DA_SpiritVisage",
    "tftitemchalice": "DA_ChaliceOfPower",
    "chalice": "DA_ChaliceOfPower",
    "tftitemzekesherald": "DA_ZekesHerald",
    "tftitemstatikkshiv": "DA_Artifact_StatikkShiv",
    "tftitemrapidfirecannon": "DA_Artifact_RapidFirecannon",
}

AUGMENT_ALIASES: dict[str, str] = {
    "bundleoshroomsgold": "DA_BundleOShrooms",
    "bundleoshroomssilver": "DA_BundleOShrooms",
    "bundleoshroomsii": "DA_BundleOShrooms",
    "bundleoshrooms": "DA_BundleOShrooms",
    "bonamii": "DA_BundleOShrooms",
    "bonam": "DA_BundleOShrooms",
    "critruneplus": "DA_CritQuintessence",
    "ngocchimangplus": "DA_CritQuintessence",
    "feelingluckyplus": "DA_FeelingLucky",
    "camthaymaymanplus": "DA_FeelingLucky",
    "gain21gold": "DA_GainGold",
    "gain28gold": "DA_GainGold",
    "knowledgedownloadii": "DA_GainGold",
    "taixuongtrithucii": "DA_GainGold",
}

ROLE_LABELS: dict[str, str] = {
    "DA_Role_MagicTank": "Magic Tank",
    "DA_Role_AttackTank": "Attack Tank",
    "DA_Role_MagicTank_Manaless": "Magic Tank",
    "DA_Role_AttackTank_Manaless": "Attack Tank",
    "DA_Role_MagicCaster": "Magic Caster",
    "DA_Role_AttackCaster": "Attack Caster",
    "DA_Role_AttackFighter": "Attack Fighter",
    "DA_Role_MagicFighter": "Magic Fighter",
    "DA_Role_AttackMarksman": "Attack Marksman",
    "DA_Role_MagicMarksman": "Magic Marksman",
    "DA_Role_AttackAssassin": "Attack Assassin",
    "DA_Role_MagicAssassin": "Magic Assassin",
    "DA_Role_MagicSpecialist": "Magic Specialist",
    "DA_Role_HybridSpecialist_Ammo": "Hybrid Specialist",
    "DA_Role_AttackSpecialist_Ammo": "Attack Specialist",
    "DA_Role_AttackSpecialist_Time": "Attack Specialist",
    "DA_MysticalInstrumentRole": "Mystical Instrument",
}

ROLE_LABELS_VI: dict[str, str] = {
    "Magic Tank": "Đỡ Đòn Phép",
    "Attack Tank": "Đỡ Đòn Vật Lý",
    "Magic Caster": "Pháp Sư Phép",
    "Attack Caster": "Thuật Sư Vật Lý",
    "Attack Fighter": "Đấu Sĩ Vật Lý",
    "Magic Fighter": "Đấu Sĩ Phép",
    "Attack Marksman": "Xạ Thủ Vật Lý",
    "Magic Marksman": "Xạ Thủ Phép",
    "Attack Assassin": "Sát Thủ Vật Lý",
    "Magic Assassin": "Sát Thủ Phép",
    "Magic Specialist": "Đặc Thù Phép",
    "Attack Specialist": "Đặc Thù Vật Lý",
    "Hybrid Specialist": "Đặc Thù Hỗn Hợp",
    "Mystical Instrument": "Nhạc Cụ Đặc Thù",
    "carry": "Chủ Lực",
}

# Authoritative Set 19 Hero Augment specs (live Patch 19.2 role transformations & carry BiS)
HERO_AUGMENT_SPECS: dict[str, dict[str, Any]] = {
    "DA_Annie19": {
        "augment_id": "DA_Annie19_HeroAugment",
        "role": "Magic Caster",
        "recommended_items": [
            "DA_BlueBuff",
            "DA_JeweledGauntlet",
            "DA_StrikersFlail",
            "DA_SpearOfShojin",
            "DA_RabadonsDeathcap",
            "DA_NashorsTooth",
        ],
        "recommended_artifacts": [
            "DA_Artifact_Dawncore",
            "DA_Artifact_LichBane",
            "DA_Artifact_EternalPact",
        ],
    },
    "DA_Elise19": {
        "augment_id": "DA_Elise19_HeroAugment",
        "role": "Magic Assassin",
        "recommended_items": [
            "DA_JeweledGauntlet",
            "DA_HandOfJustice",
            "DA_StrikersFlail",
            "DA_Bloodthirster",
            "DA_EdgeOfNight",
            "DA_RabadonsDeathcap",
        ],
        "recommended_artifacts": [
            "DA_Artifact_LichBane",
            "DA_Artifact_ZhonyasParadox",
            "DA_Artifact_SeekersArmguard",
        ],
    },
    "DA_Kennen19": {
        "augment_id": "DA_Kennen19_HeroAugment",
        "role": "Magic Assassin",
        "recommended_items": [
            "DA_JeweledGauntlet",
            "DA_HandOfJustice",
            "DA_GiantSlayer",
            "DA_Bloodthirster",
            "DA_HextechGunblade",
            "DA_TitansResolve",
        ],
        "recommended_artifacts": [
            "DA_Artifact_ZhonyasParadox",
            "DA_Artifact_LichBane",
            "DA_Artifact_SeekersArmguard",
        ],
    },
    "DA_Lillia19": {
        "augment_id": "DA_Lillia19_HeroAugment",
        "role": "Magic Fighter",
        "recommended_items": [
            "DA_ArchangelsStaff",
            "DA_HextechGunblade",
            "DA_TitansResolve",
            "DA_Bloodthirster",
            "DA_JeweledGauntlet",
            "DA_Crownguard",
        ],
        "recommended_artifacts": [
            "DA_Artifact_SeekersArmguard",
            "DA_Artifact_ZhonyasParadox",
            "DA_Artifact_BlightingJewel",
        ],
    },
    "DA_Olaf19": {
        "augment_id": "DA_Olaf19_HeroAugment",
        "role": "Attack Marksman",
        "recommended_items": [
            "DA_GuinsoosRageblade",
            "DA_InfinityEdge",
            "DA_KrakensFury",
            "DA_LastWhisper",
            "DA_RedBuff",
            "DA_GiantSlayer",
        ],
        "recommended_artifacts": [
            "DA_Artifact_RapidFireCannon",
            "DA_Artifact_NavoriFlickerblade",
            "DA_Artifact_WitsEnd",
        ],
    },
    "DA_Renekton19": {
        "augment_id": "DA_Renekton19_HeroAugment",
        "role": "Attack Fighter",
        "recommended_items": [
            "DA_HandOfJustice",
            "DA_InfinityEdge",
            "DA_SteraksGage",
            "DA_Bloodthirster",
            "DA_Deathblade",
            "DA_TitansResolve",
        ],
        "recommended_artifacts": [
            "DA_Artifact_DeathsDefiance",
            "DA_Artifact_SilvermereDawn",
            "DA_Artifact_InfinityForce",
        ],
    },
    "DA_Sett19": {
        "augment_id": "DA_Sett19_HeroAugment",
        "role": "Attack Fighter",
        "recommended_items": [
            "DA_HandOfJustice",
            "DA_InfinityEdge",
            "DA_StrikersFlail",
            "DA_Bloodthirster",
            "DA_SteraksGage",
            "DA_TitansResolve",
        ],
        "recommended_artifacts": [
            "DA_Artifact_DeathsDefiance",
            "DA_Artifact_SilvermereDawn",
            "DA_Artifact_TitanicHydra",
        ],
    },
}

# Canonical trait style codes: 0=inactive, 1=bronze, 2=silver, 3=gold, 4=prismatic, 5=unique.
# Canonical sort rank: Prismatic(4)->5 > Gold(3)->4 > Silver(2)->3 > Bronze(1)->2 > Unique(5)->1 > Inactive(0)->0.
TRAIT_STYLE_RANK: dict[int, int] = {
    4: 5,
    3: 4,
    2: 3,
    1: 2,
    5: 1,
    0: 0,
}

# Riot CommunityDragon / MetaTFT effects[].style -> canonical style code.
# CDragon Set 19 uses: 1=bronze, 2/3=silver, 4=gold, 5=prismatic/chromatic, 6=unique.
CDRAGON_STYLE_TO_CANONICAL: dict[int, int] = {
    1: 1,
    2: 2,
    3: 2,
    4: 3,
    5: 4,
    6: 5,
}

_VERSION_NUM_RE = re.compile(r"^\d+\.\d+\.\d+$")
_RELEASE_VER_RE = re.compile(r"(\d+\.\d+)(?:\.(\d+))?")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _web_dir(override: Path | None = None) -> Path:
    if override is not None:
        return override
    raw = os.getenv("WEB_DIR", "").strip()
    if raw:
        path = Path(raw)
        return path if path.is_absolute() else (ROOT / path)
    return ROOT / "web"


def get_snapshot_path(env: str = "live") -> Path:
    """Resolve the path to `data/snapshots/static_set19.json` (or PBE variant)."""
    filename = "static_set19_pbe.json" if env == "pbe" else "static_set19.json"
    raw_dir = os.getenv("SNAPSHOT_DIR", "").strip()
    if raw_dir:
        base = Path(raw_dir)
        if not base.is_absolute():
            base = ROOT / base
        return base / filename
    return ROOT / "data" / "snapshots" / filename


def safe_asset_id(raw_id: str) -> str:
    """Convert an entity ID into a deterministic filesystem/URL-safe token."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", raw_id.strip())


def parse_release_version(release: str | None) -> tuple[str, str]:
    """Parse MetaTFT `_metadata.release` (e.g. `rls-19.2.0.6144448...`) -> (`19.2.0`, `19.2`)."""
    if not release:
        return "", ""
    m = _RELEASE_VER_RE.search(str(release))
    if not m:
        return "", ""
    patch = m.group(1)
    micro = m.group(2)
    full_ver = f"{patch}.{micro}" if micro is not None else patch
    return full_ver, patch


def resolve_icon_url(
    kind: str,
    sid: str,
    online_url: str,
    *,
    web_dir: Path | None = None,
) -> str:
    """Prefer authentic local WebP when present on disk, otherwise return authentic online CDN URL."""
    wdir = _web_dir(web_dir)
    local_file = wdir / "static" / "assets" / kind / f"{sid}.webp"
    if local_file.is_file() and local_file.stat().st_size > 0:
        return f"/static/assets/{kind}/{sid}.webp"
    return online_url or f"/static/assets/{kind}/{sid}.webp"


def ddragon_img_url(dd_version: str, group: str, filename: str) -> str:
    """Construct a properly URL-encoded Riot Data Dragon CDN icon URL (`+` -> `%2B`)."""
    encoded = quote(filename, safe="")
    return f"{DDRAGON_CDN_BASE}/{dd_version}/img/{group}/{encoded}"


def strip_accents(text: str) -> str:
    """Normalize Vietnamese and Latin text to unaccented ASCII characters."""
    if not text:
        return ""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", replaced)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def norm_text(text: str) -> str:
    """Lowercase, unaccent, and collapse whitespace for fuzzy text matching."""
    cleaned = strip_accents(text).lower()
    return re.sub(r"\s+", " ", cleaned).strip()


def compact_key(text: str) -> str:
    """Alphanumeric-only unaccented lowercase key for exact/slug lookups."""
    return re.sub(r"[^a-z0-9]", "", strip_accents(text).lower())


def _normalize_team_planner_hex(raw: Any) -> str:
    """Normalize a Riot 12-bit Team Planner champion ID into 3 lowercase hex digits (e.g. '3e9')."""
    if raw is None or isinstance(raw, bool):
        return ""
    if isinstance(raw, int):
        return f"{raw:03x}" if 0 < raw <= 0xFFF else ""
    cleaned = str(raw).strip().lower()
    if cleaned.startswith("0x"):
        cleaned = cleaned[2:]
    if not cleaned or not re.fullmatch(r"[0-9a-f]{1,3}", cleaned):
        return ""
    val = int(cleaned, 16)
    return f"{val:03x}" if 0 < val <= 0xFFF else ""


def _format_number(value: float, fmt: str | None = None, precision: int | None = None) -> str:
    """Format a TFT numeric curve or attribute value according to template format."""
    fmt_low = (fmt or "").lower()
    if fmt_low in ("p", "percent"):
        num = value * 100.0
        suffix = "%"
    elif fmt_low in ("percentminusone", "minus1"):
        num = (value - 1.0) * 100.0
        suffix = "%"
    elif fmt_low == "invertedpercent":
        num = (1.0 - value) * 100.0
        suffix = "%"
    else:
        num = value
        suffix = ""

    if precision is not None:
        rounded = round(num, precision)
        text = f"{rounded:.{precision}f}" if precision > 0 else str(int(round(rounded)))
    else:
        rounded = round(num, 2)
        if abs(rounded - round(rounded)) < 1e-6:
            text = str(int(round(rounded)))
        else:
            text = f"{rounded:.2f}".rstrip("0").rstrip(".")
    return f"{text}{suffix}"


def _format_series(values: list[float], fmt: str | None = None, precision: int | None = None) -> str:
    """Format star-level values (1/2/3-star) concisely, collapsing constant series."""
    if not values:
        return ""
    trimmed = values[:3] if len(values) >= 3 else values
    rendered = [_format_number(float(v), fmt=fmt, precision=precision) for v in trimmed]
    if len(set(rendered)) == 1:
        return rendered[0]
    return "/".join(rendered)


def _lookup_curve_entries(
    curve_table: dict[str, Any] | None,
    curve_values: dict[str, Any] | None,
    row: str,
) -> list[Any] | None:
    """Look up a curve row preferring curveTable (exact then case-insensitive) before curveValues."""
    if not row:
        return None
    row_low = row.lower()
    for mapping in (curve_table, curve_values):
        if not isinstance(mapping, dict):
            continue
        exact = mapping.get(row)
        if isinstance(exact, list) and exact:
            return exact
        for key, val in mapping.items():
            if key.lower() == row_low and isinstance(val, list) and val:
                return val
    return None


def _parse_curve_knots(entries: list[Any] | None) -> list[tuple[float, float]]:
    """Parse [[x, y], ...] curve knot pairs sorted strictly by ascending x."""
    if not isinstance(entries, list) or not entries:
        return []
    by_x: dict[float, float] = {}
    for pair in entries:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            try:
                by_x[float(pair[0])] = float(pair[1])
            except (TypeError, ValueError):
                continue
    return sorted(by_x.items(), key=lambda item: item[0])


def _interp_curve_knots(knots: list[tuple[float, float]], target_x: float) -> float:
    """Evaluate a piecewise-linear curve at target_x, clamping outside endpoint knots."""
    if not knots:
        return 0.0
    if target_x <= knots[0][0]:
        return knots[0][1]
    if target_x >= knots[-1][0]:
        return knots[-1][1]
    for idx in range(len(knots) - 1):
        x0, y0 = knots[idx]
        x1, y1 = knots[idx + 1]
        if target_x == x0:
            return y0
        if target_x == x1:
            return y1
        if x0 < target_x < x1:
            return y0 + (y1 - y0) * ((target_x - x0) / (x1 - x0))
    return knots[-1][1]


def _extract_curve_series(
    curve_table: dict[str, Any] | None,
    curve_values: dict[str, Any] | None,
    row: str,
    column: int | None = None,
) -> list[float]:
    """Extract numeric values for `<TFTCurveTable row='...'/>` via piecewise-linear interpolation."""
    entries = _lookup_curve_entries(curve_table, curve_values, row)
    knots = _parse_curve_knots(entries)
    if not knots:
        return []

    if column is not None:
        return [_interp_curve_knots(knots, float(column))]

    max_x = knots[-1][0]
    if max_x <= 1.0:
        return [knots[-1][1]]
    return [_interp_curve_knots(knots, float(star)) for star in (1, 2, 3)]


def _extract_curve_stage_series(
    curve_table: dict[str, Any] | None,
    curve_values: dict[str, Any] | None,
    row: str,
) -> list[float]:
    """Extract ordered deduplicated stage-scaling knot values from a curve row."""
    entries = _lookup_curve_entries(curve_table, curve_values, row)
    knots = _parse_curve_knots(entries)
    if not knots:
        return []
    vals: list[float] = []
    for _, y in knots:
        if not vals or abs(vals[-1] - y) > 1e-9:
            vals.append(y)
    return vals


def _parse_attrs(tag: str) -> dict[str, str]:
    """Parse XML-like tag attributes."""
    return {m.group(1).lower(): m.group(2) for m in re.finditer(r'([A-Za-z0-9_]+)="([^"]*)"', tag)}


_CONDITIONAL_ACTIVE_HIDE_RE = re.compile(
    r'<TFTConditionalStyle\b[^>]*\bactiveStyle="hide"[^>]*>.*?</(?:TFTConditionalStyle)?>',
    flags=re.IGNORECASE | re.DOTALL,
)

_DEBUFF_KEYWORDS: tuple[str, ...] = (
    "Vết Thương Sâu",
    "Thiêu Đốt",
    "Cào Xé",
    "Phân Tách",
    "Tê Tái",
    "Làm Choáng",
    "Mê Hoặc",
    "Làm Chậm",
    "Hất Tung",
    "Suy Yếu",
    "Phá Năng Lượng",
    "Tổn Thương",
)

_DEBUFF_KW_RE = re.compile(
    r"(?<!\[kw\])(" + "|".join(re.escape(kw) for kw in _DEBUFF_KEYWORDS) + r")(?!\[/kw\])"
)

_PASSIVE_HEADER_RE = re.compile(r"(?:^|\n)\s*(?:Nội\s*[Tt]ại|Passive)\s*:\s*", flags=re.IGNORECASE)
_ACTIVE_HEADER_RE = re.compile(r"(?:^|\n)\s*(?:Kích\s*[Hh]oạt|Active)\s*:\s*", flags=re.IGNORECASE)

_RICH_TAG_PAIRS: tuple[tuple[str, str], ...] = (
    (r"(?:Keyword|keyword)", "kw"),
    (r"(?:colorPhysical|scaleAD|physicalDamage)", "ad"),
    (r"(?:colorMagic|scaleAP|magicDamage)", "ap"),
    (r"(?:colorTrue|trueDamage)", "true"),
    (r"(?:colorHealth|scaleHealth|healing)", "hp"),
    (r"shield", "shield"),
    (r"scaleArmor", "armor"),
    (r"scaleMR", "mr"),
    (r"scaleAS", "as"),
)


def _scale_numeric_series(
    values: list[float],
    fmt: str | None = None,
    precision: int | None = None,
) -> tuple[list[int | float], str]:
    """Convert raw star-level curve/attribute values into a 3-star numeric list and unit."""
    if not values:
        return [], ""
    fmt_low = (fmt or "").lower()
    if fmt_low in ("p", "percent"):
        unit = "%"
        converted = [float(v) * 100.0 for v in values]
    elif fmt_low in ("percentminusone", "minus1"):
        unit = "%"
        converted = [(float(v) - 1.0) * 100.0 for v in values]
    elif fmt_low == "invertedpercent":
        unit = "%"
        converted = [(1.0 - float(v)) * 100.0 for v in values]
    else:
        unit = ""
        converted = [float(v) for v in values]

    trimmed = converted[:3]
    while len(trimmed) < 3:
        trimmed.append(trimmed[-1])

    out: list[int | float] = []
    for num in trimmed:
        rounded = round(num, precision if precision is not None else 2)
        if abs(rounded - round(rounded)) < 1e-6:
            out.append(int(round(rounded)))
        else:
            out.append(round(rounded, 2))
    return out, unit


_NON_COMBAT_ROW_TOKENS: tuple[str, ...] = (
    "duration",
    "seconds",
    "timer",
    "interval",
    "cooldown",
    "delay",
    "radius",
    "hexrange",
    "numtargets",
    "numenemies",
    "numallies",
    "numcasts",
    "stacks",
)

_NON_COMBAT_TRAIL_RE = re.compile(
    r"^\s*(?:giây|second|s\b|ô\b|hex|kẻ địch|đồng đội|lần|mục tiêu)",
    flags=re.IGNORECASE,
)


def _classify_scaling_token(attrs: dict[str, str], trailing_text: str = "") -> str | None:
    """Map Riot TFTAttribute/TFTCurveTable metadata into a canonical semantic token."""
    attr_id = (attrs.get("attributeid") or "").lower()
    style = (attrs.get("style") or "").lower()
    icon = (attrs.get("icon") or "").lower()
    row = (attrs.get("row") or "").lower()
    # Restrict trailing context to the current clause so glossary/next sentences never bleed in
    clause = re.split(r"[\n.!?]", trailing_text[:48], maxsplit=1)[0]
    trail = clause.lower()

    if row and any(tok in row for tok in _NON_COMBAT_ROW_TOKENS):
        return None
    if _NON_COMBAT_TRAIL_RE.match(clause):
        return None

    if "shieldcalc" in attr_id or "shield" in row or "shield" in icon:
        return "shield"
    if "truedamage" in attr_id or style == "colortrue" or "truedamage" in row:
        return "true"
    if "physicaldamage" in attr_id or style == "colorphysical":
        return "ad"
    if "magicdamage" in attr_id or style == "colormagic":
        return "ap"
    if "healthcalc" in attr_id or style == "colorhealth":
        return "hp"
    if "attackspeedcalc" in attr_id or "icon.as" in icon or "attackspeed" in row or row.endswith("as"):
        return "as"
    if "armor" in attr_id or "icon.armor" in icon or "armor" in row:
        return "armor"
    if "magicresist" in attr_id or "icon.mr" in icon or "magicresist" in row or "mrshred" in row:
        return "mr"

    if "sát thương chuẩn" in trail or "true damage" in trail:
        return "true"
    if "sát thương vật lý" in trail or "physical damage" in trail:
        return "ad"
    if "sát thương phép" in trail or "magic damage" in trail:
        return "ap"
    if "lá chắn" in trail or "shield" in trail:
        return "shield"
    if "tốc độ đánh" in trail or "attack speed" in trail:
        return "as"
    if "kháng phép" in trail or "magic resist" in trail:
        return "mr"
    if "giáp" in trail or "armor" in trail:
        return "armor"
    if "máu" in trail or "health" in trail or "heal" in trail:
        return "hp"

    if "icon.health" in icon and ("heal" in row or "health" in row or "hp" in row):
        return "hp"
    if "icon.ad" in icon and "icon.ap" not in icon:
        return "ad"
    if "icon.ap" in icon and "icon.ad" not in icon and ("damage" in row or "dmg" in row):
        return "ap"
    if "heal" in row or "bonusmaxhealth" in row or "dragonhealth" in row or "enragehealth" in row:
        return "hp"
    if "enragead" in row or "bonusad" in row or "addamage" in row:
        return "ad"
    if "apdamage" in row or "spelldamage" in row:
        return "ap"
    return None


def _scaling_label_vi(tok_type: str, row_or_attr: str, trailing_text: str, occurrence_idx: int) -> str:
    """Produce a concise Vietnamese scaling row label."""
    trail = re.split(r"[\n.!?]", trailing_text[:48], maxsplit=1)[0].lower()
    row_low = row_or_attr.lower()
    suffix = " phụ" if occurrence_idx > 1 else ""
    if tok_type == "ad":
        return f"Sát thương vật lý{suffix}"
    if tok_type == "ap":
        return f"Sát thương phép{suffix}"
    if tok_type == "true":
        return f"Sát thương chuẩn{suffix}"
    if tok_type == "shield":
        return f"Lá chắn{suffix}"
    if tok_type == "hp":
        if "execute" in row_low:
            return f"Ngưỡng máu hành quyết{suffix}"
        if "threshold" in row_low:
            return f"Ngưỡng máu kích hoạt{suffix}"
        if "hút máu" in trail or "omnivamp" in row_low:
            return f"Hút máu toàn phần{suffix}"
        if "tối đa" in trail or "max" in row_low or "bonus" in row_low or "enrage" in row_low or "dragon" in row_low:
            return f"Máu cộng thêm{suffix}"
        return f"Hồi máu{suffix}"
    if tok_type == "armor":
        return f"Giáp{suffix}"
    if tok_type == "mr":
        return f"Kháng phép{suffix}"
    if tok_type == "as":
        return f"Tốc độ đánh{suffix}"
    if "durability" in row_low or "chống chịu" in trail:
        return "Chống chịu"
    if "stun" in row_low or "choáng" in trail:
        return "Thời gian choáng"
    if "omnivamp" in row_low or "hút máu" in trail:
        return "Hút máu toàn phần"
    return f"Chỉ số kỹ năng{suffix}"


def _split_passive_active(clean_desc: str) -> tuple[str, str]:
    """Extract optional Passive / Nội Tại and Active / Kích Hoạt bodies from plain ability text."""
    if not clean_desc:
        return "", ""
    p_match = _PASSIVE_HEADER_RE.search(clean_desc)
    a_match = _ACTIVE_HEADER_RE.search(clean_desc)
    if not p_match and not a_match:
        return "", ""

    passive = ""
    active = ""
    if p_match and a_match:
        if p_match.start() < a_match.start():
            passive = clean_desc[p_match.end() : a_match.start()].strip()
            active = clean_desc[a_match.end() :].strip()
        else:
            active = clean_desc[a_match.end() : p_match.start()].strip()
            passive = clean_desc[p_match.end() :].strip()
    elif p_match:
        passive = clean_desc[p_match.end() :].strip()
    elif a_match:
        active = clean_desc[a_match.end() :].strip()
    return passive, active


def _collapse_nested_rich_tokens(text: str) -> str:
    """Prevent accidental double-wrapped semantic bracket tokens such as [ad][ad]100[/ad][/ad]."""
    for tok in ("ad", "ap", "true", "hp", "shield", "armor", "mr", "as", "kw"):
        text = re.sub(rf"\[{tok}\]\s*\[{tok}\](.*?)\[/{tok}\]\s*\[/{tok}\]", rf"[{tok}]\1[/{tok}]", text)
    return text


def _wrap_untagged_keywords(text: str) -> str:
    """Wrap standard TFT debuff keywords in [kw]...[/kw] outside existing semantic tags."""
    if not text:
        return ""
    parts = re.split(r"(\[(?:ad|ap|true|hp|shield|armor|mr|as|kw)\].*?\[/(?:ad|ap|true|hp|shield|armor|mr|as|kw)\])", text)
    for idx in range(0, len(parts), 2):
        if parts[idx]:
            parts[idx] = _DEBUFF_KW_RE.sub(r"[kw]\1[/kw]", parts[idx])
    return "".join(parts)


_RIOT_SCALING_ICON_MAP: dict[str, str] = {
    "icon.ad": "ad",
    "icon.ap": "ap",
    "icon.health": "hp",
    "icon.hp": "hp",
    "icon.armor": "armor",
    "icon.mr": "mr",
    "icon.as": "as",
    "icon.shield": "shield",
    "icon.mana": "mana",
    "icon.manaregen": "manaregen",
    "icon.critchance": "crit",
    "icon.critdmg": "critdmg",
    "icon.omnivamp": "omnivamp",
    "icon.dura": "dura",
    "icon.dmgamp": "dmgamp",
    "icon.gold": "gold",
    "icon.range": "range",
}


def _extract_riot_scaling_icons(
    attrs: dict[str, str] | None,
    tok: str | None = None,
    row_or_attr: str = "",
    trailing_text: str = "",
) -> tuple[list[str], bool]:
    """Return (scaling_icon_keys, has_explicit_riot_icon_attr) from Riot TFTAttribute/TFTCurveTable tags."""
    explicit: list[str] = []
    raw_icon = (attrs or {}).get("icon") or ""
    if raw_icon:
        for chunk in re.split(r"[,;/\s]+", raw_icon):
            key = _RIOT_SCALING_ICON_MAP.get(chunk.strip().lower())
            if key and key not in explicit:
                explicit.append(key)
    if explicit:
        return explicit, True

    trail = re.split(r"[\n.!?]", trailing_text[:48], maxsplit=1)[0].lower()
    row_low = (row_or_attr or "").lower()
    inferred: list[str] = []
    if "hút máu" in trail or "omnivamp" in row_low:
        inferred.append("omnivamp")
    elif "chống chịu" in trail or "durability" in row_low:
        inferred.append("dura")
    elif "khuếch đại sát thương" in trail or "damageamp" in row_low or "dmgamp" in row_low:
        inferred.append("dmgamp")
    elif tok in ("ad", "ap", "hp", "shield", "armor", "mr", "as"):
        inferred.append(tok)
    return inferred, False


def parse_champion_skill_rich(
    raw: str | None,
    *,
    curve_table: dict[str, Any] | None = None,
    curve_values: dict[str, Any] | None = None,
    attr_values: dict[str, Any] | None = None,
) -> tuple[str, str, str, str, list[dict[str, Any]]]:
    """Parse raw CDragon/MetaTFT ability markup into (desc, desc_rich, passive, active, scalings)."""
    if not raw:
        return "", "", "", "", []

    source = raw.replace("\r\n", "\n").replace("\r", "\n")
    source = _CONDITIONAL_ACTIVE_HIDE_RE.sub("", source)

    scalings: list[dict[str, Any]] = []
    seen_scalings: set[tuple[str, tuple[int | float, ...], str]] = set()
    type_counts: dict[str, int] = {}

    def _record_scaling(
        tok: str | None,
        series: list[float],
        fmt: str | None,
        prec: int | None,
        row_or_attr: str,
        trailing: str,
        scaling_icons: list[str] | None = None,
    ) -> None:
        if not series or len(scalings) >= 6:
            return
        vals, unit = _scale_numeric_series(series, fmt=fmt, precision=prec)
        if not vals:
            return
        # Record if values vary by star tier OR carry an explicit combat semantic token
        varies = len(set(vals)) > 1
        if not varies and tok not in ("ad", "ap", "true", "hp", "shield", "armor", "mr", "as"):
            return
        if all(v == 0 for v in vals):
            return
        scaling_type = tok or "utility"
        sig = (scaling_type, tuple(vals), unit)
        if sig in seen_scalings:
            return
        seen_scalings.add(sig)
        type_counts[scaling_type] = type_counts.get(scaling_type, 0) + 1
        row_icons = list(scaling_icons or [])
        if scaling_type == "shield" and "shield" not in row_icons:
            row_icons = ["shield", *row_icons]
        scalings.append(
            {
                "label": _scaling_label_vi(scaling_type, row_or_attr, trailing, type_counts[scaling_type]),
                "type": scaling_type,
                "values": vals,
                "unit": unit,
                "icons": row_icons,
            }
        )

    def replace_tag_rich(match: re.Match[str]) -> str:
        tag_kind = match.group(1).lower()
        attrs = _parse_attrs(match.group(0))
        fmt = attrs.get("format")
        prec = int(attrs["precision"]) if attrs.get("precision", "").isdigit() else None
        trailing = source[match.end() : match.end() + 56]
        tok = _classify_scaling_token(attrs, trailing)

        if tag_kind == "tftcurvetable":
            row = attrs.get("row", "")
            col = int(attrs["column"]) if attrs.get("column", "").isdigit() else None
            series = _extract_curve_series(curve_table, curve_values, row, column=col)
            rendered = _format_series(series, fmt=fmt, precision=prec)
            if not rendered:
                return row
            sc_icons, has_explicit = _extract_riot_scaling_icons(attrs, tok, row, trailing)
            _record_scaling(tok, series, fmt, prec, row, trailing, sc_icons)
            icon_suffix = "".join(f"[ico:{k}]" for k in sc_icons) if has_explicit else ""
            return (f"[{tok}]{rendered}[/{tok}]{icon_suffix}" if tok else f"{rendered}{icon_suffix}")

        attr_id = attrs.get("attributeid", "")
        fallback_row = attrs.get("fallbackrow", "")
        vals: list[float] = []
        if attr_values and attr_id in attr_values and isinstance(attr_values[attr_id], list):
            vals = [float(v) for v in attr_values[attr_id]]
        elif fallback_row:
            vals = _extract_curve_series(curve_table, curve_values, fallback_row)

        rendered = _format_series(vals, fmt=fmt, precision=prec) if vals else "0"
        sc_icons, has_explicit = _extract_riot_scaling_icons(attrs, tok, attr_id or fallback_row, trailing)
        if vals:
            _record_scaling(tok, vals, fmt, prec, attr_id or fallback_row, trailing, sc_icons)
        icon_suffix = "".join(f"[ico:{k}]" for k in sc_icons) if (has_explicit and rendered != "0") else ""
        if tok and rendered != "0":
            return f"[{tok}]{rendered}[/{tok}]{icon_suffix}"
        return f"{rendered}{icon_suffix}"

    rich = re.sub(r"<(TFTCurveTable|TFTAttribute)\b[^>]*/?>", replace_tag_rich, source, flags=re.IGNORECASE)
    rich = re.sub(
        r"(?:<Rules>)?\s*(?:Current|Hiện tại):[^\n]*(?:</>|)",
        "",
        rich,
        flags=re.IGNORECASE,
    )
    for xml_pat, tok in _RICH_TAG_PAIRS:
        rich = re.sub(
            rf"<{xml_pat}\b[^>]*>([^<]+)</(?:{xml_pat})?>",
            rf"[{tok}]\1[/{tok}]",
            rich,
            flags=re.IGNORECASE,
        )
    rich = re.sub(r"<br\s*/?>", "\n", rich, flags=re.IGNORECASE)
    rich = re.sub(r"<[^>]+>", "", rich)
    rich = re.sub(r"%i:[^%\s]+%", "", rich)
    rich = _collapse_nested_rich_tokens(rich)
    rich = _wrap_untagged_keywords(rich)

    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in rich.split("\n")]
    collapsed: list[str] = []
    for line in lines:
        if line or (collapsed and collapsed[-1] != ""):
            collapsed.append(line)
    desc_rich = "\n".join(collapsed).strip()

    desc_plain = re.sub(r"\[ico:[a-z0-9_]+\]", "", desc_rich)
    desc_plain = re.sub(r"\[/?(?:ad|ap|true|hp|shield|armor|mr|as|kw)\]", "", desc_plain)
    passive, active = _split_passive_active(desc_plain)
    return desc_plain, desc_rich, passive, active, scalings


_PLAIN_SCALING_RE = re.compile(
    r"(?<![0-9A-Za-z/])(\d+(?:\.\d+)?)(%?)/(\d+(?:\.\d+)?)(%?)/(\d+(?:\.\d+)?)(%?)(?![0-9A-Za-z/])"
)


def enrich_champion_skill_from_plain(skill: ChampionSkill, role: str = "") -> ChampionSkill:
    """Populate desc_rich, passive, active, and scalings from plain skill.desc when cached offline."""
    desc = (skill.desc or "").strip()
    if not desc:
        return skill

    passive = skill.passive
    active = skill.active
    if not passive and not active:
        passive, active = _split_passive_active(desc)

    if skill.desc_rich and (skill.scalings or not _PLAIN_SCALING_RE.search(desc)):
        updated_scalings: list[dict[str, Any]] = []
        scalings_changed = False
        for sc in skill.scalings:
            if isinstance(sc, dict) and "icons" not in sc:
                inferred_icons, _ = _extract_riot_scaling_icons(
                    None,
                    str(sc.get("type") or ""),
                    str(sc.get("label") or ""),
                    str(sc.get("label") or ""),
                )
                updated_scalings.append({**sc, "icons": inferred_icons})
                scalings_changed = True
            else:
                updated_scalings.append(sc)
        if passive != skill.passive or active != skill.active or scalings_changed:
            return skill.model_copy(
                update={
                    "passive": passive,
                    "active": active,
                    "scalings": updated_scalings if scalings_changed else skill.scalings,
                }
            )
        return skill

    role_low = (role or "").lower()
    scalings: list[dict[str, Any]] = list(skill.scalings)
    seen_scalings: set[tuple[str, tuple[int | float, ...], str]] = {
        (str(s.get("type", "")), tuple(s.get("values") or ()), str(s.get("unit", "")))
        for s in scalings
        if isinstance(s, dict)
    }
    type_counts: dict[str, int] = {}

    def _infer_plain_tok(before: str, after: str) -> str:
        ctx_after = after[:42].lower()
        ctx_before = before[-28:].lower()
        if "sát thương chuẩn" in ctx_after or "true damage" in ctx_after:
            return "true"
        if "sát thương vật lý" in ctx_after or "physical damage" in ctx_after:
            return "ad"
        if "sát thương phép" in ctx_after or "magic damage" in ctx_after:
            return "ap"
        if "lá chắn" in ctx_after or "shield" in ctx_after or "lá chắn" in ctx_before:
            return "shield"
        if "hồi" in ctx_before or "máu" in ctx_after or "health" in ctx_after or "heal" in ctx_before:
            return "hp"
        if "tốc độ đánh" in ctx_after or "attack speed" in ctx_after:
            return "as"
        if "kháng phép" in ctx_after or "magic resist" in ctx_after:
            return "mr"
        if "giáp" in ctx_after or "armor" in ctx_after:
            return "armor"
        if "sát thương" in ctx_after or "damage" in ctx_after:
            return "ad" if "attack" in role_low else "ap"
        return "utility"

    def _replace_plain(match: re.Match[str]) -> str:
        raw_tok = match.group(0)
        before = desc[max(0, match.start() - 32) : match.start()]
        after = desc[match.end() : match.end() + 48]
        tok = _infer_plain_tok(before, after)
        unit = "%" if (match.group(2) or match.group(4) or match.group(6)) else ""
        nums: list[int | float] = []
        for idx in (1, 3, 5):
            val = float(match.group(idx))
            nums.append(int(val) if abs(val - round(val)) < 1e-6 else round(val, 2))
        sig = (tok, tuple(nums), unit)
        if sig not in seen_scalings and len(scalings) < 6:
            seen_scalings.add(sig)
            type_counts[tok] = type_counts.get(tok, 0) + 1
            inferred_icons, _ = _extract_riot_scaling_icons(None, tok, "", after)
            scalings.append(
                {
                    "label": _scaling_label_vi(tok, "", after, type_counts[tok]),
                    "type": tok,
                    "values": nums,
                    "unit": unit,
                    "icons": inferred_icons,
                }
            )
        if tok in ("ad", "ap", "true", "hp", "shield", "armor", "mr", "as"):
            return f"[{tok}]{raw_tok}[/{tok}]"
        return raw_tok

    desc_rich = skill.desc_rich
    if not desc_rich:
        desc_rich = _PLAIN_SCALING_RE.sub(_replace_plain, desc)
        desc_rich = _wrap_untagged_keywords(desc_rich)
    elif not scalings:
        _PLAIN_SCALING_RE.sub(_replace_plain, desc)

    return skill.model_copy(
        update={
            "desc_rich": desc_rich,
            "passive": passive,
            "active": active,
            "scalings": scalings,
        }
    )


_ICON_LABELS_VI: dict[str, str] = {
    "icon.ad": "SMCK",
    "icon.ap": "SMPT",
    "icon.as": "Tốc Độ Đánh",
    "icon.health": "Máu",
    "icon.armor": "Giáp",
    "icon.mr": "Kháng Phép",
    "icon.critchance": "Tỉ Lệ Chí Mạng",
    "icon.critdmg": "Sát Thương Chí Mạng",
    "icon.manaregen": "Hồi Năng Lượng",
    "icon.mana": "Hồi Năng Lượng",
    "icon.omnivamp": "Hút Máu Toàn Phần",
    "icon.damageamp": "Khuếch Đại Sát Thương",
    "icon.dura": "Chống Chịu",
    "icon.star": "★",
    "icon.coin": "vàng",
}

_ICON_LABELS_EN: dict[str, str] = {
    "icon.ad": "AD",
    "icon.ap": "AP",
    "icon.as": "Attack Speed",
    "icon.health": "Health",
    "icon.armor": "Armor",
    "icon.mr": "Magic Resist",
    "icon.critchance": "Crit Chance",
    "icon.critdmg": "Crit Damage",
    "icon.manaregen": "Mana Regen",
    "icon.mana": "Mana Regen",
    "icon.omnivamp": "Omnivamp",
    "icon.damageamp": "Damage Amp",
    "icon.dura": "Durability",
    "icon.star": "★",
    "icon.coin": "gold",
}

_ICON_DUP_TAIL_RE: dict[str, re.Pattern[str]] = {
    "icon.ad": re.compile(r"^\s*(?:SMCK|Sức Mạnh Công Kích|AD|Attack Damage)\b", flags=re.IGNORECASE),
    "icon.ap": re.compile(r"^\s*(?:SMPT|Sức Mạnh Phép Thuật|AP|Ability Power)\b", flags=re.IGNORECASE),
    "icon.as": re.compile(r"^\s*(?:Tốc Độ Đánh|TĐĐ|Attack Speed)\b", flags=re.IGNORECASE),
    "icon.health": re.compile(r"^\s*(?:Máu|Health)\b", flags=re.IGNORECASE),
    "icon.armor": re.compile(r"^\s*(?:Giáp|Armor)\b", flags=re.IGNORECASE),
    "icon.mr": re.compile(r"^\s*(?:Kháng Phép|Magic Resist)\b", flags=re.IGNORECASE),
    "icon.critchance": re.compile(r"^\s*(?:Tỉ Lệ Chí Mạng|Tỷ Lệ Chí Mạng|Crit(?:ical Strike)? Chance)\b", flags=re.IGNORECASE),
    "icon.critdmg": re.compile(r"^\s*(?:Sát Thương Chí Mạng|Crit(?:ical Strike)? Damage)\b", flags=re.IGNORECASE),
    "icon.manaregen": re.compile(r"^\s*(?:Hồi (?:Phục )?Năng Lượng|Năng Lượng|Mana(?: Regen)?)\b", flags=re.IGNORECASE),
    "icon.mana": re.compile(r"^\s*(?:Hồi (?:Phục )?Năng Lượng|Năng Lượng|Mana(?: Regen)?)\b", flags=re.IGNORECASE),
    "icon.omnivamp": re.compile(r"^\s*(?:Hút Máu|Omnivamp)\b", flags=re.IGNORECASE),
    "icon.damageamp": re.compile(r"^\s*(?:Khuếch Đại Sát Thương|Damage Amp)\b", flags=re.IGNORECASE),
    "icon.dura": re.compile(r"^\s*(?:Chống Chịu|Durability)\b", flags=re.IGNORECASE),
    "icon.coin": re.compile(r"^\s*(?:\d+\s*)?(?:vàng|gold)\b", flags=re.IGNORECASE),
}

# Verified Set 19 item statLine icon -> (key, full VI label, short VI label, semantic token)
_ITEM_STAT_ICON_META: dict[str, tuple[str, str, str, str]] = {
    "icon.ad": ("ad", "SMCK", "SMCK", "ad"),
    "icon.ap": ("ap", "SMPT", "SMPT", "ap"),
    "icon.as": ("as", "Tốc Độ Đánh", "TĐĐ", "as"),
    "icon.health": ("hp", "Máu", "Máu", "hp"),
    "icon.armor": ("armor", "Giáp", "Giáp", "armor"),
    "icon.mr": ("mr", "Kháng Phép", "KP", "mr"),
    "icon.critchance": ("crit", "Tỉ Lệ Chí Mạng", "Chí Mạng", "crit"),
    "icon.manaregen": ("mana", "Hồi Năng Lượng", "Hồi Mana", "mana"),
    "icon.mana": ("mana", "Hồi Năng Lượng", "Hồi Mana", "mana"),
    "icon.omnivamp": ("omnivamp", "Hút Máu Toàn Phần", "Hút Máu", "hp"),
    "icon.damageamp": ("dmgamp", "Khuếch Đại Sát Thương", "KĐST", "stat"),
    "icon.dura": ("dura", "Chống Chịu", "Chống Chịu", "armor"),
}

# Stage-scaling Set 19 items whose runtime GenericCalc1 attribute has no static attr_values array
_ITEM_STAGE_SCALING_CURVE_FALLBACKS: dict[str, str] = {
    "DA_Artifact_LichBane": "ProcDamage",
    "DA_Artifact_WitsEnd": "OnHitDamage",
    "DA_Swiftstriker19_Emblem": "OnHitTrueDamage",
    "DA_Artifact_AegisOfDawn": "StageScalingMultiplier",
}

# Clean intro summaries for the 4 multi-tier Set 19 traits whose raw top-level desc is null
_TRAIT_INTRO_SUMMARIES: dict[str, tuple[str, str]] = {
    "DA_DemonVision19": (
        "Triệu hồi Thần Tượng Hỏa Ngục hỗ trợ chiến đấu và cường hóa sức mạnh theo các mốc Rock.",
        "Summon the Infernal Idol to fight alongside Rock champions, empowering it at higher tiers.",
    ),
    "DA_EDM19": (
        "Cường hóa toàn diện các Kỹ Năng của tướng EDM khi kích hoạt.",
        "Empowers EDM champions' Abilities when active.",
    ),
    "DA_Heartsteel19": (
        "Mỗi thành viên Heartsteel trao hiệu ứng thưởng riêng cho toàn đội; đạt mốc cao để chọn Bias và kích hoạt Kim Cương.",
        "Heartsteel members grant team-wide bonuses; reach higher tiers to choose Biases and unlock Prismatic.",
    ),
    "DA_RnB19": (
        "Giảm sát thương Kỹ Năng nhận vào cho toàn đội và liên kết linh hồn giữa Mel và Rell.",
        "Reduces incoming Ability damage for your team and soul-links your strongest Mel and Rell.",
    ),
}

_EMBLEM_TRAIT_OVERRIDES: dict[str, str] = {
    "da_oceansong19_emblem": "DA_OceanSong19",
    "da_illbeats19_emblem": "DA_Illbeats19",
    "tft_emblem_changeme": "DA_Prodigy19",
}

_UNIQUE_ITEM_RE = re.compile(
    r"duy\s+nhất|chỉ\s+1\s+mỗi\s+tướng|\bunique\b",
    flags=re.IGNORECASE,
)

_RUNTIME_INLINE_PARENS_RE = re.compile(
    r"\s*\(\s*(?:\{[^}]*XPGained\}[^)]*|<TFTAttribute\b[^>]*Stack[^>]*/?>\s*/[^)]+)\)",
    flags=re.IGNORECASE,
)

_RUNTIME_COUNTER_LINE_RE = re.compile(
    r"^[ \t]*(?:<[^>]+>[ \t]*)*(?:"
    r"(?:Điểm\s+)?Hiện\s*[Tt]ại"
    r"|Current(?:\s+Score|\s+Hats)?"
    r"|Tổng\s+Máu"
    r"|Total\s+Health"
    r"|Hợp\s+Đồng\s+Tiếp\s+Theo"
    r"|Next\s+Contract"
    r"|Điểm\s+Phấn\s+Khích\s+Đã\s+Tích[^\n:]*"
    r"|Hype\s+Stored[^\n:]*"
    r"|Số\s+Mũ\s+hiện\s+tại"
    r"|(?:Số\s+)?[Vv]àng\s+đã\s+(?:tạo\s+ra|thu\s+được)[^\n:]*"
    r"|Gold\s+(?:generated|collected)[^\n:]*"
    r"|Hồi\s+Máu\s+Đồng\s+Minh"
    r"|Ally\s+Healing"
    r")[ \t]*(?:</?[A-Za-z]*>[ \t]*)*:[^\n]*$",
    flags=re.IGNORECASE | re.MULTILINE,
)

_SAME_ICON_RANGE_FOLLOW_RE = re.compile(
    r'^\s*(?:-|–|to|đến)\s*<TFTCurveTable\b[^>]*\bicon="([^"]+)"',
    flags=re.IGNORECASE,
)

_SLASH_PERCENT_INHERIT_RE = re.compile(
    r'^(?:/(?:<TFT(?:Attribute|CurveTable)\b[^>]*/?>|\d+(?:\.\d+)?%?))*?/(?:<TFT(?:Attribute|CurveTable)\b[^>]*\bformat="(?:p|percent)"|\d+(?:\.\d+)?%)',
    flags=re.IGNORECASE,
)

_IMG_RUN_RE = re.compile(
    r'(?:<img\b[^>]*\bid="[^"]+"[^>]*/?>(?:\s*<img\b[^>]*\bid="[^"]+"[^>]*/?>)*)',
    flags=re.IGNORECASE,
)

_IMG_ID_RE = re.compile(r'\bid="([^"]+)"', flags=re.IGNORECASE)

_HIGH_SCORE_LIST_RE = re.compile(
    r"((?:Điểm Cao|High Scores):)\s*\n((?:\d{4,}(?:\n|$)){3,})",
    flags=re.IGNORECASE,
)


def _normalize_icon_keys(raw_icon: str) -> tuple[str, ...]:
    """Parse comma-separated Riot icon identifiers into lowercased canonical keys."""
    out: list[str] = []
    for part in str(raw_icon or "").split(","):
        key = part.strip().lower()
        if key and key not in out:
            out.append(key)
    return tuple(out)


def _format_icon_keys(icon_keys: tuple[str, ...], lang: Literal["vi", "en"] = "vi") -> str:
    """Map normalized Riot icon keys into a readable Vietnamese or English stat label."""
    table = _ICON_LABELS_EN if lang == "en" else _ICON_LABELS_VI
    labels: list[str] = []
    for key in icon_keys:
        lbl = table.get(key)
        if lbl and lbl not in labels:
            labels.append(lbl)
    if not labels:
        return ""
    if labels == ["★"]:
        return "★"
    return " & ".join(labels)


def _trailing_already_has_stat(icon_keys: tuple[str, ...], trailing_raw: str) -> bool:
    """Return True if the plain text immediately following an icon already names that stat."""
    plain_tail = re.sub(r"<[^>]+>", "", trailing_raw[:64])
    if not plain_tail:
        return False
    for key in icon_keys:
        pat = _ICON_DUP_TAIL_RE.get(key)
        if pat and pat.match(plain_tail):
            return True
    return False


def _format_thousands(num_text: str, lang: Literal["vi", "en"]) -> str:
    """Format large integer score thresholds cleanly (e.g. 50000 -> 50.000 in VI, 50,000 in EN)."""
    sep = "," if lang == "en" else "."
    try:
        return f"{int(num_text):,}".replace(",", sep)
    except ValueError:
        return num_text


def clean_tft_text(
    raw: str | None,
    *,
    curve_table: dict[str, Any] | None = None,
    curve_values: dict[str, Any] | None = None,
    attr_values: dict[str, Any] | None = None,
    default_column: int | None = None,
    lang: Literal["vi", "en"] = "vi",
    preserve_icons: bool = True,
    stage_scaling_row: str | None = None,
) -> str:
    """Resolve TFT curve/attribute/icon tags and strip Riot XML & runtime counters into readable text."""
    if not raw:
        return ""

    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = _CONDITIONAL_ACTIVE_HIDE_RE.sub("", text)
    text = _RUNTIME_INLINE_PARENS_RE.sub("", text)
    text = _RUNTIME_COUNTER_LINE_RE.sub("", text)
    text = re.sub(r"\{[^}]+\}", "", text)

    def replace_curve(match: re.Match[str]) -> str:
        attrs = _parse_attrs(match.group(0))
        row = attrs.get("row", "")
        fmt = attrs.get("format")
        col = int(attrs["column"]) if attrs.get("column", "").isdigit() else default_column
        prec = int(attrs["precision"]) if attrs.get("precision", "").isdigit() else None
        series = _extract_curve_series(curve_table, curve_values, row, column=col)
        if not series and attrs.get("fallbackrow"):
            series = _extract_curve_series(curve_table, curve_values, attrs["fallbackrow"], column=col)
        rendered = _format_series(series, fmt=fmt, precision=prec)
        if not rendered:
            return row

        icon_raw = attrs.get("icon", "")
        if preserve_icons and icon_raw:
            icon_keys = _normalize_icon_keys(icon_raw)
            trailing_raw = text[match.end() : match.end() + 180]
            range_match = _SAME_ICON_RANGE_FOLLOW_RE.match(trailing_raw)
            same_range_tail = bool(range_match and _normalize_icon_keys(range_match.group(1)) == icon_keys)
            if not same_range_tail and not _trailing_already_has_stat(icon_keys, trailing_raw):
                icon_label = _format_icon_keys(icon_keys, lang=lang)
                if icon_label == "★":
                    return f"{rendered}★"
                if icon_label:
                    return f"{rendered} {icon_label}"
        return rendered

    def replace_attr(match: re.Match[str]) -> str:
        attrs = _parse_attrs(match.group(0))
        attr_id = attrs.get("attributeid", "")
        fmt = attrs.get("format")
        prec = int(attrs["precision"]) if attrs.get("precision", "").isdigit() else None
        fallback_row = attrs.get("fallbackrow", "")
        trailing_raw = text[match.end() : match.end() + 180]

        if not fmt and _SLASH_PERCENT_INHERIT_RE.match(trailing_raw):
            fmt = "p"

        vals: list[float] = []
        if attr_values and attr_id:
            if attr_id in attr_values and isinstance(attr_values[attr_id], list):
                vals = [float(v) for v in attr_values[attr_id]]
            else:
                attr_low = attr_id.lower()
                for k, v in attr_values.items():
                    if k.lower() == attr_low and isinstance(v, list):
                        vals = [float(x) for x in v]
                        break
        if vals:
            rendered = _format_series(vals, fmt=fmt, precision=prec)
            if rendered:
                return rendered

        if fallback_row:
            series = _extract_curve_series(curve_table, curve_values, fallback_row, column=default_column)
            rendered = _format_series(series, fmt=fmt, precision=prec)
            if rendered:
                return rendered

        if stage_scaling_row:
            stage_vals = _extract_curve_stage_series(curve_table, curve_values, stage_scaling_row)
            if stage_vals:
                rendered_parts = [_format_number(float(v), fmt=fmt, precision=prec) for v in stage_vals]
                if len(set(rendered_parts)) == 1:
                    return rendered_parts[0]
                return "/".join(rendered_parts)

        return "0"

    text = re.sub(r"<TFTCurveTable\b[^>]*/?>", replace_curve, text, flags=re.IGNORECASE)
    text = re.sub(r"<TFTAttribute\b[^>]*/?>", replace_attr, text, flags=re.IGNORECASE)

    if preserve_icons:
        def replace_img_run(match: re.Match[str]) -> str:
            raw_ids = _IMG_ID_RE.findall(match.group(0))
            icon_keys = _normalize_icon_keys(",".join(raw_ids))
            if not icon_keys:
                return ""
            if icon_keys == ("icon.star",):
                return "★"
            trailing_raw = text[match.end() : match.end() + 72]
            plain_tail = re.sub(r"<[^>]+>", "", trailing_raw)
            # Suppress decorative leading stat icons before "+10% ..." on component items
            if re.match(r"^\s*\+", plain_tail):
                return ""
            if _trailing_already_has_stat(icon_keys, trailing_raw):
                return ""
            label = _format_icon_keys(icon_keys, lang=lang)
            if not label:
                return ""
            prev_char = text[match.start() - 1] if match.start() > 0 else ""
            needs_space = bool(prev_char and (prev_char.isalnum() or prev_char == "%"))
            return f" {label}" if needs_space else label

        text = _IMG_RUN_RE.sub(replace_img_run, text)

    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"%i:[^%\s]+%", "", text)
    # Fix missing spaces where Riot's raw template abuts a word and a percent number (e.g. "ít đi10%")
    text = re.sub(r"([A-Za-zÀ-ỹ])(\d+(?:[.,]\d+)?%)", r"\1 \2", text)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.split("\n")]
    collapsed: list[str] = []
    for line in lines:
        if line or (collapsed and collapsed[-1] != ""):
            collapsed.append(line)
    cleaned = "\n".join(collapsed).strip()

    def _compact_high_scores(m: re.Match[str]) -> str:
        nums = [ln.strip() for ln in m.group(2).splitlines() if ln.strip().isdigit()]
        formatted = " / ".join(_format_thousands(n, lang) for n in nums)
        return f"{m.group(1)} {formatted}"

    cleaned = _HIGH_SCORE_LIST_RE.sub(_compact_high_scores, cleaned)
    return cleaned.strip()


def parse_item_stats(
    stat_line: str | None,
    *,
    curve_table: dict[str, Any] | None = None,
    curve_values: dict[str, Any] | None = None,
    attr_values: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Parse Riot Set 19 item `statLine` XML tags into structured base stat dictionaries."""
    if not stat_line:
        return []

    stats: list[dict[str, Any]] = []
    for match in re.finditer(r"<(TFTCurveTable|TFTAttribute)\b[^>]*/?>", stat_line, flags=re.IGNORECASE):
        tag_kind = match.group(1).lower()
        attrs = _parse_attrs(match.group(0))
        icon_key = (attrs.get("icon") or "").strip().lower()
        meta = _ITEM_STAT_ICON_META.get(icon_key)
        if not meta:
            continue

        fmt = attrs.get("format")
        prec = int(attrs["precision"]) if attrs.get("precision", "").isdigit() else None
        raw_val: float | None = None

        if tag_kind == "tftcurvetable":
            row = attrs.get("row", "")
            col = int(attrs["column"]) if attrs.get("column", "").isdigit() else 1
            series = _extract_curve_series(curve_table, curve_values, row, column=col)
            if not series and attrs.get("fallbackrow"):
                series = _extract_curve_series(curve_table, curve_values, attrs["fallbackrow"], column=col)
            if series:
                raw_val = float(series[0])
        else:
            attr_id = attrs.get("attributeid", "")
            if attr_values and attr_id:
                arr = attr_values.get(attr_id)
                if arr is None:
                    low_id = attr_id.lower()
                    arr = next((v for k, v in attr_values.items() if k.lower() == low_id), None)
                if isinstance(arr, list) and arr:
                    raw_val = float(arr[0])
            if raw_val is None and attrs.get("fallbackrow"):
                series = _extract_curve_series(curve_table, curve_values, attrs["fallbackrow"], column=1)
                if series:
                    raw_val = float(series[0])

        if raw_val is None:
            continue

        formatted = _format_number(raw_val, fmt=fmt, precision=prec)
        if not formatted:
            continue
        signed = formatted if formatted.startswith(("+", "-")) else f"+{formatted}"
        key, label, short_label, token = meta
        stats.append(
            {
                "key": key,
                "label": label,
                "short": short_label,
                "value": signed,
                "token": token,
            }
        )
    return stats


def _detect_unique_item(desc_vi: str, desc_en: str = "") -> bool:
    """Detect whether an item is unique (1 per champion) from localized descriptions."""
    return bool(_UNIQUE_ITEM_RE.search(f"{desc_vi or ''}\n{desc_en or ''}"))


def _resolve_item_associated_traits(
    item_id: str,
    name_vi: str,
    name_en: str,
    category: str,
    raw_associated: list[Any] | None,
    traits: dict[str, Trait],
) -> list[str]:
    """Resolve canonical Set 19 trait ID(s) granted by an emblem or trait-linked item."""
    resolved: list[str] = []
    if raw_associated:
        for ref in raw_associated:
            s_ref = str(ref or "").strip()
            if s_ref in traits and s_ref not in resolved:
                resolved.append(s_ref)
    if resolved or category != "emblem":
        return resolved

    low_id = item_id.lower()
    if low_id in _EMBLEM_TRAIT_OVERRIDES:
        tid = _EMBLEM_TRAIT_OVERRIDES[low_id]
        if tid in traits:
            return [tid]

    by_low = {tid.lower(): tid for tid in traits}
    by_compact = {compact_key(tid): tid for tid in traits}
    for tid, tr in traits.items():
        for lbl in (tr.name_vi, tr.name_en, tr.name):
            if lbl:
                by_compact.setdefault(compact_key(lbl), tid)

    base_id = re.sub(r"_emblem$", "", low_id)
    if base_id in by_low:
        return [by_low[base_id]]
    c_base = compact_key(base_id)
    if c_base in by_compact:
        return [by_compact[c_base]]

    for raw_name in (name_vi, name_en):
        stripped = re.sub(r"^(?:ấn|an)\s+", "", raw_name.strip(), flags=re.IGNORECASE)
        stripped = re.sub(r"\s+emblem$", "", stripped, flags=re.IGNORECASE).strip()
        c_name = compact_key(stripped)
        if c_name in by_compact:
            return [by_compact[c_name]]
        if c_name in TRAIT_ALIASES and TRAIT_ALIASES[c_name] in traits:
            return [TRAIT_ALIASES[c_name]]

    return resolved


def _synthesize_oceansong_effects(
    curve_table: dict[str, Any] | None,
    curve_values: dict[str, Any] | None,
) -> list[TraitEffect]:
    """Synthesize real (3)/(5)/(7) Beach Pop breakpoint rows from Riot's live curveTable."""
    as_vals = [
        _format_series(_extract_curve_series(curve_table, curve_values, "AttackSpeed", column=col), fmt="percent")
        or default
        for col, default in ((1, "25%"), (2, "45%"), (3, "45%"))
    ]
    mana_vals = [
        _format_series(_extract_curve_series(curve_table, curve_values, "ManaRegen", column=col))
        or default
        for col, default in ((1, "5"), (2, "9"), (3, "9"))
    ]
    regen_sec = _format_series(_extract_curve_series(curve_table, curve_values, "RegenEveryXSeconds", column=1)) or "3"
    breeze_sec = _format_series(_extract_curve_series(curve_table, curve_values, "OceanBreezeAfterXSeconds", column=1)) or "10"
    breeze_hp = _format_series(_extract_curve_series(curve_table, curve_values, "OceanBreezeHealing", column=3), fmt="percent") or "20%"
    breeze_mana = _format_series(_extract_curve_series(curve_table, curve_values, "OceanBreezeMana", column=3)) or "30"

    specs: list[tuple[int, int | None, int, str, str]] = [
        (
            3,
            4,
            1,
            f"{as_vals[0]} Tốc Độ Đánh, hồi {mana_vals[0]} Năng Lượng mỗi {regen_sec} giây",
            f"{as_vals[0]} Attack Speed, restore {mana_vals[0]} Mana every {regen_sec} seconds",
        ),
        (
            5,
            6,
            2,
            f"{as_vals[1]} Tốc Độ Đánh, hồi {mana_vals[1]} Năng Lượng mỗi {regen_sec} giây",
            f"{as_vals[1]} Attack Speed, restore {mana_vals[1]} Mana every {regen_sec} seconds",
        ),
        (
            7,
            None,
            3,
            f"{as_vals[2]} Tốc Độ Đánh, hồi {mana_vals[2]} Năng Lượng mỗi {regen_sec} giây; sau {breeze_sec} giây, hồi {breeze_hp} Máu & {breeze_mana} Năng Lượng",
            f"{as_vals[2]} Attack Speed, restore {mana_vals[2]} Mana every {regen_sec} seconds; after {breeze_sec} seconds, restore {breeze_hp} Health & {breeze_mana} Mana",
        ),
    ]
    return [
        TraitEffect(
            min_units=min_u,
            max_units=max_u,
            style=style,
            label=str(min_u),
            desc_vi=d_vi,
            desc_en=d_en,
            desc_rich=format_augment_desc_rich(d_vi),
        )
        for min_u, max_u, style, d_vi, d_en in specs
    ]


_HEARTSTEEL_MEMBER_SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": "sett",
        "champion_id": "DA_Sett19",
        "label_vi": "Sett",
        "label_en": "Sett",
        "row": "SettHealth",
        "fmt": "",
        "default": "75",
        "stat_vi": "Máu",
        "stat_en": "Health",
        "stat_icons": ["hp"],
        "token": "hp",
    },
    {
        "key": "kayn",
        "champion_id": "DA_Kayn19",
        "label_vi": "Kayn",
        "label_en": "Kayn",
        "row": "KaynAD",
        "fmt": "percent",
        "default": "7%",
        "stat_vi": "SMCK",
        "stat_en": "AD",
        "stat_icons": ["ad"],
        "token": "ad",
    },
    {
        "key": "ezreal",
        "champion_id": "DA_Ezreal19",
        "label_vi": "Ezreal",
        "label_en": "Ezreal",
        "row": "EzrealCritChance",
        "fmt": "percent",
        "default": "10%",
        "stat_vi": "Tỉ Lệ Chí Mạng",
        "stat_en": "Crit Chance",
        "stat_icons": ["crit"],
        "token": "crit",
    },
    {
        "key": "ksante",
        "champion_id": "DA_KSante19",
        "label_vi": "K'Sante",
        "label_en": "K'Sante",
        "row": "KSanteArmorMR",
        "fmt": "",
        "default": "8",
        "stat_vi": "Giáp & Kháng Phép",
        "stat_en": "Armor & Magic Resist",
        "stat_icons": ["armor", "mr"],
        "token": "armor",
    },
    {
        "key": "alune",
        "champion_id": "DA_Alune19",
        "label_vi": "Alune",
        "label_en": "Alune",
        "row": "AluneAP",
        "fmt": "percent",
        "default": "7%",
        "stat_vi": "SMPT",
        "stat_en": "AP",
        "stat_icons": ["ap"],
        "token": "ap",
    },
    {
        "key": "yone",
        "champion_id": "DA_Yone19",
        "label_vi": "Yone",
        "label_en": "Yone",
        "row": "YoneOmnivamp",
        "fmt": "percent",
        "default": "5%",
        "stat_vi": "Hút Máu Toàn Phần",
        "stat_en": "Omnivamp",
        "stat_icons": ["omnivamp"],
        "token": "hp",
    },
    {
        "key": "aphelios",
        "champion_id": "DA_Aphelios19",
        "label_vi": "Aphelios",
        "label_en": "Aphelios",
        "row": "ApheliosAS",
        "fmt": "percent",
        "default": "6%",
        "stat_vi": "Tốc Độ Đánh",
        "stat_en": "Attack Speed",
        "stat_icons": ["as"],
        "token": "as",
    },
    {
        "key": "emblem",
        "item_id": "DA_Heartsteel19_Emblem",
        "label_vi": "Ấn Heartsteel",
        "label_en": "Heartsteel Emblem",
        "row": "EmblemDurability",
        "fmt": "percent",
        "default": "3%",
        "stat_vi": "Chống Chịu",
        "stat_en": "Durability",
        "stat_icons": ["dura"],
        "token": "stat",
    },
    {
        "key": "sona",
        "champion_id": "DA_Sona19",
        "label_vi": "Sona",
        "label_en": "Sona",
        "row": "SonaHealShieldPower",
        "fmt": "percent",
        "default": "5%",
        "stat_vi": "Hồi Máu & Lá Chắn",
        "stat_en": "Healing & Shielding",
        "stat_icons": ["shield"],
        "token": "shield",
    },
)


def build_heartsteel_member_bonuses(
    curve_table: dict[str, Any] | None,
    curve_values: dict[str, Any] | None,
) -> list[TraitMemberBonus]:
    """Parse per-member Heartsteel team stat buffs dynamically from CT_Heartsteel19."""
    bonuses: list[TraitMemberBonus] = []
    for spec in _HEARTSTEEL_MEMBER_SPECS:
        raw_val = (
            _format_series(
                _extract_curve_series(curve_table, curve_values, spec["row"], column=1),
                fmt=spec["fmt"],
            )
            or spec["default"]
        )
        signed = raw_val if raw_val.startswith(("+", "-")) else f"+{raw_val}"
        bonuses.append(
            TraitMemberBonus(
                key=spec["key"],
                champion_id=spec.get("champion_id"),
                item_id=spec.get("item_id"),
                label_vi=spec["label_vi"],
                label_en=spec["label_en"],
                value=signed,
                stat_vi=spec["stat_vi"],
                stat_en=spec["stat_en"],
                stat_icons=list(spec["stat_icons"]),
                token=spec["token"],
                desc_vi=f"{spec['label_vi']}: {signed} {spec['stat_vi']}",
                desc_en=f"{spec['label_en']}: {signed} {spec['stat_en']}",
            )
        )
    return bonuses


def format_heartsteel_member_summary(bonuses: list[TraitMemberBonus]) -> tuple[str, str]:
    """Build concise localized summary lines listing every Heartsteel member's team buff."""
    if not bonuses:
        return "", ""
    vi_parts = [f"{b.label_vi} ({b.value} {b.stat_vi})" for b in bonuses]
    en_parts = [f"{b.label_en} ({b.value} {b.stat_en})" for b in bonuses]
    return (
        f"Thưởng chỉ số từng thành viên cho toàn đội: {', '.join(vi_parts)}.",
        f"Per-member team bonuses: {', '.join(en_parts)}.",
    )


def _clean_effect_prefix(
    trait_id: str,
    min_u: int,
    raw_vi: str,
    clean_vi: str,
    clean_en: str,
) -> tuple[str, str, str]:
    """Extract clean tier badge label and strip redundant leading `(N)` / `N)` prefix from effect text."""
    # True Damage carries 2 alternating sides (A-Side: Win / B-Side: Lose) across 6 rows
    if trait_id == "DA_TrueDamage19":
        is_side_a = bool(
            re.search(r"Mặt\s*A|A-Side|SideB_|KNOW MY NAME", f"{raw_vi}\n{clean_vi}\n{clean_en}", flags=re.IGNORECASE)
        )
        side_vi = "Mặt A" if is_side_a else "Mặt B"
        label = f"{min_u} ({side_vi})"
        d_vi = re.sub(r"^Mặt\s+([AB])\s*:\s*([^\n]+)\n\s*\d+\)\s*", r"Mặt \1 (\2): ", clean_vi).strip()
        d_vi = re.sub(r"^\(?\d+★?\)?\s*", "", d_vi).strip()
        d_en = re.sub(r"^([AB])-Side\s*:\s*([^\n]+)\n\s*\d+\)\s*", r"\1-Side (\2): ", clean_en).strip()
        d_en = re.sub(r"^\(?\d+★?\)?\s*", "", d_en).strip()
        return label, d_vi, d_en

    is_star = bool(re.match(r"^\(\d+★\)\s*", clean_vi) or re.match(r"^\(\d+★\)\s*", clean_en))
    label = f"{min_u}★" if is_star else str(min_u)
    d_vi = re.sub(r"^(?:\(\d+★?\)|\d+\))\s*", "", clean_vi).strip()
    d_en = re.sub(r"^(?:\(\d+★?\)|\d+\))\s*", "", clean_en).strip()
    return label, d_vi, d_en


def build_trait_effects(
    trait_id: str,
    raw_effects_vi: list[dict[str, Any]] | None,
    raw_effects_en: list[dict[str, Any]] | None,
    *,
    curve_table_vi: dict[str, Any] | None = None,
    curve_values_vi: dict[str, Any] | None = None,
    attr_values_vi: dict[str, Any] | None = None,
    curve_table_en: dict[str, Any] | None = None,
    curve_values_en: dict[str, Any] | None = None,
    attr_values_en: dict[str, Any] | None = None,
    bp_styles: dict[str, int] | None = None,
) -> list[TraitEffect]:
    """Parse ordered per-breakpoint TraitEffect rows from MetaTFT Set 19 trait effects."""
    if trait_id == "DA_OceanSong19":
        return _synthesize_oceansong_effects(curve_table_vi or curve_table_en, curve_values_vi or curve_values_en)

    effs_vi = raw_effects_vi or []
    effs_en = raw_effects_en or []
    primary = effs_vi if effs_vi else effs_en
    styles_map = bp_styles or {}
    parsed: list[TraitEffect] = []

    for idx, eff in enumerate(primary):
        if not isinstance(eff, dict):
            continue
        eff_en = effs_en[idx] if idx < len(effs_en) and isinstance(effs_en[idx], dict) else eff
        try:
            min_u = int(eff.get("minUnits") or eff_en.get("minUnits") or 0)
        except (TypeError, ValueError):
            continue
        if min_u <= 0:
            continue

        raw_desc_vi = str(eff.get("desc") or "").strip()
        raw_desc_en = str(eff_en.get("desc") or "").strip()
        if "chuck it in" in raw_desc_vi.lower() or "chuck it in" in raw_desc_en.lower():
            continue
        if not raw_desc_vi and not raw_desc_en:
            continue

        clean_vi = clean_tft_text(
            raw_desc_vi or raw_desc_en,
            curve_table=curve_table_vi or curve_table_en,
            curve_values=curve_values_vi or curve_values_en,
            attr_values=attr_values_vi or attr_values_en,
            default_column=1,
            lang="vi",
        )
        clean_en = clean_tft_text(
            raw_desc_en or raw_desc_vi,
            curve_table=curve_table_en or curve_table_vi,
            curve_values=curve_values_en or curve_values_vi,
            attr_values=attr_values_en or attr_values_vi,
            default_column=1,
            lang="en",
        )
        if not clean_vi and not clean_en:
            continue

        label, desc_vi, desc_en = _clean_effect_prefix(trait_id, min_u, raw_desc_vi or raw_desc_en, clean_vi, clean_en)
        style = map_cdragon_trait_style(eff.get("style") if eff.get("style") is not None else eff_en.get("style"))
        if style <= 0:
            style = int(styles_map.get(str(min_u), 1))

        raw_max = eff.get("maxUnits") if eff.get("maxUnits") is not None else eff_en.get("maxUnits")
        max_units: int | None = None
        if isinstance(raw_max, (int, float)):
            max_int = int(raw_max)
            if min_u <= max_int < 200:
                max_units = max_int

        parsed.append(
            TraitEffect(
                min_units=min_u,
                max_units=max_units,
                style=style,
                label=label,
                desc_vi=desc_vi or desc_en,
                desc_en=desc_en or desc_vi,
                desc_rich=format_augment_desc_rich(desc_vi or desc_en),
            )
        )
    return parsed


_AUG_RICH_TAGS: tuple[str, ...] = (
    "gold",
    "ad",
    "ap",
    "hp",
    "shield",
    "armor",
    "mr",
    "as",
    "mana",
    "crit",
    "true",
    "kw",
    "stat",
)

_AUG_RICH_SPAN_RE = re.compile(
    r"\[(" + "|".join(_AUG_RICH_TAGS) + r")\][^\[]*?\[/\1\]"
)

_AUG_NUM_PAT = r"[+\-]?\d+(?:[.,]\d+)?%?(?:/\d+(?:[.,]\d+)?%?)*"

_AUG_RICH_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    # Compound AD + AP (e.g. "4% Sức Mạnh Công Kích và Sức Mạnh Phép Thuật", "30% SMCK & SMPT")
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:Sức Mạnh Công Kích|SMCK))(\s+(?:và|&)\s+)(Sức Mạnh Phép Thuật|SMPT)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[ad]\1[/ad]\2[ap]\3[/ap]",
    ),
    # Compound Armor + MR (e.g. "10 Giáp và Kháng Phép", "30 Giáp & Kháng Phép")
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*Giáp)(\s+(?:và|&)\s+)(Kháng Phép)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[armor]\1[/armor]\2[mr]\3[/mr]",
    ),
    # Gold / XP / Shop rerolls
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:vàng|XP|kinh nghiệm|lượt đổi(?:\s+(?:Cửa Hàng|miễn phí))?))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[gold]\1[/gold]",
    ),
    # Critical strike chance & damage
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:Tỉ Lệ Chí Mạng|Tỷ Lệ Chí Mạng|Sát Thương Chí Mạng))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[crit]\1[/crit]",
    ),
    (
        re.compile(
            r"(?<![A-Za-zÀ-ỹ])(Tỉ Lệ Chí Mạng|Tỷ Lệ Chí Mạng|Sát Thương Chí Mạng)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[crit]\1[/crit]",
    ),
    # True damage
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*Sát Thương Chuẩn)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[true]\1[/true]",
    ),
    (
        re.compile(
            r"(?<![A-Za-zÀ-ỹ])(Sát Thương Chuẩn)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[true]\1[/true]",
    ),
    # Attack damage / physical damage
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:Sức Mạnh Công Kích|SMCK|sát thương vật lý))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[ad]\1[/ad]",
    ),
    (
        re.compile(
            r"(?<![A-Za-zÀ-ỹ])(Sức Mạnh Công Kích|sát thương vật lý)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[ad]\1[/ad]",
    ),
    # Ability power / magic damage
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:Sức Mạnh Phép Thuật|SMPT|sát thương phép))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[ap]\1[/ap]",
    ),
    (
        re.compile(
            r"(?<![A-Za-zÀ-ỹ])(Sức Mạnh Phép Thuật|sát thương phép)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[ap]\1[/ap]",
    ),
    # Attack speed
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:Tốc Độ Đánh|TĐĐ))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[as]\1[/as]",
    ),
    (
        re.compile(
            r"(?<![A-Za-zÀ-ỹ])(Tốc Độ Đánh)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[as]\1[/as]",
    ),
    # Shield
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*Lá Chắn)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[shield]\1[/shield]",
    ),
    (
        re.compile(
            r"(?<![A-Za-zÀ-ỹ])(Lá Chắn)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[shield]\1[/shield]",
    ),
    # Health & Omnivamp (numeric prefix avoids matching item names like "Giáp Máu Warmog")
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:Máu tối đa|Máu đã mất|Máu cộng thêm|Máu|Hút Máu Toàn Phần))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[hp]\1[/hp]",
    ),
    (
        re.compile(
            r"(?<![A-Za-zÀ-ỹ])(Hút Máu Toàn Phần)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[hp]\1[/hp]",
    ),
    # Armor (negative lookahead avoids Vietnamese item names starting with "Giáp")
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*Giáp)(?!\s*(?:Máu|Tâm|Đại|Lưới|Tay|Vai|Gai))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[armor]\1[/armor]",
    ),
    # Magic Resist
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*Kháng Phép)(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[mr]\1[/mr]",
    ),
    # Standard TFT keywords (applied before mana so "Phá Năng Lượng" remains [kw])
    (
        re.compile(
            r"(?<![A-Za-zÀ-ỹ])(Chuẩn Xác|Vết Thương Sâu|Thiêu Đốt|Cào Xé|Phân Tách|Tê Tái|Làm Choáng|Mê Hoặc|Làm Chậm|Hất Tung|Suy Yếu|Phá Năng Lượng|Không Thể Cản Phá|Bất Tử)(?![A-Za-zÀ-ỹ])"
        ),
        r"[kw]\1[/kw]",
    ),
    # Mana & Mana Regen
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:Hồi Phục Năng Lượng|Hồi Năng Lượng|Năng Lượng tối đa|Năng Lượng))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[mana]\1[/mana]",
    ),
    # Range combat stats (e.g. "18% - 25% Chống Chịu")
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*[-–]\s*{_AUG_NUM_PAT}\s*(?:Chống Chịu|Khuếch Đại Sát Thương))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[stat]\1[/stat]",
    ),
    # Generic combat stats / durations / rounds / hexes
    (
        re.compile(
            rf"(?<![0-9A-Za-zÀ-ỹ])({_AUG_NUM_PAT}\s*(?:Khuếch Đại Sát Thương|Chống Chịu|giây|vòng đấu|vòng|giao tranh người chơi|ô|lần|cộng dồn|giai đoạn))(?![A-Za-zÀ-ỹ])",
            flags=re.IGNORECASE,
        ),
        r"[stat]\1[/stat]",
    ),
    # Standalone percentages (including slash-delimited star series like 70%/105%/500%)
    (
        re.compile(
            r"(?<![0-9A-Za-zÀ-ỹ/.])([+\-]?\d+(?:[.,]\d+)?(?:%?(?:/\d+(?:[.,]\d+)?%?)*)%)(?![0-9A-Za-zÀ-ỹ%/])"
        ),
        r"[stat]\1[/stat]",
    ),
)


def _apply_outside_aug_rich_tags(text: str, pattern: re.Pattern[str], repl: str) -> str:
    """Apply regex substitution strictly outside existing semantic bracket spans."""
    if not text:
        return ""
    out: list[str] = []
    pos = 0
    for match in _AUG_RICH_SPAN_RE.finditer(text):
        if match.start() > pos:
            out.append(pattern.sub(repl, text[pos : match.start()]))
        out.append(match.group(0))
        pos = match.end()
    if pos < len(text):
        out.append(pattern.sub(repl, text[pos:]))
    return "".join(out)


def format_augment_desc_rich(desc_vi: str) -> str:
    """Normalize NBSP/breaks and wrap Set 19 augment stat/gold/keyword phrases in safe semantic tokens."""
    if not desc_vi:
        return ""
    text = str(desc_vi).replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.split("\n")]
    collapsed: list[str] = []
    for line in lines:
        if line or (collapsed and collapsed[-1] != ""):
            collapsed.append(line)
    rich = "\n".join(collapsed).strip()
    if not rich:
        return ""
    for pattern, repl in _AUG_RICH_RULES:
        rich = _apply_outside_aug_rich_tags(rich, pattern, repl)
    return rich


def _format_role(raw_role: str | None) -> str:
    """Normalize Riot role identifier into a readable label."""
    if not raw_role:
        return "carry"
    if raw_role in ROLE_LABELS:
        return ROLE_LABELS[raw_role]
    cleaned = raw_role.removeprefix("DA_Role_")
    cleaned = re.sub(r"_(Manaless|Ammo|Time)$", "", cleaned)
    spaced = re.sub(r"(?<!^)(?<!\s)([A-Z])", r" \1", cleaned)
    spaced = re.sub(r"\s+", " ", spaced).strip()
    return spaced or "carry"


def format_role_vi(role: str | None) -> str:
    """Convert normalized or raw Riot TFT role into the official Vietnamese role label."""
    normalized = _format_role(role)
    if normalized in ROLE_LABELS_VI:
        return ROLE_LABELS_VI[normalized]
    low = normalized.lower()
    if "tank" in low:
        base = "Đỡ Đòn"
    elif "marksman" in low:
        base = "Xạ Thủ"
    elif "fighter" in low:
        base = "Đấu Sĩ"
    elif "assassin" in low:
        base = "Sát Thủ"
    elif "specialist" in low:
        base = "Đặc Thù"
    elif "caster" in low:
        base = "Pháp Sư" if "magic" in low else "Thuật Sư"
    else:
        return "Chủ Lực"
    if "hybrid" in low:
        return f"{base} Hỗn Hợp"
    if "attack" in low or "physical" in low:
        return f"{base} Vật Lý"
    if "magic" in low:
        return f"{base} Phép"
    return base


def derive_damage_type(
    role: str | None,
    raw_desc: str = "",
    clean_desc: str = "",
) -> Literal["physical", "magic", "hybrid", "true"]:
    """Determine champion primary damage profile (physical, magic, hybrid, or true)."""
    role_low = (role or "").lower()
    combined = f"{raw_desc}\n{clean_desc}".lower()
    body = re.sub(r"(?:<rules>.*?</(?:rules)?>|hiệu ứng bất lợi:[^\n]*)", "", combined, flags=re.DOTALL)

    has_p = bool(
        "physicaldamage" in body
        or "colorphysical" in body
        or "[ad]" in body
        or "sát thương vật lý" in body
        or "physical damage" in body
    )
    has_m = bool(
        "magicdamage" in body
        or "colormagic" in body
        or "[ap]" in body
        or "sát thương phép" in body
        or "magic damage" in body
    )
    has_t = bool(
        "truedamage" in body
        or "colortrue" in body
        or "[true]" in body
        or "sát thương chuẩn" in body
        or "true damage" in body
    )

    if "hybrid" in role_low:
        return "hybrid"
    if has_t and not has_p and not has_m:
        return "true"
    if has_p and has_m:
        return "hybrid"
    if "attack" in role_low or "physical" in role_low:
        return "physical"
    if "magic" in role_low:
        return "magic"
    if has_p and not has_m:
        return "physical"
    if has_m and not has_p:
        return "magic"
    return "magic"


def map_cdragon_trait_style(raw_style: Any) -> int:
    """Map Riot CDragon effects[].style (1,2,3,4,5,6) to canonical style code (0..5)."""
    try:
        val = int(raw_style)
    except (TypeError, ValueError):
        return 0
    return CDRAGON_STYLE_TO_CANONICAL.get(val, 0)


def infer_trait_breakpoint_styles(breakpoints: list[int], trait_id: str = "") -> dict[str, int]:
    """Infer canonical breakpoint_styles (0..5) when CDragon effects[].style metadata is absent."""
    bps = sorted({int(bp) for bp in breakpoints if isinstance(bp, int) and bp > 0})
    if not bps:
        return {}
    if len(bps) == 1:
        bp = bps[0]
        if bp == 1:
            return {"1": 5}
        return {str(bp): 3}
    if len(bps) == 2:
        return {str(bps[0]): 1, str(bps[1]): 3}
    if len(bps) == 3:
        return {str(bps[0]): 1, str(bps[1]): 2, str(bps[2]): 3}

    out: dict[str, int] = {}
    has_prismatic_top = bps[-1] >= 9 or (trait_id.lower().endswith("kda19") and bps[-1] >= 15)
    for idx, bp in enumerate(bps):
        if idx == 0:
            out[str(bp)] = 1
        elif idx == len(bps) - 1:
            out[str(bp)] = 4 if has_prismatic_top else 3
        elif has_prismatic_top and idx == len(bps) - 2:
            out[str(bp)] = 3
        else:
            out[str(bp)] = 2
    return out


def extract_trait_breakpoint_styles(
    effects: list[dict[str, Any]] | None,
    breakpoints: list[int],
    trait_id: str = "",
) -> tuple[dict[str, int], bool]:
    """Extract canonical breakpoint_styles and is_unique flag from CDragon trait effects."""
    styles: dict[str, int] = {}
    for eff in effects or []:
        if not isinstance(eff, dict):
            continue
        try:
            min_u = int(eff.get("minUnits") or 0)
        except (TypeError, ValueError):
            continue
        if min_u <= 0:
            continue
        mapped = map_cdragon_trait_style(eff.get("style"))
        if mapped <= 0:
            continue
        key = str(min_u)
        # When two effects share the same minUnits (e.g., Gold baseline + Prismatic quest at 7),
        # keep the baseline (smaller) positive style unless only Prismatic exists at that threshold.
        if key not in styles or mapped < styles[key]:
            styles[key] = mapped

    fallback = infer_trait_breakpoint_styles(breakpoints, trait_id=trait_id)
    for bp in breakpoints:
        key = str(bp)
        if key not in styles and key in fallback:
            styles[key] = fallback[key]

    ordered_styles = {str(bp): styles[str(bp)] for bp in sorted(breakpoints) if str(bp) in styles}
    for k, v in styles.items():
        if k not in ordered_styles:
            ordered_styles[k] = v

    is_unique = len(breakpoints) == 1 and breakpoints[0] == 1 and ordered_styles.get("1") == 5
    return ordered_styles, is_unique


def resolve_trait_style(
    trait: Trait | None,
    active_breakpoint: int | None,
    breakpoint_styles: dict[str, int] | None = None,
    breakpoints: list[int] | None = None,
) -> int:
    """Resolve canonical style code (0..5) for a trait at a given active breakpoint."""
    if active_breakpoint is None:
        return 0
    styles_map = breakpoint_styles or (trait.breakpoint_styles if trait is not None else None) or {}
    key = str(active_breakpoint)
    if key in styles_map:
        return int(styles_map[key])
    bps = breakpoints or (trait.breakpoints if trait is not None else [])
    inferred = infer_trait_breakpoint_styles(bps, trait_id=(trait.id if trait is not None else ""))
    if key in inferred:
        return int(inferred[key])
    if trait is not None and trait.is_unique:
        return 5
    return 1


def trait_summary_sort_key(summary: CompTraitSummary) -> tuple[int, int, int, float, str]:
    """Canonical MetaTFT/TFTAcademy trait sort key (active -> style_rank -> count -> progress -> name)."""
    is_active = summary.active_breakpoint is not None or summary.style > 0
    style_rank = TRAIT_STYLE_RANK.get(summary.style, 0) if is_active else 0
    if is_active:
        inactive_progress = 0.0
    else:
        min_bp = min((bp for bp in summary.breakpoints if bp > 0), default=1)
        inactive_progress = summary.count / max(1, min_bp)
    return (
        0 if is_active else 1,
        -style_rank,
        -summary.count,
        -inactive_progress,
        summary.name,
    )


def sort_trait_summaries(summaries: list[CompTraitSummary]) -> list[CompTraitSummary]:
    """Return trait summaries ordered by canonical MetaTFT/TFTAcademy sort priority."""
    return sorted(summaries, key=trait_summary_sort_key)


def enrich_champion_stats(stats: dict[str, Any] | None) -> dict[str, Any]:
    """Ensure champion stats dict carries AP, 1/2/3-star HP/AD, DPS, and DPS-by-star cleanly."""
    out: dict[str, Any] = dict(stats) if isinstance(stats, dict) else {}
    out.setdefault("ap", 100)

    hp_raw = out.get("hp")
    if isinstance(hp_raw, (int, float)) and hp_raw > 0:
        out["hp_by_star"] = [
            int(round(hp_raw)),
            int(round(hp_raw * 1.8)),
            int(round(hp_raw * 3.24)),
        ]

    ad_raw = out.get("damage")
    if isinstance(ad_raw, (int, float)) and ad_raw > 0:
        ad_by_star = [
            int(round(ad_raw)),
            int(round(ad_raw * 1.5)),
            int(round(ad_raw * 2.25)),
        ]
        out["ad_by_star"] = ad_by_star
        aspd_raw = out.get("attackSpeed")
        if isinstance(aspd_raw, (int, float)) and aspd_raw > 0:
            out["dps"] = round(float(ad_raw) * float(aspd_raw), 1)
            out["dps_by_star"] = [round(float(val) * float(aspd_raw), 1) for val in ad_by_star]
    return out


def _classify_item(item_id: str, name_en: str, tags: list[str], components: list[str]) -> str:
    """Classify an item into component, craftable, emblem, artifact, radiant, support, consumable, or special."""
    tag_set = set(tags)
    id_low = item_id.lower()
    name_low = name_en.lower()
    if "Component" in tag_set or "Item.Equippable.Item.Component" in tag_set or item_id.startswith("DA_Component_"):
        return "component"
    if "Emblem" in tag_set or "Item.Equippable.Item.Emblem" in tag_set or "emblem" in id_low or "emblem" in name_low:
        return "emblem"
    if (
        "Consumable" in tag_set
        or "Item.Equippable.Consumable" in tag_set
        or any("consumable" in t.lower() for t in tag_set)
        or "consumable" in id_low
        or item_id == "DA_Reforger"
        or "selector" in id_low
        or "contract" in id_low
        or (item_id.startswith("DA_IonicSpark19_") and "emblem" not in id_low and "quest" not in id_low)
    ):
        return "consumable"
    if "Radiant" in tag_set or "Item.Equippable.Item.Radiant" in tag_set or "radiant" in id_low:
        return "radiant"
    if "Artifact" in tag_set or "Item.Equippable.Item.Artifact" in tag_set or "artifact" in id_low:
        return "artifact"
    if "Item.Equippable.Item.Support" in tag_set:
        return "support"
    if "Item.Equippable.Item.Craftable" in tag_set or len(components) == 2 or "tactician" in id_low:
        return "craftable"
    return "special"


def _normalize_augments_dict(
    raw_augments: dict[str, Augment] | dict[str, str] | list[Augment] | list[dict[str, Any]],
    augment_en: dict[str, str] | None = None,
) -> dict[str, Augment]:
    """Normalize either structured Augment objects or legacy {id: name_vi} mappings."""
    en_map = augment_en or {}
    out: dict[str, Augment] = {}
    if isinstance(raw_augments, list):
        for entry in raw_augments:
            aug = entry if isinstance(entry, Augment) else Augment.model_validate(entry)
            out[aug.id] = aug
        return out

    for aid, val in (raw_augments or {}).items():
        if isinstance(val, Augment):
            out[aid] = val
        elif isinstance(val, dict):
            item = dict(val)
            item.setdefault("id", str(aid))
            out[str(aid)] = Augment.model_validate(item)
        else:
            name_vi = str(val or aid)
            name_en = str(en_map.get(str(aid)) or name_vi)
            sid = safe_asset_id(str(aid))
            out[str(aid)] = Augment(
                id=str(aid),
                name=name_vi,
                name_en=name_en,
                name_vi=name_vi,
                icon_url=f"/static/assets/augments/{sid}.webp",
                online_icon_url="",
            )
    return out


class StaticCatalog:
    """In-memory Set 19 catalog (Live or PBE) with fast resolution and trait calculation."""

    def __init__(
        self,
        champions: dict[str, Champion],
        traits: dict[str, Trait],
        items: dict[str, Item],
        augments: dict[str, Augment] | dict[str, str] | list[Augment],
        *,
        set_number: int = TFT_SET,
        set_name: str = TFT_SET_NAME,
        patch: str = "",
        updated_at: str = "",
        champion_aliases: dict[str, str] | None = None,
        augment_en: dict[str, str] | None = None,
        ddragon_version: str = "",
        ddragon_prev_version: str = "",
        live_version: str = "",
        live_release: str = "",
        pbe_version: str = "",
        pbe_release: str = "",
        live_etag: str = "",
        live_last_modified: str = "",
        pbe_etag: str = "",
        pbe_last_modified: str = "",
        synced_at: str = "",
        env: Literal["live", "pbe"] = "live",
    ) -> None:
        self.set = set_number
        self.set_name = set_name
        self.patch = patch
        self.updated_at = updated_at or _utc_now_iso()
        self.synced_at = synced_at or self.updated_at
        self.ddragon_version = ddragon_version
        self.ddragon_prev_version = ddragon_prev_version
        self.live_version = live_version
        self.live_release = live_release
        self.pbe_version = pbe_version
        self.pbe_release = pbe_release
        self.live_etag = live_etag
        self.live_last_modified = live_last_modified
        self.pbe_etag = pbe_etag
        self.pbe_last_modified = pbe_last_modified
        self.env: Literal["live", "pbe"] = env

        self.champions = champions
        self.traits = traits
        self.items = items
        self.augments: dict[str, Augment] = _normalize_augments_dict(augments, augment_en=augment_en)
        self._champion_aliases = champion_aliases or {}
        self._augment_en: dict[str, str] = {
            aid: (aug.name_en or aug.name)
            for aid, aug in self.augments.items()
        }

        self._champ_exact: dict[str, Champion] = {}
        self._champ_compact: dict[str, Champion] = {}
        self._champ_fallback: dict[str, Champion] = {}
        self._trait_exact: dict[str, Trait] = {}
        self._trait_compact: dict[str, Trait] = {}
        self._item_exact: dict[str, Item] = {}
        self._item_compact: dict[str, Item] = {}
        self._augment_exact: dict[str, Augment] = {}
        self._augment_compact: dict[str, Augment] = {}
        self._ensure_enriched_entities()
        self._build_indexes()

    def _ensure_enriched_entities(self) -> None:
        """Idempotently populate Wave 2 & Round 3 champion, trait, item & augment enrichments on cached catalogs."""
        for tid, trait in self.traits.items():
            if not trait.breakpoint_styles and trait.breakpoints:
                trait.breakpoint_styles = infer_trait_breakpoint_styles(trait.breakpoints, trait_id=tid)
            elif trait.breakpoint_styles:
                trait.breakpoint_styles = {str(k): int(v) for k, v in trait.breakpoint_styles.items()}
            if (
                not trait.is_unique
                and len(trait.breakpoints) == 1
                and trait.breakpoints[0] == 1
                and trait.breakpoint_styles.get("1") == 5
            ):
                trait.is_unique = True
            if "\xa0" in trait.description:
                trait.description = trait.description.replace("\xa0", " ")
            if "\xa0" in trait.description_vi:
                trait.description_vi = trait.description_vi.replace("\xa0", " ")
            if "\xa0" in trait.description_en:
                trait.description_en = trait.description_en.replace("\xa0", " ")
            if not trait.description_vi and tid in _TRAIT_INTRO_SUMMARIES:
                intro_vi, intro_en = _TRAIT_INTRO_SUMMARIES[tid]
                trait.description_vi = intro_vi
                trait.description = intro_vi
                if not trait.description_en:
                    trait.description_en = intro_en
            if tid == "DA_Heartsteel19":
                if not trait.member_bonuses:
                    trait.member_bonuses = build_heartsteel_member_bonuses(None, None)
                sum_vi, sum_en = format_heartsteel_member_summary(trait.member_bonuses)
                if sum_vi and "Sett (" not in (trait.description_vi or ""):
                    base_vi = (trait.description_vi or _TRAIT_INTRO_SUMMARIES["DA_Heartsteel19"][0]).strip()
                    trait.description_vi = f"{base_vi}\n{sum_vi}"
                    trait.description = trait.description_vi
                    trait.desc_rich = format_augment_desc_rich(trait.description_vi)
                if sum_en and "Sett (" not in (trait.description_en or ""):
                    base_en = (trait.description_en or _TRAIT_INTRO_SUMMARIES["DA_Heartsteel19"][1]).strip()
                    trait.description_en = f"{base_en}\n{sum_en}"
            raw_trait_desc = trait.description_vi or trait.description or trait.description_en
            if raw_trait_desc and (not trait.desc_rich or "\xa0" in trait.desc_rich):
                trait.desc_rich = format_augment_desc_rich(raw_trait_desc)
            for eff in trait.effects:
                if "\xa0" in eff.desc_vi:
                    eff.desc_vi = eff.desc_vi.replace("\xa0", " ")
                if "\xa0" in eff.desc_en:
                    eff.desc_en = eff.desc_en.replace("\xa0", " ")
                raw_eff = eff.desc_vi or eff.desc_en
                if raw_eff and (not eff.desc_rich or "\xa0" in eff.desc_rich):
                    eff.desc_rich = format_augment_desc_rich(raw_eff)

        for champ in self.champions.values():
            if not champ.role_vi:
                champ.role_vi = format_role_vi(champ.role)
            champ.skill = enrich_champion_skill_from_plain(champ.skill, role=champ.role)
            if "damage_type" not in champ.model_fields_set:
                champ.damage_type = derive_damage_type(
                    champ.role,
                    "",
                    champ.skill.desc_rich or champ.skill.desc,
                )
            champ.stats = enrich_champion_stats(champ.stats)
            if champ.hero_augment is not None:
                ha = champ.hero_augment
                if not ha.role_vi and ha.role:
                    ha.role_vi = format_role_vi(ha.role)
                ha.skill = enrich_champion_skill_from_plain(ha.skill, role=ha.role or champ.role)
                ha.stats = enrich_champion_stats(ha.stats or champ.stats)
                if (ha.desc_vi or ha.desc) and not ha.desc_rich:
                    ha.desc_rich = format_augment_desc_rich(ha.desc_vi or ha.desc)

        for iid, item in self.items.items():
            if "\xa0" in item.desc:
                item.desc = item.desc.replace("\xa0", " ")
            if "\xa0" in item.desc_vi:
                item.desc_vi = item.desc_vi.replace("\xa0", " ")
            if "\xa0" in item.desc_en:
                item.desc_en = item.desc_en.replace("\xa0", " ")
            if iid == "DA_RadiantLuckyItemChest" and item.category == "radiant":
                item.category = "consumable"
            if not item.is_unique and _detect_unique_item(item.desc_vi or item.desc, item.desc_en):
                item.is_unique = True
            if item.category == "emblem" and not item.associated_traits:
                item.associated_traits = _resolve_item_associated_traits(
                    iid,
                    item.name_vi or item.name,
                    item.name_en or item.name,
                    item.category,
                    None,
                    self.traits,
                )
            raw_item_desc = item.desc_vi or item.desc or item.desc_en
            if raw_item_desc and (not item.desc_rich or "\xa0" in item.desc_rich):
                item.desc_rich = format_augment_desc_rich(raw_item_desc)

        for aug in self.augments.values():
            if "\xa0" in aug.desc:
                aug.desc = aug.desc.replace("\xa0", " ")
            if "\xa0" in aug.desc_vi:
                aug.desc_vi = aug.desc_vi.replace("\xa0", " ")
            raw_desc = aug.desc_vi or aug.desc or aug.desc_en
            if raw_desc and (not aug.desc_rich or "\xa0" in aug.desc_rich):
                aug.desc_rich = format_augment_desc_rich(raw_desc)

    def _build_indexes(self) -> None:
        # 1. Champions
        for cid, champ in self.champions.items():
            self._champ_exact[cid] = champ
            self._champ_exact[cid.lower()] = champ
            self._champ_compact[compact_key(cid)] = champ

            for label in (champ.name, champ.name_en, champ.name_vi):
                if not label:
                    continue
                n_label = norm_text(label)
                c_label = compact_key(label)
                if n_label:
                    self._champ_exact.setdefault(n_label, champ)
                if c_label:
                    self._champ_compact.setdefault(c_label, champ)

        for alias, cid in self._champion_aliases.items():
            champ = self.champions.get(cid)
            if not champ:
                continue
            self._champ_exact.setdefault(alias.lower(), champ)
            self._champ_compact.setdefault(compact_key(alias), champ)

        for cid, champ in self.champions.items():
            stripped = re.sub(r"^(?:da_19_|da_|tft19_|tft_)", "", cid.lower())
            stripped = re.sub(r"(?:_?19)$", "", stripped)
            if stripped:
                self._champ_fallback.setdefault(stripped, champ)
                self._champ_fallback.setdefault(compact_key(stripped), champ)
            if cid == "DA_AkaliKDA19":
                for k in ("akalikda", "akali kda", "akali (k/da)", "akali"):
                    self._champ_fallback.setdefault(compact_key(k), champ)
            elif cid == "DA_Akali_TrueDamage19":
                for k in ("akalitruedamage", "akali true damage", "akalitd", "akali (true damage)"):
                    self._champ_compact[compact_key(k)] = champ
            elif cid == "DA_Seraphine19_Indie":
                for k in ("seraphine", "da_seraphine19", "da_19_seraphine"):
                    self._champ_fallback.setdefault(compact_key(k), champ)

        # 2. Traits
        for tid, trait in self.traits.items():
            self._trait_exact[tid] = trait
            self._trait_exact[tid.lower()] = trait
            self._trait_compact[compact_key(tid)] = trait

            for label in (trait.name, trait.name_en, trait.name_vi):
                if not label:
                    continue
                self._trait_exact.setdefault(norm_text(label), trait)
                self._trait_compact.setdefault(compact_key(label), trait)

            stripped = re.sub(r"^(?:da_19_|da_|tft19_|set19_)", "", tid.lower())
            stripped = re.sub(r"(?:_?19(?:_uniquetrait)?|_uniquetrait|trait)$", "", stripped)
            if stripped:
                self._trait_compact.setdefault(compact_key(stripped), trait)

        for alias, tid in TRAIT_ALIASES.items():
            trait = self.traits.get(tid)
            if trait:
                self._trait_compact[compact_key(alias)] = trait

        # 3. Items
        for iid, item in self.items.items():
            self._item_exact[iid] = item
            self._item_exact[iid.lower()] = item
            self._item_compact[compact_key(iid)] = item

            for label in (item.name, item.name_en, item.name_vi):
                if not label:
                    continue
                self._item_exact.setdefault(norm_text(label), item)
                self._item_compact.setdefault(compact_key(label), item)

            stripped = re.sub(r"^(?:da_component_|da_artifact_|da_|tft_item_|tft_)", "", iid.lower())
            if stripped:
                self._item_compact.setdefault(compact_key(stripped), item)

        for alias, iid in ITEM_ALIASES.items():
            item = self.items.get(iid)
            if item:
                self._item_compact[compact_key(alias)] = item

        # 4. Augments
        for aid, aug in self.augments.items():
            self._augment_exact[aid] = aug
            self._augment_exact[aid.lower()] = aug
            self._augment_compact[compact_key(aid)] = aug

            stripped = re.sub(r"^(?:da_19_|da_18_|da_|tft19_augment_|tft_augment_|tft_)", "", aid.lower())
            if stripped:
                self._augment_compact.setdefault(compact_key(stripped), aug)

            for label in (aug.name, aug.name_vi, aug.name_en, *aug.aliases):
                if not label:
                    continue
                n_label = norm_text(label)
                c_label = compact_key(label)
                if n_label:
                    self._augment_exact.setdefault(n_label, aug)
                if c_label:
                    self._augment_compact.setdefault(c_label, aug)

        for alias, aid in AUGMENT_ALIASES.items():
            aug = self.augments.get(aid)
            if aug:
                self._augment_compact[compact_key(alias)] = aug

    def refresh_local_icon_urls(self, web_dir: Path | None = None) -> None:
        """Re-check local WebP availability on disk so icon_url stays 100% accurate."""
        wdir = _web_dir(web_dir)
        for cid, champ in self.champions.items():
            sid = safe_asset_id(cid)
            champ.icon_url = resolve_icon_url("champions", sid, champ.online_icon_url, web_dir=wdir)
            if champ.skill.online_icon_url or (wdir / "static" / "assets" / "abilities" / f"{sid}.webp").is_file():
                champ.skill.icon_url = resolve_icon_url(
                    "abilities", sid, champ.skill.online_icon_url, web_dir=wdir
                )
            if champ.hero_augment is not None:
                ha = champ.hero_augment
                ha.icon_url = resolve_icon_url(
                    "augments", safe_asset_id(ha.augment_id), ha.online_icon_url, web_dir=wdir
                )
                hero_ab_sid = f"{sid}_HeroAugment"
                if (
                    ha.skill.online_icon_url
                    or (wdir / "static" / "assets" / "abilities" / f"{hero_ab_sid}.webp").is_file()
                ):
                    ha.skill.icon_url = resolve_icon_url(
                        "abilities", hero_ab_sid, ha.skill.online_icon_url, web_dir=wdir
                    )
        for tid, trait in self.traits.items():
            trait.icon_url = resolve_icon_url("traits", safe_asset_id(tid), trait.online_icon_url, web_dir=wdir)
        for iid, item in self.items.items():
            item.icon_url = resolve_icon_url("items", safe_asset_id(iid), item.online_icon_url, web_dir=wdir)
        for aid, aug in self.augments.items():
            aug.icon_url = resolve_icon_url("augments", safe_asset_id(aid), aug.online_icon_url, web_dir=wdir)

    def resolve_champion(self, ref: str) -> Champion | None:
        """Resolve a champion by canonical ID, legacy/short ID, EN/VI name, unaccented VI, or slug."""
        if not ref or not isinstance(ref, str):
            return None
        raw = ref.strip()
        if not raw:
            return None

        if raw in self._champ_exact:
            return self._champ_exact[raw]
        low = raw.lower()
        if low in self._champ_exact:
            return self._champ_exact[low]

        n_key = norm_text(raw)
        if n_key in self._champ_exact:
            return self._champ_exact[n_key]

        c_key = compact_key(raw)
        if c_key in self._champ_compact:
            return self._champ_compact[c_key]
        if c_key in self._champ_fallback:
            return self._champ_fallback[c_key]

        dyn = re.sub(r"^(?:da19|da|tft19|tft|set19)", "", c_key)
        dyn = re.sub(r"19$", "", dyn)
        if dyn:
            if dyn in self._champ_compact:
                return self._champ_compact[dyn]
            if dyn in self._champ_fallback:
                return self._champ_fallback[dyn]
        return None

    def resolve_trait(self, ref: str) -> Trait | None:
        """Resolve a trait by canonical ID, short ID, EN/VI name, unaccented VI, or alias."""
        if not ref or not isinstance(ref, str):
            return None
        raw = ref.strip()
        if not raw:
            return None

        if raw in self._trait_exact:
            return self._trait_exact[raw]
        low = raw.lower()
        if low in self._trait_exact:
            return self._trait_exact[low]

        n_key = norm_text(raw)
        if n_key in self._trait_exact:
            return self._trait_exact[n_key]

        c_key = compact_key(raw)
        if c_key in self._trait_compact:
            return self._trait_compact[c_key]

        dyn = re.sub(r"^(?:da19|da|tft19|set19)", "", c_key)
        dyn = re.sub(r"(?:19uniquetrait|uniquetrait|trait|19)$", "", dyn)
        if dyn and dyn in self._trait_compact:
            return self._trait_compact[dyn]
        return None

    def resolve_item(self, ref: str) -> Item | None:
        """Resolve an item by canonical ID, TFT_Item_* ID, EN/VI name, unaccented VI, or slug."""
        if not ref or not isinstance(ref, str):
            return None
        raw = ref.strip()
        if not raw:
            return None

        if raw in self._item_exact:
            return self._item_exact[raw]
        low = raw.lower()
        if low in self._item_exact:
            return self._item_exact[low]

        n_key = norm_text(raw)
        if n_key in self._item_exact:
            return self._item_exact[n_key]

        c_key = compact_key(raw)
        if c_key in self._item_compact:
            return self._item_compact[c_key]

        dyn = re.sub(r"^(?:dacomponent|daartifact|da|tftitem|tft)", "", c_key)
        if dyn and dyn in self._item_compact:
            return self._item_compact[dyn]
        return None

    def resolve_augment_obj(self, ref: str) -> Augment | None:
        """Resolve an augment by canonical ID, EN/VI name, alias, or stripped ID."""
        if not ref or not isinstance(ref, str):
            return None
        raw = ref.strip()
        if not raw:
            return None

        if raw in self._augment_exact:
            return self._augment_exact[raw]
        low = raw.lower()
        if low in self._augment_exact:
            return self._augment_exact[low]

        n_key = norm_text(raw)
        if n_key in self._augment_exact:
            return self._augment_exact[n_key]

        c_key = compact_key(raw)
        if c_key in self._augment_compact:
            return self._augment_compact[c_key]

        # Handle trailing tier qualifier (e.g. "Bundle O Shrooms Gold" / "Silver" / "Prismatic")
        no_tier = re.sub(r"(?:gold|silver|prismatic)$", "", c_key)
        if no_tier and no_tier != c_key and no_tier in self._augment_compact:
            return self._augment_compact[no_tier]

        dyn = re.sub(r"^(?:da19|da18|da|tft19augment|tftaugment|tft)", "", c_key)
        if dyn and dyn in self._augment_compact:
            return self._augment_compact[dyn]

        return None

    def resolve_augment(self, ref: str) -> str:
        """Resolve an augment ID/name to its canonical localized display name, or clean input fallback."""
        if not ref or not isinstance(ref, str):
            return ""
        raw = ref.strip()
        if not raw:
            return ""

        aug = self.resolve_augment_obj(raw)
        if aug is not None:
            return aug.name

        if raw.startswith(("DA_", "TFT_")):
            cleaned = re.sub(r"^(?:DA_19_|DA_18_|DA_|TFT19_Augment_|TFT_Augment_|TFT_)", "", raw)
            return re.sub(r"(?<!^)([A-Z])", r" \1", cleaned).replace("_", " ").strip()
        return raw

    def build_team_planner_code(
        self,
        champion_ids: list[str],
        *,
        set_suffix: str | None = None,
    ) -> str:
        """Encode up to 10 Set 19 champions into Riot's official v2 Team Planner string (02 + 10x3hex + TFTSet19)."""
        slots: list[str] = []
        seen_hex: set[str] = set()
        for ref in champion_ids:
            champ = self.resolve_champion(ref)
            if not champ:
                continue
            code_hex = _normalize_team_planner_hex(champ.team_planner_code)
            if not code_hex or code_hex in seen_hex:
                continue
            seen_hex.add(code_hex)
            slots.append(code_hex)
            if len(slots) >= 10:
                break
        if not slots:
            return ""
        while len(slots) < 10:
            slots.append("000")
        suffix = set_suffix or f"TFTSet{self.set}"
        return f"02{''.join(slots)}{suffix}"

    def compute_traits(self, champion_ids: list[str]) -> list[CompTraitSummary]:
        """Compute active and partial traits from a list of champion IDs/references."""
        seen_ids: set[str] = set()
        counts: dict[str, int] = {}

        for ref in champion_ids:
            champ = self.resolve_champion(ref)
            if not champ or champ.id in seen_ids:
                continue
            seen_ids.add(champ.id)
            for tid in dict.fromkeys(champ.traits):
                if tid in self.traits:
                    counts[tid] = counts.get(tid, 0) + 1

        summaries: list[CompTraitSummary] = []
        for tid, count in counts.items():
            trait = self.traits[tid]
            reached = [bp for bp in trait.breakpoints if count >= bp]
            active_bp = reached[-1] if reached else None
            bp_styles = dict(trait.breakpoint_styles) if trait.breakpoint_styles else infer_trait_breakpoint_styles(
                trait.breakpoints, trait_id=tid
            )
            style = resolve_trait_style(trait, active_bp, breakpoint_styles=bp_styles, breakpoints=trait.breakpoints)
            summaries.append(
                CompTraitSummary(
                    id=tid,
                    name=trait.name,
                    count=count,
                    active_breakpoint=active_bp,
                    breakpoints=list(trait.breakpoints),
                    style=style,
                    breakpoint_styles=bp_styles,
                    icon_url=trait.icon_url,
                    online_icon_url=trait.online_icon_url,
                )
            )

        return sort_trait_summaries(summaries)

    def to_snapshot_dict(self) -> dict[str, Any]:
        """Serialize the static catalog into a JSON-safe snapshot dict."""
        return {
            "env": self.env,
            "set": self.set,
            "set_name": self.set_name,
            "patch": self.patch,
            "ddragon_version": self.ddragon_version,
            "ddragon_prev_version": self.ddragon_prev_version,
            "live_version": self.live_version,
            "live_release": self.live_release,
            "pbe_version": self.pbe_version,
            "pbe_release": self.pbe_release,
            "live_etag": self.live_etag,
            "live_last_modified": self.live_last_modified,
            "pbe_etag": self.pbe_etag,
            "pbe_last_modified": self.pbe_last_modified,
            "updated_at": self.updated_at,
            "synced_at": self.synced_at,
            "champions": [c.model_dump() for c in sorted(self.champions.values(), key=lambda x: (x.cost, x.name))],
            "traits": [t.model_dump() for t in sorted(self.traits.values(), key=lambda x: x.name)],
            "items": [i.model_dump() for i in sorted(self.items.values(), key=lambda x: (x.category, x.name))],
            "augments": [a.model_dump() for a in sorted(self.augments.values(), key=lambda x: x.name)],
            "augment_map": {aid: aug.name for aid, aug in sorted(self.augments.items())},
            "augment_en": dict(sorted(self._augment_en.items())),
            "champion_aliases": dict(sorted(self._champion_aliases.items())),
        }

    @classmethod
    def from_snapshot_dict(cls, payload: dict[str, Any]) -> StaticCatalog:
        """Hydrate a StaticCatalog from a serialized snapshot dict (supports legacy & enriched formats)."""
        champions = {c["id"]: Champion.model_validate(c) for c in payload.get("champions", [])}
        traits = {t["id"]: Trait.model_validate(t) for t in payload.get("traits", [])}
        items = {i["id"]: Item.model_validate(i) for i in payload.get("items", [])}
        raw_augments = payload.get("augments")
        augment_en = {str(k): str(v) for k, v in (payload.get("augment_en") or {}).items()}
        champion_aliases = {str(k): str(v) for k, v in (payload.get("champion_aliases") or {}).items()}
        env_raw = str(payload.get("env") or "live")
        env: Literal["live", "pbe"] = "pbe" if env_raw == "pbe" else "live"

        catalog = cls(
            champions=champions,
            traits=traits,
            items=items,
            augments=raw_augments if raw_augments is not None else {},
            set_number=int(payload.get("set", TFT_SET)),
            set_name=str(payload.get("set_name", TFT_SET_NAME)),
            patch=str(payload.get("patch") or ""),
            updated_at=str(payload.get("updated_at") or ""),
            synced_at=str(payload.get("synced_at") or payload.get("updated_at") or ""),
            champion_aliases=champion_aliases,
            augment_en=augment_en,
            ddragon_version=str(payload.get("ddragon_version") or ""),
            ddragon_prev_version=str(payload.get("ddragon_prev_version") or ""),
            live_version=str(payload.get("live_version") or ""),
            live_release=str(payload.get("live_release") or ""),
            pbe_version=str(payload.get("pbe_version") or ""),
            pbe_release=str(payload.get("pbe_release") or ""),
            live_etag=str(payload.get("live_etag") or ""),
            live_last_modified=str(payload.get("live_last_modified") or ""),
            pbe_etag=str(payload.get("pbe_etag") or ""),
            pbe_last_modified=str(payload.get("pbe_last_modified") or ""),
            env=env,
        )
        return catalog


async def discover_ddragon_versions(
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 15.0,
) -> tuple[str, str]:
    """Dynamically fetch latest and previous Riot Data Dragon versions (IPv4)."""
    override = os.getenv("TFT_DDRAGON_VERSION", "").strip()
    headers = {"User-Agent": os.getenv("USER_AGENT", "TFT-Live-Guide/2.0 (+local-analytics)")}

    async def _fetch(c: httpx.AsyncClient) -> list[str]:
        resp = await c.get(DDRAGON_VERSIONS_URL)
        resp.raise_for_status()
        raw = resp.json()
        if not isinstance(raw, list):
            raise ValueError("Unexpected DDragon versions.json payload")
        return [str(v) for v in raw if isinstance(v, str) and _VERSION_NUM_RE.match(v)]

    if client is not None:
        versions = await _fetch(client)
    else:
        async with httpx.AsyncClient(
            timeout=timeout_seconds,
            headers=headers,
            follow_redirects=True,
            transport=make_async_transport(),
        ) as own_client:
            versions = await _fetch(own_client)

    if not versions:
        raise RuntimeError("No valid numeric versions returned by Riot Data Dragon")

    if override:
        latest = override
        if override in versions:
            idx = versions.index(override)
            prev = versions[idx + 1] if idx + 1 < len(versions) else versions[-1]
        else:
            prev = versions[0]
        return latest, prev

    latest = versions[0]
    prev = versions[1] if len(versions) > 1 else versions[0]
    return latest, prev


async def check_upstream_version_fingerprint(
    timeout_seconds: float = 12.0,
) -> dict[str, str]:
    """Lightweight version probe: DDragon versions.json + HEAD ETags on MetaTFT live/PBE."""
    headers = {"User-Agent": os.getenv("USER_AGENT", "TFT-Live-Guide/2.0 (+local-analytics)")}
    async with httpx.AsyncClient(
        timeout=timeout_seconds,
        headers=headers,
        follow_redirects=True,
        transport=make_async_transport(),
    ) as client:
        dd_task = discover_ddragon_versions(client=client, timeout_seconds=timeout_seconds)
        live_head_task = client.head(MT_LIVE_EN_URL)
        pbe_head_task = client.head(MT_PBE_EN_URL)
        dd_res, live_head, pbe_head = await asyncio.gather(
            dd_task, live_head_task, pbe_head_task, return_exceptions=True
        )

    out: dict[str, str] = {
        "ddragon_version": "",
        "ddragon_prev_version": "",
        "live_etag": "",
        "live_last_modified": "",
        "pbe_etag": "",
        "pbe_last_modified": "",
    }
    if not isinstance(dd_res, Exception):
        out["ddragon_version"], out["ddragon_prev_version"] = dd_res
    if isinstance(live_head, httpx.Response) and live_head.status_code < 400:
        out["live_etag"] = live_head.headers.get("etag", "")
        out["live_last_modified"] = live_head.headers.get("last-modified", "")
    if isinstance(pbe_head, httpx.Response) and pbe_head.status_code < 400:
        out["pbe_etag"] = pbe_head.headers.get("etag", "")
        out["pbe_last_modified"] = pbe_head.headers.get("last-modified", "")
    return out


def _disambiguate_champion_names(
    champ_ids: list[str],
    dd_champ_en: dict[str, Any],
    dd_champ_vi: dict[str, Any],
    mt_units_en: dict[str, dict[str, Any]],
    mt_units_vi: dict[str, dict[str, Any]],
    traits_by_id: dict[str, Trait],
) -> tuple[dict[str, str], dict[str, str]]:
    """Disambiguate duplicate champion names (e.g. Akali K/DA vs True Damage) via distinguishing trait."""
    en_counts: dict[str, int] = {}
    vi_counts: dict[str, int] = {}
    raw_en: dict[str, str] = {}
    raw_vi: dict[str, str] = {}
    for cid in champ_ids:
        d_en = dd_champ_en.get(cid) or {}
        d_vi = dd_champ_vi.get(cid) or {}
        m_en = mt_units_en.get(cid) or {}
        m_vi = mt_units_vi.get(cid) or {}
        en_name = str(d_en.get("name") or m_en.get("name") or cid).strip()
        vi_name = str(d_vi.get("name") or m_vi.get("name") or en_name).strip()
        raw_en[cid] = en_name
        raw_vi[cid] = vi_name
        en_counts[en_name] = en_counts.get(en_name, 0) + 1
        vi_counts[vi_name] = vi_counts.get(vi_name, 0) + 1

    resolved_en: dict[str, str] = {}
    resolved_vi: dict[str, str] = {}
    for cid in champ_ids:
        en_name = raw_en[cid]
        vi_name = raw_vi[cid]
        unit_traits = list((mt_units_en.get(cid) or {}).get("traitApiNames") or [])
        primary_tid = unit_traits[0] if unit_traits else ""
        trait = traits_by_id.get(primary_tid)

        if en_counts.get(en_name, 0) > 1 and trait:
            en_name = f"{en_name} ({trait.name_en})"
        if vi_counts.get(vi_name, 0) > 1 and trait:
            vi_name = f"{vi_name} ({trait.name_vi})"
        resolved_en[cid] = en_name
        resolved_vi[cid] = vi_name

    return resolved_en, resolved_vi


def _extract_champion_stats(raw_stats: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(raw_stats, dict):
        return enrich_champion_stats({})
    keys = ("hp", "armor", "magicResist", "damage", "attackSpeed", "mana", "initialMana", "range", "critChance", "critMultiplier")
    out: dict[str, Any] = {}
    for k in keys:
        val = raw_stats.get(k)
        if val is not None:
            out[k] = round(val, 4) if isinstance(val, float) else val
    return enrich_champion_stats(out)


async def build_static_catalog_from_remote(
    timeout_seconds: float = 30.0,
    *,
    env: Literal["live", "pbe"] = "live",
    web_dir: Path | None = None,
) -> tuple[StaticCatalog, dict[str, dict[str, str]]]:
    """Fetch Set 19 metadata dynamically from Riot Data Dragon + MetaTFT Live/PBE lookups (IPv4)."""
    headers = {"User-Agent": os.getenv("USER_AGENT", "TFT-Live-Guide/2.0 (+local-analytics)")}
    async with httpx.AsyncClient(
        timeout=timeout_seconds,
        headers=headers,
        follow_redirects=True,
        transport=make_async_transport(),
    ) as client:
        dd_version, dd_prev_version = await discover_ddragon_versions(client=client, timeout_seconds=timeout_seconds)
        dd_base = f"{DDRAGON_CDN_BASE}/{dd_version}"
        mt_en_url = MT_PBE_EN_URL if env == "pbe" else MT_LIVE_EN_URL
        mt_vi_url = MT_PBE_VI_URL if env == "pbe" else MT_LIVE_VI_URL

        urls = {
            "dd_champ_en": f"{dd_base}/data/en_US/tft-champion.json",
            "dd_champ_vi": f"{dd_base}/data/vi_VN/tft-champion.json",
            "dd_trait_en": f"{dd_base}/data/en_US/tft-trait.json",
            "dd_trait_vi": f"{dd_base}/data/vi_VN/tft-trait.json",
            "dd_item_en": f"{dd_base}/data/en_US/tft-item.json",
            "dd_item_vi": f"{dd_base}/data/vi_VN/tft-item.json",
            "dd_aug_en": f"{dd_base}/data/en_US/tft-augments.json",
            "dd_aug_vi": f"{dd_base}/data/vi_VN/tft-augments.json",
            "mt_en": mt_en_url,
            "mt_vi": mt_vi_url,
        }

        async def _get_entry(key: str, url: str) -> tuple[str, Any, dict[str, str]]:
            resp = await client.get(url)
            resp.raise_for_status()
            return key, resp.json(), {
                "etag": resp.headers.get("etag", ""),
                "last_modified": resp.headers.get("last-modified", ""),
            }

        # Also fetch companion env metadata (PBE release when building live, or live release when building PBE)
        other_mt_url = MT_LIVE_EN_URL if env == "pbe" else MT_PBE_EN_URL

        primary_items = list(urls.items())
        fetched_primary = await asyncio.gather(
            *[_get_entry(k, u) for k, u in primary_items],
        )
        other_result: tuple[str, Any, dict[str, str]] | None = None
        try:
            other_result = await _get_entry("mt_other_en", other_mt_url)
        except Exception as exc:
            log.warning("companion lookup %s unavailable: %s", other_mt_url, exc)

    raw: dict[str, Any] = {}
    meta_headers: dict[str, dict[str, str]] = {}
    for key, data, hdrs in fetched_primary:
        raw[key] = data
        meta_headers[key] = hdrs
    if other_result is not None:
        key, data, hdrs = other_result
        raw[key] = data
        meta_headers[key] = hdrs

    mt_en_meta = raw["mt_en"].get("_metadata") or {}
    mt_other_meta = (raw.get("mt_other_en") or {}).get("_metadata") or {}

    if env == "live":
        live_release = str(mt_en_meta.get("release") or "")
        pbe_release = str(mt_other_meta.get("release") or "")
        live_etag = meta_headers["mt_en"]["etag"]
        live_lm = meta_headers["mt_en"]["last_modified"]
        pbe_etag = meta_headers.get("mt_other_en", {}).get("etag", "")
        pbe_lm = meta_headers.get("mt_other_en", {}).get("last_modified", "")
    else:
        pbe_release = str(mt_en_meta.get("release") or "")
        live_release = str(mt_other_meta.get("release") or "")
        pbe_etag = meta_headers["mt_en"]["etag"]
        pbe_lm = meta_headers["mt_en"]["last_modified"]
        live_etag = meta_headers.get("mt_other_en", {}).get("etag", "")
        live_lm = meta_headers.get("mt_other_en", {}).get("last_modified", "")

    live_version, live_patch = parse_release_version(live_release)
    pbe_version, pbe_patch = parse_release_version(pbe_release)

    env_patch_override = os.getenv("TFT_PATCH", "").strip()
    if env == "pbe":
        resolved_patch = pbe_patch or live_patch or env_patch_override
    else:
        resolved_patch = env_patch_override or live_patch or pbe_patch

    dd_champ_en: dict[str, Any] = raw["dd_champ_en"]["data"]
    dd_champ_vi: dict[str, Any] = raw["dd_champ_vi"]["data"]
    dd_trait_en: dict[str, Any] = raw["dd_trait_en"]["data"]
    dd_trait_vi: dict[str, Any] = raw["dd_trait_vi"]["data"]
    dd_item_en: dict[str, Any] = raw["dd_item_en"]["data"]
    dd_item_vi: dict[str, Any] = raw["dd_item_vi"]["data"]
    dd_aug_en: dict[str, Any] = raw["dd_aug_en"]["data"]
    dd_aug_vi: dict[str, Any] = raw["dd_aug_vi"]["data"]

    mt_units_en = {u["apiName"]: u for u in raw["mt_en"].get("units", []) if u.get("apiName")}
    mt_units_vi = {u["apiName"]: u for u in raw["mt_vi"].get("units", []) if u.get("apiName")}
    mt_traits_en = {t["apiName"]: t for t in raw["mt_en"].get("traits", []) if t.get("apiName")}
    mt_traits_vi = {t["apiName"]: t for t in raw["mt_vi"].get("traits", []) if t.get("apiName")}
    mt_items_en = {i["apiName"]: i for i in raw["mt_en"].get("items", []) if i.get("apiName")}
    mt_items_vi = {i["apiName"]: i for i in raw["mt_vi"].get("items", []) if i.get("apiName")}
    mt_armory_en = {i["apiName"]: i for i in raw["mt_en"].get("armory_items", []) if i.get("apiName")}
    mt_armory_vi = {i["apiName"]: i for i in raw["mt_vi"].get("armory_items", []) if i.get("apiName")}

    asset_sources: dict[str, dict[str, str]] = {
        "champions": {},
        "traits": {},
        "items": {},
        "augments": {},
    }
    wdir = _web_dir(web_dir)

    # 1. Traits (union of DDragon & MetaTFT so new PBE traits also appear automatically)
    traits: dict[str, Trait] = {}
    all_trait_ids = sorted(set(dd_trait_en.keys()) | set(mt_traits_en.keys()))
    for tid in all_trait_ids:
        d_en = dd_trait_en.get(tid) or {}
        d_vi = dd_trait_vi.get(tid) or {}
        m_en = mt_traits_en.get(tid) or {}
        m_vi = mt_traits_vi.get(tid) or {}

        name_en = str(d_en.get("name") or m_en.get("name") or tid).strip()
        name_vi = str(d_vi.get("name") or m_vi.get("name") or name_en).strip()

        bps = sorted(
            {
                int(eff["minUnits"])
                for eff in (m_en.get("effects") or [])
                if isinstance(eff, dict) and int(eff.get("minUnits") or 0) > 0
            }
        )
        if not bps and tid in TRAIT_BREAKPOINT_OVERRIDES:
            bps = list(TRAIT_BREAKPOINT_OVERRIDES[tid])
        bp_styles, is_unique = extract_trait_breakpoint_styles(
            m_en.get("effects") or m_vi.get("effects") or [],
            bps,
            trait_id=tid,
        )

        desc_en = clean_tft_text(
            m_en.get("desc") or "",
            curve_table=m_en.get("curveTable"),
            curve_values=m_en.get("curveValues"),
            attr_values=m_en.get("attributeValues"),
            lang="en",
        )
        desc_vi = clean_tft_text(
            m_vi.get("desc") or m_en.get("desc") or "",
            curve_table=m_vi.get("curveTable") or m_en.get("curveTable"),
            curve_values=m_vi.get("curveValues") or m_en.get("curveValues"),
            attr_values=m_vi.get("attributeValues") or m_en.get("attributeValues"),
            lang="vi",
        )
        parsed_effects = build_trait_effects(
            tid,
            m_vi.get("effects"),
            m_en.get("effects"),
            curve_table_vi=m_vi.get("curveTable"),
            curve_values_vi=m_vi.get("curveValues"),
            attr_values_vi=m_vi.get("attributeValues"),
            curve_table_en=m_en.get("curveTable"),
            curve_values_en=m_en.get("curveValues"),
            attr_values_en=m_en.get("attributeValues"),
            bp_styles=bp_styles,
        )

        member_bonuses: list[TraitMemberBonus] = []
        if tid == "DA_Heartsteel19":
            member_bonuses = build_heartsteel_member_bonuses(
                m_vi.get("curveTable") or m_en.get("curveTable"),
                m_vi.get("curveValues") or m_en.get("curveValues"),
            )

        if is_unique and not desc_vi and parsed_effects:
            desc_vi = parsed_effects[0].desc_vi
            desc_en = desc_en or parsed_effects[0].desc_en
            parsed_effects = []
        elif not desc_vi:
            if tid in _TRAIT_INTRO_SUMMARIES:
                desc_vi, fallback_en = _TRAIT_INTRO_SUMMARIES[tid]
                if not desc_en:
                    desc_en = fallback_en
            elif parsed_effects:
                desc_vi = "\n".join(f"({e.label}) {e.desc_vi}" for e in parsed_effects)
                if not desc_en:
                    desc_en = "\n".join(f"({e.label}) {e.desc_en}" for e in parsed_effects)

        if member_bonuses:
            sum_vi, sum_en = format_heartsteel_member_summary(member_bonuses)
            if sum_vi and "Sett (" not in desc_vi:
                desc_vi = f"{desc_vi}\n{sum_vi}" if desc_vi else sum_vi
            if sum_en and "Sett (" not in desc_en:
                desc_en = f"{desc_en}\n{sum_en}" if desc_en else sum_en

        sid = safe_asset_id(tid)
        # MetaTFT CDN provides crisp 256x256 trait PNGs; fall back to DDragon if needed.
        img_full = (d_en.get("image") or {}).get("full") or ""
        if tid in mt_traits_en:
            online_url = f"{METATFT_CDN_BASE}/traits/{tid.lower()}.png"
        elif img_full:
            online_url = ddragon_img_url(dd_version, "tft-trait", img_full)
        else:
            online_url = f"{METATFT_CDN_BASE}/traits/{tid.lower()}.png"

        asset_sources["traits"][sid] = online_url
        icon_url = resolve_icon_url("traits", sid, online_url, web_dir=wdir)

        final_vi = desc_vi or desc_en
        traits[tid] = Trait(
            id=tid,
            name=name_vi,
            name_en=name_en,
            name_vi=name_vi,
            breakpoints=bps,
            breakpoint_styles=bp_styles,
            is_unique=is_unique,
            icon_url=icon_url,
            online_icon_url=online_url,
            description=final_vi,
            description_en=desc_en,
            description_vi=final_vi,
            desc_rich=format_augment_desc_rich(final_vi),
            effects=parsed_effects,
            member_bonuses=member_bonuses,
        )

    # 2. Champions (DDragon canonical units + any shopUnit=True in MetaTFT for PBE additions)
    mt_shop_unit_ids = {cid for cid, u in mt_units_en.items() if u.get("shopUnit") is True}
    all_champ_ids = sorted(set(dd_champ_en.keys()) | mt_shop_unit_ids)

    champ_names_en, champ_names_vi = _disambiguate_champion_names(
        all_champ_ids, dd_champ_en, dd_champ_vi, mt_units_en, mt_units_vi, traits
    )
    champions: dict[str, Champion] = {}
    champion_aliases: dict[str, str] = {}

    for cid in all_champ_ids:
        d_en = dd_champ_en.get(cid) or {}
        m_en = mt_units_en.get(cid) or {}
        m_vi = mt_units_vi.get(cid) or {}

        trait_ids = [t for t in (m_en.get("traitApiNames") or []) if t in traits]
        trait_names = [traits[t].name for t in trait_ids]

        stats = m_en.get("stats") or {}
        rng = stats.get("range")
        mana_max_raw = stats.get("mana")
        mana_start_raw = stats.get("initialMana")
        mana_max = int(mana_max_raw) if isinstance(mana_max_raw, (int, float)) and mana_max_raw > 0 else None
        mana_start = (
            int(mana_start_raw)
            if mana_max is not None and isinstance(mana_start_raw, (int, float))
            else None
        )

        ab_vi = m_vi.get("ability") or {}
        ab_en = m_en.get("ability") or {}
        skill_name = str(ab_vi.get("name") or ab_en.get("name") or champ_names_vi[cid]).strip()
        skill_desc_raw = ab_vi.get("desc") or ab_en.get("desc") or ""
        skill_desc, skill_desc_rich, skill_passive, skill_active, skill_scalings = parse_champion_skill_rich(
            skill_desc_raw,
            curve_table=m_vi.get("curveTable") or m_en.get("curveTable"),
            curve_values=m_vi.get("curveValues") or m_en.get("curveValues"),
            attr_values=ab_vi.get("attributeValues") or ab_en.get("attributeValues"),
        )
        norm_role = _format_role(m_en.get("role"))
        role_vi = format_role_vi(m_en.get("role"))
        dmg_type = derive_damage_type(norm_role, skill_desc_raw, skill_desc)

        sid = safe_asset_id(cid)
        img_meta = d_en.get("image") or {}
        img_name = img_meta.get("icon") or img_meta.get("full") or ""
        if img_name:
            online_url = ddragon_img_url(dd_version, "tft-champion", img_name)
        else:
            online_url = f"{METATFT_CDN_BASE}/champions/{cid.lower()}.png"

        asset_sources["champions"][sid] = online_url
        icon_url = resolve_icon_url("champions", sid, online_url, web_dir=wdir)

        raw_ab_icon = str(ab_en.get("icon") or ab_vi.get("icon") or "").strip()
        ab_icon_stem = re.sub(r"\.(?:png|webp|tex|dds|jpg|jpeg)$", "", raw_ab_icon, flags=re.IGNORECASE).lower()
        ab_online_url = f"{METATFT_CDN_BASE}/champions/{quote(ab_icon_stem, safe='')}.png" if ab_icon_stem else ""
        ab_icon_url = (
            resolve_icon_url("abilities", sid, ab_online_url, web_dir=wdir)
            if (ab_online_url or (wdir / "static" / "assets" / "abilities" / f"{sid}.webp").is_file())
            else ""
        )

        for alias_name in m_en.get("assetNames") or []:
            if alias_name and alias_name != cid:
                champion_aliases[str(alias_name)] = cid
        char_name = m_en.get("characterName")
        if char_name and char_name != cid:
            champion_aliases[str(char_name)] = cid

        champions[cid] = Champion(
            id=cid,
            name=champ_names_vi[cid],
            name_en=champ_names_en[cid],
            name_vi=champ_names_vi[cid],
            cost=int(m_en.get("cost") if env == "pbe" and m_en.get("cost") else (d_en.get("cost") or m_en.get("cost") or 1)),
            traits=trait_ids,
            trait_names=trait_names,
            icon_url=icon_url,
            online_icon_url=online_url,
            role=norm_role,
            role_vi=role_vi,
            damage_type=dmg_type,
            range=int(rng) if isinstance(rng, (int, float)) and rng > 0 else 1,
            skill=ChampionSkill(
                name=skill_name,
                desc=skill_desc,
                icon_url=ab_icon_url,
                online_icon_url=ab_online_url,
                mana_start=mana_start,
                mana_max=mana_max,
                desc_rich=skill_desc_rich,
                passive=skill_passive,
                active=skill_active,
                scalings=skill_scalings,
            ),
            is_unlockable=bool(m_en.get("unlock")),
            team_planner_code=_normalize_team_planner_hex(m_en.get("code")),
            stats=_extract_champion_stats(stats),
        )

    # 3. Items (union of Data Dragon items + extra Set 19 items/emblems in MetaTFT; armory_items as metadata fallback)
    items: dict[str, Item] = {}
    all_item_ids = sorted(set(dd_item_en.keys()) | set(mt_items_en.keys()))
    for iid in all_item_ids:
        d_en = dd_item_en.get(iid) or {}
        d_vi = dd_item_vi.get(iid) or {}
        m_en = mt_items_en.get(iid) or mt_armory_en.get(iid) or {}
        m_vi = mt_items_vi.get(iid) or mt_armory_vi.get(iid) or {}

        name_en = str(d_en.get("name") or m_en.get("name") or iid).strip()
        name_vi = str(d_vi.get("name") or m_vi.get("name") or name_en).strip()
        components = [str(c) for c in (m_en.get("composition") or []) if c]
        tags = [str(t) for t in (m_en.get("tags") or m_vi.get("tags") or []) if t]
        category = _classify_item(iid, name_en, tags, components)
        stage_row = _ITEM_STAGE_SCALING_CURVE_FALLBACKS.get(iid)

        desc_en = clean_tft_text(
            m_en.get("desc") or "",
            curve_table=m_en.get("curveTable"),
            curve_values=m_en.get("curveValues"),
            attr_values=m_en.get("attributeValues"),
            lang="en",
            stage_scaling_row=stage_row,
        )
        desc_vi = clean_tft_text(
            m_vi.get("desc") or m_en.get("desc") or "",
            curve_table=m_vi.get("curveTable") or m_en.get("curveTable"),
            curve_values=m_vi.get("curveValues") or m_en.get("curveValues"),
            attr_values=m_vi.get("attributeValues") or m_en.get("attributeValues"),
            lang="vi",
            stage_scaling_row=stage_row,
        )
        item_stats = parse_item_stats(
            m_vi.get("statLine") or m_en.get("statLine") or "",
            curve_table=m_vi.get("curveTable") or m_en.get("curveTable"),
            curve_values=m_vi.get("curveValues") or m_en.get("curveValues"),
            attr_values=m_vi.get("attributeValues") or m_en.get("attributeValues"),
        )
        is_unique_item = _detect_unique_item(desc_vi, desc_en)
        associated_traits = _resolve_item_associated_traits(
            iid,
            name_vi,
            name_en,
            category,
            m_en.get("associatedTraits") or m_vi.get("associatedTraits"),
            traits,
        )

        sid = safe_asset_id(iid)
        img_full = (d_en.get("image") or {}).get("full") or ""
        if img_full:
            online_url = ddragon_img_url(dd_version, "tft-item", img_full)
        else:
            online_url = f"{METATFT_CDN_BASE}/items/{iid.lower()}.png"

        asset_sources["items"][sid] = online_url
        icon_url = resolve_icon_url("items", sid, online_url, web_dir=wdir)

        final_vi = desc_vi or desc_en
        items[iid] = Item(
            id=iid,
            name=name_vi,
            name_en=name_en,
            name_vi=name_vi,
            icon_url=icon_url,
            online_icon_url=online_url,
            components=components,
            desc=final_vi,
            desc_en=desc_en,
            desc_vi=final_vi,
            desc_rich=format_augment_desc_rich(final_vi),
            category=category,
            stats=item_stats,
            is_unique=is_unique_item,
            associated_traits=associated_traits,
        )

    # 4. Augments (union of all ~368+ Set 19 augments from DDragon + MetaTFT)
    mt_augs_en_grouped: dict[str, list[dict[str, Any]]] = {}
    for row in raw["mt_en"].get("augments", []):
        aid = row.get("apiName")
        if aid:
            mt_augs_en_grouped.setdefault(str(aid), []).append(row)

    mt_augs_vi_grouped: dict[str, list[dict[str, Any]]] = {}
    for row in raw["mt_vi"].get("augments", []):
        aid = row.get("apiName")
        if aid:
            mt_augs_vi_grouped.setdefault(str(aid), []).append(row)

    augments: dict[str, Augment] = {}
    all_aug_ids = sorted(set(dd_aug_en.keys()) | set(mt_augs_en_grouped.keys()))
    for aid in all_aug_ids:
        d_en = dd_aug_en.get(aid) or {}
        d_vi = dd_aug_vi.get(aid) or {}
        m_en_rows = mt_augs_en_grouped.get(aid) or []
        m_vi_rows = mt_augs_vi_grouped.get(aid) or []

        # Pick primary MetaTFT row matching DDragon name when duplicates exist, else first row
        dd_en_name = str(d_en.get("name") or "").strip()
        m_en_primary = next(
            (r for r in m_en_rows if dd_en_name and str(r.get("name") or "").strip().lower() == dd_en_name.lower()),
            m_en_rows[0] if m_en_rows else {},
        )
        m_vi_primary = next(
            (
                r
                for r in m_vi_rows
                if r.get("rarity") == m_en_primary.get("rarity") and r.get("rounds") == m_en_primary.get("rounds")
            ),
            m_vi_rows[0] if m_vi_rows else {},
        )

        name_en = str(d_en.get("name") or m_en_primary.get("name") or aid).strip()
        name_vi = str(d_vi.get("name") or m_vi_primary.get("name") or name_en).strip()

        tier = str(m_en_primary.get("rarity") or "").strip()
        rounds_set: list[str] = []
        for r in m_en_rows:
            for rnd in r.get("rounds") or []:
                s_rnd = str(rnd)
                if s_rnd and s_rnd not in rounds_set:
                    rounds_set.append(s_rnd)

        mt_desc_en = clean_tft_text(
            m_en_primary.get("desc") or "",
            curve_table=m_en_primary.get("curveTable"),
            curve_values=m_en_primary.get("curveValues"),
            attr_values=m_en_primary.get("attributeValues"),
        )
        mt_desc_vi = clean_tft_text(
            m_vi_primary.get("desc") or m_en_primary.get("desc") or "",
            curve_table=m_vi_primary.get("curveTable") or m_en_primary.get("curveTable"),
            curve_values=m_vi_primary.get("curveValues") or m_en_primary.get("curveValues"),
            attr_values=m_vi_primary.get("attributeValues") or m_en_primary.get("attributeValues"),
        )
        dd_desc_en = clean_tft_text(d_en.get("description") or "")
        dd_desc_vi = clean_tft_text(d_vi.get("description") or "")

        if env == "pbe":
            desc_en = mt_desc_en or dd_desc_en
            desc_vi = mt_desc_vi or dd_desc_vi or desc_en
        else:
            desc_en = dd_desc_en or mt_desc_en
            desc_vi = dd_desc_vi or mt_desc_vi or desc_en

        # Collect variant aliases (handles duplicate apiNames & rarity-suffixed strings like "Bundle O Shrooms Gold/Silver")
        aliases: list[str] = []
        seen_alias: set[str] = {name_en.lower(), name_vi.lower()}
        for rows in (m_en_rows, m_vi_rows):
            for r in rows:
                r_name = str(r.get("name") or "").strip()
                if r_name and r_name.lower() not in seen_alias:
                    aliases.append(r_name)
                    seen_alias.add(r_name.lower())
        if len(m_en_rows) > 1:
            base_clean = re.sub(r"\s+(?:I+|II+|\+)$", "", name_en).strip()
            for r in m_en_rows:
                rarity = str(r.get("rarity") or "").strip()
                if rarity and base_clean:
                    for variant in (f"{base_clean} {rarity}", f"{base_clean.replace(chr(39), '')} {rarity}"):
                        if variant.lower() not in seen_alias:
                            aliases.append(variant)
                            seen_alias.add(variant.lower())
        if aid == "DA_BundleOShrooms":
            for extra in ("Bundle O Shrooms Gold", "Bundle O Shrooms Silver"):
                if extra.lower() not in seen_alias:
                    aliases.append(extra)
                    seen_alias.add(extra.lower())

        sid = safe_asset_id(aid)
        img_full = (d_en.get("image") or {}).get("full") or ""
        if img_full:
            online_url = ddragon_img_url(dd_version, "tft-augment", img_full)
        else:
            online_url = f"{METATFT_CDN_BASE}/augments/{aid.lower()}.png"

        asset_sources["augments"][sid] = online_url
        icon_url = resolve_icon_url("augments", sid, online_url, web_dir=wdir)

        augments[aid] = Augment(
            id=aid,
            name=name_vi,
            name_en=name_en,
            name_vi=name_vi,
            tier=tier,
            desc=desc_vi or desc_en,
            desc_en=desc_en,
            desc_vi=desc_vi or desc_en,
            desc_rich=format_augment_desc_rich(desc_vi or desc_en),
            rounds=rounds_set,
            icon_url=icon_url,
            online_icon_url=online_url,
            aliases=aliases,
        )

    # 5. Hero Augment transformations (link *_HeroAugment augments + live Riot override abilities onto champions)
    mt_hero_override_units_vi: dict[str, dict[str, Any]] = {}
    mt_hero_override_units_en: dict[str, dict[str, Any]] = {}
    for u in raw["mt_vi"].get("units", []):
        u_api = str(u.get("apiName") or "")
        for asset_nm in u.get("assetNames") or []:
            m_ov = re.match(r"^(DA_[A-Za-z0-9_]+)_HeroAugment_?Override$", str(asset_nm), re.IGNORECASE)
            if m_ov and m_ov.group(1) != u_api:
                mt_hero_override_units_vi.setdefault(m_ov.group(1), u)
    for u in raw["mt_en"].get("units", []):
        u_api = str(u.get("apiName") or "")
        for asset_nm in u.get("assetNames") or []:
            m_ov = re.match(r"^(DA_[A-Za-z0-9_]+)_HeroAugment_?Override$", str(asset_nm), re.IGNORECASE)
            if m_ov and m_ov.group(1) != u_api:
                mt_hero_override_units_en.setdefault(m_ov.group(1), u)

    # Discover all *_HeroAugment augments (union of HERO_AUGMENT_SPECS + dynamic Riot Hero augments)
    hero_aug_by_champ: dict[str, str] = {
        cid: str(spec["augment_id"]) for cid, spec in HERO_AUGMENT_SPECS.items()
    }
    for aid in augments:
        m_ha = re.match(r"^(DA_[A-Za-z0-9_]+19)_HeroAugment$", aid)
        if m_ha and m_ha.group(1) in champions:
            hero_aug_by_champ.setdefault(m_ha.group(1), aid)

    for cid, aug_id in hero_aug_by_champ.items():
        champ = champions.get(cid)
        aug = augments.get(aug_id)
        if champ is None or aug is None:
            continue
        spec = HERO_AUGMENT_SPECS.get(cid) or {}
        m_vi = mt_units_vi.get(cid) or {}
        m_en = mt_units_en.get(cid) or {}

        # Prefer extraAbilities['*HeroAugment*'], fallback to separate override unit (e.g. TFT19_Elise)
        ov_vi: dict[str, Any] = {}
        ov_en: dict[str, Any] = {}
        for k, v in (m_vi.get("extraAbilities") or {}).items():
            if "heroaugment" in str(k).lower() and isinstance(v, dict):
                ov_vi = v
                break
        for k, v in (m_en.get("extraAbilities") or {}).items():
            if "heroaugment" in str(k).lower() and isinstance(v, dict):
                ov_en = v
                break

        alt_unit_vi = mt_hero_override_units_vi.get(cid) or {}
        alt_unit_en = mt_hero_override_units_en.get(cid) or {}
        if not ov_vi and alt_unit_vi:
            alt_ab_vi = alt_unit_vi.get("ability") or {}
            ov_vi = {
                "name": alt_ab_vi.get("name"),
                "desc": alt_ab_vi.get("desc"),
                "icon": alt_ab_vi.get("icon"),
                "stats": alt_unit_vi.get("stats"),
                "curveTable": alt_unit_vi.get("curveTable"),
                "curveValues": alt_unit_vi.get("curveValues"),
                "attributeValues": alt_ab_vi.get("attributeValues") or alt_unit_vi.get("attributeValues"),
                "role": alt_unit_vi.get("role"),
            }
        if not ov_en and alt_unit_en:
            alt_ab_en = alt_unit_en.get("ability") or {}
            ov_en = {
                "name": alt_ab_en.get("name"),
                "desc": alt_ab_en.get("desc"),
                "icon": alt_ab_en.get("icon"),
                "stats": alt_unit_en.get("stats"),
                "curveTable": alt_unit_en.get("curveTable"),
                "curveValues": alt_unit_en.get("curveValues"),
                "attributeValues": alt_ab_en.get("attributeValues") or alt_unit_en.get("attributeValues"),
                "role": alt_unit_en.get("role"),
            }

        ov_stats = ov_en.get("stats") or ov_vi.get("stats") or (m_en.get("stats") or {})
        ov_rng_raw = ov_stats.get("range")
        ov_range = int(ov_rng_raw) if isinstance(ov_rng_raw, (int, float)) and ov_rng_raw > 0 else champ.range
        ov_mana_max_raw = ov_stats.get("mana")
        ov_mana_start_raw = ov_stats.get("initialMana")
        ov_mana_max = int(ov_mana_max_raw) if isinstance(ov_mana_max_raw, (int, float)) and ov_mana_max_raw > 0 else None
        ov_mana_start = (
            int(ov_mana_start_raw)
            if ov_mana_max is not None and isinstance(ov_mana_start_raw, (int, float))
            else None
        )

        ov_skill_name = str(ov_vi.get("name") or ov_en.get("name") or aug.name_vi or aug.name).strip()
        ov_desc_raw = str(ov_vi.get("desc") or ov_en.get("desc") or aug.desc_vi or aug.desc or "")
        ov_desc, ov_desc_rich, ov_passive, ov_active, ov_scalings = parse_champion_skill_rich(
            ov_desc_raw,
            curve_table=ov_vi.get("curveTable") or ov_en.get("curveTable"),
            curve_values=ov_vi.get("curveValues") or ov_en.get("curveValues"),
            attr_values=ov_vi.get("attributeValues") or ov_en.get("attributeValues"),
        )

        raw_ov_icon = str(ov_en.get("icon") or ov_vi.get("icon") or "").strip()
        ov_icon_stem = re.sub(r"\.(?:png|webp|tex|dds|jpg|jpeg)$", "", raw_ov_icon, flags=re.IGNORECASE).lower()
        ov_online_url = (
            f"{METATFT_CDN_BASE}/champions/{quote(ov_icon_stem, safe='')}.png"
            if ov_icon_stem
            else aug.online_icon_url
        )
        hero_ab_sid = f"{safe_asset_id(cid)}_HeroAugment"
        ov_icon_url = (
            resolve_icon_url("abilities", hero_ab_sid, ov_online_url, web_dir=wdir)
            if (ov_online_url or (wdir / "static" / "assets" / "abilities" / f"{hero_ab_sid}.webp").is_file())
            else aug.icon_url
        )

        ov_role_raw = spec.get("role") or ov_en.get("role") or ov_vi.get("role") or champ.role
        ov_role = _format_role(str(ov_role_raw))
        ov_role_vi = format_role_vi(ov_role)
        ov_dmg_type = derive_damage_type(ov_role, ov_desc_raw, ov_desc)

        rec_items = [iid for iid in (spec.get("recommended_items") or []) if iid in items]
        rec_arts = [iid for iid in (spec.get("recommended_artifacts") or []) if iid in items]

        champ.hero_augment = ChampionHeroAugment(
            augment_id=aug.id,
            name=aug.name,
            name_en=aug.name_en,
            name_vi=aug.name_vi,
            tier=aug.tier or "Silver",
            desc=aug.desc,
            desc_vi=aug.desc_vi,
            desc_rich=aug.desc_rich,
            icon_url=aug.icon_url,
            online_icon_url=aug.online_icon_url,
            role=ov_role,
            role_vi=ov_role_vi,
            damage_type=ov_dmg_type,
            range=ov_range,
            stats=_extract_champion_stats(ov_stats),
            skill=ChampionSkill(
                name=ov_skill_name,
                desc=ov_desc,
                icon_url=ov_icon_url,
                online_icon_url=ov_online_url,
                mana_start=ov_mana_start,
                mana_max=ov_mana_max,
                desc_rich=ov_desc_rich,
                passive=ov_passive,
                active=ov_active,
                scalings=ov_scalings,
            ),
            recommended_items=rec_items,
            recommended_artifacts=rec_arts,
        )

    now_iso = _utc_now_iso()
    catalog = StaticCatalog(
        champions=champions,
        traits=traits,
        items=items,
        augments=augments,
        set_number=TFT_SET,
        set_name=TFT_SET_NAME,
        patch=resolved_patch,
        updated_at=now_iso,
        synced_at=now_iso,
        champion_aliases=champion_aliases,
        ddragon_version=dd_version,
        ddragon_prev_version=dd_prev_version,
        live_version=live_version,
        live_release=live_release,
        pbe_version=pbe_version,
        pbe_release=pbe_release,
        live_etag=live_etag,
        live_last_modified=live_lm,
        pbe_etag=pbe_etag,
        pbe_last_modified=pbe_lm,
        env=env,
    )
    return catalog, asset_sources


def save_static_snapshot(catalog: StaticCatalog, path: Path | None = None) -> Path:
    """Persist StaticCatalog atomically to disk."""
    target = path or get_snapshot_path(catalog.env)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(catalog.to_snapshot_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


def load_static_snapshot(path: Path | None = None, *, env: str = "live") -> StaticCatalog:
    """Load StaticCatalog from disk snapshot."""
    target = path or get_snapshot_path(env)
    payload = json.loads(target.read_text(encoding="utf-8"))
    catalog = StaticCatalog.from_snapshot_dict(payload)
    catalog.refresh_local_icon_urls()
    return catalog


def _is_trusted_icon_url(url: str) -> bool:
    if not url:
        return False
    return url.startswith(TRUSTED_ICON_PREFIXES)


def _snapshot_is_valid(catalog: StaticCatalog) -> bool:
    """Sanity-check loaded snapshot counts and ensure authentic icon URLs."""
    if len(catalog.champions) < 90 or len(catalog.traits) < 45 or len(catalog.items) < 150:
        return False
    if len(catalog.augments) < 300:
        return False
    # Require enriched metadata (online_icon_url + ddragon_version + structured augments)
    if not catalog.ddragon_version:
        return False
    for group in (
        catalog.champions.values(),
        catalog.traits.values(),
        catalog.items.values(),
        catalog.augments.values(),
    ):
        for obj in group:
            if not _is_trusted_icon_url(obj.icon_url):
                return False
            if obj.online_icon_url and not obj.online_icon_url.startswith(
                ("https://ddragon.leagueoflegends.com/", "https://cdn.metatft.com/")
            ):
                return False
    return True


def _snapshot_age_seconds(snap_path: Path, catalog: StaticCatalog) -> float:
    """Compute elapsed seconds since catalog sync (prefers synced_at/updated_at over file mtime)."""
    for ts in (catalog.synced_at, catalog.updated_at):
        if ts:
            try:
                parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                return max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds())
            except ValueError:
                pass
    return max(0.0, time.time() - snap_path.stat().st_mtime)


_CATALOG_CACHE: dict[str, tuple[float, float, StaticCatalog]] = {}
# env -> (disk_mtime, last_upstream_check_monotonic, catalog)
_VERSION_CHECK_COOLDOWN_SEC = 120.0


async def _upstream_has_changed(catalog: StaticCatalog, env: Literal["live", "pbe"]) -> tuple[bool, dict[str, str]]:
    """Return (changed, fingerprint) by comparing lightweight DDragon version + MetaTFT ETag."""
    fp = await check_upstream_version_fingerprint(timeout_seconds=10.0)
    dd_latest = fp.get("ddragon_version") or ""
    if dd_latest and catalog.ddragon_version and dd_latest != catalog.ddragon_version:
        log.info(
            "upstream ddragon version changed: %s -> %s",
            catalog.ddragon_version,
            dd_latest,
        )
        return True, fp

    if env == "live":
        up_etag = fp.get("live_etag") or ""
        if up_etag and catalog.live_etag and up_etag != catalog.live_etag:
            log.info("upstream MetaTFT live lookup ETag changed")
            return True, fp
    else:
        up_etag = fp.get("pbe_etag") or ""
        if up_etag and catalog.pbe_etag and up_etag != catalog.pbe_etag:
            log.info("upstream MetaTFT PBE lookup ETag changed")
            return True, fp

    return False, fp


async def get_static_catalog(
    force_refresh: bool = False,
    *,
    ttl_seconds: float | None = None,
    check_upstream: bool = True,
    env: Literal["live", "pbe"] = "live",
) -> StaticCatalog:
    """Return Set 19 StaticCatalog (Live or PBE), respecting TTL & automatic upstream version checks."""
    snap_path = get_snapshot_path(env)
    effective_ttl = (
        float(ttl_seconds)
        if ttl_seconds is not None
        else float(os.getenv("STATIC_TTL_SECONDS", "21600"))
    )

    cached_catalog: StaticCatalog | None = None
    last_check_at = 0.0
    disk_mtime = 0.0

    if not force_refresh and snap_path.is_file():
        disk_mtime = snap_path.stat().st_mtime
        mem = _CATALOG_CACHE.get(env)
        if mem is not None and mem[0] == disk_mtime:
            last_check_at = mem[1]
            cached_catalog = mem[2]
        else:
            try:
                loaded = load_static_snapshot(snap_path, env=env)
                if _snapshot_is_valid(loaded):
                    cached_catalog = loaded
                    _CATALOG_CACHE[env] = (disk_mtime, 0.0, loaded)
            except Exception as exc:
                log.warning("failed to load static snapshot %s: %s", snap_path, exc)

    if not force_refresh and cached_catalog is not None:
        age = _snapshot_age_seconds(snap_path, cached_catalog)
        now_mono = time.monotonic()
        expired = effective_ttl > 0 and age >= effective_ttl

        if not expired:
            # Periodic lightweight upstream check so new patches sync automatically 1:1,
            # while avoiding redundant probes when the disk snapshot was just synced.
            recently_synced = age < _VERSION_CHECK_COOLDOWN_SEC
            if check_upstream and not recently_synced and (now_mono - last_check_at) >= _VERSION_CHECK_COOLDOWN_SEC:
                try:
                    changed, _ = await _upstream_has_changed(cached_catalog, env)
                    _CATALOG_CACHE[env] = (disk_mtime, now_mono, cached_catalog)
                    if not changed:
                        return cached_catalog
                except Exception as exc:
                    log.debug("upstream version check skipped (%s): %s", env, exc)
                    _CATALOG_CACHE[env] = (disk_mtime, now_mono, cached_catalog)
                    return cached_catalog
            else:
                return cached_catalog

    try:
        catalog, _ = await build_static_catalog_from_remote(env=env)
        save_static_snapshot(catalog, snap_path)
        new_mtime = snap_path.stat().st_mtime
        _CATALOG_CACHE[env] = (new_mtime, time.monotonic(), catalog)
        return catalog
    except Exception as exc:
        if cached_catalog is not None:
            log.warning("remote catalog refresh failed (%s), using cached snapshot: %s", env, exc)
            return cached_catalog
        if snap_path.is_file():
            catalog = load_static_snapshot(snap_path, env=env)
            _CATALOG_CACHE[env] = (snap_path.stat().st_mtime, time.monotonic(), catalog)
            return catalog
        raise


async def get_pbe_catalog(
    force_refresh: bool = False,
    *,
    ttl_seconds: float | None = None,
    check_upstream: bool = True,
) -> StaticCatalog:
    """Convenience wrapper returning the Set 19 PBE StaticCatalog."""
    effective_ttl = (
        float(ttl_seconds)
        if ttl_seconds is not None
        else float(os.getenv("PBE_TTL_SECONDS", "3600"))
    )
    return await get_static_catalog(
        force_refresh=force_refresh,
        ttl_seconds=effective_ttl,
        check_upstream=check_upstream,
        env="pbe",
    )


__all__ = [
    "AUGMENT_ALIASES",
    "CDRAGON_STYLE_TO_CANONICAL",
    "DDRAGON_CDN_BASE",
    "DDRAGON_VERSIONS_URL",
    "ITEM_ALIASES",
    "METATFT_CDN_BASE",
    "MT_EN_URL",
    "MT_LIVE_EN_URL",
    "MT_LIVE_VI_URL",
    "MT_PBE_EN_URL",
    "MT_PBE_VI_URL",
    "MT_VI_URL",
    "ROLE_LABELS",
    "ROLE_LABELS_VI",
    "StaticCatalog",
    "TFT_SET",
    "TFT_SET_NAME",
    "TRAIT_ALIASES",
    "TRAIT_BREAKPOINT_OVERRIDES",
    "TRAIT_STYLE_RANK",
    "build_static_catalog_from_remote",
    "build_trait_effects",
    "check_upstream_version_fingerprint",
    "clean_tft_text",
    "compact_key",
    "ddragon_img_url",
    "derive_damage_type",
    "discover_ddragon_versions",
    "enrich_champion_skill_from_plain",
    "enrich_champion_stats",
    "extract_trait_breakpoint_styles",
    "format_augment_desc_rich",
    "format_role_vi",
    "get_pbe_catalog",
    "get_snapshot_path",
    "get_static_catalog",
    "infer_trait_breakpoint_styles",
    "load_static_snapshot",
    "map_cdragon_trait_style",
    "norm_text",
    "parse_champion_skill_rich",
    "parse_item_stats",
    "parse_release_version",
    "resolve_icon_url",
    "resolve_trait_style",
    "safe_asset_id",
    "save_static_snapshot",
    "sort_trait_summaries",
    "strip_accents",
    "trait_summary_sort_key",
]
