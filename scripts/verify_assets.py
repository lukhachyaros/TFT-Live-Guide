#!/usr/bin/env python3
"""Verify authentic local WebP assets, static catalog snapshots, and web/data bundles.

Validates all four icon categories (`champions`, `traits`, `items`, `augments`) for:
- Minimum expected Set 19 entity coverage (>=94 champions, >=50 traits, >=170 items, >=340 augments)
- Authentic, decodable WebP format with exact target dimensions and alpha channel on traits
- Non-blank / non-tiny / non-placeholder visual entropy (rejects empty, solid, or synthetic stubs)
- Authentic local `/static/assets/*.webp` paths and trusted official CDN `online_icon_url` fields
  (`https://ddragon.leagueoflegends.com/` and `https://cdn.metatft.com/`)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ALL_KINDS: tuple[str, ...] = ("champions", "traits", "items", "augments")
ASSET_FOLDER_KINDS: tuple[str, ...] = ("champions", "traits", "items", "augments", "abilities")
EXPECTED_MIN_COUNTS: dict[str, int] = {
    "champions": 94,
    "traits": 50,
    "items": 170,
    "augments": 340,
    "abilities": 101,
}
EXPECTED_DIMENSIONS: dict[str, tuple[int, int]] = {
    "champions": (96, 96),
    "traits": (48, 48),
    "items": (64, 64),
    "augments": (96, 96),
    "abilities": (64, 64),
}
MIN_FILE_BYTES: dict[str, int] = {
    "champions": 400,
    "traits": 200,
    "items": 400,
    "augments": 400,
    "abilities": 300,
}
MIN_DISTINCT_COLORS: dict[str, int] = {
    "champions": 16,
    "traits": 8,
    "items": 16,
    "augments": 16,
    "abilities": 12,
}
MIN_PIXEL_STDDEV = 10.0

ALLOWED_ONLINE_CDN_PREFIXES: tuple[str, ...] = (
    "https://ddragon.leagueoflegends.com/",
    "https://cdn.metatft.com/",
)

# In-process stat-keyed cache so repeated /api/health calls stay fast while catching any file change.
_WEBP_CHECK_CACHE: dict[tuple[str, int, int, str], str | None] = {}


def safe_id(raw_id: str) -> str:
    """Convert an entity API name into a deterministic filesystem/URL-safe token."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", raw_id.strip())


def _web_root(web_dir_override: str | None = None) -> Path:
    web_dir = (web_dir_override or os.getenv("WEB_DIR", "")).strip()
    if web_dir:
        base = Path(web_dir)
        if not base.is_absolute():
            base = ROOT / base
        return base
    return ROOT / "web"


def _is_trusted_online_url(url: str) -> bool:
    if not url or any(ch.isspace() for ch in url):
        return False
    return url.startswith(ALLOWED_ONLINE_CDN_PREFIXES)


def _is_local_webp_url(url: str) -> bool:
    if not url or url.startswith(("http://", "https://", "data:")):
        return False
    normalized = url.lstrip(".")
    return normalized.startswith("/static/assets/") and normalized.endswith(".webp")


def _resolve_icon_path(icon_url: str, web_root: Path) -> Path | None:
    if not _is_local_webp_url(icon_url):
        return None
    rel = icon_url.lstrip("./")
    return web_root / rel


