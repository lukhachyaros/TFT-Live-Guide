"""Static catalog loader, normalizer, and entity resolver for TFT Set 19 (Prismatic Tour)."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .schemas import Champion, ChampionSkill, CompTraitSummary, Item, Trait

ROOT = Path(__file__).resolve().parent.parent
DDRAGON_VERSION = os.getenv("TFT_DDRAGON_VERSION", "16.24.1")
TFT_SET = 19
TFT_SET_NAME = "Prismatic Tour"
TFT_PATCH = os.getenv("TFT_PATCH", "19.1c")

DD_BASE = f"https://ddragon.leagueoflegends.com/cdn/{DDRAGON_VERSION}"
DD_CHAMP_EN_URL = f"{DD_BASE}/data/en_US/tft-champion.json"
DD_CHAMP_VI_URL = f"{DD_BASE}/data/vi_VN/tft-champion.json"
DD_TRAIT_EN_URL = f"{DD_BASE}/data/en_US/tft-trait.json"
DD_TRAIT_VI_URL = f"{DD_BASE}/data/vi_VN/tft-trait.json"
DD_ITEM_EN_URL = f"{DD_BASE}/data/en_US/tft-item.json"
DD_ITEM_VI_URL = f"{DD_BASE}/data/vi_VN/tft-item.json"
MT_EN_URL = "https://data.metatft.com/lookups/TFTSet19_latest_en_us.json"
MT_VI_URL = "https://data.metatft.com/lookups/TFTSet19_latest_vi_vn.json"

# Riot's TFTSet19_latest trait JSON carries a sentinel minUnits=0 for Beach Pop;
# live Set 19 Patch 19.1c activates Beach Pop at 3 / 5 / 7 units.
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
}


def get_snapshot_path() -> Path:
    """Resolve the path to `data/snapshots/static_set19.json`."""
    raw_dir = os.getenv("SNAPSHOT_DIR", "").strip()
    if raw_dir:
        base = Path(raw_dir)
        if not base.is_absolute():
            base = ROOT / base
        return base / "static_set19.json"
    return ROOT / "data" / "snapshots" / "static_set19.json"


def safe_asset_id(raw_id: str) -> str:
    """Convert an entity ID into a deterministic filesystem/URL-safe token."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", raw_id.strip())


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


def _format_number(value: float, fmt: str | None = None, precision: int | None = None) -> str:
    """Format a TFT numeric curve or attribute value according to template format."""
    fmt_low = (fmt or "").lower()
    if fmt_low in ("p", "percent"):
        num = value * 100.0
        suffix = "%"
    elif fmt_low == "percentminusone":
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
    # Champions typically carry 3 playable star levels (+ optional 4-star); show 1..3 when distinct.
    trimmed = values[:3] if len(values) >= 3 else values
    rendered = [_format_number(float(v), fmt=fmt, precision=precision) for v in trimmed]
    if len(set(rendered)) == 1:
        return rendered[0]
    return "/".join(rendered)


def _extract_curve_series(
    curve_table: dict[str, Any] | None,
    curve_values: dict[str, Any] | None,
    row: str,
    column: int | None = None,
) -> list[float]:
    """Extract numeric star-level values for a `<TFTCurveTable row='...'/>` reference."""
    entries = None
    if curve_table and row in curve_table:
        entries = curve_table[row]
    elif curve_values and row in curve_values:
        entries = curve_values[row]
    if not isinstance(entries, list) or not entries:
        return []

    by_star: dict[int, float] = {}
    for pair in entries:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            star = int(pair[0])
            val = float(pair[1])
            by_star[star] = val

    if not by_star:
        return []

    if column is not None:
        if column in by_star:
            return [by_star[column]]
        # Nearest lower key <= column
        candidates = [k for k in sorted(by_star) if k <= column]
        if candidates:
            return [by_star[candidates[-1]]]
        return [next(iter(by_star.values()))]

    # Expand star levels 1..3 if sparse (e.g. [[1, 6], [4, 6]] -> [6, 6, 6])
    max_star = max(by_star)
    if max_star <= 1:
        return [by_star[max_star]]
    out: list[float] = []
    sorted_keys = sorted(by_star)
    last_val = by_star[sorted_keys[0]]
    for star in (1, 2, 3):
        if star in by_star:
            last_val = by_star[star]
        out.append(last_val)
    return out


