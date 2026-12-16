"""TFTactics curated tierlist adapter for TFT Set 19."""

from __future__ import annotations

from html.parser import HTMLParser
import json
import re
import time
from typing import Any
from urllib.parse import urljoin

from app.adapters.base import (
    AdapterResult,
    CompSourceAdapter,
    RawComp,
    build_level_plan_from_style,
    dedupe_preserve_order,
    derive_positioning,
    normalize_tier,
    utc_iso_now,
)
from app.http_client import PoliteHttpClient
from app.static_data import StaticCatalog

_JSON_PARSE_MOD_RE = re.compile(r"(\d+):function\([^)]*\)\{e\.exports=JSON\.parse\('")


class _ScriptSrcParser(HTMLParser):
    """Stdlib HTML parser extracting <script src="..."> URLs from TFTactics page."""

    def __init__(self) -> None:
        super().__init__()
        self.srcs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "script":
            return
        for key, val in attrs:
            if key == "src" and val:
                self.srcs.append(val)


def _decode_js_single_quoted(raw: str) -> str:
    """Decode the body of a JavaScript single-quoted string literal into plain text."""
    out: list[str] = []
    i = 0
    n = len(raw)
    escapes = {"'": "'", '"': '"', "\\": "\\", "n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f"}
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
            elif nxt == "u" and i + 5 < n:
                out.append(chr(int(raw[i + 2 : i + 6], 16)))
                i += 6
            elif nxt == "x" and i + 3 < n:
                out.append(chr(int(raw[i + 2 : i + 4], 16)))
                i += 4
            else:
                out.append(nxt)
                i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _extract_js_single_quoted_arg(text: str, start: int) -> str | None:
    """Read from just after the opening single quote up to the matching unescaped closing quote."""
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "'":
            return text[start:i]
        i += 1
    return None


class TftacticsAdapter(CompSourceAdapter):
    """Fetches Set 19 team compositions from TFTactics' live SPA data bundle."""

    name = "tftactics"
    source_url = "https://tftactics.gg/tierlist/team-comps/"

    async def fetch(self, client: PoliteHttpClient, catalog: StaticCatalog) -> AdapterResult:
        t0 = time.perf_counter()
        fetched_at = utc_iso_now()
        fallback_patch = catalog.patch or ""
        try:
            html = await client.get_text(self.source_url)
            bundle_urls = self._find_bundle_urls(html)
            if not bundle_urls:
                raise ValueError("No JS chunk URLs found in TFTactics HTML")

            bundle_text = ""
            for url in bundle_urls:
                candidate = await client.get_text(url)
                if '"characters"' in candidate and '"playstyle"' in candidate:
                    bundle_text = candidate
                    break
            if not bundle_text:
                raise ValueError("TFTactics team-comps JSON module not found in JS chunks")
        except Exception as exc:
            return AdapterResult(
                source_name=self.name,
                source_url=self.source_url,
                ok=False,
                comps=[],
                patch=fallback_patch,
                fetched_at=fetched_at,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                error=str(exc),
            )

        patch = self._extract_patch(bundle_text) or fallback_patch
        raw_comps = self._extract_set19_comps(bundle_text)
        comps: list[RawComp] = []

        for entry in raw_comps:
            name = str(entry.get("name") or "").strip()
            if not name:
                continue

            tier = normalize_tier(entry.get("tier"))
            champions: list[str] = []
            core_items: dict[str, list[str]] = {}
            positioning: dict[str, int] = {}
            used_cells: set[int] = set()

            for char in entry.get("characters") or []:
                champ = catalog.resolve_champion(str(char.get("name") or ""))
                if champ is None:
                    continue
                if champ.id not in champions:
                    champions.append(champ.id)

                pos_str = str(char.get("position") or "").strip().lower()
                if pos_str.startswith("p") and pos_str[1:].isdigit():
                    cell = int(pos_str[1:]) - 1
                    if 0 <= cell <= 27 and cell not in used_cells:
                        positioning[champ.id] = cell
                        used_cells.add(cell)

                resolved_items: list[str] = []
                for it_ref in char.get("items") or []:
                    item = catalog.resolve_item(str(it_ref))
                    if item is not None:
                        resolved_items.append(item.id)
                if resolved_items and champ.id not in core_items:
                    core_items[champ.id] = resolved_items[:3]

            champions = dedupe_preserve_order(champions)
            if not champions:
                continue

            if len(positioning) < len(champions):
                fallback_pos = derive_positioning(champions, core_items, catalog)
                for cid in champions:
                    if cid not in positioning and cid in fallback_pos and fallback_pos[cid] not in used_cells:
                        positioning[cid] = fallback_pos[cid]
                        used_cells.add(fallback_pos[cid])

            early_champions: list[str] = []
            for mid_name in entry.get("mid") or []:
                champ = catalog.resolve_champion(str(mid_name))
                if champ is not None:
                    early_champions.append(champ.id)
            early_champions = dedupe_preserve_order(early_champions)

            playstyle = str(entry.get("playstyle") or "Fast 8")
            carry_costs = [
                catalog.champions[cid].cost
                for cid in core_items
                if cid in catalog.champions
            ]
            level_up_plan, base_early = build_level_plan_from_style(
                playstyle,
                carry_cost=max(carry_costs) if carry_costs else 4,
            )
            desc = str(entry.get("description") or "").strip()
            early_game = f"{desc} ({base_early})" if desc else base_early

            comps.append(
                RawComp(
                    name=name,
                    tier=tier,
                    win_rate=None,
                    top4_rate=None,
                    avg_placement=None,
                    pick_rate=None,
                    champions=champions,
                    core_items=core_items,
                    augments_suggested=[],
                    early_game=early_game,
                    early_champions=early_champions,
                    level_up_plan=level_up_plan,
                    positioning=positioning,
                    patch=patch,
                    source=self.name,
                    fetched_at=fetched_at,
                )
            )

        return AdapterResult(
            source_name=self.name,
            source_url=self.source_url,
            ok=bool(comps),
            comps=comps,
            patch=patch,
            fetched_at=fetched_at,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            error=None if comps else "No Set 19 team comps found in TFTactics bundle",
        )

    def _find_bundle_urls(self, html: str) -> list[str]:
        parser = _ScriptSrcParser()
        parser.feed(html)
        candidates = [
            urljoin(self.source_url, src)
            for src in parser.srcs
            if ".chunk.js" in src or src.endswith(".js")
        ]
        # Prefer main.*.chunk.js first to minimize HTTP requests
        candidates.sort(key=lambda u: ("main." not in u, u))
        return candidates

    @staticmethod
    def _extract_patch(bundle_text: str) -> str | None:
        m = re.search(r'\{"Set":"19","Ver":"([^"]+)"', bundle_text)
        return m.group(1) if m else None

    @staticmethod
    def _extract_set19_comps(bundle_text: str) -> list[dict[str, Any]]:
        for match in _JSON_PARSE_MOD_RE.finditer(bundle_text):
            raw_lit = _extract_js_single_quoted_arg(bundle_text, match.end())
            if not raw_lit:
                continue
            if '"set":[19]' not in raw_lit or '"characters"' not in raw_lit:
                continue
            decoded = _decode_js_single_quoted(raw_lit)
            try:
                data = json.loads(decoded)
            except json.JSONDecodeError:
                continue
            if isinstance(data, list):
                return [
                    entry
                    for entry in data
                    if isinstance(entry, dict) and 19 in (entry.get("set") or [])
                ]
        return []