def _check_webp(path: Path, expected_kind: str, *, use_cache: bool = True) -> str | None:
    if not path.is_file():
        return f"Missing asset file: {path}"
    st = path.stat()
    if st.st_size == 0:
        return f"Empty asset file: {path}"
    min_bytes = MIN_FILE_BYTES.get(expected_kind, 200)
    if st.st_size < min_bytes:
        return f"Suspiciously tiny asset ({st.st_size} B < {min_bytes} B): {path}"

    cache_key = (str(path), st.st_mtime_ns, st.st_size, expected_kind)
    if use_cache and cache_key in _WEBP_CHECK_CACHE:
        return _WEBP_CHECK_CACHE[cache_key]

    err: str | None = None
    try:
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            img.load()
            if img.format != "WEBP":
                err = f"Invalid format ({img.format}) for {path}, expected WEBP"
            else:
                expected_size = EXPECTED_DIMENSIONS.get(expected_kind)
                if expected_size and img.size != expected_size:
                    err = f"Unexpected dimensions {img.size} for {path}, expected {expected_size}"
                elif expected_kind == "traits" and "A" not in img.getbands():
                    err = f"Trait icon {path} is missing alpha channel (mode={img.mode})"
                else:
                    rgba = img.convert("RGBA")
                    stat = ImageStat.Stat(rgba)
                    if expected_kind == "traits":
                        a_min, a_max = rgba.getchannel("A").getextrema()
                        if a_min == a_max or stat.stddev[3] < MIN_PIXEL_STDDEV:
                            err = (
                                f"Suspiciously blank/flat trait icon {path} "
                                f"(alpha range={a_min}..{a_max}, std={stat.stddev[3]:.2f})"
                            )
                    else:
                        max_std = max(stat.stddev)
                        if max_std < MIN_PIXEL_STDDEV:
                            err = f"Suspiciously blank/solid icon {path} (max channel std={max_std:.2f})"

                    if err is None:
                        min_colors = MIN_DISTINCT_COLORS.get(expected_kind, 8)
                        colors = rgba.getcolors(maxcolors=64)
                        if colors is not None and len(colors) < min_colors:
                            err = (
                                f"Suspiciously low-detail/placeholder icon {path} "
                                f"({len(colors)} distinct colors < {min_colors})"
                            )
    except Exception as exc:  # noqa: BLE001
        err = f"Corrupt/undecodable WebP {path}: {exc}"

    if use_cache:
        _WEBP_CHECK_CACHE[cache_key] = err
    return err


def _validate_entity_icons(
    kind: str,
    eid: str,
    icon_url: str,
    online_icon_url: str,
    web_root: Path,
    *,
    use_cache: bool = True,
) -> list[str]:
    errors: list[str] = []

    if online_icon_url:
        if online_icon_url.startswith("data:") or not _is_trusted_online_url(online_icon_url):
            errors.append(f"{kind}/{eid} has untrusted online_icon_url: {online_icon_url!r}")

    if not icon_url:
        errors.append(f"{kind}/{eid} is missing icon_url")
        return errors

    if icon_url.startswith("data:"):
        errors.append(f"{kind}/{eid} has forbidden synthetic/data URI icon_url")
        return errors

    if _is_local_webp_url(icon_url):
        asset_path = _resolve_icon_path(icon_url, web_root)
        if asset_path is None:
            errors.append(f"{kind}/{eid} could not resolve icon path for {icon_url!r}")
        else:
            err = _check_webp(asset_path, kind, use_cache=use_cache)
            if err:
                errors.append(f"{kind}/{eid}: {err}")
    elif _is_trusted_online_url(icon_url):
        # Authentic Riot DDragon / MetaTFT CDN URL allowed as live/PBE fallback.
        pass
    else:
        errors.append(f"{kind}/{eid} has invalid/untrusted icon_url: {icon_url!r}")

    return errors


