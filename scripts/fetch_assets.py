#!/usr/bin/env python3
"""Fetch authentic official TFT Set 19 Live + PBE icons and convert them to local WebPs.

Downloads strictly authentic official Riot Data Dragon and MetaTFT CDN artwork for the
union of Set 19 Live (`TFTSet19_latest`), Set 19 PBE (`TFTSet19_pbe`), and the latest
Riot Data Dragon release (resolved dynamically from `versions.json`). Never generates
or synthesizes placeholder images.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
ASSETS_ROOT = ROOT / "web" / "static" / "assets"

DDRAGON_VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json"
METATFT_LIVE_URL = "https://data.metatft.com/lookups/TFTSet19_latest_en_us.json"
METATFT_PBE_URL = "https://data.metatft.com/lookups/TFTSet19_pbe_en_us.json"
METATFT_CDN_BASE = "https://cdn.metatft.com/file/metatft"
CDRAGON_TEXTICONS_URL = "https://raw.communitydragon.org/latest/game/assets/ux/fonts/texticons.png"

# Authentic in-game Riot TFT stat sprites inside TextIcons.png (verified from stylesheet.json)
RIOT_STAT_ICON_SPECS: dict[str, tuple[int, int, int, int]] = {
    "armor": (0, 48, 22, 22),
    "mr": (72, 0, 22, 22),
    "ad": (0, 24, 22, 22),
    "ap": (96, 24, 22, 22),
    "as": (24, 48, 22, 22),
    "hp": (96, 48, 24, 24),
    "mana": (0, 0, 22, 22),
    "manaregen": (24, 0, 22, 22),
    "crit": (72, 48, 22, 22),
    "critdmg": (24, 240, 24, 24),
    "omnivamp": (24, 24, 24, 24),
    "dmgamp": (24, 192, 24, 24),
    "dura": (48, 192, 24, 24),
    "shield": (72, 264, 22, 22),
    "gold": (48, 96, 22, 20),
    "range": (72, 72, 22, 22),
}

ALL_KINDS: tuple[str, ...] = ("champions", "traits", "items", "augments", "abilities")
TARGET_SIZES: dict[str, tuple[int, int]] = {
    "champions": (96, 96),
    "traits": (48, 48),
    "items": (64, 64),
    "augments": (96, 96),
    "abilities": (64, 64),
}


def safe_id(api_name: str) -> str:
    """Convert an entity API name into a deterministic filesystem/URL-safe token."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", api_name.strip())


def _web_assets_root(web_dir_override: str | None = None) -> Path:
    web_dir = (web_dir_override or os.getenv("WEB_DIR", "")).strip()
    if web_dir:
        base = Path(web_dir)
        if not base.is_absolute():
            base = ROOT / base
        return base / "static" / "assets"
    return ASSETS_ROOT


def _build_ipv4_client(timeout: float = 30.0) -> httpx.AsyncClient:
    """Create an AsyncClient bound to IPv4 (0.0.0.0) to avoid IPv6 stalls to DDragon."""
    headers = {
        "User-Agent": os.getenv("USER_AGENT", "TFT-Live-Guide/2.0 (+local-analytics)"),
        "Accept": "application/json,image/png,image/webp,*/*;q=0.8",
    }
    transport = httpx.AsyncHTTPTransport(local_address="0.0.0.0", retries=2)
    limits = httpx.Limits(max_connections=32, max_keepalive_connections=16)
    return httpx.AsyncClient(
        transport=transport,
        timeout=timeout,
        headers=headers,
        follow_redirects=True,
        limits=limits,
    )


def _dd_img_url(dd_ver: str, folder: str, filename: str) -> str:
    """Build a properly URL-encoded Riot Data Dragon image URL (e.g. '+' -> '%2B')."""
    encoded = quote(filename.strip(), safe="")
    return f"https://ddragon.leagueoflegends.com/cdn/{dd_ver}/img/{folder}/{encoded}"


def _clean_icon_stem(raw_icon: str | None) -> str:
    """Normalize a MetaTFT `icon` reference into a lowercase path/stem without extension."""
    if not raw_icon:
        return ""
    cleaned = str(raw_icon).strip().lstrip("/")
    for ext in (".png", ".webp", ".tex", ".dds", ".jpg", ".jpeg"):
        if cleaned.lower().endswith(ext):
            cleaned = cleaned[: -len(ext)]
            break
    return cleaned.lower()


