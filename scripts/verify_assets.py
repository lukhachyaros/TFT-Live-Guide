#!/usr/bin/env python3
"""Verify Set 19 static snapshot, optional comps snapshot, and local WebP asset integrity."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.static_data import StaticCatalog, get_snapshot_path, load_static_snapshot  # noqa: E402

EXPECTED_MIN_COUNTS = {
    "champions": 94,
    "traits": 50,
    "items": 171,
}
EXPECTED_DIMENSIONS = {
    "champions": (96, 96),
    "traits": (48, 48),
    "items": (64, 64),
}


def _web_root() -> Path:
    web_dir = os.getenv("WEB_DIR", "").strip()
    if web_dir:
        base = Path(web_dir)
        if not base.is_absolute():
            base = ROOT / base
        return base
    return ROOT / "web"


def _resolve_icon_path(icon_url: str, web_root: Path) -> Path | None:
    if not icon_url or icon_url.startswith(("http://", "https://")):
        return None
    rel = icon_url.lstrip("/")
    return web_root / rel


def _check_webp(path: Path, expected_kind: str) -> str | None:
    if not path.is_file():
        return f"Missing asset file: {path}"
    if path.stat().st_size == 0:
        return f"Empty asset file: {path}"
    try:
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            if img.format != "WEBP":
                return f"Invalid format ({img.format}) for {path}, expected WEBP"
            expected_size = EXPECTED_DIMENSIONS.get(expected_kind)
            if expected_size and img.size != expected_size:
                return f"Unexpected dimensions {img.size} for {path}, expected {expected_size}"
            if expected_kind == "traits" and "A" not in img.getbands():
                return f"Trait icon {path} is missing alpha channel (mode={img.mode})"
    except Exception as exc:  # noqa: BLE001
        return f"Corrupt/undecodable WebP {path}: {exc}"
    return None


def verify_assets_integrity(
    catalog: StaticCatalog,
    comps: list[Any] | None = None,
    *,
    web_root: Path | None = None,
) -> tuple[bool, list[str]]:
    """Validate catalog entities, local WebP files, and optional comp references."""
    errors: list[str] = []
    root = web_root or _web_root()

    if len(catalog.champions) < EXPECTED_MIN_COUNTS["champions"]:
        errors.append(
            f"Expected at least {EXPECTED_MIN_COUNTS['champions']} champions, got {len(catalog.champions)}"
        )
    if len(catalog.traits) < EXPECTED_MIN_COUNTS["traits"]:
        errors.append(
            f"Expected at least {EXPECTED_MIN_COUNTS['traits']} traits, got {len(catalog.traits)}"
        )
    if len(catalog.items) < EXPECTED_MIN_COUNTS["items"]:
        errors.append(
            f"Expected at least {EXPECTED_MIN_COUNTS['items']} items, got {len(catalog.items)}"
        )

    groups: tuple[tuple[str, dict[str, Any]], ...] = (
        ("champions", catalog.champions),
        ("traits", catalog.traits),
        ("items", catalog.items),
    )
    for kind, entities in groups:
        for eid, entity in entities.items():
            icon_url = getattr(entity, "icon_url", "")
            if not icon_url.startswith("/static/assets/") or not icon_url.endswith(".webp"):
                errors.append(f"{kind}/{eid} has invalid local icon_url: {icon_url!r}")
                continue
            if icon_url.startswith(("http://", "https://")):
                errors.append(f"{kind}/{eid} has forbidden external icon_url: {icon_url!r}")
                continue
            asset_path = _resolve_icon_path(icon_url, root)
            if asset_path is None:
                errors.append(f"{kind}/{eid} could not resolve icon path for {icon_url!r}")
                continue
            err = _check_webp(asset_path, kind)
            if err:
                errors.append(f"{kind}/{eid}: {err}")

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
                    champ = catalog.champions.get(cid)
                    if champ is None:
                        errors.append(f"Comp {comp_name!r} references unknown champion_id {cid!r}")
                    else:
                        path = _resolve_icon_path(champ.icon_url, root)
                        if path is None or not path.is_file():
                            errors.append(f"Comp {comp_name!r} champion {cid!r} missing icon file {path}")
            elif units_list is not None:
                for uref in units_list:
                    if catalog.resolve_champion(str(uref)) is None:
                        errors.append(f"Legacy comp {comp_name!r} references unresolvable unit {uref!r}")

            if isinstance(core_items, dict):
                for cid, item_ids in core_items.items():
                    if catalog.champions.get(cid) is None and catalog.resolve_champion(str(cid)) is None:
                        errors.append(f"Comp {comp_name!r} core_items references unknown champion {cid!r}")
                    for iid in item_ids or []:
                        item = catalog.items.get(iid)
                        if item is None:
                            errors.append(f"Comp {comp_name!r} core_items[{cid!r}] references unknown item {iid!r}")
                        else:
                            path = _resolve_icon_path(item.icon_url, root)
                            if path is None or not path.is_file():
                                errors.append(f"Comp {comp_name!r} item {iid!r} missing icon file {path}")

            for tr in comp_traits:
                t_icon = tr.get("icon_url", "") if isinstance(tr, dict) else getattr(tr, "icon_url", "")
                if t_icon.startswith(("http://", "https://")):
                    errors.append(f"Comp {comp_name!r} trait has external icon_url: {t_icon!r}")

    return (len(errors) == 0, errors)


def _load_comps_from_disk() -> list[dict[str, Any]] | None:
    snap_dir = os.getenv("SNAPSHOT_DIR", "").strip()
    comps_snap = (
        (Path(snap_dir) if Path(snap_dir).is_absolute() else ROOT / snap_dir) / "comps_set19.json"
        if snap_dir
        else ROOT / "data" / "snapshots" / "comps_set19.json"
    )
    fallback_comps = ROOT / "data" / "comps.json"

    loaded: list[dict[str, Any]] = []
    found_any = False
    for path in (comps_snap, fallback_comps):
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
    snap_path = get_snapshot_path()
    if not snap_path.is_file():
        print(f"ERROR: Static snapshot not found at {snap_path}", file=sys.stderr)
        return 1

    catalog = load_static_snapshot(snap_path)
    comps = _load_comps_from_disk()
    ok, errors = verify_assets_integrity(catalog, comps=comps)

    if not ok:
        print(f"Asset verification FAILED with {len(errors)} error(s):", file=sys.stderr)
        for err in errors[:50]:
            print(f"  - {err}", file=sys.stderr)
        if len(errors) > 50:
            print(f"  ... and {len(errors) - 50} more.", file=sys.stderr)
        return 1

    comps_msg = f", {len(comps)} comp entries checked" if comps is not None else ""
    print(
        f"Asset verification PASSED: {len(catalog.champions)} champions, "
        f"{len(catalog.traits)} traits, {len(catalog.items)} items, "
        f"{len(catalog.augments)} augments{comps_msg}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