def verify_asset_folders(
    web_root: Path | None = None,
    *,
    use_cache: bool = False,
) -> tuple[bool, list[str], dict[str, int]]:
    """Verify all local WebP files across champions, traits, items, and augments folders."""
    errors: list[str] = []
    counts: dict[str, int] = {}
    root = web_root or _web_root()
    assets_root = root / "static" / "assets"

    for kind in ASSET_FOLDER_KINDS:
        folder = assets_root / kind
        if not folder.is_dir():
            counts[kind] = 0
            errors.append(f"Missing assets directory: {folder}")
            continue

        # Flag any stray synthetic SVGs or non-WebP image stubs.
        for stray in sorted(folder.iterdir()):
            if stray.is_file() and stray.suffix.lower() not in (".webp",):
                errors.append(f"Unexpected non-WebP file in {kind}/: {stray.name}")

        webp_files = sorted(folder.glob("*.webp"))
        counts[kind] = len(webp_files)
        min_count = EXPECTED_MIN_COUNTS[kind]
        if len(webp_files) < min_count:
            errors.append(f"Expected at least {min_count} {kind} WebP files, found {len(webp_files)}")

        for path in webp_files:
            err = _check_webp(path, kind, use_cache=use_cache)
            if err:
                errors.append(f"{kind}/{path.stem}: {err}")

    manifest_path = assets_root / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict) or not manifest.get("ddragon_version"):
                errors.append(f"Invalid manifest.json missing ddragon_version: {manifest_path}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Corrupt manifest.json at {manifest_path}: {exc}")

    return (len(errors) == 0, errors, counts)


def _extract_catalog_augments(catalog: Any) -> tuple[dict[str, Any], bool]:
    """Extract augment entries from either upgraded structured or legacy string-map StaticCatalog."""
    for attr in ("augment_items", "augment_objects", "augment_catalog", "augments"):
        val = getattr(catalog, attr, None)
        if isinstance(val, dict) and val:
            sample = next(iter(val.values()))
            if not isinstance(sample, str):
                return val, True
        elif isinstance(val, list) and val:
            mapped = {}
            for item in val:
                aid = item.get("id") if isinstance(item, dict) else getattr(item, "id", None)
                if aid:
                    mapped[str(aid)] = item
            if mapped:
                return mapped, True

    raw = getattr(catalog, "augments", None)
    if isinstance(raw, dict):
        return raw, False
    return {}, False