def _parse_attrs(tag: str) -> dict[str, str]:
    """Parse XML-like tag attributes."""
    return {m.group(1).lower(): m.group(2) for m in re.finditer(r'([A-Za-z0-9_]+)="([^"]*)"', tag)}


def clean_tft_text(
    raw: str | None,
    *,
    curve_table: dict[str, Any] | None = None,
    curve_values: dict[str, Any] | None = None,
    attr_values: dict[str, Any] | None = None,
) -> str:
    """Resolve TFT curve/attribute tags and strip Riot XML markup into readable text."""
    if not raw:
        return ""

    def replace_curve(match: re.Match[str]) -> str:
        attrs = _parse_attrs(match.group(0))
        row = attrs.get("row", "")
        fmt = attrs.get("format")
        col = int(attrs["column"]) if attrs.get("column", "").isdigit() else None
        prec = int(attrs["precision"]) if attrs.get("precision", "").isdigit() else None
        series = _extract_curve_series(curve_table, curve_values, row, column=col)
        rendered = _format_series(series, fmt=fmt, precision=prec)
        return rendered if rendered else row

    def replace_attr(match: re.Match[str]) -> str:
        attrs = _parse_attrs(match.group(0))
        attr_id = attrs.get("attributeid", "")
        fmt = attrs.get("format")
        prec = int(attrs["precision"]) if attrs.get("precision", "").isdigit() else None
        fallback_row = attrs.get("fallbackrow", "")
        if attr_values and attr_id in attr_values and isinstance(attr_values[attr_id], list):
            vals = [float(v) for v in attr_values[attr_id]]
            rendered = _format_series(vals, fmt=fmt, precision=prec)
            if rendered:
                return rendered
        if fallback_row:
            series = _extract_curve_series(curve_table, curve_values, fallback_row)
            rendered = _format_series(series, fmt=fmt, precision=prec)
            if rendered:
                return rendered
        return "0"

    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"<TFTCurveTable\b[^>]*/?>", replace_curve, text, flags=re.IGNORECASE)
    text = re.sub(r"<TFTAttribute\b[^>]*/?>", replace_attr, text, flags=re.IGNORECASE)
    # Remove dynamic in-game "Current: ..." / "Hiện tại: ..." counter lines that only apply mid-match.
    text = re.sub(
        r"(?:<Rules>)?\s*(?:Current|Hiện tại):[^\n]*(?:</>|)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"%i:[^%\s]+%", "", text)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.split("\n")]
    collapsed: list[str] = []
    for line in lines:
        if line or (collapsed and collapsed[-1] != ""):
            collapsed.append(line)
    return "\n".join(collapsed).strip()


def _format_role(raw_role: str | None) -> str:
    """Normalize Riot role identifier into a readable label."""
    if not raw_role:
        return "carry"
    if raw_role in ROLE_LABELS:
        return ROLE_LABELS[raw_role]
    cleaned = raw_role.removeprefix("DA_Role_")
    cleaned = re.sub(r"_(Manaless|Ammo|Time)$", "", cleaned)
    spaced = re.sub(r"(?<!^)([A-Z])", r" \1", cleaned).strip()
    return spaced or "carry"


def _classify_item(item_id: str, name_en: str, tags: list[str], components: list[str]) -> str:
    """Classify an item into component, craftable, emblem, artifact, radiant, support, consumable, or special."""
    tag_set = set(tags)
    id_low = item_id.lower()
    name_low = name_en.lower()
    if "Component" in tag_set or "Item.Equippable.Item.Component" in tag_set or item_id.startswith("DA_Component_"):
        return "component"
    if "Emblem" in tag_set or "Item.Equippable.Item.Emblem" in tag_set or "emblem" in id_low or "emblem" in name_low:
        return "emblem"
    if "Radiant" in tag_set or "Item.Equippable.Item.Radiant" in tag_set or "radiant" in id_low:
        return "radiant"
    if "Artifact" in tag_set or "Item.Equippable.Item.Artifact" in tag_set or "artifact" in id_low:
        return "artifact"
    if "Item.Equippable.Item.Support" in tag_set:
        return "support"
    if (
        "Consumable" in tag_set
        or "Item.Equippable.Consumable" in tag_set
        or "consumable" in id_low
        or item_id == "DA_Reforger"
        or "selector" in id_low
        or "contract" in id_low
        or (item_id.startswith("DA_IonicSpark19_") and "emblem" not in id_low)
    ):
        return "consumable"
    if "Item.Equippable.Item.Craftable" in tag_set or len(components) == 2 or "tactician" in id_low:
        return "craftable"
    return "special"


class StaticCatalog:
    """In-memory Set 19 catalog with fast resolution and trait calculation."""

    def __init__(
        self,
        champions: dict[str, Champion],
        traits: dict[str, Trait],
        items: dict[str, Item],
        augments: dict[str, str],
        *,
        set_number: int = TFT_SET,
        set_name: str = TFT_SET_NAME,
        patch: str = TFT_PATCH,
        updated_at: str = "",
        champion_aliases: dict[str, str] | None = None,
        augment_en: dict[str, str] | None = None,
    ) -> None:
        self.set = set_number
        self.set_name = set_name
        self.patch = patch
        self.updated_at = updated_at or datetime.now(timezone.utc).isoformat()
        self.champions = champions
        self.traits = traits
        self.items = items
        self.augments = augments
        self._champion_aliases = champion_aliases or {}
        self._augment_en = augment_en or {}

        self._champ_exact: dict[str, Champion] = {}
        self._champ_compact: dict[str, Champion] = {}
        self._champ_fallback: dict[str, Champion] = {}
        self._trait_exact: dict[str, Trait] = {}
        self._trait_compact: dict[str, Trait] = {}
        self._item_exact: dict[str, Item] = {}
        self._item_compact: dict[str, Item] = {}
        self._augment_index: dict[str, str] = {}
        self._build_indexes()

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

        # Register explicit assetName/characterName aliases (e.g., DA_Ahri19 -> DA_19_Ahri)
        for alias, cid in self._champion_aliases.items():
            champ = self.champions.get(cid)
            if not champ:
                continue
            self._champ_exact.setdefault(alias.lower(), champ)
            self._champ_compact.setdefault(compact_key(alias), champ)

        # Register stripped ID fallbacks only when unambiguous (low priority)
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
        for aid, name_vi in self.augments.items():
            display = name_vi or self._augment_en.get(aid) or aid
            self._augment_index[aid] = display
            self._augment_index[aid.lower()] = display
            self._augment_index[compact_key(aid)] = display
            stripped = re.sub(r"^(?:da_19_|da_|tft19_augment_|tft_augment_|tft_)", "", aid.lower())
            if stripped:
                self._augment_index.setdefault(compact_key(stripped), display)
            if name_vi:
                self._augment_index.setdefault(norm_text(name_vi), display)
                self._augment_index.setdefault(compact_key(name_vi), display)
            name_en = self._augment_en.get(aid)
            if name_en:
                self._augment_index.setdefault(norm_text(name_en), display)
                self._augment_index.setdefault(compact_key(name_en), display)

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

        # Dynamic prefix/suffix stripping for unseen source prefixes (TFT19_*, DA_19_*, etc.)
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

    def resolve_augment(self, ref: str) -> str:
        """Resolve an augment ID/name to its canonical localized display name, or clean input fallback."""
        if not ref or not isinstance(ref, str):
            return ""
        raw = ref.strip()
        if not raw:
            return ""

        if raw in self._augment_index:
            return self._augment_index[raw]
        low = raw.lower()
        if low in self._augment_index:
            return self._augment_index[low]

        n_key = norm_text(raw)
        if n_key in self._augment_index:
            return self._augment_index[n_key]

        c_key = compact_key(raw)
        if c_key in self._augment_index:
            return self._augment_index[c_key]

        dyn = re.sub(r"^(?:da19|da|tft19augment|tftaugment|tft)", "", c_key)
        if dyn and dyn in self._augment_index:
            return self._augment_index[dyn]

        # Clean human-readable fallback if an unknown augment ID appears
        if raw.startswith(("DA_", "TFT_")):
            cleaned = re.sub(r"^(?:DA_19_|DA_|TFT19_Augment_|TFT_Augment_|TFT_)", "", raw)
            return re.sub(r"(?<!^)([A-Z])", r" \1", cleaned).replace("_", " ").strip()
        return raw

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
            summaries.append(
                CompTraitSummary(
                    id=tid,
                    name=trait.name,
                    count=count,
                    active_breakpoint=active_bp,
                    breakpoints=list(trait.breakpoints),
                    icon_url=trait.icon_url,
                )
            )

        summaries.sort(
            key=lambda s: (
                s.active_breakpoint is None,
                -(s.active_breakpoint or 0),
                -s.count,
                s.name,
            )
        )
        return summaries

    def to_snapshot_dict(self) -> dict[str, Any]:
        """Serialize the static catalog into a JSON-safe snapshot dict (zero external URLs)."""
        return {
            "set": self.set,
            "set_name": self.set_name,
            "patch": self.patch,
            "ddragon_version": DDRAGON_VERSION,
            "updated_at": self.updated_at,
            "champions": [c.model_dump() for c in sorted(self.champions.values(), key=lambda x: (x.cost, x.name))],
            "traits": [t.model_dump() for t in sorted(self.traits.values(), key=lambda x: x.name)],
            "items": [i.model_dump() for i in sorted(self.items.values(), key=lambda x: (x.category, x.name))],
            "augments": dict(sorted(self.augments.items())),
            "augment_en": dict(sorted(self._augment_en.items())),
            "champion_aliases": dict(sorted(self._champion_aliases.items())),
        }

    @classmethod
    def from_snapshot_dict(cls, payload: dict[str, Any]) -> StaticCatalog:
        """Hydrate a StaticCatalog from a serialized snapshot dict."""
        champions = {c["id"]: Champion.model_validate(c) for c in payload.get("champions", [])}
        traits = {t["id"]: Trait.model_validate(t) for t in payload.get("traits", [])}
        items = {i["id"]: Item.model_validate(i) for i in payload.get("items", [])}
        augments = {str(k): str(v) for k, v in (payload.get("augments") or {}).items()}
        augment_en = {str(k): str(v) for k, v in (payload.get("augment_en") or {}).items()}
        champion_aliases = {str(k): str(v) for k, v in (payload.get("champion_aliases") or {}).items()}
        return cls(
            champions=champions,
            traits=traits,
            items=items,
            augments=augments,
            set_number=int(payload.get("set", TFT_SET)),
            set_name=str(payload.get("set_name", TFT_SET_NAME)),
            patch=str(payload.get("patch", TFT_PATCH)),
            updated_at=str(payload.get("updated_at", "")),
            champion_aliases=champion_aliases,
            augment_en=augment_en,
        )


def _disambiguate_champion_names(
    dd_champ_en: dict[str, Any],
    dd_champ_vi: dict[str, Any],
    mt_units_en: dict[str, dict[str, Any]],
    traits_by_id: dict[str, Trait],
) -> tuple[dict[str, str], dict[str, str]]:
    """Disambiguate duplicate champion names (e.g. Akali K/DA vs True Damage) via distinguishing trait."""
    en_counts: dict[str, int] = {}
    vi_counts: dict[str, int] = {}
    for cid, entry in dd_champ_en.items():
        en_name = str(entry.get("name") or cid).strip()
        vi_name = str((dd_champ_vi.get(cid) or {}).get("name") or en_name).strip()
        en_counts[en_name] = en_counts.get(en_name, 0) + 1
        vi_counts[vi_name] = vi_counts.get(vi_name, 0) + 1

    resolved_en: dict[str, str] = {}
    resolved_vi: dict[str, str] = {}
    for cid, entry in dd_champ_en.items():
        en_name = str(entry.get("name") or cid).strip()
        vi_name = str((dd_champ_vi.get(cid) or {}).get("name") or en_name).strip()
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


async def build_static_catalog_from_remote(
    timeout_seconds: float = 30.0,
) -> tuple[StaticCatalog, dict[str, dict[str, str]]]:
    """Fetch Set 19 metadata from Riot Data Dragon 16.24.1 and MetaTFT lookups."""
    urls = {
        "dd_champ_en": DD_CHAMP_EN_URL,
        "dd_champ_vi": DD_CHAMP_VI_URL,
        "dd_trait_en": DD_TRAIT_EN_URL,
        "dd_trait_vi": DD_TRAIT_VI_URL,
        "dd_item_en": DD_ITEM_EN_URL,
        "dd_item_vi": DD_ITEM_VI_URL,
        "mt_en": MT_EN_URL,
        "mt_vi": MT_VI_URL,
    }
    headers = {"User-Agent": os.getenv("USER_AGENT", "TFT-Live-Guide/2.0 (+local-analytics)")}
    raw: dict[str, Any] = {}
    async with httpx.AsyncClient(timeout=timeout_seconds, headers=headers, follow_redirects=True) as client:
        for key, url in urls.items():
            resp = await client.get(url)
            resp.raise_for_status()
            raw[key] = resp.json()

    dd_champ_en: dict[str, Any] = raw["dd_champ_en"]["data"]
    dd_champ_vi: dict[str, Any] = raw["dd_champ_vi"]["data"]
    dd_trait_en: dict[str, Any] = raw["dd_trait_en"]["data"]
    dd_trait_vi: dict[str, Any] = raw["dd_trait_vi"]["data"]
    dd_item_en: dict[str, Any] = raw["dd_item_en"]["data"]
    dd_item_vi: dict[str, Any] = raw["dd_item_vi"]["data"]

    mt_units_en = {u["apiName"]: u for u in raw["mt_en"].get("units", []) if u.get("apiName")}
    mt_units_vi = {u["apiName"]: u for u in raw["mt_vi"].get("units", []) if u.get("apiName")}
    mt_traits_en = {t["apiName"]: t for t in raw["mt_en"].get("traits", []) if t.get("apiName")}
    mt_traits_vi = {t["apiName"]: t for t in raw["mt_vi"].get("traits", []) if t.get("apiName")}
    mt_items_en = {i["apiName"]: i for i in raw["mt_en"].get("items", []) if i.get("apiName")}
    mt_items_vi = {i["apiName"]: i for i in raw["mt_vi"].get("items", []) if i.get("apiName")}

    asset_sources: dict[str, dict[str, str]] = {"champions": {}, "traits": {}, "items": {}}

    # 1. Traits (canonical 50 traits from Data Dragon 16.24.1)
    traits: dict[str, Trait] = {}
    for tid, d_en in dd_trait_en.items():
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

        raw_desc = m_vi.get("desc") or m_en.get("desc") or ""
        curve_t = m_vi.get("curveTable") or m_en.get("curveTable")
        curve_v = m_vi.get("curveValues") or m_en.get("curveValues")
        desc = clean_tft_text(raw_desc, curve_table=curve_t, curve_values=curve_v)

        sid = safe_asset_id(tid)
        img_full = (d_en.get("image") or {}).get("full") or f"{tid}.png"
        asset_sources["traits"][sid] = f"{DD_BASE}/img/tft-trait/{img_full}"

        traits[tid] = Trait(
            id=tid,
            name=name_vi,
            name_en=name_en,
            name_vi=name_vi,
            breakpoints=bps,
            icon_url=f"/static/assets/traits/{sid}.webp",
            description=desc,
        )

    # 2. Champions (strictly the 94 canonical Set 19 units from Data Dragon 16.24.1)
    champ_names_en, champ_names_vi = _disambiguate_champion_names(
        dd_champ_en, dd_champ_vi, mt_units_en, traits
    )
    champions: dict[str, Champion] = {}
    champion_aliases: dict[str, str] = {}

    for cid, d_en in dd_champ_en.items():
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
        skill_desc = clean_tft_text(
            skill_desc_raw,
            curve_table=m_vi.get("curveTable") or m_en.get("curveTable"),
            curve_values=m_vi.get("curveValues") or m_en.get("curveValues"),
            attr_values=ab_vi.get("attributeValues") or ab_en.get("attributeValues"),
        )

        sid = safe_asset_id(cid)
        img_meta = d_en.get("image") or {}
        # Prefer Data Dragon's 128x128 square portrait (`image.icon`) when available, falling back to `image.full`.
        img_name = img_meta.get("icon") or img_meta.get("full") or f"{cid}.png"
        asset_sources["champions"][sid] = f"{DD_BASE}/img/tft-champion/{img_name}"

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
            cost=int(d_en.get("cost") or m_en.get("cost") or 1),
            traits=trait_ids,
            trait_names=trait_names,
            icon_url=f"/static/assets/champions/{sid}.webp",
            role=_format_role(m_en.get("role")),
            range=int(rng) if isinstance(rng, (int, float)) and rng > 0 else 1,
            skill=ChampionSkill(
                name=skill_name,
                desc=skill_desc,
                mana_start=mana_start,
                mana_max=mana_max,
            ),
            is_unlockable=bool(m_en.get("unlock")),
        )

    # 3. Items (all 171 Data Dragon items + extra Set 19 items/emblems in TFTSet19_latest)
    items: dict[str, Item] = {}
    all_item_ids = sorted(set(dd_item_en.keys()) | set(mt_items_en.keys()))
    for iid in all_item_ids:
        d_en = dd_item_en.get(iid) or {}
        d_vi = dd_item_vi.get(iid) or {}
        m_en = mt_items_en.get(iid) or {}
        m_vi = mt_items_vi.get(iid) or {}

        name_en = str(d_en.get("name") or m_en.get("name") or iid).strip()
        name_vi = str(d_vi.get("name") or m_vi.get("name") or name_en).strip()
        components = [str(c) for c in (m_en.get("composition") or []) if c]
        tags = [str(t) for t in (m_en.get("tags") or []) if t]

        raw_desc = m_vi.get("desc") or m_en.get("desc") or ""
        desc = clean_tft_text(
            raw_desc,
            curve_table=m_vi.get("curveTable") or m_en.get("curveTable"),
            curve_values=m_vi.get("curveValues") or m_en.get("curveValues"),
            attr_values=m_vi.get("attributeValues") or m_en.get("attributeValues"),
        )

        sid = safe_asset_id(iid)
        if iid in dd_item_en and (dd_item_en[iid].get("image") or {}).get("full"):
            img_full = dd_item_en[iid]["image"]["full"]
            asset_sources["items"][sid] = f"{DD_BASE}/img/tft-item/{img_full}"
        else:
            # Items only present in TFTSet19_latest (e.g. DA_GlitterBomb19_Emblem, DA_Artifact_SnipersFocus)
            asset_sources["items"][sid] = f"https://cdn.metatft.com/file/metatft/items/{iid.lower()}.png"

        items[iid] = Item(
            id=iid,
            name=name_vi,
            name_en=name_en,
            name_vi=name_vi,
            icon_url=f"/static/assets/items/{sid}.webp",
            components=components,
            desc=desc,
            category=_classify_item(iid, name_en, tags, components),
        )

    # 4. Augments (372 Set 19 augments)
    augments: dict[str, str] = {}
    augment_en: dict[str, str] = {}
    mt_aug_vi = {a["apiName"]: a for a in raw["mt_vi"].get("augments", []) if a.get("apiName")}
    for aug in raw["mt_en"].get("augments", []):
        aid = aug.get("apiName")
        if not aid:
            continue
        name_en = str(aug.get("name") or aid).strip()
        name_vi = str((mt_aug_vi.get(aid) or {}).get("name") or name_en).strip()
        augments[aid] = name_vi
        augment_en[aid] = name_en

    catalog = StaticCatalog(
        champions=champions,
        traits=traits,
        items=items,
        augments=augments,
        set_number=TFT_SET,
        set_name=TFT_SET_NAME,
        patch=TFT_PATCH,
        updated_at=datetime.now(timezone.utc).isoformat(),
        champion_aliases=champion_aliases,
        augment_en=augment_en,
    )
    return catalog, asset_sources


