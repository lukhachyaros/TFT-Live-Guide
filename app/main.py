"""FastAPI application entrypoint for TFT Live Guide (Set 19 / Patch 19.1c)."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from scripts.verify_assets import verify_assets_integrity

from .config import Settings, get_settings
from .logging_config import configure_logging
from .player import (
    PlayerLookupUnavailableError,
    PlayerNotFoundError,
    build_player_analysis,
    fetch_player_raw,
)
from .schemas import (
    Champion,
    Comp,
    HealthResponse,
    Item,
    PlayerAnalysisResponse,
    SourceStatus,
    SuggestRequest,
    SuggestResponse,
    Trait,
)
from .sources import AllSourcesUnavailableError, CompsBundle, CompsPipeline, create_pipeline
from .static_data import StaticCatalog, norm_text
from .suggest import suggest_comps

log = logging.getLogger("tft")


async def _warm_loop(active_pipeline: CompsPipeline) -> None:
    """Keep static catalog and live compositions warmed on the configured TTL cadence."""
    while True:
        with contextlib.suppress(Exception):
            await active_pipeline.get_catalog()
        with contextlib.suppress(Exception):
            await active_pipeline.get_bundle()
        interval = max(
            60.0,
            float(
                min(
                    active_pipeline.settings.static_ttl_seconds,
                    active_pipeline.settings.cache_ttl_seconds,
                )
            ),
        )
        await asyncio.sleep(interval)


def _expected_refresh_token(cfg: Settings) -> str | None:
    if "REFRESH_TOKEN" in os.environ:
        raw = os.environ["REFRESH_TOKEN"].strip()
        return raw or None
    return cfg.refresh_token


def _build_health_response(
    catalog: StaticCatalog | None,
    bundle: CompsBundle | None,
    cfg: Settings,
    sources_override: dict[str, SourceStatus] | None = None,
) -> HealthResponse:
    comps = bundle.comps if bundle is not None else []
    assets_ok = False
    if catalog is not None:
        assets_ok, _ = verify_assets_integrity(
            catalog,
            comps=comps or None,
            web_root=cfg.web_dir,
        )

    counts = {
        "champions": len(catalog.champions) if catalog is not None else 0,
        "traits": len(catalog.traits) if catalog is not None else 0,
        "items": len(catalog.items) if catalog is not None else 0,
        "augments": len(catalog.augments) if catalog is not None else 0,
        "comps": len(comps),
    }
    sources = (
        sources_override
        if sources_override is not None
        else (bundle.sources if bundle is not None else {})
    )
    return HealthResponse(
        ok=bool(catalog is not None and catalog.champions and comps),
        set=catalog.set if catalog is not None else cfg.tft_set,
        set_name=catalog.set_name if catalog is not None else "Prismatic Tour",
        patch=bundle.patch if bundle is not None else cfg.tft_patch,
        updated_at=(
            bundle.updated_at
            if bundle is not None
            else (catalog.updated_at if catalog is not None else "")
        ),
        cache_ttl_seconds=cfg.cache_ttl_seconds,
        using_snapshot=bundle.using_snapshot if bundle is not None else False,
        assets_verified=assets_ok,
        counts=counts,
        sources=sources,
    )


def _sort_comps(
    comps: list[Comp],
    sort: Literal["win_rate", "avg_placement", "pick_rate", "top4_rate"],
) -> list[Comp]:
    if sort == "avg_placement":
        return sorted(comps, key=lambda c: (c.avg_placement, -c.win_rate, -c.pick_rate, c.name))
    if sort == "pick_rate":
        return sorted(comps, key=lambda c: (-c.pick_rate, -c.win_rate, c.avg_placement, c.name))
    if sort == "top4_rate":
        return sorted(
            comps,
            key=lambda c: (
                -(c.top4_rate if c.top4_rate is not None else -1.0),
                -c.win_rate,
                c.avg_placement,
                c.name,
            ),
        )
    return sorted(comps, key=lambda c: (-c.win_rate, c.avg_placement, -c.pick_rate, c.name))


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = custom_settings or get_settings()
    configure_logging(cfg.log_level)
    local_pipeline = create_pipeline(cfg)

    def _active_pipeline() -> CompsPipeline:
        if custom_settings is None and "pipeline" in globals():
            return globals()["pipeline"]
        return local_pipeline

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        active = _active_pipeline()
        application.state.pipeline = active
        task = asyncio.create_task(_warm_loop(active))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    application = FastAPI(
        title="TFT Live Guide API",
        description="Set 19 (Prismatic Tour / Patch 19.1c) live composition advisor",
        version="2.0.0",
        lifespan=lifespan,
    )
    application.state.pipeline = local_pipeline

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Refresh-Token", "Accept"],
    )

    @application.get("/api/champions", response_model=list[Champion])
    async def get_champions(
        q: str | None = Query(default=None, max_length=80),
        cost: int | None = Query(default=None, ge=1, le=10),
        trait: str | None = Query(default=None, max_length=80),
    ) -> list[Champion]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog()
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable: {exc}") from exc

        results = list(catalog.champions.values())

        if cost is not None:
            results = [c for c in results if c.cost == cost]

        if trait and trait.strip():
            resolved_trait = catalog.resolve_trait(trait.strip())
            if resolved_trait is not None:
                results = [c for c in results if resolved_trait.id in c.traits]
            else:
                q_trait = norm_text(trait)
                results = [
                    c
                    for c in results
                    if any(q_trait in norm_text(t) for t in c.traits + c.trait_names)
                ]

        if q and q.strip():
            q_norm = norm_text(q)
            filtered: list[Champion] = []
            for c in results:
                haystack = norm_text(
                    " ".join([c.id, c.name, c.name_en, c.name_vi, *c.traits, *c.trait_names])
                )
                if q_norm in haystack:
                    filtered.append(c)
            results = filtered

        results.sort(key=lambda c: (c.cost, c.name))
        return results

    @application.get("/api/traits", response_model=list[Trait])
    async def get_traits() -> list[Trait]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog()
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable: {exc}") from exc
        return sorted(catalog.traits.values(), key=lambda t: t.name)

    @application.get("/api/items", response_model=list[Item])
    async def get_items(category: str | None = Query(default=None, max_length=40)) -> list[Item]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog()
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable: {exc}") from exc
        items = list(catalog.items.values())
        if category and category.strip():
            cat_norm = category.strip().lower()
            items = [item for item in items if item.category.lower() == cat_norm]
        items.sort(key=lambda item: (item.category, item.name))
        return items

    @application.get("/api/augments")
    async def get_augments() -> list[dict[str, str]]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog()
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable: {exc}") from exc
        augment_en = getattr(catalog, "_augment_en", {})
        out = [
            {
                "id": aid,
                "name": name_vi,
                "name_vi": name_vi,
                "name_en": augment_en.get(aid, name_vi),
            }
            for aid, name_vi in catalog.augments.items()
        ]
        out.sort(key=lambda entry: entry["name"])
        return out

    @application.get("/api/comps", response_model=list[Comp])
    async def get_comps(
        sort: Literal["win_rate", "avg_placement", "pick_rate", "top4_rate"] = Query("win_rate"),
    ) -> list[Comp]:
        active = _active_pipeline()
        try:
            bundle = await active.get_bundle()
        except Exception as exc:
            raise HTTPException(503, f"Compositions unavailable: {exc}") from exc
        return _sort_comps(bundle.comps, sort)

    @application.post("/api/suggest", response_model=SuggestResponse)
    async def suggest(req: SuggestRequest) -> SuggestResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Recommendation data unavailable: {exc}") from exc
        return suggest_comps(req, bundle.comps, catalog, patch=bundle.patch)

    @application.get("/api/player", response_model=PlayerAnalysisResponse)
    async def analyze_player(
        riot_id: str = Query(..., min_length=3, max_length=60, description="Riot ID formatted as Name#Tag"),
        region: str = Query(default="vn", max_length=10, description="Region code (vn, sg, kr, na, euw, tw, jp, oce, auto)"),
        refresh: bool = Query(default=False, description="Force bypass player lookup cache"),
    ) -> PlayerAnalysisResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc

        try:
            raw_bundle = await fetch_player_raw(
                riot_id=riot_id,
                region=region,
                refresh=refresh,
                settings=active.settings,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except PlayerNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PlayerLookupUnavailableError as exc:
            raise HTTPException(503, str(exc)) from exc

        return await build_player_analysis(
            raw_bundle,
            bundle.comps,
            catalog,
            gemini_api_key=active.settings.gemini_api_key,
        )

    @application.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        active = _active_pipeline()
        catalog: StaticCatalog | None = None
        bundle: CompsBundle | None = None
        sources_override: dict[str, SourceStatus] | None = None

        try:
            catalog = await active.get_catalog()
        except Exception as exc:
            log.error("health catalog check failed", extra={"error": str(exc)})

        try:
            bundle = await active.get_bundle()
        except AllSourcesUnavailableError as exc:
            sources_override = exc.sources
            log.warning("health comps check degraded (no snapshot)", extra={"error": str(exc)})
        except Exception as exc:
            log.error("health comps check failed", extra={"error": str(exc)})

        return _build_health_response(catalog, bundle, active.settings, sources_override=sources_override)

    @application.post("/api/refresh", response_model=HealthResponse)
    async def refresh(
        x_refresh_token: str | None = Header(default=None, alias="X-Refresh-Token"),
    ) -> HealthResponse:
        active = _active_pipeline()
        expected_token = _expected_refresh_token(active.settings)
        if expected_token:
            if not x_refresh_token or not hmac.compare_digest(x_refresh_token, expected_token):
                raise HTTPException(status_code=401, detail="Invalid or missing X-Refresh-Token")

        try:
            await active.refresh_all(force=True, refresh_static=True)
            catalog = await active.get_catalog()
            bundle = await active.get_bundle()
        except AllSourcesUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Refresh failed: {exc}") from exc

        return _build_health_response(catalog, bundle, active.settings)

    web_dir: Path = cfg.web_dir
    guide_html = web_dir / "tft-live-guide.html"
    static_dir = web_dir / "static"

    @application.get("/tft-live-guide.html", include_in_schema=False)
    async def serve_guide_html() -> FileResponse:
        if not guide_html.is_file():
            raise HTTPException(404, "tft-live-guide.html not found")
        return FileResponse(guide_html, media_type="text/html; charset=utf-8")

    if static_dir.is_dir():
        application.mount("/static", StaticFiles(directory=static_dir), name="static")

    if web_dir.is_dir():
        application.mount("/", StaticFiles(directory=web_dir, html=True), name="web")

    return application


settings = get_settings()
app = create_app()
pipeline: CompsPipeline = app.state.pipeline

__all__ = ["app", "create_app", "pipeline", "settings"]