def verify_assets_integrity(
    catalog: Any,
    comps: list[Any] | None = None,
    *,
    web_root: Path | None = None,
) -> tuple[bool, list[str]]:
    """Validate catalog entities (champions/traits/items/augments), local WebP files, and optional comps."""
    errors: list[str] = []
    root = web_root or _web_root()

    champions = getattr(catalog, "champions", {}) or {}
    traits = getattr(catalog, "traits", {}) or {}
    items = getattr(catalog, "items", {}) or {}
    augments_map, augments_structured = _extract_catalog_augments(catalog)

    for kind, collection in (
        ("champions", champions),
        ("traits", traits),
        ("items", items),
        ("augments", augments_map),
    ):
        min_count = EXPECTED_MIN_COUNTS[kind]
        if len(collection) < min_count:
            errors.append(f"Expected at least {min_count} {kind}, got {len(collection)}")

    for kind, entities in (
        ("champions", champions),
        ("traits", traits),
        ("items", items),
    ):
        for eid, entity in entities.items():
            icon_url = (
                entity.get("icon_url", "") if isinstance(entity, dict) else getattr(entity, "icon_url", "")
            ) or ""
            online_url = (
                entity.get("online_icon_url", "")
                if isinstance(entity, dict)
                else getattr(entity, "online_icon_url", "")
            ) or ""
            errors.extend(_validate_entity_icons(kind, str(eid), str(icon_url), str(online_url), root))
            if kind == "champions":
                skill = entity.get("skill") if isinstance(entity, dict) else getattr(entity, "skill", None)
                if skill is not None:
                    sk_icon = (skill.get("icon_url", "") if isinstance(skill, dict) else getattr(skill, "icon_url", "")) or ""
                    sk_online = (skill.get("online_icon_url", "") if isinstance(skill, dict) else getattr(skill, "online_icon_url", "")) or ""
                    if sk_icon or sk_online:
                        errors.extend(_validate_entity_icons("abilities", f"{eid}:skill", str(sk_icon), str(sk_online), root))
                hero = entity.get("hero_augment") if isinstance(entity, dict) else getattr(entity, "hero_augment", None)
                if hero is not None:
                    h_skill = hero.get("skill") if isinstance(hero, dict) else getattr(hero, "skill", None)
                    if h_skill is not None:
                        hk_icon = (h_skill.get("icon_url", "") if isinstance(h_skill, dict) else getattr(h_skill, "icon_url", "")) or ""
                        hk_online = (h_skill.get("online_icon_url", "") if isinstance(h_skill, dict) else getattr(h_skill, "online_icon_url", "")) or ""
                        if hk_icon or hk_online:
                            errors.extend(_validate_entity_icons("abilities", f"{eid}:hero_skill", str(hk_icon), str(hk_online), root))

    for aid, aug in augments_map.items():
        if augments_structured:
            icon_url = (
                aug.get("icon_url", "") if isinstance(aug, dict) else getattr(aug, "icon_url", "")
            ) or ""
            online_url = (
                aug.get("online_icon_url", "")
                if isinstance(aug, dict)
                else getattr(aug, "online_icon_url", "")
            ) or ""
            errors.extend(_validate_entity_icons("augments", str(aid), str(icon_url), str(online_url), root))
        else:
            # Legacy StaticCatalog.augments: dict[str, str] -> verify local WebP exists by safe_id.
            expected_url = f"/static/assets/augments/{safe_id(str(aid))}.webp"
            errors.extend(_validate_entity_icons("augments", str(aid), expected_url, "", root))

    # Validate comps if provided (supports Pydantic Comp models and dict payloads).
    if comps is not None:
        for idx, comp in enumerate(comps):
            if isinstance(comp, dict):
                comp_name = comp.get("name") or f"comp[{idx}]"
                champions_list = comp.get("champions")
                units_list = comp.get("units")
                core_items = comp.get("core_items") or {}
                comp_traits = comp.get("traits") or []
            else:
                comp_name = getattr(comp, "name", f"comp[{idx}]")
                champions_list = getattr(comp, "champions", None)
                units_list = None
                core_items = getattr(comp, "core_items", {}) or {}
                comp_traits = getattr(comp, "traits", []) or []

            if champions_list is not None:
                for cid in champions_list:
                    champ = champions.get(cid)
                    if champ is None:
                        errors.append(f"Comp {comp_name!r} references unknown champion_id {cid!r}")
                    else:
                        c_icon = champ.get("icon_url", "") if isinstance(champ, dict) else getattr(champ, "icon_url", "")
                        if _is_local_webp_url(c_icon):
                            path = _resolve_icon_path(c_icon, root)
                            if path is None or not path.is_file():
                                errors.append(f"Comp {comp_name!r} champion {cid!r} missing icon file {path}")
                        elif not _is_trusted_online_url(c_icon):
                            errors.append(f"Comp {comp_name!r} champion {cid!r} invalid icon_url {c_icon!r}")
            elif units_list is not None:
                resolver = getattr(catalog, "resolve_champion", None)
                for uref in units_list:
                    if resolver is not None and resolver(str(uref)) is None:
                        errors.append(f"Legacy comp {comp_name!r} references unresolvable unit {uref!r}")

            if isinstance(core_items, dict):
                resolver = getattr(catalog, "resolve_champion", None)
                for cid, item_ids in core_items.items():
                    if champions.get(cid) is None and (resolver is None or resolver(str(cid)) is None):
                        errors.append(f"Comp {comp_name!r} core_items references unknown champion {cid!r}")
                    for iid in item_ids or []:
                        item = items.get(iid)
                        if item is None:
                            errors.append(f"Comp {comp_name!r} core_items[{cid!r}] references unknown item {iid!r}")
                        else:
                            i_icon = item.get("icon_url", "") if isinstance(item, dict) else getattr(item, "icon_url", "")
                            if _is_local_webp_url(i_icon):
                                path = _resolve_icon_path(i_icon, root)
                                if path is None or not path.is_file():
                                    errors.append(f"Comp {comp_name!r} item {iid!r} missing icon file {path}")
                            elif not _is_trusted_online_url(i_icon):
                                errors.append(f"Comp {comp_name!r} item {iid!r} invalid icon_url {i_icon!r}")

            for tr in comp_traits:
                t_icon = (tr.get("icon_url", "") if isinstance(tr, dict) else getattr(tr, "icon_url", "")) or ""
                t_online = (
                    tr.get("online_icon_url", "") if isinstance(tr, dict) else getattr(tr, "online_icon_url", "")
                ) or ""
                if t_icon and not (_is_local_webp_url(t_icon) or _is_trusted_online_url(t_icon)):
                    errors.append(f"Comp {comp_name!r} trait has invalid icon_url: {t_icon!r}")
                if t_online and not _is_trusted_online_url(t_online):
                    errors.append(f"Comp {comp_name!r} trait has untrusted online_icon_url: {t_online!r}")

    return (len(errors) == 0, errors)


