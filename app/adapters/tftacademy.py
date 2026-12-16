"""TFTAcademy curated tierlist adapter for TFT Set 19."""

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
    patch_sort_key,
    utc_iso_now,
)
from app.http_client import PoliteHttpClient
from app.schemas import LevelStep
from app.static_data import StaticCatalog


class TftAcademyAdapter(CompSourceAdapter):
    """Fetches Set 19 curated guides, stage tips, and 4x7 positioning from TFTAcademy."""

    name = "tftacademy"
    source_url = "https://tftacademy.com/tierlist/comps"
    api_url = "https://tftacademy.com/api/tierlist/comps?set=19"

    async def fetch(self, client: PoliteHttpClient, catalog: StaticCatalog) -> AdapterResult:
        t0 = time.perf_counter()
        fetched_at = utc_iso_now()
        fallback_patch = catalog.patch or ""
        try:
            payload = await client.get_json(self.api_url)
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

        guides: list[dict[str, Any]] = payload.get("guides") or []
        comps: list[RawComp] = []
        detected_patch = fallback_patch

        for guide in guides:
            if guide.get("set") not in (19, "19"):
                continue
            if guide.get("isPublic") is False:
                continue

            patch = str(guide.get("patch") or fallback_patch)
            if patch and patch_sort_key(patch) > patch_sort_key(detected_patch):
                detected_patch = patch

            title = str(guide.get("title") or guide.get("metaTitle") or guide.get("compSlug") or "").strip()
            if not title:
                continue

            tier = normalize_tier(guide.get("tier"))

            champions: list[str] = []
            core_items: dict[str, list[str]] = {}
            positioning: dict[str, int] = {}
            used_cells: set[int] = set()

            for unit in guide.get("finalComp") or []:
                api_name = str(unit.get("apiName") or "")
                champ = catalog.resolve_champion(api_name)
                if champ is None:
                    continue
                if champ.id not in champions:
                    champions.append(champ.id)

                b_idx = unit.get("boardIndex")
                if isinstance(b_idx, int) and 0 <= b_idx <= 27 and b_idx not in used_cells:
                    positioning[champ.id] = b_idx
                    used_cells.add(b_idx)

                items_resolved: list[str] = []
                for it_ref in unit.get("items") or []:
                    item = catalog.resolve_item(str(it_ref))
                    if item is not None:
                        items_resolved.append(item.id)
                if items_resolved and champ.id not in core_items:
                    core_items[champ.id] = items_resolved[:3]

            # Fallback altBuilds if primary carry has no items recorded
            for alt in guide.get("altBuilds") or []:
                champ = catalog.resolve_champion(str(alt.get("apiName") or ""))
                if champ is None or champ.id in core_items:
                    continue
                alt_items = [
                    it.id
                    for ref in (alt.get("items") or [])
                    if (it := catalog.resolve_item(str(ref))) is not None
                ]
                if alt_items:
                    core_items[champ.id] = alt_items[:3]

            champions = dedupe_preserve_order(champions)
            if not champions:
                continue

            # Fill any champions lacking explicit boardIndex into open hexes
            if len(positioning) < len(champions):
                fallback_pos = derive_positioning(champions, core_items, catalog)
                for cid in champions:
                    if cid not in positioning:
                        cell = fallback_pos.get(cid)
                        if cell is not None and cell not in used_cells:
                            positioning[cid] = cell
                            used_cells.add(cell)
                        else:
                            for open_cell in range(28):
                                if open_cell not in used_cells:
                                    positioning[cid] = open_cell
                                    used_cells.add(open_cell)
                                    break

            early_champions: list[str] = []
            for unit in guide.get("earlyComp") or []:
                champ = catalog.resolve_champion(str(unit.get("apiName") or ""))
                if champ is not None:
                    early_champions.append(champ.id)
            early_champions = dedupe_preserve_order(early_champions)

            augments_suggested: list[str] = []
            for aug_list_key in ("augments", "overlayAugments"):
                for aug in guide.get(aug_list_key) or []:
                    if isinstance(aug, dict) and not aug.get("disabled") and aug.get("apiName"):
                        augments_suggested.append(catalog.resolve_augment(str(aug["apiName"])))
            augments_suggested = dedupe_preserve_order(augments_suggested)[:8]

            main_cost = int((guide.get("mainChampion") or {}).get("cost") or 4)
            style = str(guide.get("style") or "4-Cost Fast 8")
            base_steps, base_early = build_level_plan_from_style(style, carry_cost=main_cost)

            tips = guide.get("tips") or []
            tip_by_stage = {
                str(t.get("stage") or "").strip().lower(): str(t.get("tip") or "").strip()
                for t in tips
                if isinstance(t, dict) and t.get("tip")
            }

            level_up_plan: list[LevelStep] = []
            for step in base_steps:
                extra_tip = ""
                if step.stage.startswith("2") and "stage 2" in tip_by_stage:
                    extra_tip = tip_by_stage["stage 2"]
                elif step.stage.startswith("3") and "stage 3" in tip_by_stage:
                    extra_tip = tip_by_stage["stage 3"]
                elif step.stage.startswith("4") and "stage 4" in tip_by_stage:
                    extra_tip = tip_by_stage["stage 4"]
                elif step.stage.startswith("5") and "stage 5" in tip_by_stage:
                    extra_tip = tip_by_stage["stage 5"]
                notes = f"{step.notes} ({extra_tip})" if extra_tip else step.notes
                level_up_plan.append(
                    LevelStep(
                        level=step.level,
                        stage=step.stage,
                        gold_plan=step.gold_plan,
                        notes=notes,
                    )
                )

            early_parts = [tip_by_stage.get("stage 2") or base_early]
            aug_tip = str(guide.get("augmentsTip") or "").strip()
            if aug_tip:
                early_parts.append(aug_tip)
            early_game = " ".join(p for p in early_parts if p)[:500]

            comps.append(
                RawComp(
                    name=title,
                    tier=tier,
                    win_rate=None,
                    top4_rate=None,
                    avg_placement=None,
                    pick_rate=None,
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
            patch=detected_patch,
            fetched_at=fetched_at,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            error=None if comps else "No public Set 19 guides returned by TFTAcademy",
        )
