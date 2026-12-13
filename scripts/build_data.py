#!/usr/bin/env python3
"""Fetch the current TFT set from CommunityDragon and write static JSON for the web UI.

Output: web/data/set.json (champions, traits, breakpoints, icon URLs) and web/data/comps.json.
Env: TFT_SET (force a set number), CDRAGON_SOURCE (URL or local path, for offline runs).
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SRC = os.getenv("CDRAGON_SOURCE", "https://raw.communitydragon.org/latest/cdragon/tft/en_us.json")
GAME = "https://raw.communitydragon.org/latest/game/"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "data"
MIN_CHAMPIONS, MIN_TRAITS = 40, 8


def asset(path: str | None) -> str | None:
    if not path:
        return None
    p = path.lower()
    for ext in (".tex", ".dds"):
        if p.endswith(ext):
            p = p[: -len(ext)] + ".png"
    return GAME + p


def load_raw() -> dict[str, Any]:
    if SRC.startswith(("http://", "https://")):
        req = urllib.request.Request(SRC, headers={"User-Agent": "TFT-Live-Guide/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    return json.loads(Path(SRC).read_text(encoding="utf-8"))


def pick_set(raw: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    cands: dict[int, dict[str, Any]] = {}
    for key, val in (raw.get("sets") or {}).items():
        if str(key).isdigit() and isinstance(val, dict) and val.get("champions"):
            cands[int(key)] = val
    for val in raw.get("setData") or []:
        num = val.get("number")
        if isinstance(num, int) and val.get("champions") and num not in cands:
            cands[num] = val
    if not cands:
        raise SystemExit(f"no usable set in payload; top-level keys: {sorted(raw)}")
    forced = os.getenv("TFT_SET")
    if forced:
        if not forced.isdigit() or int(forced) not in cands:
            raise SystemExit(f"TFT_SET={forced} not found; available: {sorted(cands)}")
        return int(forced), cands[int(forced)]
    num = max(cands)
    return num, cands[num]


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
    number, data = pick_set(raw)
    traits = []
    for t in data.get("traits") or []:
        bps = sorted({int(e["minUnits"]) for e in t.get("effects") or [] if e.get("minUnits")})
        if bps and t.get("name"):
            traits.append({"name": t["name"], "icon": asset(t.get("icon")), "breakpoints": bps})
    champions, seen = [], set()
    for c in data.get("champions") or []:
        name, cost, tr = c.get("name"), c.get("cost"), c.get("traits") or []
        if not name or not cost or not tr or name in seen:
            continue
        seen.add(name)
        stats = c.get("stats") or {}
        rng = stats.get("range")
        champions.append(
            {
                "name": name,
                "cost": int(cost),
                "icon": asset(c.get("squareIcon") or c.get("tileIcon") or c.get("icon")),
                "traits": list(tr),
                "range": int(rng) if isinstance(rng, (int, float)) else None,
                "role": c.get("role"),
            }
        )
    if len(champions) < MIN_CHAMPIONS or len(traits) < MIN_TRAITS:
        raise SystemExit(f"suspicious data: {len(champions)} champions, {len(traits)} traits (set {number})")
    champions.sort(key=lambda c: (c["cost"], c["name"]))
    traits.sort(key=lambda t: t["name"])
    return {
        "set": number,
        "name": data.get("name") or f"Set {number}",
        "fetched_at": int(time.time()),
        "champions": champions,
        "traits": traits,
    }


def main() -> int:
    out = normalize(load_raw())
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "set.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shutil.copyfile(ROOT / "data" / "comps.json", OUT / "comps.json")
    print(f"set {out['set']} ({out['name']}): {len(out['champions'])} champions, {len(out['traits'])} traits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
