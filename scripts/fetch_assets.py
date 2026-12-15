#!/usr/bin/env python3
"""Fetch TFT Set 19 static metadata and convert all champion/trait/item icons to local WebPs."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from io import BytesIO
from pathlib import Path

import httpx
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.static_data import (  # noqa: E402
    build_static_catalog_from_remote,
    get_snapshot_path,
    save_static_snapshot,
)

ASSETS_ROOT = ROOT / "web" / "static" / "assets"
TARGET_SIZES: dict[str, tuple[int, int]] = {
    "champions": (96, 96),
    "traits": (48, 48),
    "items": (64, 64),
}


def _web_assets_root() -> Path:
    web_dir = os.getenv("WEB_DIR", "").strip()
    if web_dir:
        base = Path(web_dir)
        if not base.is_absolute():
            base = ROOT / base
        return base / "static" / "assets"
    return ASSETS_ROOT


def _center_crop_square(image: Image.Image) -> Image.Image:
    width, height = image.size
    if width == height:
        return image
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    return image.crop((left, top, left + side, top + side))


def _convert_to_webp(raw_bytes: bytes, kind: str, target_path: Path) -> None:
    size = TARGET_SIZES[kind]
    with Image.open(BytesIO(raw_bytes)) as img:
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
            save_kwargs = {"format": "WEBP", "lossless": True, "quality": 95, "method": 6}
        else:
            squared = _center_crop_square(rgba)
            out_img = squared.resize(size, Image.Resampling.LANCZOS)
            save_kwargs = {"format": "WEBP", "quality": 88, "method": 6}

        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.with_suffix(".tmp.webp")
        out_img.save(tmp_path, **save_kwargs)
        tmp_path.replace(target_path)


def _is_valid_existing_webp(path: Path, expected_size: tuple[int, int]) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        with Image.open(path) as img:
            img.load()
            return img.format == "WEBP" and img.size == expected_size
    except Exception:
        return False


def _candidate_urls(kind: str, sid: str, primary_url: str) -> list[str]:
    urls = [primary_url]
    low = sid.lower()
    if kind == "items":
        urls.extend(
            [
                f"https://cdn.metatft.com/file/metatft/items/{low}.png",
                f"https://raw.communitydragon.org/latest/game/assets/maps/tft/icons/items/hexcore/{low}.png",
                f"https://raw.communitydragon.org/latest/game/assets/maps/particles/tft/item_icons/ornn_items/{low}.png",
            ]
        )
    elif kind == "champions":
        urls.append(f"https://cdn.metatft.com/file/metatft/champions/{low}.png")
    elif kind == "traits":
        urls.append(f"https://cdn.metatft.com/file/metatft/traits/{low}.png")
    # Deduplicate while preserving order
    return list(dict.fromkeys(urls))


async def _download_one(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    kind: str,
    sid: str,
    primary_url: str,
    target_path: Path,
    *,
    force: bool,
) -> tuple[str, str]:
    expected_size = TARGET_SIZES[kind]
    if not force and _is_valid_existing_webp(target_path, expected_size):
        return ("skipped", sid)

    candidates = _candidate_urls(kind, sid, primary_url)
    last_exc: Exception | None = None

    async with sem:
        for url in candidates:
            for attempt in range(3):
                try:
                    resp = await client.get(url)
                    if resp.status_code == 404:
                        break
                    resp.raise_for_status()
                    _convert_to_webp(resp.content, kind, target_path)
                    return ("downloaded", sid)
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    await asyncio.sleep(0.4 * (2**attempt))

    raise RuntimeError(f"Failed to download/convert {kind}/{sid} from {candidates}: {last_exc}")


async def run_fetch(*, force: bool = False, concurrency: int = 12) -> int:
    catalog, asset_sources = await build_static_catalog_from_remote()
    snap_path = save_static_snapshot(catalog, get_snapshot_path())
    assets_root = _web_assets_root()

    headers = {"User-Agent": os.getenv("USER_AGENT", "TFT-Live-Guide/2.0 (+local-analytics)")}
    sem = asyncio.Semaphore(concurrency)
    tasks: list[asyncio.Task[tuple[str, str]]] = []

    async with httpx.AsyncClient(timeout=30.0, headers=headers, follow_redirects=True) as client:
        for kind in ("champions", "traits", "items"):
            out_dir = assets_root / kind
            out_dir.mkdir(parents=True, exist_ok=True)
            for sid, url in sorted(asset_sources[kind].items()):
                target = out_dir / f"{sid}.webp"
                tasks.append(
                    asyncio.create_task(
                        _download_one(client, sem, kind, sid, url, target, force=force)
                    )
                )
        results = await asyncio.gather(*tasks)

    downloaded = sum(1 for status, _ in results if status == "downloaded")
    skipped = sum(1 for status, _ in results if status == "skipped")
    print(
        f"Snapshot saved to {snap_path}: "
        f"{len(catalog.champions)} champions, {len(catalog.traits)} traits, "
        f"{len(catalog.items)} items, {len(catalog.augments)} augments."
    )
    print(f"Assets processed: {downloaded} downloaded/converted, {skipped} reused.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Set 19 static catalog and WebP assets.")
    parser.add_argument("--force", action="store_true", help="Re-download and reconvert all icons.")
    parser.add_argument("--concurrency", type=int, default=12, help="Max concurrent downloads.")
    args = parser.parse_args()
    return asyncio.run(run_fetch(force=args.force, concurrency=max(1, args.concurrency)))


if __name__ == "__main__":
    sys.exit(main())