def verify_web_data_bundles(
    web_root: Path | None = None,
) -> tuple[bool, list[str], dict[str, int]] | None:
    """Validate built `web/data/{champions,traits,items,augments}.json` bundles if present."""
    root = web_root or _web_root()
    data_dir = root / "data"
    if not data_dir.is_dir():
        return None

    present = [kind for kind in ALL_KINDS if (data_dir / f"{kind}.json").is_file()]
    if not present:
        return None

    errors: list[str] = []
    counts: dict[str, int] = {}

    for kind in ALL_KINDS:
        path = data_dir / f"{kind}.json"
        if not path.is_file():
            counts[kind] = 0
            errors.append(f"Missing built bundle file: {path}")
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            counts[kind] = 0
            errors.append(f"Corrupt JSON in {path}: {exc}")
            continue

        entries: list[dict[str, Any]]
        if isinstance(payload, list):
            entries = [e for e in payload if isinstance(e, dict)]
        elif isinstance(payload, dict):
            entries = [v if isinstance(v, dict) else {"id": k, "name": v} for k, v in payload.items()]
        else:
            counts[kind] = 0
            errors.append(f"Unexpected JSON structure in {path}")
            continue

        counts[kind] = len(entries)
        if len(entries) < EXPECTED_MIN_COUNTS[kind]:
            errors.append(
                f"Built {kind}.json has {len(entries)} entries, expected >= {EXPECTED_MIN_COUNTS[kind]}"
            )

        for idx, entry in enumerate(entries):
            eid = str(entry.get("id") or f"{kind}[{idx}]")
            icon_url = str(entry.get("icon_url") or "")
            online_url = str(entry.get("online_icon_url") or "")
            if not icon_url and kind == "augments":
                icon_url = f"/static/assets/augments/{safe_id(eid)}.webp"
            errors.extend(_validate_entity_icons(kind, eid, icon_url, online_url, root))

    # Also validate optional pbe_catalog.json if generated.
    pbe_path = data_dir / "pbe_catalog.json"
    if pbe_path.is_file():
        try:
            pbe_payload = json.loads(pbe_path.read_text(encoding="utf-8"))
            if isinstance(pbe_payload, dict):
                for kind in ALL_KINDS:
                    for idx, entry in enumerate(pbe_payload.get(kind) or []):
                        if not isinstance(entry, dict):
                            continue
                        eid = str(entry.get("id") or f"pbe:{kind}[{idx}]")
                        errors.extend(
                            _validate_entity_icons(
                                kind,
                                f"pbe:{eid}",
                                str(entry.get("icon_url") or ""),
                                str(entry.get("online_icon_url") or ""),
                                root,
                            )
                        )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Corrupt pbe_catalog.json: {exc}")

    return (len(errors) == 0, errors, counts)