def save_static_snapshot(catalog: StaticCatalog, path: Path | None = None) -> Path:
    """Persist StaticCatalog atomically to `data/snapshots/static_set19.json`."""
    target = path or get_snapshot_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(catalog.to_snapshot_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


def load_static_snapshot(path: Path | None = None) -> StaticCatalog:
    """Load StaticCatalog from `data/snapshots/static_set19.json`."""
    target = path or get_snapshot_path()
    payload = json.loads(target.read_text(encoding="utf-8"))
    return StaticCatalog.from_snapshot_dict(payload)


def _snapshot_is_valid(catalog: StaticCatalog) -> bool:
    """Sanity-check loaded snapshot counts and guarantee zero external icon URLs."""
    if len(catalog.champions) < 90 or len(catalog.traits) < 45 or len(catalog.items) < 150:
        return False
    for group in (catalog.champions.values(), catalog.traits.values(), catalog.items.values()):
        for obj in group:
            if obj.icon_url.startswith(("http://", "https://")):
                return False
    return True


_CATALOG_CACHE: tuple[float, StaticCatalog] | None = None


async def get_static_catalog(force_refresh: bool = False) -> StaticCatalog:
    """Return the Set 19 StaticCatalog, reading from snapshot or fetching live when needed."""
    global _CATALOG_CACHE
    snap_path = get_snapshot_path()

    if not force_refresh and snap_path.is_file():
        mtime = snap_path.stat().st_mtime
        if _CATALOG_CACHE is not None and _CATALOG_CACHE[0] == mtime:
            return _CATALOG_CACHE[1]
        catalog = load_static_snapshot(snap_path)
        if _snapshot_is_valid(catalog):
            _CATALOG_CACHE = (mtime, catalog)
            return catalog

    try:
        catalog, _ = await build_static_catalog_from_remote()
        save_static_snapshot(catalog, snap_path)
        _CATALOG_CACHE = (snap_path.stat().st_mtime, catalog)
        return catalog
    except Exception:
        if snap_path.is_file():
            catalog = load_static_snapshot(snap_path)
            _CATALOG_CACHE = (snap_path.stat().st_mtime, catalog)
            return catalog
        raise


__all__ = [
    "StaticCatalog",
    "build_static_catalog_from_remote",
    "clean_tft_text",
    "compact_key",
    "get_snapshot_path",
    "get_static_catalog",
    "load_static_snapshot",
    "norm_text",
    "safe_asset_id",
    "save_static_snapshot",
    "strip_accents",
]