def _quote_path(rel_path: str) -> str:
    return "/".join(quote(seg, safe="") for seg in rel_path.split("/") if seg)


def _center_crop_square(image: Image.Image) -> Image.Image:
    width, height = image.size
    if width == height:
        return image
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    return image.crop((left, top, left + side, top + side))


def _convert_to_webp(raw_bytes: bytes, kind: str, target_path: Path) -> None:
    """Decode authentic official PNG/image bytes and atomically save as normalized WebP."""
    size = TARGET_SIZES[kind]
    with Image.open(BytesIO(raw_bytes)) as img:
        img.load()
        if img.width < 16 or img.height < 16:
            raise ValueError(f"Suspiciously tiny source image ({img.size}) for {kind}/{target_path.stem}")
        rgba = img.convert("RGBA")
        if kind == "traits":
            # Preserve exact trait emblem proportions centered on a transparent 48x48 RGBA canvas.
            if rgba.size[0] != rgba.size[1]:
                contained = ImageOps.contain(rgba, size, method=Image.Resampling.LANCZOS)
                canvas = Image.new("RGBA", size, (0, 0, 0, 0))
                offset = ((size[0] - contained.width) // 2, (size[1] - contained.height) // 2)
                canvas.paste(contained, offset, contained)
                out_img = canvas
            else:
                out_img = rgba.resize(size, Image.Resampling.LANCZOS)
            save_kwargs: dict[str, Any] = {
                "format": "WEBP",
                "lossless": True,
                "quality": 95,
                "method": 6,
            }
        else:
            squared = _center_crop_square(rgba)
            out_img = squared.resize(size, Image.Resampling.LANCZOS)
            save_kwargs = {"format": "WEBP", "quality": 88, "method": 6}

        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.with_name(f".{target_path.stem}.{os.getpid()}.tmp.webp")
        try:
            out_img.save(tmp_path, **save_kwargs)
            tmp_path.replace(target_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)


def _is_valid_existing_webp(path: Path, expected_size: tuple[int, int]) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        with Image.open(path) as img:
            img.load()
            if img.format != "WEBP" or img.size != expected_size:
                return False
            if expected_size == TARGET_SIZES["traits"] and "A" not in img.getbands():
                return False
            return True
    except Exception:
        return False


async def _fetch_json(client: httpx.AsyncClient, url: str) -> Any:
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            await asyncio.sleep(0.5 * (2**attempt))
    raise RuntimeError(f"Failed to fetch JSON from {url}: {last_exc}")


async def _resolve_ddragon_versions(
    client: httpx.AsyncClient,
    version_override: str | None = None,
) -> tuple[str, str | None]:
    versions = await _fetch_json(client, DDRAGON_VERSIONS_URL)
    if not isinstance(versions, list) or not versions:
        raise RuntimeError(f"Unexpected DDragon versions payload: {versions!r}")
    if version_override:
        dd_ver = version_override.strip()
        dd_prev = next((str(v) for v in versions if str(v) != dd_ver), None)
        return dd_ver, dd_prev
    dd_ver = str(versions[0]).strip()
    dd_prev = str(versions[1]).strip() if len(versions) > 1 else None
    return dd_ver, dd_prev


def _dedupe(urls: list[str]) -> list[str]:
    return list(dict.fromkeys(u for u in urls if u))


def _build_asset_plan(
    *,
    dd_ver: str,
    dd_prev_ver: str | None,
    dd_champs: dict[str, Any],
    dd_traits: dict[str, Any],
    dd_items: dict[str, Any],
    dd_augs: dict[str, Any],
    mt_live: dict[str, Any],
    mt_pbe: dict[str, Any] | None,
) -> dict[str, dict[str, list[str]]]:
    """Build {kind: {safe_id: [authentic_candidate_urls...]}} across DDragon + Live + PBE."""
    mt_payloads = [mt_live] + ([mt_pbe] if mt_pbe else [])

    mt_shop_units: dict[str, dict[str, Any]] = {}
    mt_hero_override_units: dict[str, dict[str, Any]] = {}
    mt_traits: dict[str, dict[str, Any]] = {}
    mt_items: dict[str, dict[str, Any]] = {}
    mt_augs: dict[str, list[dict[str, Any]]] = {}

    for payload in mt_payloads:
        for u in payload.get("units", []):
            api = u.get("apiName")
            if not api:
                continue
            if u.get("shopUnit") is True:
                mt_shop_units.setdefault(api, u)
            for asset_nm in u.get("assetNames") or []:
                m_override = re.match(r"^(DA_[A-Za-z0-9_]+)_HeroAugment_?Override$", str(asset_nm), re.IGNORECASE)
                if m_override and m_override.group(1) != api:
                    mt_hero_override_units.setdefault(m_override.group(1), u)
        for t in payload.get("traits", []):
            api = t.get("apiName")
            if api:
                mt_traits.setdefault(api, t)
        for it in payload.get("items", []):
            api = it.get("apiName")
            if api:
                mt_items.setdefault(api, it)
        for aug in payload.get("augments", []):
            api = aug.get("apiName")
            if api:
                mt_augs.setdefault(api, []).append(aug)

    plan: dict[str, dict[str, list[str]]] = {k: {} for k in ALL_KINDS}

    # 1. Champions (96x96 WebP) & Ability Icons (64x64 WebP, base + Hero Augment overrides)
    for api in sorted(set(dd_champs.keys()) | set(mt_shop_units.keys())):
        sid = safe_id(api)
        dd_row = dd_champs.get(api) or {}
        mt_row = mt_shop_units.get(api) or {}
        img_meta = dd_row.get("image") or {}

        candidates: list[str] = []
        if img_meta.get("icon"):
            candidates.append(_dd_img_url(dd_ver, "tft-champion", str(img_meta["icon"])))
        if img_meta.get("full"):
            candidates.append(_dd_img_url(dd_ver, "tft-champion", str(img_meta["full"])))
        candidates.append(f"{METATFT_CDN_BASE}/champions/{quote(api.lower(), safe='')}.png")
        icon_stem = _clean_icon_stem(mt_row.get("icon"))
        if icon_stem:
            q_stem = _quote_path(icon_stem)
            candidates.append(f"{METATFT_CDN_BASE}/champions/{q_stem}.png")
            candidates.append(f"{METATFT_CDN_BASE}/{q_stem}.png")
        plan["champions"][sid] = _dedupe(candidates)

        ab_icon_stem = _clean_icon_stem((mt_row.get("ability") or {}).get("icon"))
        if ab_icon_stem:
            q_ab = _quote_path(ab_icon_stem)
            plan["abilities"][sid] = _dedupe(
                [
                    f"{METATFT_CDN_BASE}/champions/{q_ab}.png",
                    f"{METATFT_CDN_BASE}/augments/{q_ab}.png",
                    f"{METATFT_CDN_BASE}/{q_ab}.png",
                ]
            )

        hero_ab_icon_raw = ""
        for extra_key, extra_val in (mt_row.get("extraAbilities") or {}).items():
            if "heroaugment" in str(extra_key).lower() and isinstance(extra_val, dict):
                hero_ab_icon_raw = str(extra_val.get("icon") or "")
                break
        if not hero_ab_icon_raw and api in mt_hero_override_units:
            hero_ab_icon_raw = str(((mt_hero_override_units[api].get("ability") or {}).get("icon")) or "")
        hero_ab_stem = _clean_icon_stem(hero_ab_icon_raw)
        if hero_ab_stem:
            q_hab = _quote_path(hero_ab_stem)
            plan["abilities"][f"{sid}_HeroAugment"] = _dedupe(
                [
                    f"{METATFT_CDN_BASE}/champions/{q_hab}.png",
                    f"{METATFT_CDN_BASE}/augments/{q_hab}.png",
                    f"{METATFT_CDN_BASE}/{q_hab}.png",
                ]
            )

    # 2. Traits (48x48 lossless RGBA WebP; MetaTFT CDN 256x256 primary -> DDragon fallback)
    for api in sorted(set(dd_traits.keys()) | set(mt_traits.keys())):
        sid = safe_id(api)
        dd_row = dd_traits.get(api) or {}
        mt_row = mt_traits.get(api) or {}
        img_meta = dd_row.get("image") or {}

        candidates = [f"{METATFT_CDN_BASE}/traits/{quote(api.lower(), safe='')}.png"]
        if img_meta.get("full"):
            candidates.append(_dd_img_url(dd_ver, "tft-trait", str(img_meta["full"])))
        icon_stem = _clean_icon_stem(mt_row.get("icon"))
        if icon_stem:
            q_stem = _quote_path(icon_stem)
            candidates.append(f"{METATFT_CDN_BASE}/traits/{q_stem}.png")
            candidates.append(f"{METATFT_CDN_BASE}/{q_stem}.png")
        plan["traits"][sid] = _dedupe(candidates)

    # 3. Items (64x64 WebP; DDragon tft-item/{quote(image.full)} primary -> MetaTFT CDN fallback)
    for api in sorted(set(dd_items.keys()) | set(mt_items.keys())):
        sid = safe_id(api)
        dd_row = dd_items.get(api) or {}
        mt_row = mt_items.get(api) or {}
        img_meta = dd_row.get("image") or {}

        candidates = []
        if img_meta.get("full"):
            candidates.append(_dd_img_url(dd_ver, "tft-item", str(img_meta["full"])))
        candidates.append(f"{METATFT_CDN_BASE}/items/{quote(api.lower(), safe='')}.png")
        icon_stem = _clean_icon_stem(mt_row.get("icon"))
        if icon_stem:
            q_stem = _quote_path(icon_stem)
            candidates.append(f"{METATFT_CDN_BASE}/items/{q_stem}.png")
            candidates.append(f"{METATFT_CDN_BASE}/{q_stem}.png")
        if dd_prev_ver and not img_meta.get("full"):
            candidates.append(_dd_img_url(dd_prev_ver, "tft-item", f"{api}.png"))
        plan["items"][sid] = _dedupe(candidates)

    # 4. Augments (96x96 WebP; DDragon tft-augment/{quote(image.full)} primary -> MetaTFT CDN fallback)
    for api in sorted(set(dd_augs.keys()) | set(mt_augs.keys())):
        sid = safe_id(api)
        dd_row = dd_augs.get(api) or {}
        mt_rows = mt_augs.get(api) or []
        img_meta = dd_row.get("image") or {}

        candidates = []
        if img_meta.get("full"):
            candidates.append(_dd_img_url(dd_ver, "tft-augment", str(img_meta["full"])))
        candidates.append(f"{METATFT_CDN_BASE}/augments/{quote(api.lower(), safe='')}.png")
        for mt_row in mt_rows:
            icon_stem = _clean_icon_stem(mt_row.get("icon"))
            if icon_stem:
                q_stem = _quote_path(icon_stem)
                candidates.append(f"{METATFT_CDN_BASE}/augments/{q_stem}.png")
                candidates.append(f"{METATFT_CDN_BASE}/{q_stem}.png")
        if dd_prev_ver and not img_meta.get("full"):
            candidates.append(_dd_img_url(dd_prev_ver, "tft-augment", f"{api}.png"))
        plan["augments"][sid] = _dedupe(candidates)

    return plan


async def _download_one(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    kind: str,
    sid: str,
    candidates: list[str],
    target_path: Path,
    *,
    force: bool,
) -> tuple[str, str, str, str | None]:
    """Download and convert one authentic asset. Returns (kind, status, sid, source_url_or_err)."""
    expected_size = TARGET_SIZES[kind]
    if not force and _is_valid_existing_webp(target_path, expected_size):
        return (kind, "skipped", sid, None)

    last_err: str | None = None
    async with sem:
        for url in candidates:
            for attempt in range(3):
                try:
                    resp = await client.get(url)
                    if resp.status_code in (403, 404):
                        last_err = f"HTTP {resp.status_code} for {url}"
                        break
                    resp.raise_for_status()
                    _convert_to_webp(resp.content, kind, target_path)
                    return (kind, "downloaded", sid, url)
                except Exception as exc:  # noqa: BLE001
                    last_err = f"{type(exc).__name__}: {exc} ({url})"
                    await asyncio.sleep(0.35 * (2**attempt))

    return (kind, "failed", sid, last_err or f"All {len(candidates)} authentic URLs failed")


def _write_manifest(
    assets_root: Path,
    *,
    dd_ver: str,
    dd_prev_ver: str | None,
    live_release: str,
    pbe_release: str,
) -> Path:
    """Write a lightweight manifest.json indexing all local WebP assets on disk."""
    counts: dict[str, int] = {}
    ids_by_kind: dict[str, list[str]] = {}
    for kind in ALL_KINDS:
        folder = assets_root / kind
        ids = sorted(p.stem for p in folder.glob("*.webp")) if folder.is_dir() else []
        counts[kind] = len(ids)
        ids_by_kind[kind] = ids

    manifest = {
        "ddragon_version": dd_ver,
        "ddragon_prev_version": dd_prev_ver,
        "live_release": live_release,
        "pbe_release": pbe_release,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "authentic_cdns": [
            "https://ddragon.leagueoflegends.com",
            "https://cdn.metatft.com",
        ],
        "dimensions": {k: list(v) for k, v in TARGET_SIZES.items()},
        "counts": counts,
        "ids": ids_by_kind,
    }
    manifest_path = assets_root / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_name(f".manifest.{os.getpid()}.tmp.json")
    try:
        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(manifest_path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return manifest_path


async def run_fetch(
    *,
    force: bool = False,
    only_missing: bool = False,
    kinds: tuple[str, ...] = ALL_KINDS,
    concurrency: int = 16,
    ddragon_version: str | None = None,
    include_pbe: bool = True,
    write_manifest: bool = True,
    web_dir: str | None = None,
) -> int:
    effective_force = bool(force and not only_missing)
    assets_root = _web_assets_root(web_dir)

    async with _build_ipv4_client(timeout=30.0) as client:
        dd_ver, dd_prev_ver = await _resolve_ddragon_versions(client, ddragon_version)
        dd_base = f"https://ddragon.leagueoflegends.com/cdn/{dd_ver}"

        dd_urls = {
            "dd_champ": f"{dd_base}/data/en_US/tft-champion.json",
            "dd_trait": f"{dd_base}/data/en_US/tft-trait.json",
            "dd_item": f"{dd_base}/data/en_US/tft-item.json",
            "dd_aug": f"{dd_base}/data/en_US/tft-augments.json",
            "mt_live": METATFT_LIVE_URL,
        }
        fetched_values = await asyncio.gather(*(_fetch_json(client, u) for u in dd_urls.values()))
        raw = dict(zip(dd_urls.keys(), fetched_values))

        mt_pbe: dict[str, Any] | None = None
        if include_pbe:
            try:
                mt_pbe = await _fetch_json(client, METATFT_PBE_URL)
            except Exception as exc:  # noqa: BLE001
                print(f"Warning: PBE lookup unavailable ({exc}); proceeding with Live + DDragon", file=sys.stderr)

        live_release = str((raw["mt_live"].get("_metadata") or {}).get("release") or "")
        pbe_release = str(((mt_pbe or {}).get("_metadata") or {}).get("release") or "")

        plan = _build_asset_plan(
            dd_ver=dd_ver,
            dd_prev_ver=dd_prev_ver,
            dd_champs=raw["dd_champ"].get("data") or {},
            dd_traits=raw["dd_trait"].get("data") or {},
            dd_items=raw["dd_item"].get("data") or {},
            dd_augs=raw["dd_aug"].get("data") or {},
            mt_live=raw["mt_live"],
            mt_pbe=mt_pbe,
        )

        sem = asyncio.Semaphore(max(1, concurrency))
        tasks: list[asyncio.Task[tuple[str, str, str, str | None]]] = []
        for kind in kinds:
            out_dir = assets_root / kind
            out_dir.mkdir(parents=True, exist_ok=True)
            for sid, candidates in sorted(plan[kind].items()):
                target = out_dir / f"{sid}.webp"
                tasks.append(
                    asyncio.create_task(
                        _download_one(
                            client,
                            sem,
                            kind,
                            sid,
                            candidates,
                            target,
                            force=effective_force,
                        )
                    )
                )

        results = await asyncio.gather(*tasks)

        # Ensure authentic in-game Riot TFT stat icons (stats/*.webp) are extracted from TextIcons.png
        stats_dir = assets_root / "stats"
        stats_dir.mkdir(parents=True, exist_ok=True)
        missing_stats = [
            name
            for name in RIOT_STAT_ICON_SPECS
            if effective_force or not (stats_dir / f"{name}.webp").is_file() or (stats_dir / f"{name}.webp").stat().st_size < 64
        ]
        if missing_stats:
            resp = await client.get(CDRAGON_TEXTICONS_URL)
            resp.raise_for_status()
            with Image.open(BytesIO(resp.content)) as atlas_img:
                atlas = atlas_img.convert("RGBA")
                for stat_name in missing_stats:
                    sx, sy, sw, sh = RIOT_STAT_ICON_SPECS[stat_name]
                    raw_crop = atlas.crop((sx, sy, sx + sw, sy + sh))
                    bbox = raw_crop.getbbox()
                    trimmed = raw_crop.crop(bbox) if bbox else raw_crop
                    canvas = Image.new("RGBA", (24, 24), (0, 0, 0, 0))
                    ox = (24 - trimmed.width) // 2
                    oy = (24 - trimmed.height) // 2
                    canvas.paste(trimmed, (ox, oy), trimmed)
                    out_file = stats_dir / f"{stat_name}.webp"
                    tmp_file = out_file.with_suffix(".webp.tmp")
                    canvas.save(tmp_file, format="WEBP", lossless=True, quality=100, method=6)
                    tmp_file.replace(out_file)

    by_kind: dict[str, dict[str, int]] = {
        k: {"downloaded": 0, "skipped": 0, "failed": 0} for k in kinds
    }
    failures: list[tuple[str, str, str | None]] = []
    for kind, status, sid, detail in results:
        by_kind[kind][status] += 1
        if status == "failed":
            failures.append((kind, sid, detail))

    if write_manifest:
        manifest_path = _write_manifest(
            assets_root,
            dd_ver=dd_ver,
            dd_prev_ver=dd_prev_ver,
            live_release=live_release,
            pbe_release=pbe_release,
        )
    else:
        manifest_path = None

    print(
        f"DDragon {dd_ver} (prev {dd_prev_ver or 'n/a'}) | "
        f"Live: {live_release or 'n/a'} | PBE: {pbe_release or 'n/a'}"
    )
    for kind in kinds:
        c = by_kind[kind]
        total = c["downloaded"] + c["skipped"] + c["failed"]
        print(
            f"  {kind:10s}: total={total:3d}  downloaded={c['downloaded']:3d}  "
            f"reused={c['skipped']:3d}  failed={c['failed']:3d}"
        )
    if manifest_path:
        print(f"Manifest written to {manifest_path}")

    if failures:
        print(f"ERROR: {len(failures)} authentic asset(s) failed to download:", file=sys.stderr)
        for kind, sid, detail in failures[:50]:
            print(f"  - {kind}/{sid}: {detail}", file=sys.stderr)
        return 1

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch authentic TFT Set 19 Live + PBE icons from Riot DDragon & MetaTFT CDN."
    )
    parser.add_argument(
        "--only-missing",
        action="store_true",
        help="Incremental mode: download only missing or invalid WebPs (default unless --force is set).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download and reconvert all selected icons from authentic official CDNs.",
    )
    parser.add_argument(
        "--kinds",
        type=str,
        default=",".join(ALL_KINDS),
        help="Comma-separated asset categories to process (champions,traits,items,augments).",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=16,
        help="Max concurrent image downloads (default: 16).",
    )
    parser.add_argument(
        "--ddragon-version",
        type=str,
        default=None,
        help="Optional Data Dragon version override (defaults to latest from versions.json).",
    )
    parser.add_argument(
        "--skip-pbe",
        action="store_true",
        help="Skip fetching MetaTFT PBE lookup (default includes both Live and PBE).",
    )
    parser.add_argument(
        "--no-manifest",
        action="store_true",
        help="Skip writing web/static/assets/manifest.json.",
    )
    parser.add_argument(
        "--web-dir",
        type=str,
        default=None,
        help="Optional override for web/ directory (default: WEB_DIR env or ./web).",
    )
    args = parser.parse_args()

    selected = tuple(k.strip().lower() for k in args.kinds.split(",") if k.strip())
    invalid = [k for k in selected if k not in ALL_KINDS]
    if invalid or not selected:
        print(f"Invalid --kinds: {args.kinds!r}. Valid choices: {', '.join(ALL_KINDS)}", file=sys.stderr)
        return 2

    return asyncio.run(
        run_fetch(
            force=args.force,
            only_missing=args.only_missing,
            kinds=selected,
            concurrency=max(1, args.concurrency),
            ddragon_version=args.ddragon_version,
            include_pbe=not args.skip_pbe,
            write_manifest=not args.no_manifest,
            web_dir=args.web_dir,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