def _discover_snapshot_path() -> Path | None:
    snap_dir_env = os.getenv("SNAPSHOT_DIR", "").strip()
    snap_dir = (
        (Path(snap_dir_env) if Path(snap_dir_env).is_absolute() else ROOT / snap_dir_env)
        if snap_dir_env
        else ROOT / "data" / "snapshots"
    )
    if not snap_dir.is_dir():
        return None
    candidates = sorted(snap_dir.glob("static_set*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0] if candidates else None


def _load_comps_from_disk() -> list[dict[str, Any]] | None:
    snap_dir_env = os.getenv("SNAPSHOT_DIR", "").strip()
    snap_dir = (
        (Path(snap_dir_env) if Path(snap_dir_env).is_absolute() else ROOT / snap_dir_env)
        if snap_dir_env
        else ROOT / "data" / "snapshots"
    )
    paths: list[Path] = []
    if snap_dir.is_dir():
        paths.extend(sorted(snap_dir.glob("comps_set*.json")))
    fallback_comps = ROOT / "data" / "comps.json"
    if fallback_comps.is_file():
        paths.append(fallback_comps)

    loaded: list[dict[str, Any]] = []
    found_any = False
    for path in paths:
        if not path.is_file():
            continue
        found_any = True
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, list):
            loaded.extend(payload)
        elif isinstance(payload, dict):
            items = payload.get("comps") or payload.get("results") or []
            if isinstance(items, list):
                loaded.extend(items)
    return loaded if found_any else None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify authentic local WebP icons, static snapshots, and built web/data bundles."
    )
    parser.add_argument(
        "--web-dir",
        type=str,
        default=None,
        help="Optional override for web/ directory (default: WEB_DIR env or ./web).",
    )
    parser.add_argument(
        "--folders-only",
        action="store_true",
        help="Only verify web/static/assets/{champions,traits,items,augments} WebP integrity.",
    )
    args = parser.parse_args()

    web_root = _web_root(args.web_dir)
    all_errors: list[str] = []

    # 1. Always verify all 4 local WebP folders directly on disk.
    folders_ok, folder_errors, folder_counts = verify_asset_folders(web_root=web_root, use_cache=False)
    all_errors.extend(folder_errors)

    summary_counts = dict(folder_counts)
    extra_notes: list[str] = []

    if not args.folders_only:
        # 2. Validate static snapshot + comps if present on disk.
        snap_path = _discover_snapshot_path()
        if snap_path is not None and snap_path.is_file():
            from app.static_data import load_static_snapshot  # noqa: PLC0415

            catalog = load_static_snapshot(snap_path)
            comps = _load_comps_from_disk()
            _, snap_errors = verify_assets_integrity(catalog, comps=comps, web_root=web_root)
            all_errors.extend(snap_errors)
            summary_counts = {
                "champions": len(catalog.champions),
                "traits": len(catalog.traits),
                "items": len(catalog.items),
                "augments": len(catalog.augments),
            }
            if comps is not None:
                extra_notes.append(f"{len(comps)} comp entries checked")
            extra_notes.append(f"snapshot={snap_path.name}")

        # 3. Validate built web/data/*.json bundles if present.
        bundle_result = verify_web_data_bundles(web_root=web_root)
        if bundle_result is not None:
            _, bundle_errors, bundle_counts = bundle_result
            all_errors.extend(bundle_errors)
            extra_notes.append(
                "web/data verified "
                f"({bundle_counts['champions']}/{bundle_counts['traits']}/"
                f"{bundle_counts['items']}/{bundle_counts['augments']})"
            )

    if all_errors:
        print(f"Asset verification FAILED with {len(all_errors)} error(s):", file=sys.stderr)
        for err in all_errors[:50]:
            print(f"  - {err}", file=sys.stderr)
        if len(all_errors) > 50:
            print(f"  ... and {len(all_errors) - 50} more.", file=sys.stderr)
        return 1

    notes_suffix = f" ({', '.join(extra_notes)})" if extra_notes else " (asset folders verified)"
    print(
        f"Asset verification PASSED: {summary_counts['champions']} champions, "
        f"{summary_counts['traits']} traits, {summary_counts['items']} items, "
        f"{summary_counts['augments']} augments{notes_suffix}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
