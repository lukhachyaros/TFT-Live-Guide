#!/usr/bin/env python3
"""Build offline JSON bundles in web/data/ from Set 19 static & comps snapshots.

Reads `data/snapshots/static_set19.json` and `data/snapshots/comps_set19.json`
(falling back to `data/comps.json`, and fetching Set 19 static catalog from
Riot Data Dragon / MetaTFT lookups only if static_set19.json does not exist).
Never accesses Set 18 CommunityDragon payloads.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings, get_settings  # noqa: E402
from app.sources import create_pipeline  # noqa: E402
from app.static_data import StaticCatalog, get_static_catalog, load_static_snapshot  # noqa: E402

MIN_CHAMPIONS = 94
MIN_TRAITS = 50
MIN_ITEMS = 171


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _load_static(snapshot_dir: Path) -> StaticCatalog:
    static_path = snapshot_dir / "static_set19.json"
    if static_path.is_file():
        return load_static_snapshot(static_path)
    return asyncio.run(get_static_catalog(force_refresh=False))


def _load_live_bundle(cfg: Settings) -> dict[str, Any] | None:
    if os.getenv("BUILD_LIVE_COMPS") != "1":
        return None
    try:
        pipeline = create_pipeline(cfg)
        bundle = asyncio.run(pipeline.get_bundle(force_refresh=True))
        if bundle.comps:
            return bundle.model_dump()
    except Exception as exc:
        print(f"Warning: live comps refresh failed during build_data ({exc}); using local snapshot", file=sys.stderr)
    return None


def _load_comps(cfg: Settings) -> dict[str, Any]:
    live_payload = _load_live_bundle(cfg)
    if live_payload is not None:
        return live_payload

    for candidate in (cfg.snapshot_dir / f"comps_set{cfg.tft_set}.json", cfg.comps_file):
        if not candidate.is_file():
            continue
        payload = json.loads(candidate.read_text(encoding="utf-8"))
        if isinstance(payload, list) and payload:
            return {
                "set": cfg.tft_set,
                "set_name": "Prismatic Tour",
                "patch": cfg.tft_patch,
                "comps": payload,
            }
        if isinstance(payload, dict) and isinstance(payload.get("comps"), list) and payload["comps"]:
            return payload
    raise SystemExit("No valid Set 19 compositions snapshot found in data/snapshots/comps_set19.json or data/comps.json")


def _synthesize_sources(comps_payload: dict[str, Any]) -> dict[str, Any]:
    existing = comps_payload.get("sources")
    if isinstance(existing, dict) and existing:
        return existing

    counts: dict[str, int] = {}
    latest_by_source: dict[str, str] = {}
    for comp in comps_payload.get("comps") or []:
        contributing = comp.get("sources_contributing") or ([comp.get("source")] if comp.get("source") else [])
        fetched_at = comp.get("fetched_at") or ""
        for src in contributing:
            counts[src] = counts.get(src, 0) + 1
            if fetched_at > latest_by_source.get(src, ""):
                latest_by_source[src] = fetched_at

    return {
        src: {
            "name": src,
            "url": "",
            "ok": True,
            "comps_count": cnt,
            "latency_ms": None,
            "patch": comps_payload.get("patch") or "19.1c",
            "fetched_at": latest_by_source.get(src) or comps_payload.get("updated_at"),
            "error": None,
        }
        for src, cnt in sorted(counts.items())
    }


def _validate_offline_payloads(catalog: StaticCatalog, comps_payload: dict[str, Any]) -> None:
    if catalog.set != 19:
        raise SystemExit(f"Expected TFT Set 19, got Set {catalog.set}")
    if len(catalog.champions) < MIN_CHAMPIONS:
        raise SystemExit(f"Expected >= {MIN_CHAMPIONS} champions, got {len(catalog.champions)}")
    if len(catalog.traits) < MIN_TRAITS:
        raise SystemExit(f"Expected >= {MIN_TRAITS} traits, got {len(catalog.traits)}")
    if len(catalog.items) < MIN_ITEMS:
        raise SystemExit(f"Expected >= {MIN_ITEMS} items, got {len(catalog.items)}")

    for group in (catalog.champions.values(), catalog.traits.values(), catalog.items.values()):
        for entity in group:
            if entity.icon_url.startswith(("http://", "https://")):
                raise SystemExit(f"External icon_url forbidden in offline bundle: {entity.icon_url}")

    comps = comps_payload.get("comps") or []
    if not comps:
        raise SystemExit("Compositions list is empty")


def main() -> int:
    cfg = get_settings()
    out_dir = cfg.web_dir / "data"

    catalog = _load_static(cfg.snapshot_dir)
    comps_payload = _load_comps(cfg)
    _validate_offline_payloads(catalog, comps_payload)

    static_dict = catalog.to_snapshot_dict()
    augments_list = [
        {
            "id": aid,
            "name": name_vi,
            "name_vi": name_vi,
            "name_en": catalog._augment_en.get(aid, name_vi),
        }
        for aid, name_vi in sorted(catalog.augments.items(), key=lambda kv: kv[1])
    ]

    comps_list = comps_payload.get("comps") or []
    patch = comps_payload.get("patch") or catalog.patch or cfg.tft_patch
    updated_at = comps_payload.get("updated_at") or catalog.updated_at
    health_payload = {
        "ok": bool(catalog.champions and comps_list),
        "set": catalog.set,
        "set_name": catalog.set_name,
        "patch": patch,
        "updated_at": updated_at,
        "cache_ttl_seconds": cfg.static_ttl_seconds,
        "using_snapshot": False,
        "assets_verified": True,
        "counts": {
            "champions": len(catalog.champions),
            "traits": len(catalog.traits),
            "items": len(catalog.items),
            "augments": len(catalog.augments),
            "comps": len(comps_list),
        },
        "sources": _synthesize_sources(comps_payload),
    }

    _write_json(out_dir / "static_set19.json", static_dict)
    _write_json(out_dir / "champions.json", static_dict["champions"])
    _write_json(out_dir / "traits.json", static_dict["traits"])
    _write_json(out_dir / "items.json", static_dict["items"])
    _write_json(out_dir / "augments.json", augments_list)
    _write_json(out_dir / "comps_set19.json", comps_payload)
    _write_json(out_dir / "comps.json", comps_payload)
    _write_json(out_dir / "health.json", health_payload)

    print(
        f"Generated web/data/ for Set {catalog.set} ({catalog.set_name}, Patch {patch}): "
        f"{len(catalog.champions)} champions, {len(catalog.traits)} traits, "
        f"{len(catalog.items)} items, {len(catalog.augments)} augments, "
        f"{len(comps_list)} comps"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
