from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .sources import ROOT, TTLStore, load_comps, load_set

log = logging.getLogger("tft")

SET_TTL = float(os.getenv("SET_TTL_SECONDS", 6 * 3600))
COMPS_TTL = float(os.getenv("COMPS_TTL_SECONDS", 30 * 60))

set_store: TTLStore[dict[str, Any]] = TTLStore("set", load_set, SET_TTL)
comps_store: TTLStore[dict[str, Any]] = TTLStore("comps", load_comps, COMPS_TTL, snapshot=False)


async def _warm() -> None:
    while True:
        for store in (set_store, comps_store):
            with contextlib.suppress(Exception):
                await store.get()
        await asyncio.sleep(min(SET_TTL, COMPS_TTL))


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(_warm())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


app = FastAPI(title="TFT Comp Advisor API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


class AnalyzeRequest(BaseModel):
    units: list[str] = Field(default_factory=list, max_length=28, description="Champion ids or names on the board")
    sort: Literal["top4", "fit"] = "top4"
    only_fit: bool = False


def _index(set_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    idx: dict[str, dict[str, Any]] = {}
    for c in set_data["champions"]:
        idx[c["id"].lower()] = c
        idx[c["name"].lower()] = c
    return idx


def _traits(set_data: dict[str, Any], units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    meta = {t["id"]: t for t in set_data["traits"]}
    counts: dict[str, int] = {}
    for u in units:
        for tid in set(u["traits"]):
            counts[tid] = counts.get(tid, 0) + 1
    out = []
    for tid, n in counts.items():
        t = meta.get(tid)
        if not t:
            continue
        reached = [b for b in t["breakpoints"] if n >= b]
        upcoming = [b for b in t["breakpoints"] if n < b]
        out.append(
            {
                "id": tid,
                "name": t["name"],
                "icon": t["icon"],
                "count": n,
                "active": reached[-1] if reached else None,
                "next": upcoming[0] if upcoming else None,
                "breakpoints": t["breakpoints"],
            }
        )
    out.sort(key=lambda t: (t["active"] is None, -(t["active"] or 0), -t["count"], t["name"]))
    return out


@app.get("/api/health")
async def health() -> dict[str, Any]:
    s = await set_store.get()
    return {"ok": True, "set": s["set"], "champions": len(s["champions"])}


@app.get("/api/set")
async def get_set() -> dict[str, Any]:
    try:
        return await set_store.get()
    except Exception as exc:
        raise HTTPException(503, f"set data unavailable: {exc}") from exc


@app.get("/api/comps")
async def get_comps(sort: Literal["top4", "avg_place"] = Query("top4")) -> dict[str, Any]:
    data = await comps_store.get()
    comps = sorted(data["comps"], key=(lambda c: -c["top4"]) if sort == "top4" else (lambda c: c["avg_place"]))
    return {**data, "comps": comps}


@app.post("/api/analyze")
async def analyze(req: AnalyzeRequest) -> dict[str, Any]:
    try:
        set_data, comp_data = await asyncio.gather(set_store.get(), comps_store.get())
    except Exception as exc:
        raise HTTPException(503, f"data unavailable: {exc}") from exc

    idx = _index(set_data)
    board, unknown, seen = [], [], set()
    for ref in req.units:
        champ = idx.get(ref.lower())
        if not champ:
            unknown.append(ref)
        elif champ["id"] not in seen:
            seen.add(champ["id"])
            board.append(champ)
    names = {c["name"].lower() for c in board}

    results = []
    for comp in comp_data["comps"]:
        resolved = [idx[u.lower()]["name"] if u.lower() in idx else u for u in comp["units"]]
        have = [u for u in resolved if u.lower() in names]
        results.append(
            {
                **comp,
                "units": [
                    {"name": u, "champion": idx[u.lower()]["id"] if u.lower() in idx else None, "have": u in have}
                    for u in resolved
                ],
                "matched": len(have),
                "total": len(resolved),
            }
        )
    if req.only_fit and board:
        results = [r for r in results if r["matched"] >= min(2, len(board))]
    key = (lambda r: (-r["matched"], -r["top4"])) if req.sort == "fit" else (lambda r: -r["top4"])
    results.sort(key=key)

    return {
        "set": set_data["set"],
        "patch": comp_data.get("patch"),
        "board": [c["id"] for c in board],
        "unknown": unknown,
        "traits": _traits(set_data, board),
        "comps": results,
    }


WEB_DIR = Path(os.getenv("WEB_DIR", ROOT / "web"))
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
