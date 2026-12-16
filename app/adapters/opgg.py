"""OP.GG (VN) live meta comps adapter for TFT Set 19."""

from __future__ import annotations

from html.parser import HTMLParser
import json
import re
import time
from typing import Any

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

_NEXT_F_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')


class _OpggHtmlFallbackParser(HTMLParser):
    """Stdlib HTML fallback parser extracting meta description/headings if RSC structure shifts."""

    def __init__(self) -> None:
        super().__init__()
        self.meta_description = ""
        self.headings: list[str] = []
        self._in_heading = False
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "meta" and attr_map.get("name") == "description" and attr_map.get("content"):
            self.meta_description = attr_map["content"] or ""
        elif tag in ("h2", "h3"):
            self._in_heading = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("h2", "h3") and self._in_heading:
            self._in_heading = False
            text = "".join(self._buf).strip()
            if text:
                self.headings.append(text)

    def handle_data(self, data: str) -> None:
        if self._in_heading:
            self._buf.append(data)


class OpggAdapter(CompSourceAdapter):
    """Extracts Set 19 live comps and telemetry from OP.GG Vietnamese meta trends."""

    name = "opgg"
    source_url = "https://op.gg/vi/tft/meta-trends/comps"

    async def fetch(self, client: PoliteHttpClient, catalog: StaticCatalog) -> AdapterResult:
        t0 = time.perf_counter()
        fetched_at = utc_iso_now()
        fallback_patch = catalog.patch or ""
        try:
            html = await client.get_text(self.source_url)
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

        payload = self._extract_rsc_payload(html)
        if not payload:
            fallback_parser = _OpggHtmlFallbackParser()
            fallback_parser.feed(html)
            return AdapterResult(
                source_name=self.name,
                source_url=self.source_url,
                ok=False,
                comps=[],
                patch=fallback_patch,
                fetched_at=fetched_at,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                error="OP.GG RSC comps payload not found in SSR HTML",
            )

        value = payload.get("value") or {}
        generation = value.get("generation") or {}
        if generation.get("set") not in (19, "19", None):
            return AdapterResult(
                source_name=self.name,
                source_url=self.source_url,
                ok=False,
                comps=[],
                patch=str(generation.get("patch") or fallback_patch),
                fetched_at=fetched_at,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                error=f"OP.GG payload set mismatch: {generation.get('set')!r}",
            )

        patch = str(generation.get("patch") or fallback_patch)
        tables = payload.get("tables") or {}
        table_champions: list[dict[str, Any]] = tables.get("champions") or []
        table_items: list[dict[str, Any]] = tables.get("items") or []

        comps: list[RawComp] = []
        for raw_comp in value.get("comps") or []:
            team_code = str(raw_comp.get("teamCode") or "")
            if team_code and "TFTSet" in team_code and "TFTSet19" not in team_code:
                continue

            name = str(raw_comp.get("name") or "").strip()
            if not name:
                continue

            stats = raw_comp.get("stats") or {}
            integrated = raw_comp.get("integratedTier") or {}
            avg_placement = (
                round(float(stats["avgPlacement"]), 2)
                if stats.get("avgPlacement") is not None
                else None
            )
            win_rate = (
                round(float(stats["winRate"]) * 100.0, 2)
                if stats.get("winRate") is not None
                else None
            )
            top4_rate = (
                round(float(stats["top4Rate"]) * 100.0, 2)
                if stats.get("top4Rate") is not None
                else None
            )
            pick_rate = (
                round(float(stats["pickRate"]) * 100.0, 2)
                if stats.get("pickRate") is not None
                else None
            )
            tier = normalize_tier(stats.get("tier") or integrated.get("tier"), avg_placement)

            champions: list[str] = []
            core_items: dict[str, list[str]] = {}
            positioning: dict[str, int] = {}
            used_cells: set[int] = set()

            for unit in raw_comp.get("units") or []:
                c_idx = unit.get("champion")
                if not isinstance(c_idx, int) or not (0 <= c_idx < len(table_champions)):
                    continue
                champ_meta = table_champions[c_idx]
                champ = catalog.resolve_champion(str(champ_meta.get("key") or ""))
                if champ is None and champ_meta.get("name"):
                    champ = catalog.resolve_champion(str(champ_meta["name"]))
                if champ is None:
                    continue

                if champ.id not in champions:
                    champions.append(champ.id)

                cell = unit.get("cell")
                if isinstance(cell, int) and 0 <= cell <= 27 and cell not in used_cells:
                    positioning[champ.id] = cell
                    used_cells.add(cell)

                resolved_items: list[str] = []
                for it_idx in unit.get("items") or []:
                    if isinstance(it_idx, int) and 0 <= it_idx < len(table_items):
                        item_meta = table_items[it_idx]
                        item = catalog.resolve_item(str(item_meta.get("key") or ""))
                        if item is None and item_meta.get("name"):
                            item = catalog.resolve_item(str(item_meta["name"]))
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

            is_reroll = bool(raw_comp.get("isReroll"))
            strat_level = int(raw_comp.get("strategyLevel") or raw_comp.get("level") or 8)
            target_level = int(raw_comp.get("level") or 8)
            if is_reroll and strat_level <= 5:
                style = "1-Cost Reroll"
            elif is_reroll and strat_level == 6:
                style = "2-Cost Reroll"
            elif is_reroll and strat_level == 7:
                style = "3-Cost Reroll"
            elif target_level >= 9:
                style = "Fast 9"
            else:
                style = "Fast 8"

            carry_costs = [
                catalog.champions[cid].cost
                for cid in core_items
                if cid in catalog.champions
            ]
            level_up_plan, early_game = build_level_plan_from_style(
                style,
                carry_cost=max(carry_costs) if carry_costs else 4,
            )

            early_champions = [
                cid
                for cid in champions
                if cid in catalog.champions and catalog.champions[cid].cost <= 2
            ][:4]

            comps.append(
                RawComp(
                    name=name,
                    tier=tier,
                    win_rate=win_rate,
                    top4_rate=top4_rate,
                    avg_placement=avg_placement,
                    pick_rate=pick_rate,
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
            error=None if comps else "No Set 19 comps extracted from OP.GG",
        )

    @staticmethod
    def _extract_rsc_payload(html: str) -> dict[str, Any] | None:
        chunks = _NEXT_F_PUSH_RE.findall(html)
        if not chunks:
            return None
        decoded_parts: list[str] = []
        for chunk in chunks:
            try:
                decoded_parts.append(json.loads(f'"{chunk}"'))
            except json.JSONDecodeError:
                continue
        stream = "".join(decoded_parts)
        marker = '{"payload":{"tables"'
        idx = stream.find(marker)
        if idx == -1:
            return None
        try:
            obj, _ = json.JSONDecoder().raw_decode(stream, idx)
        except json.JSONDecodeError:
            return None
        payload = obj.get("payload")
        return payload if isinstance(payload, dict) else None
