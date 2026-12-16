"""MetaTFT live telemetry adapter for TFT Set 19."""

from __future__ import annotations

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


class MetaTftAdapter(CompSourceAdapter):
    """Fetches live Set 19 cluster compositions and placement histograms from MetaTFT."""

    name = "metatft"
    source_url = "https://www.metatft.com/comps"
    comps_data_url = "https://api-hc.metatft.com/tft-comps-api/comps_data"
    comps_stats_url = (
        "https://api-hc.metatft.com/tft-comps-api/comps_stats"
        "?queue=1100&patch=current&days=2"
        "&rank=CHALLENGER,DIAMOND,GRANDMASTER,MASTER&permit_filter_adjustment=true"
    )

    async def fetch(self, client: PoliteHttpClient, catalog: StaticCatalog) -> AdapterResult:
        t0 = time.perf_counter()
        fetched_at = utc_iso_now()
        fallback_patch = catalog.patch or ""
        try:
            data_payload = await client.get_json(self.comps_data_url)
            stats_payload = await client.get_json(self.comps_stats_url)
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

        tft_set = data_payload.get("tft_set") or stats_payload.get("tft_set") or ""
        if tft_set != "TFTSet19":
            return AdapterResult(
                source_name=self.name,
                source_url=self.source_url,
                ok=False,
                comps=[],
                patch=fallback_patch,
                fetched_at=fetched_at,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                error=f"Unexpected MetaTFT set {tft_set!r}, expected 'TFTSet19'",
            )

        resolved_patch = stats_payload.get("resolved_patch") or {}
        if isinstance(resolved_patch, dict) and resolved_patch.get("patch"):
            patch = f"{resolved_patch['patch']}{resolved_patch.get('b_patch_version', '')}"
        else:
            patch = fallback_patch

        stats_rows: list[dict[str, Any]] = stats_payload.get("results") or []
        total_boards = 0
        stats_by_cluster: dict[str, dict[str, Any]] = {}
        for row in stats_rows:
            cid = str(row.get("cluster") or "")
            if cid == "":
                places = row.get("places") or []
                if places:
                    total_boards = int(places[0])
            else:
                stats_by_cluster[cid] = row

        if total_boards <= 0:
            total_boards = sum(int(r.get("count") or 0) for r in stats_by_cluster.values())

        cluster_details: dict[str, dict[str, Any]] = (
            (data_payload.get("results") or {}).get("data") or {}
        ).get("cluster_details") or {}

        comps: list[RawComp] = []
        for cluster_id, detail in cluster_details.items():
            stat = stats_by_cluster.get(str(cluster_id))
            if not stat:
                continue
            places = stat.get("places") or []
            if len(places) < 8:
                continue
            count = sum(int(p) for p in places[:8])
            if count <= 0:
                continue

            win_rate = round(float(places[0]) / count * 100.0, 2)
            top4_rate = round(sum(float(p) for p in places[:4]) / count * 100.0, 2)
            avg_placement = round(
                sum((idx + 1) * float(p) for idx, p in enumerate(places[:8])) / count,
                2,
            )
            pick_rate = round((count / total_boards * 100.0) if total_boards > 0 else 0.0, 2)

            raw_units = [u.strip() for u in (detail.get("units_string") or "").split(",") if u.strip()]
            champions: list[str] = []
            for ref in raw_units:
                champ = catalog.resolve_champion(ref)
                if champ is not None:
                    champions.append(champ.id)
            champions = dedupe_preserve_order(champions)
            if not champions:
                continue

            core_items: dict[str, list[str]] = {}
            for build in detail.get("builds") or []:
                unit_ref = build.get("unit")
                if not unit_ref:
                    continue
                champ = catalog.resolve_champion(str(unit_ref))
                if champ is None or champ.id in core_items:
                    continue
                resolved_items: list[str] = []
                for item_ref in build.get("buildName") or []:
                    item = catalog.resolve_item(str(item_ref))
                    if item is not None:
                        resolved_items.append(item.id)
                if resolved_items:
                    core_items[champ.id] = resolved_items[:3]
                if len(core_items) >= 4:
                    break

            name = self._format_name(detail, catalog)
            tier = self._tier_from_avg(avg_placement)

            carry_costs = [
                catalog.champions[cid].cost
                for cid in core_items
                if cid in catalog.champions
            ]
            max_carry_cost = max(carry_costs) if carry_costs else max(
                (catalog.champions[cid].cost for cid in champions if cid in catalog.champions),
                default=4,
            )
            levelling = str(detail.get("levelling") or "Fast 8")
            level_up_plan, early_game = build_level_plan_from_style(levelling, carry_cost=max_carry_cost)

            early_champions = [
                cid
                for cid in champions
                if cid in catalog.champions and catalog.champions[cid].cost <= 2
            ][:4]

            augments_suggested: list[str] = []
            for aug in detail.get("top_augments") or []:
                aug_ref = aug.get("aug") if isinstance(aug, dict) else aug
                if aug_ref:
                    augments_suggested.append(catalog.resolve_augment(str(aug_ref)))
            augments_suggested = dedupe_preserve_order(augments_suggested)[:6]

            positioning = derive_positioning(champions, core_items, catalog)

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
                    augments_suggested=augments_suggested,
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
            error=None if comps else "No Set 19 clusters returned by MetaTFT",
        )

    @staticmethod
    def _tier_from_avg(avg_placement: float) -> str:
        if avg_placement <= 4.25:
            return "S"
        if avg_placement <= 4.45:
            return "A"
        if avg_placement <= 4.75:
            return "B"
        return "C"

    @staticmethod
    def _format_name(detail: dict[str, Any], catalog: StaticCatalog) -> str:
        parts: list[str] = []
        for entry in detail.get("name") or []:
            if not isinstance(entry, dict):
                continue
            raw_ref = str(entry.get("name") or "")
            kind = entry.get("type")
            if kind == "trait":
                trait = catalog.resolve_trait(raw_ref)
                parts.append(trait.name if trait else raw_ref.removeprefix("DA_").removesuffix("19"))
            elif kind == "unit":
                champ = catalog.resolve_champion(raw_ref)
                parts.append(champ.name if champ else raw_ref.removeprefix("DA_").removesuffix("19"))
        parts = dedupe_preserve_order(parts)
        if parts:
            return " ".join(parts[:3])
        raw_str = str(detail.get("name_string") or "").replace("DA_", "").replace("19", "")
        tokens = [t.strip() for t in raw_str.split(",") if t.strip()]
        return " ".join(tokens[:3]) or f"MetaTFT {detail.get('Cluster', 'Comp')}"
