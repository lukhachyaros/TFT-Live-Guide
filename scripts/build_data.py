#!/usr/bin/env python3
"""Build offline & GitHub Pages JSON bundles in web/data/ and data/snapshots/.

Generates:
  - web/data/champions.json
  - web/data/traits.json
  - web/data/items.json
  - web/data/augments.json
  - web/data/comps.json (+ comps_set19.json)
  - web/data/pbe_catalog.json
  - web/data/pbe_changes.json
  - web/data/health.json
  - web/data/knowledge_base.json
  - web/data/static_set19.json
  - web/data/stats_units.json
  - web/data/stats_items.json
  - web/data/stats_traits.json
  - web/data/explorer_dataset.json

When BUILD_LIVE_COMPS=1, refreshes Set 19 Live catalog, PBE catalog, Live comps
(from MetaTFT / OP.GG / TFTAcademy / TFTactics), Riot Patch Notes + PBE diff 1:1,
and live Set 19 unit/item/trait/explorer statistics.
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
from app.emblem_advisor import export_full_unlock_bundle  # noqa: E402
from app.knowledge_base import build_kb_export_payload  # noqa: E402
from app.merger import enrich_comps  # noqa: E402
from app.pbe import (  # noqa: E402
    build_pbe_changes,
    load_pbe_changes_snapshot,
    save_pbe_changes_snapshot,
)
from app.schemas import Comp, PbeCatalogResponse, PbeChangesResponse  # noqa: E402
from app.sources import create_pipeline  # noqa: E402
from app.static_data import (  # noqa: E402
    TRUSTED_ICON_PREFIXES,
    StaticCatalog,
    get_pbe_catalog,
    get_snapshot_path,
    get_static_catalog,
    load_static_snapshot,
)
from app.stats_engine import create_stats_engine  # noqa: E402
from scripts.verify_assets import verify_assets_integrity  # noqa: E402

MIN_CHAMPIONS = 94
MIN_TRAITS = 50
MIN_ITEMS = 170
MIN_AUGMENTS = 340


def _write_json(path: Path, payload: Any, *, pretty: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        if pretty:
            text = json.dumps(payload, ensure_ascii=False, indent=2)
        else:
            text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


async def _load_live_and_pbe_data(
    cfg: Settings,
    *,
    force_live: bool,
) -> tuple[StaticCatalog, StaticCatalog | None, dict[str, Any], PbeChangesResponse | None]:
    # 1. Live static catalog
    static_path = cfg.snapshot_dir / f"static_set{cfg.tft_set}.json"
    if not force_live and static_path.is_file():
        catalog = load_static_snapshot(static_path, env="live")
    else:
        catalog = await get_static_catalog(force_refresh=force_live, env="live")

    # 2. PBE static catalog
    pbe_catalog: StaticCatalog | None = None
    pbe_snap = get_snapshot_path("pbe")
    try:
        if not force_live and pbe_snap.is_file():
            pbe_catalog = load_static_snapshot(pbe_snap, env="pbe")
        else:
            pbe_catalog = await get_pbe_catalog(force_refresh=force_live)
    except Exception as exc:
        print(f"Warning: PBE catalog fetch failed ({exc}); continuing without fresh PBE catalog", file=sys.stderr)
        if pbe_snap.is_file():
            pbe_catalog = load_static_snapshot(pbe_snap, env="pbe")

    # 3. Live comps bundle
    comps_payload: dict[str, Any] | None = None
    if force_live:
        try:
            pipeline = create_pipeline(cfg)
            bundle = await pipeline.get_bundle(force_refresh=True)
            if bundle.comps:
                comps_payload = bundle.model_dump()
        except Exception as exc:
            print(f"Warning: live comps refresh failed ({exc}); falling back to local snapshot", file=sys.stderr)

    if comps_payload is None:
        for candidate in (cfg.snapshot_dir / f"comps_set{cfg.tft_set}.json", cfg.comps_file):
            if not candidate.is_file():
                continue
            payload = json.loads(candidate.read_text(encoding="utf-8"))
            if isinstance(payload, list) and payload:
                comps_payload = {
                    "set": cfg.tft_set,
                    "set_name": catalog.set_name,
                    "patch": catalog.patch or cfg.tft_patch,
                    "comps": payload,
                }
                break
            if isinstance(payload, dict) and isinstance(payload.get("comps"), list) and payload["comps"]:
                comps_payload = payload
                break

    if comps_payload is None:
        raise SystemExit(
            "No valid Set 19 compositions snapshot found in data/snapshots/comps_set19.json or data/comps.json"
        )

    # 4. Patch notes + Live-vs-PBE diff
    pbe_changes: PbeChangesResponse | None = None
    pbe_changes_snap = cfg.snapshot_dir / f"pbe_changes_set{cfg.tft_set}.json"
    if not force_live and pbe_changes_snap.is_file():
        pbe_changes = load_pbe_changes_snapshot(pbe_changes_snap)

    if pbe_changes is None or force_live:
        try:
            pbe_changes = await build_pbe_changes(catalog)
            save_pbe_changes_snapshot(pbe_changes, pbe_changes_snap)
        except Exception as exc:
            print(f"Warning: PBE changes build failed ({exc}); checking disk snapshot", file=sys.stderr)
            pbe_changes = load_pbe_changes_snapshot(pbe_changes_snap)

    return catalog, pbe_catalog, comps_payload, pbe_changes


def _synthesize_sources(comps_payload: dict[str, Any], default_patch: str) -> dict[str, Any]:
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
            "patch": comps_payload.get("patch") or default_patch,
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
    if len(catalog.augments) < MIN_AUGMENTS:
        raise SystemExit(f"Expected >= {MIN_AUGMENTS} augments, got {len(catalog.augments)}")

    for group in (
        catalog.champions.values(),
        catalog.traits.values(),
        catalog.items.values(),
        catalog.augments.values(),
    ):
        for entity in group:
            if not entity.icon_url.startswith(TRUSTED_ICON_PREFIXES):
                raise SystemExit(f"Untrusted icon_url in bundle for {entity.id}: {entity.icon_url!r}")
            if entity.online_icon_url and not entity.online_icon_url.startswith(
                ("https://ddragon.leagueoflegends.com/", "https://cdn.metatft.com/")
            ):
                raise SystemExit(f"Untrusted online_icon_url in bundle for {entity.id}: {entity.online_icon_url!r}")

    comps = comps_payload.get("comps") or []
    if not comps:
        raise SystemExit("Compositions list is empty")


def _build_pbe_catalog_payload(pbe_catalog: StaticCatalog) -> dict[str, Any]:
    champs = sorted(pbe_catalog.champions.values(), key=lambda c: (c.cost, c.name))
    traits = sorted(pbe_catalog.traits.values(), key=lambda t: t.name)
    items = sorted(pbe_catalog.items.values(), key=lambda i: (i.category, i.name))
    augs = sorted(pbe_catalog.augments.values(), key=lambda a: a.name)
    model = PbeCatalogResponse(
        env="pbe",
        set=pbe_catalog.set,
        set_name=pbe_catalog.set_name,
        patch=pbe_catalog.patch,
        version=pbe_catalog.pbe_version or pbe_catalog.patch,
        release=pbe_catalog.pbe_release,
        ddragon_version=pbe_catalog.ddragon_version,
        updated_at=pbe_catalog.updated_at,
        counts={
            "champions": len(champs),
            "traits": len(traits),
            "items": len(items),
            "augments": len(augs),
        },
        champions=champs,
        traits=traits,
        items=items,
        augments=augs,
    )
    return model.model_dump()


def main() -> int:
    cfg = get_settings()
    out_dir = cfg.web_dir / "data"
    force_live = os.getenv("BUILD_LIVE_COMPS") == "1"

    catalog, pbe_catalog, comps_payload, pbe_changes = asyncio.run(
        _load_live_and_pbe_data(cfg, force_live=force_live)
    )
    catalog.refresh_local_icon_urls(cfg.web_dir)
    if pbe_catalog is not None:
        pbe_catalog.refresh_local_icon_urls(cfg.web_dir)

    _validate_offline_payloads(catalog, comps_payload)

    static_dict = catalog.to_snapshot_dict()
    raw_comps = comps_payload.get("comps") or []
    enriched_models = enrich_comps(
        [c if isinstance(c, Comp) else Comp.model_validate(c) for c in raw_comps],
        catalog,
    )
    comps_list = [c.model_dump() for c in enriched_models]
    comps_payload = {**comps_payload, "comps": comps_list}
    patch = comps_payload.get("patch") or catalog.patch or cfg.tft_patch
    updated_at = comps_payload.get("updated_at") or catalog.updated_at

    assets_ok, asset_errors = verify_assets_integrity(
        catalog,
        comps=comps_list,
        web_root=cfg.web_dir,
    )
    if not assets_ok:
        print(f"Warning: asset verification reported {len(asset_errors)} issue(s):", file=sys.stderr)
        for err in asset_errors[:10]:
            print(f"  - {err}", file=sys.stderr)

    health_payload = {
        "ok": bool(catalog.champions and comps_list),
        "set": catalog.set,
        "set_name": catalog.set_name,
        "patch": patch,
        "live_version": catalog.live_version,
        "pbe_version": (pbe_catalog.pbe_version if pbe_catalog else "") or catalog.pbe_version,
        "ddragon_version": catalog.ddragon_version,
        "ddragon_prev_version": catalog.ddragon_prev_version,
        "live_release": catalog.live_release,
        "pbe_release": (pbe_catalog.pbe_release if pbe_catalog else "") or catalog.pbe_release,
        "synced_at": catalog.synced_at or updated_at,
        "auto_sync_interval_sec": cfg.auto_sync_interval_sec,
        "updated_at": updated_at,
        "cache_ttl_seconds": cfg.static_ttl_seconds,
        "using_snapshot": False,
        "assets_verified": assets_ok,
        "counts": {
            "champions": len(catalog.champions),
            "traits": len(catalog.traits),
            "items": len(catalog.items),
            "augments": len(catalog.augments),
            "comps": len(comps_list),
        },
        "sources": _synthesize_sources(comps_payload, patch),
    }

    kb_payload = build_kb_export_payload(catalog, comps=enriched_models)
    missing_rich = sum(1 for a in static_dict["augments"] if not a.get("desc_rich"))
    if missing_rich:
        raise SystemExit(f"Expected all augments to have desc_rich populated ({missing_rich} missing)")
    missing_trait_desc = sum(1 for t in static_dict["traits"] if not t.get("description_vi") or not t.get("desc_rich"))
    if missing_trait_desc:
        raise SystemExit(f"Expected all traits to have description_vi & desc_rich ({missing_trait_desc} missing)")
    missing_trait_effects = sum(
        1 for t in static_dict["traits"] if len(t.get("breakpoints") or []) >= 2 and not t.get("effects")
    )
    if missing_trait_effects:
        raise SystemExit(
            f"Expected all multi-breakpoint traits to have effects populated ({missing_trait_effects} missing)"
        )
    missing_item_desc = sum(1 for i in static_dict["items"] if not i.get("desc_vi") or not i.get("desc_rich"))
    if missing_item_desc:
        raise SystemExit(f"Expected all items to have desc_vi & desc_rich ({missing_item_desc} missing)")
    items_with_stats = sum(1 for i in static_dict["items"] if i.get("stats"))
    if items_with_stats < 140:
        raise SystemExit(f"Expected >= 140 items with parsed base stats, got {items_with_stats}")
    missing_rec = sum(
        1 for entry in kb_payload["champion_bis"].values() if not entry.get("recommended_items")
    )
    if missing_rec:
        raise SystemExit(f"Expected all KB champion_bis entries to have recommended_items ({missing_rec} missing)")

    _write_json(out_dir / "static_set19.json", static_dict)
    _write_json(out_dir / "champions.json", static_dict["champions"])
    _write_json(out_dir / "traits.json", static_dict["traits"])
    _write_json(out_dir / "items.json", static_dict["items"])
    _write_json(out_dir / "augments.json", static_dict["augments"])
    _write_json(out_dir / "comps_set19.json", comps_payload)
    _write_json(out_dir / "comps.json", comps_payload)
    _write_json(out_dir / "health.json", health_payload)
    _write_json(out_dir / "knowledge_base.json", kb_payload)
    _write_json(out_dir / "unlocks.json", export_full_unlock_bundle(catalog))

    if pbe_catalog is not None:
        _write_json(out_dir / "pbe_catalog.json", _build_pbe_catalog_payload(pbe_catalog))

    if pbe_changes is not None:
        _write_json(out_dir / "pbe_changes.json", pbe_changes.model_dump())

    # 5. Live Set 19 Stats (Units, Items, Traits) & Explorer baseline dataset
    stats_engine = create_stats_engine(cfg)
    stats_bundle = asyncio.run(
        stats_engine.get_all_stats(
            catalog,
            enriched_models,
            rank="diamond_plus",
            days=2,
            force_refresh=force_live,
        )
    )
    _write_json(out_dir / "stats_units.json", stats_bundle.units.model_dump())
    _write_json(out_dir / "stats_items.json", stats_bundle.items.model_dump())
    _write_json(out_dir / "stats_traits.json", stats_bundle.traits.model_dump())
    _write_json(out_dir / "explorer_dataset.json", stats_bundle.explorer_dataset)

    # Ensure data/comps.json is also refreshed when live build runs
    if force_live:
        _write_json(cfg.comps_file, comps_payload, pretty=True)

    generated_routes = _generate_static_route_pages(cfg.web_dir, comps_list, patch)

    pn_total = pbe_changes.patch_notes.summary.get("total", 0) if pbe_changes else 0
    pbe_total = pbe_changes.pbe_diff.summary.get("total", 0) if pbe_changes else 0
    print(
        f"Generated web/data/ + {generated_routes} static route pages for Set {catalog.set} ({catalog.set_name}, Live Patch {patch} / "
        f"{catalog.live_version}, PBE {health_payload['pbe_version']}, DD {catalog.ddragon_version}): "
        f"{len(catalog.champions)} champions, {len(catalog.traits)} traits, "
        f"{len(catalog.items)} items, {len(catalog.augments)} augments, "
        f"{len(comps_list)} comps, {len(stats_bundle.units.units)} unit stats "
        f"({stats_bundle.units.total_games} games), {len(stats_bundle.traits.tiers)} trait tiers, "
        f"{pn_total} patch-note entries, {pbe_total} PBE diffs "
        f"(assets_verified={assets_ok})"
    )
    return 0


def _file_short_hash(path: Path) -> str:
    """Return an 8-char SHA-256 digest of a file for automatic cache busting."""
    import hashlib

    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def _rewrite_relative_assets(
    html_text: str,
    depth: int,
    *,
    css_ver: str = "",
    js_ver: str = "",
    stats_css_ver: str = "",
    stats_js_ver: str = "",
    explorer_js_ver: str = "",
) -> str:
    """Adjust relative asset, cache-buster query, and top-route paths for nested static route entry pages."""
    css_assets = (
        ("styles.css", f"?v={css_ver}" if css_ver else ""),
        ("stats.css", f"?v={stats_css_ver}" if stats_css_ver else ""),
    )
    js_assets = (
        ("app.js", f"?v={js_ver}" if js_ver else ""),
        ("stats_pages.js", f"?v={stats_js_ver}" if stats_js_ver else ""),
        ("explorer.js", f"?v={explorer_js_ver}" if explorer_js_ver else ""),
    )
    out = html_text
    if depth <= 0:
        for fname, query in css_assets:
            out = out.replace(f'href="./{fname}"', f'href="./{fname}{query}"')
            out = out.replace(f"href='./{fname}'", f"href='./{fname}{query}'")
        for fname, query in js_assets:
            out = out.replace(f'src="./{fname}"', f'src="./{fname}{query}"')
            out = out.replace(f"src='./{fname}'", f"src='./{fname}{query}'")
        return out

    prefix = "../" * depth
    for fname, query in css_assets:
        out = out.replace(f'href="./{fname}"', f'href="{prefix}{fname}{query}"')
        out = out.replace(f'href="./{fname}?', f'href="{prefix}{fname}?')
        out = out.replace(f"href='./{fname}'", f"href='{prefix}{fname}{query}'")
    for fname, query in js_assets:
        out = out.replace(f'src="./{fname}"', f'src="{prefix}{fname}{query}"')
        out = out.replace(f'src="./{fname}?', f'src="{prefix}{fname}?')
        out = out.replace(f"src='./{fname}'", f"src='{prefix}{fname}{query}'")

    for attr in ("src", "href", "poster", "data-src", "data-online-src", "data-alt-online-src"):
        for folder in ("static/", "data/"):
            out = out.replace(f'{attr}="./{folder}', f'{attr}="{prefix}{folder}')
            out = out.replace(f'{attr}="/{folder}', f'{attr}="{prefix}{folder}')
            out = out.replace(f'{attr}="{folder}', f'{attr}="{prefix}{folder}')
            out = out.replace(f"{attr}='./{folder}", f"{attr}='{prefix}{folder}")
            out = out.replace(f"{attr}='/{folder}", f"{attr}='{prefix}{folder}")
            out = out.replace(f"{attr}='{folder}", f"{attr}='{prefix}{folder}")
    out = out.replace('url("./static/', f'url("{prefix}static/')
    out = out.replace("url('./static/", f"url('{prefix}static/")
    out = out.replace("url(./static/", f"url({prefix}static/")
    for slug in (
        "tier-list",
        "units",
        "items",
        "traits",
        "explorer",
        "emblems",
        "unlocks",
        "builder",
        "patch-notes",
        "pbe",
        "player",
        "live",
    ):
        out = out.replace(f'href="./{slug}"', f'href="{prefix}{slug}"')
    return out


def _replace_title(html_text: str, title: str) -> str:
    import html as html_lib
    import re

    safe_title = html_lib.escape(title, quote=False)
    return re.sub(r"<title>.*?</title>", f"<title>{safe_title}</title>", html_text, count=1, flags=re.DOTALL)


def _generate_static_route_pages(web_dir: Path, comps_list: list[dict[str, Any]], patch: str) -> int:
    """Materialize real HTTP 200 entry HTML pages for GitHub Pages multi-route navigation."""
    index_path = web_dir / "index.html"
    if not index_path.is_file():
        return 0
    base_html = index_path.read_text(encoding="utf-8")
    css_ver = _file_short_hash(web_dir / "styles.css")
    js_ver = _file_short_hash(web_dir / "app.js")
    stats_css_ver = _file_short_hash(web_dir / "stats.css")
    stats_js_ver = _file_short_hash(web_dir / "stats_pages.js")
    explorer_js_ver = _file_short_hash(web_dir / "explorer.js")

    top_routes: list[tuple[str, str]] = [
        ("tier-list", f"Tier List Đội Hình TFT Set 19 (Patch {patch}) — TFT Live Guide"),
        ("units", f"Thống Kê Tướng TFT Set 19 (Patch {patch}) — TFT Live Guide"),
        ("items", f"Thống Kê Trang Bị TFT Set 19 (Patch {patch}) — TFT Live Guide"),
        ("traits", f"Thống Kê Tộc / Hệ TFT Set 19 (Patch {patch}) — TFT Live Guide"),
        ("explorer", f"Explorer & Phòng Lab Off-Meta TFT Set 19 (Patch {patch}) — TFT Live Guide"),
        ("emblems", f"Tư Vấn Đội Hình Theo Ấn Set 19 (Patch {patch}) — TFT Live Guide"),
        ("unlocks", f"Mở Khóa Smeech, Collab → Sona & Tướng Đặc Biệt Set 19 (Patch {patch}) — TFT Live Guide"),
        ("builder", f"Bàn Cờ 4x7 & Gợi Ý Đội Hình Set 19 (Patch {patch}) — TFT Live Guide"),
        ("patch-notes", f"Bản Cập Nhật TFT {patch} — TFT Live Guide"),
        ("pbe", "Cập Nhật PBE TFT Set 19 — TFT Live Guide"),
        ("player", "Tra Cứu Riot#ID & AI Coach TFT Set 19 — TFT Live Guide"),
        ("live", "Xem Trực Tiếp Từng Vòng & AI Live Coach TFT Set 19 — TFT Live Guide"),
    ]
    count = 0
    for route_slug, title in top_routes:
        out_file = web_dir / route_slug / "index.html"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_html = _replace_title(
            _rewrite_relative_assets(
                base_html,
                depth=1,
                css_ver=css_ver,
                js_ver=js_ver,
                stats_css_ver=stats_css_ver,
                stats_js_ver=stats_js_ver,
                explorer_js_ver=explorer_js_ver,
            ),
            title,
        )
        out_file.write_text(out_html, encoding="utf-8")
        count += 1

    # Generate direct HTTP 200 guide pages for every comp (/comp/<id>/)
    comp_root = web_dir / "comp"
    comp_root.mkdir(parents=True, exist_ok=True)
    valid_slugs: set[str] = set()
    for comp in comps_list:
        raw_id = str(comp.get("id") or "").strip()
        if not raw_id or "/" in raw_id or "\\" in raw_id or ".." in raw_id:
            continue
        valid_slugs.add(raw_id)
        comp_name = str(comp.get("name") or raw_id).strip()
        comp_tier = str(comp.get("tier") or "").strip().upper()
        tier_prefix = f"[Tier {comp_tier}] " if comp_tier else ""
        comp_title = f"{tier_prefix}{comp_name} — Hướng Dẫn Đội Hình TFT Patch {patch}"
        out_file = comp_root / raw_id / "index.html"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_html = _replace_title(
            _rewrite_relative_assets(
                base_html,
                depth=2,
                css_ver=css_ver,
                js_ver=js_ver,
                stats_css_ver=stats_css_ver,
                stats_js_ver=stats_js_ver,
                explorer_js_ver=explorer_js_ver,
            ),
            comp_title,
        )
        out_file.write_text(out_html, encoding="utf-8")
        count += 1

    # Prune stale comp folders if a comp was removed in a newer patch
    for child in comp_root.iterdir():
        if child.is_dir() and child.name not in valid_slugs:
            import shutil

            shutil.rmtree(child, ignore_errors=True)

    return count


if __name__ == "__main__":
    sys.exit(main())
