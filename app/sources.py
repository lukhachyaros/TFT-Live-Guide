from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Generic, TypeVar

import httpx

log = logging.getLogger("tft.sources")

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SNAPSHOT_DIR = DATA_DIR / "snapshots"

CDRAGON_JSON = "https://raw.communitydragon.org/latest/cdragon/tft/en_us.json"
CDRAGON_GAME = "https://raw.communitydragon.org/latest/game/"

T = TypeVar("T")


def asset_url(path: str | None) -> str | None:
    if not path:
        return None
    p = path.lower()
    for ext in (".tex", ".dds"):
        if p.endswith(ext):
            p = p[: -len(ext)] + ".png"
    return CDRAGON_GAME + p


def _pick_set(raw: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    sets = raw.get("sets") or {}
    forced = os.getenv("TFT_SET")
    if forced and forced in sets:
        return forced, sets[forced]
    numeric = [k for k in sets if k.isdigit()]
    if not numeric:
        raise ValueError("no sets in CommunityDragon payload")
    key = max(numeric, key=int)
    return key, sets[key]


def normalize_set(raw: dict[str, Any]) -> dict[str, Any]:
    number, data = _pick_set(raw)
    traits = []
    for t in data.get("traits", []):
        breakpoints = sorted({int(e["minUnits"]) for e in t.get("effects", []) if e.get("minUnits")})
        if not breakpoints:
            continue
        traits.append(
            {
                "id": t["apiName"],
                "name": t["name"],
                "icon": asset_url(t.get("icon")),
                "breakpoints": breakpoints,
            }
        )
    trait_by_name = {t["name"]: t["id"] for t in traits}
    champions = []
    for c in data.get("champions", []):
        cost = c.get("cost")
        names = c.get("traits") or []
        if not cost or not names:
            continue
        champions.append(
            {
                "id": c["apiName"],
                "name": c["name"],
                "cost": int(cost),
                "icon": asset_url(c.get("squareIcon") or c.get("tileIcon") or c.get("icon")),
                "traits": [trait_by_name.get(n, n) for n in names],
            }
        )
    champions.sort(key=lambda c: (c["cost"], c["name"]))
    return {
        "set": int(number),
        "name": data.get("name") or f"Set {number}",
        "fetched_at": int(time.time()),
        "champions": champions,
        "traits": sorted(traits, key=lambda t: t["name"]),
    }


class TTLStore(Generic[T]):
    """Async cache: refresh on TTL expiry, serve stale data when upstream fails,
    fall back to an on-disk snapshot on cold start."""

    def __init__(self, name: str, loader: Callable[[], Awaitable[T]], ttl: float, snapshot: bool = True):
        self.name, self.loader, self.ttl, self.snapshot = name, loader, ttl, snapshot
        self._value: T | None = None
        self._at = 0.0
        self._lock = asyncio.Lock()

    @property
    def _path(self) -> Path:
        return SNAPSHOT_DIR / f"{self.name}.json"

    async def get(self) -> T:
        if self._value is not None and time.monotonic() - self._at < self.ttl:
            return self._value
        async with self._lock:
            if self._value is not None and time.monotonic() - self._at < self.ttl:
                return self._value
            try:
                self._value = await self.loader()
                self._at = time.monotonic()
                if self.snapshot:
                    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
                    tmp = self._path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(self._value, ensure_ascii=False), encoding="utf-8")
                    tmp.replace(self._path)
            except Exception as exc:
                log.warning("refresh %s failed: %s", self.name, exc)
                if self._value is None and self.snapshot and self._path.exists():
                    self._value = json.loads(self._path.read_text(encoding="utf-8"))
                    self._at = time.monotonic() - self.ttl + 60  # retry in a minute
                if self._value is None:
                    raise
            return self._value


async def load_set() -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        r = await client.get(CDRAGON_JSON)
        r.raise_for_status()
        return normalize_set(r.json())


async def load_comps() -> dict[str, Any]:
    """Comps provider. Reads data/comps.json; to add a live provider (MetaTFT, OP.GG,
    tactics.tools) return the same shape from this function."""
    path = Path(os.getenv("COMPS_FILE", DATA_DIR / "comps.json"))
    return json.loads(path.read_text(encoding="utf-8"))
