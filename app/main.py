"""FastAPI application entrypoint for TFT Live Guide (Set 19 — Auto-Synced Live & PBE)."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import sys
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from scripts.verify_assets import verify_assets_integrity

from .config import Settings, get_settings
from .emblem_advisor import (
    build_unlock_planner_response,
    export_full_unlock_bundle,
    list_emblem_infos,
    recommend_emblem_comps,
)
from .knowledge_base import build_kb_export_payload
from .live_session import live_session_manager
from .logging_config import configure_logging
from .merger import enrich_comps
from .player import (
    PlayerLookupUnavailableError,
    PlayerNotFoundError,
    build_player_analysis,
    fetch_and_build_match_detail,
    fetch_live_match_scout,
    fetch_player_raw,
    search_players_by_name,
)
from .schemas import (
    Augment,
    Champion,
    Comp,
    EmblemAdvisorRequest,
    EmblemAdvisorResponse,
    EmblemInfo,
    ExplorerQueryRequest,
    ExplorerQueryResponse,
    HealthResponse,
    Item,
    ItemDetailResponse,
    ItemStatsResponse,
    LiveMatchResponse,
    LiveSessionCreateRequest,
    LiveSessionCreateResponse,
    LiveSessionPushRequest,
    LiveSessionState,
    MatchDetailResponse,
    PbeCatalogResponse,
    PbeChangesResponse,
    PlayerAnalysisResponse,
    PlayerSearchCandidate,
    SourceStatus,
    SuggestRequest,
    SuggestResponse,
    Trait,
    TraitStatsResponse,
    UnitDetailResponse,
    UnitStatsResponse,
    UnlockPlannerRequest,
    UnlockPlannerResponse,
)
from .sources import AllSourcesUnavailableError, CompsBundle, CompsPipeline, create_pipeline
from .static_data import StaticCatalog, norm_text
from .stats_engine import StatsEngine, create_stats_engine
from .suggest import suggest_comps

log = logging.getLogger("tft")


def _auto_sync_enabled(cfg: Settings) -> bool:
    """Return True when the background live-sync watcher should run."""
    if cfg.auto_sync_interval_sec <= 0:
        return False
    # Disable unsolicited background network polling under unittest/pytest unless explicitly opted in
    if ("unittest" in sys.modules or "pytest" in sys.modules) and "AUTO_SYNC_INTERVAL_SEC" not in os.environ:
        return False
    return True


async def _live_sync_loop(active_pipeline: CompsPipeline) -> None:
    """Periodically check upstream Riot/MetaTFT versions and keep Live + PBE data synced 1:1."""
    # Short startup grace delay so ASGI test clients / cold starts stay snappy
    await asyncio.sleep(3.0)
    while True:
        with contextlib.suppress(Exception):
            await active_pipeline.get_catalog()
        with contextlib.suppress(Exception):
            await active_pipeline.get_bundle()
        with contextlib.suppress(Exception):
            await active_pipeline.sync_if_upstream_changed()

        interval = max(60.0, float(active_pipeline.settings.auto_sync_interval_sec))
        await asyncio.sleep(interval)


def _expected_refresh_token(cfg: Settings) -> str | None:
    if "REFRESH_TOKEN" in os.environ:
        raw = os.environ["REFRESH_TOKEN"].strip()
        return raw or None
    return cfg.refresh_token


_ASSETS_INTEGRITY_CACHE: tuple[Any, Any, str, bool] | None = None


class CachedStaticFiles(StaticFiles):
    """StaticFiles mount with HTTP Cache-Control headers for assets, bundles, and HTML."""

    def __init__(self, *args: Any, immutable_assets: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._immutable_assets = immutable_assets

    async def get_response(self, path: str, scope: Any) -> Any:
        response = await super().get_response(path, scope)
        if getattr(response, "status_code", 0) == 200 and "cache-control" not in response.headers:
            low = path.lower()
            qs = scope.get("query_string", b"") if isinstance(scope, dict) else b""
            if self._immutable_assets or low.endswith((".webp", ".png", ".jpg", ".jpeg", ".svg", ".ico", ".woff2")):
                response.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
            elif low.endswith((".css", ".js")):
                if b"v=" in qs:
                    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                else:
                    response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=3600"
            elif low.endswith(".json"):
                response.headers["Cache-Control"] = "public, max-age=120, stale-while-revalidate=600"
            elif low.endswith(".html") or low == "":
                response.headers["Cache-Control"] = "no-cache"
        return response


def _build_health_response(
    catalog: StaticCatalog | None,
    bundle: CompsBundle | None,
    cfg: Settings,
    sources_override: dict[str, SourceStatus] | None = None,
    *,
    synced_at: str = "",
    force_verify: bool = False,
) -> HealthResponse:
    global _ASSETS_INTEGRITY_CACHE
    comps = bundle.comps if bundle is not None else []
    assets_ok = False
    if catalog is not None:
        web_root_key = str(cfg.web_dir)
        cached = _ASSETS_INTEGRITY_CACHE
        if (
            not force_verify
            and cached is not None
            and cached[0] is catalog
            and cached[1] is bundle
            and cached[2] == web_root_key
        ):
            assets_ok = cached[3]
        else:
            assets_ok, _ = verify_assets_integrity(
                catalog,
                comps=comps or None,
                web_root=cfg.web_dir,
            )
            _ASSETS_INTEGRITY_CACHE = (catalog, bundle, web_root_key, assets_ok)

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
    resolved_patch = (
        (bundle.patch if bundle is not None and bundle.patch else "")
        or (catalog.patch if catalog is not None and catalog.patch else "")
        or cfg.tft_patch
    )
    updated_at = (
        bundle.updated_at
        if bundle is not None
        else (catalog.updated_at if catalog is not None else "")
    )
    effective_synced_at = (
        synced_at
        or (catalog.synced_at if catalog is not None and catalog.synced_at else "")
        or updated_at
    )
    return HealthResponse(
        ok=bool(catalog is not None and catalog.champions and comps),
        set=catalog.set if catalog is not None else cfg.tft_set,
        set_name=catalog.set_name if catalog is not None else "Prismatic Tour",
        patch=resolved_patch,
        live_version=catalog.live_version if catalog is not None else "",
        pbe_version=catalog.pbe_version if catalog is not None else "",
        ddragon_version=catalog.ddragon_version if catalog is not None else "",
        ddragon_prev_version=catalog.ddragon_prev_version if catalog is not None else "",
        live_release=catalog.live_release if catalog is not None else "",
        pbe_release=catalog.pbe_release if catalog is not None else "",
        synced_at=effective_synced_at,
        auto_sync_interval_sec=cfg.auto_sync_interval_sec,
        updated_at=updated_at,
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
    local_stats_engine = create_stats_engine(cfg)

    def _active_pipeline() -> CompsPipeline:
        if custom_settings is None and "pipeline" in globals():
            return globals()["pipeline"]
        return local_pipeline

    def _active_stats_engine() -> StatsEngine:
        if custom_settings is None and "stats_engine" in globals():
            return globals()["stats_engine"]
        return local_stats_engine

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        active = _active_pipeline()
        application.state.pipeline = active
        application.state.stats_engine = _active_stats_engine()
        task: asyncio.Task[None] | None = None
        if _auto_sync_enabled(active.settings):
            task = asyncio.create_task(_live_sync_loop(active))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    application = FastAPI(
        title="TFT Live Guide API",
        description="Set 19 (Prismatic Tour) real-time synced Live & PBE composition advisor",
        version="2.1.0",
        lifespan=lifespan,
    )
    application.state.pipeline = local_pipeline
    application.state.stats_engine = local_stats_engine

    application.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=3)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_origin_regex=r"^https://([a-z0-9-]+\.github\.io|[a-z0-9-]+\.onrender\.com|[a-z0-9-]+\.run\.app|[a-z0-9-]+\.cloud\.run)$",
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Refresh-Token", "X-Host-Token", "Accept"],
    )

    # Memoize pure catalog/bundle derivations keyed by object identity so warm API requests skip ~240ms rebuilds.
    _enriched_cache: tuple[CompsBundle, StaticCatalog, list[Comp]] | None = None
    _kb_cache: tuple[StaticCatalog, dict[str, Any]] | None = None
    _emblems_cache: tuple[StaticCatalog, list[EmblemInfo]] | None = None
    _unlocks_cache: tuple[StaticCatalog, dict[str, Any]] | None = None

    def _get_enriched_comps(bundle: CompsBundle, catalog: StaticCatalog) -> list[Comp]:
        nonlocal _enriched_cache
        cached = _enriched_cache
        if cached is not None and cached[0] is bundle and cached[1] is catalog:
            return list(cached[2])
        enriched = enrich_comps(bundle.comps, catalog)
        _enriched_cache = (bundle, catalog, enriched)
        return list(enriched)

    def _get_kb_payload(catalog: StaticCatalog) -> dict[str, Any]:
        nonlocal _kb_cache
        cached = _kb_cache
        if cached is not None and cached[0] is catalog:
            return cached[1]
        payload = build_kb_export_payload(catalog)
        _kb_cache = (catalog, payload)
        return payload

    def _get_emblem_infos(catalog: StaticCatalog) -> list[EmblemInfo]:
        nonlocal _emblems_cache
        cached = _emblems_cache
        if cached is not None and cached[0] is catalog:
            return list(cached[1])
        infos = list_emblem_infos(catalog)
        _emblems_cache = (catalog, infos)
        return list(infos)

    def _get_unlock_bundle(catalog: StaticCatalog) -> dict[str, Any]:
        nonlocal _unlocks_cache
        cached = _unlocks_cache
        if cached is not None and cached[0] is catalog:
            return cached[1]
        bundle_out = export_full_unlock_bundle(catalog)
        _unlocks_cache = (catalog, bundle_out)
        return bundle_out

    @application.get("/api/champions", response_model=list[Champion])
    async def get_champions(
        q: str | None = Query(default=None, max_length=80),
        cost: int | None = Query(default=None, ge=1, le=10),
        trait: str | None = Query(default=None, max_length=80),
        env: Literal["live", "pbe"] = Query(default="live"),
    ) -> list[Champion]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog(env=env)
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable ({env}): {exc}") from exc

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
    async def get_traits(
        env: Literal["live", "pbe"] = Query(default="live"),
    ) -> list[Trait]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog(env=env)
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable ({env}): {exc}") from exc
        return sorted(catalog.traits.values(), key=lambda t: t.name)

    @application.get("/api/items", response_model=list[Item])
    async def get_items(
        category: str | None = Query(default=None, max_length=40),
        env: Literal["live", "pbe"] = Query(default="live"),
    ) -> list[Item]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog(env=env)
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable ({env}): {exc}") from exc
        items = list(catalog.items.values())
        if category and category.strip():
            cat_norm = category.strip().lower()
            items = [item for item in items if item.category.lower() == cat_norm]
        items.sort(key=lambda item: (item.category, item.name))
        return items

    @application.get("/api/augments", response_model=list[Augment])
    async def get_augments(
        tier: str | None = Query(default=None, max_length=32),
        env: Literal["live", "pbe"] = Query(default="live"),
    ) -> list[Augment]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog(env=env)
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable ({env}): {exc}") from exc
        out = list(catalog.augments.values())
        if tier and tier.strip():
            t_norm = tier.strip().lower()
            out = [a for a in out if a.tier.lower() == t_norm]
        out.sort(key=lambda entry: entry.name)
        return out

    @application.get("/api/knowledge")
    async def get_knowledge_base(
        env: Literal["live", "pbe"] = Query(default="live"),
    ) -> dict[str, Any]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog(env=env)
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable ({env}): {exc}") from exc
        return _get_kb_payload(catalog)

    @application.get("/api/pbe/catalog", response_model=PbeCatalogResponse)
    async def get_pbe_catalog_endpoint(
        refresh: bool = Query(default=False, description="Force refresh PBE catalog"),
    ) -> PbeCatalogResponse:
        active = _active_pipeline()
        try:
            pbe_cat = await active.get_pbe_catalog(force_refresh=refresh)
        except Exception as exc:
            raise HTTPException(503, f"PBE catalog unavailable: {exc}") from exc

        champs = sorted(pbe_cat.champions.values(), key=lambda c: (c.cost, c.name))
        traits = sorted(pbe_cat.traits.values(), key=lambda t: t.name)
        items = sorted(pbe_cat.items.values(), key=lambda i: (i.category, i.name))
        augs = sorted(pbe_cat.augments.values(), key=lambda a: a.name)
        return PbeCatalogResponse(
            env="pbe",
            set=pbe_cat.set,
            set_name=pbe_cat.set_name,
            patch=pbe_cat.patch,
            version=pbe_cat.pbe_version or pbe_cat.patch,
            release=pbe_cat.pbe_release,
            ddragon_version=pbe_cat.ddragon_version,
            updated_at=pbe_cat.updated_at,
            counts={
                "champions": len(champs),
                "traits": len(traits),
                "items": len(items),
                "augments": len(augs),
            },
            champions=champs,
            traits=traits,
            items=items,
            augments=augs,
        )

    @application.get("/api/pbe-changes", response_model=PbeChangesResponse)
    async def get_pbe_changes_endpoint(
        refresh: bool = Query(default=False, description="Force rebuild patch notes & Live-vs-PBE diff"),
    ) -> PbeChangesResponse:
        active = _active_pipeline()
        try:
            return await active.get_pbe_changes(force_refresh=refresh)
        except Exception as exc:
            raise HTTPException(503, f"PBE changes unavailable: {exc}") from exc

    @application.get("/api/comps", response_model=list[Comp])
    async def get_comps(
        sort: Literal["win_rate", "avg_placement", "pick_rate", "top4_rate"] = Query("win_rate"),
    ) -> list[Comp]:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Compositions unavailable: {exc}") from exc
        enriched = _get_enriched_comps(bundle, catalog)
        return _sort_comps(enriched, sort)

    @application.post("/api/suggest", response_model=SuggestResponse)
    async def suggest(req: SuggestRequest) -> SuggestResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Recommendation data unavailable: {exc}") from exc
        return suggest_comps(req, bundle.comps, catalog, patch=bundle.patch or catalog.patch)

    @application.get("/api/emblems", response_model=list[EmblemInfo])
    async def get_emblems(
        env: Literal["live", "pbe"] = Query(default="live"),
    ) -> list[EmblemInfo]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog(env=env)
        except Exception as exc:
            raise HTTPException(503, f"Static catalog unavailable ({env}): {exc}") from exc
        return _get_emblem_infos(catalog)

    @application.post("/api/emblem-advisor", response_model=EmblemAdvisorResponse)
    async def emblem_advisor(req: EmblemAdvisorRequest) -> EmblemAdvisorResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Emblem advisor data unavailable: {exc}") from exc
        try:
            enriched_comps = _get_enriched_comps(bundle, catalog)
            return recommend_emblem_comps(req, enriched_comps, catalog, patch=bundle.patch or catalog.patch)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @application.get("/api/unlocks")
    async def get_unlocks_catalog(
        env: Literal["live", "pbe"] = Query(default="live"),
    ) -> dict[str, Any]:
        active = _active_pipeline()
        try:
            catalog = await active.get_catalog(env=env)
        except Exception as exc:
            raise HTTPException(503, f"Unlock catalog unavailable ({env}): {exc}") from exc
        return _get_unlock_bundle(catalog)

    @application.post("/api/unlock-planner", response_model=UnlockPlannerResponse)
    async def unlock_planner(req: UnlockPlannerRequest) -> UnlockPlannerResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Unlock planner data unavailable: {exc}") from exc
        try:
            enriched_comps = _get_enriched_comps(bundle, catalog)
            return build_unlock_planner_response(req, enriched_comps, catalog, patch=bundle.patch or catalog.patch)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @application.post("/api/unlocks/smeech", response_model=UnlockPlannerResponse)
    async def unlock_planner_smeech(req: UnlockPlannerRequest) -> UnlockPlannerResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Unlock planner data unavailable: {exc}") from exc
        try:
            enriched_comps = _get_enriched_comps(bundle, catalog)
            smeech_req = req.model_copy(update={"target": "smeech"})
            return build_unlock_planner_response(
                smeech_req, enriched_comps, catalog, patch=bundle.patch or catalog.patch
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @application.get("/api/stats/units", response_model=UnitStatsResponse)
    async def get_stats_units(
        rank: Literal["diamond_plus", "emerald_plus", "gm_plus"] = Query(default="diamond_plus"),
        days: Literal[2, 7] = Query(default=2),
        refresh: bool = Query(default=False),
    ) -> UnitStatsResponse:
        active = _active_pipeline()
        engine = _active_stats_engine()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc
        enriched = _get_enriched_comps(bundle, catalog)
        return await engine.get_unit_stats(catalog, enriched, rank=rank, days=days, force_refresh=refresh)

    @application.get("/api/stats/units/{unit_id}", response_model=UnitDetailResponse)
    async def get_stats_unit_detail(
        unit_id: str,
        rank: Literal["diamond_plus", "emerald_plus", "gm_plus"] = Query(default="diamond_plus"),
        days: Literal[2, 7] = Query(default=2),
    ) -> UnitDetailResponse:
        active = _active_pipeline()
        engine = _active_stats_engine()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc
        enriched = _get_enriched_comps(bundle, catalog)
        try:
            return await engine.fetch_unit_detail(unit_id, catalog, enriched, rank=rank, days=days)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @application.get("/api/stats/items", response_model=ItemStatsResponse)
    async def get_stats_items(
        rank: Literal["diamond_plus", "emerald_plus", "gm_plus"] = Query(default="diamond_plus"),
        days: Literal[2, 7] = Query(default=2),
        refresh: bool = Query(default=False),
    ) -> ItemStatsResponse:
        active = _active_pipeline()
        engine = _active_stats_engine()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc
        enriched = _get_enriched_comps(bundle, catalog)
        return await engine.get_item_stats(catalog, enriched, rank=rank, days=days, force_refresh=refresh)

    @application.get("/api/stats/items/{item_id}", response_model=ItemDetailResponse)
    async def get_stats_item_detail(
        item_id: str,
        rank: Literal["diamond_plus", "emerald_plus", "gm_plus"] = Query(default="diamond_plus"),
        days: Literal[2, 7] = Query(default=2),
    ) -> ItemDetailResponse:
        active = _active_pipeline()
        engine = _active_stats_engine()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc
        enriched = _get_enriched_comps(bundle, catalog)
        try:
            return await engine.fetch_item_detail(item_id, catalog, enriched, rank=rank, days=days)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @application.get("/api/stats/traits", response_model=TraitStatsResponse)
    async def get_stats_traits(
        rank: Literal["diamond_plus", "emerald_plus", "gm_plus"] = Query(default="diamond_plus"),
        days: Literal[2, 7] = Query(default=2),
        refresh: bool = Query(default=False),
    ) -> TraitStatsResponse:
        active = _active_pipeline()
        engine = _active_stats_engine()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc
        enriched = _get_enriched_comps(bundle, catalog)
        return await engine.get_trait_stats(catalog, enriched, rank=rank, days=days, force_refresh=refresh)

    @application.post("/api/explorer/query", response_model=ExplorerQueryResponse)
    async def post_explorer_query(req: ExplorerQueryRequest) -> ExplorerQueryResponse:
        active = _active_pipeline()
        engine = _active_stats_engine()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc
        enriched = _get_enriched_comps(bundle, catalog)
        return await engine.query_explorer(req, catalog, enriched)

    @application.get("/api/player/search", response_model=list[PlayerSearchCandidate])
    async def search_players(
        q: str = Query(..., min_length=1, max_length=40, description="Player name query (no #Tag required)"),
        region: str = Query(default="vn", max_length=10, description="Region code (vn, sg, kr, na, euw, tw, jp, oce, auto)"),
        limit: int = Query(default=8, ge=1, le=20, description="Maximum candidate accounts to return"),
    ) -> list[PlayerSearchCandidate]:
        active = _active_pipeline()
        try:
            return await search_players_by_name(
                query=q,
                region=region,
                limit=limit,
                settings=active.settings,
            )
        except Exception as exc:
            log.warning("player search endpoint failed", extra={"q": q, "region": region, "error": str(exc)})
            return []

    @application.get("/api/player", response_model=PlayerAnalysisResponse)
    async def analyze_player(
        riot_id: str = Query(..., min_length=1, max_length=60, description="Player name or Riot ID (Name or Name#Tag)"),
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
            _get_enriched_comps(bundle, catalog),
            catalog,
            gemini_api_key=active.settings.gemini_api_key,
        )

    @application.get("/api/player/live", response_model=LiveMatchResponse)
    async def get_player_live_match(
        riot_id: str = Query(..., min_length=1, max_length=60, description="Player Riot ID (Name#Tag)"),
        region: str = Query(default="vn", max_length=10, description="Region slug"),
        puuid: str = Query(default="", max_length=120, description="Optional player PUUID hint"),
        refresh: bool = Query(default=False, description="Bypass 25s live-match cache"),
    ) -> LiveMatchResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc

        try:
            return await fetch_live_match_scout(
                riot_id=riot_id,
                region=region,
                comps=_get_enriched_comps(bundle, catalog),
                catalog=catalog,
                puuid=puuid,
                refresh=refresh,
                settings=active.settings,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @application.get("/api/match/{match_id}", response_model=MatchDetailResponse)
    async def get_match_detail(
        match_id: str,
        region: str = Query(default="vn", max_length=10, description="Region slug"),
        focus_riot_id: str = Query(default="", max_length=60, description="Focused player Riot ID to highlight"),
        shard: str = Query(default="", max_length=4, description="Optional match shard hint"),
    ) -> MatchDetailResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc

        try:
            return await fetch_and_build_match_detail(
                match_id=match_id,
                comps=_get_enriched_comps(bundle, catalog),
                catalog=catalog,
                region=region,
                focus_riot_id=focus_riot_id,
                match_data_shard=shard,
                settings=active.settings,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except PlayerNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PlayerLookupUnavailableError as exc:
            raise HTTPException(503, str(exc)) from exc

    @application.post("/api/live-session/create", response_model=LiveSessionCreateResponse)
    async def create_live_session(req: LiveSessionCreateRequest) -> LiveSessionCreateResponse:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc
        return await live_session_manager.create_room(req, _get_enriched_comps(bundle, catalog), catalog)

    @application.get("/api/live-session/active/list", response_model=list[LiveSessionState])
    async def list_active_live_sessions(
        limit: int = Query(default=15, ge=1, le=50),
    ) -> list[LiveSessionState]:
        return await live_session_manager.list_public_rooms(limit=limit)

    @application.get("/api/live-session/companion-script", response_class=PlainTextResponse)
    async def download_companion_script() -> PlainTextResponse:
        script_path = Path(__file__).resolve().parent.parent / "companion" / "tft_live_bridge.py"
        if not script_path.is_file():
            raise HTTPException(404, "Companion bridge script not found")
        return PlainTextResponse(
            content=script_path.read_text(encoding="utf-8"),
            media_type="text/x-python; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="tft_live_bridge.py"'},
        )

    @application.get("/api/live-session/by-player", response_model=LiveSessionState | None)
    async def get_live_session_by_player(
        riot_id: str = Query(..., min_length=1, max_length=60),
        verified_only: bool = Query(default=False, description="Only return rooms with active PC Companion"),
    ) -> LiveSessionState | None:
        return await live_session_manager.find_by_riot_id(riot_id, verified_only=verified_only)

    @application.get("/api/live-session/{code}", response_model=LiveSessionState)
    async def get_live_session(code: str) -> LiveSessionState:
        state = await live_session_manager.get_room(code)
        if not state:
            raise HTTPException(404, f"Không tìm thấy phòng Live '{code}'.")
        return state

    @application.post("/api/live-session/{code}/push", response_model=LiveSessionState)
    async def push_live_session_update(
        code: str,
        req: LiveSessionPushRequest,
        x_host_token: str | None = Header(default=None, alias="X-Host-Token"),
    ) -> LiveSessionState:
        active = _active_pipeline()
        try:
            catalog, bundle = await asyncio.gather(active.get_catalog(), active.get_bundle())
        except Exception as exc:
            raise HTTPException(503, f"Set 19 reference data unavailable: {exc}") from exc
        try:
            return await live_session_manager.push_update(
                code=code,
                host_token=x_host_token or "",
                req=req,
                comps=_get_enriched_comps(bundle, catalog),
                catalog=catalog,
            )
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    @application.delete("/api/live-session/{code}")
    async def close_live_session(
        code: str,
        x_host_token: str | None = Header(default=None, alias="X-Host-Token"),
    ) -> dict[str, Any]:
        try:
            await live_session_manager.delete_room(code, x_host_token or "")
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        return {"ok": True, "room_code": code.strip().upper()}

    @application.websocket("/ws/live-session/{code}")
    async def ws_live_session(websocket: WebSocket, code: str) -> None:
        await websocket.accept()
        initial = await live_session_manager.register_viewer(code, websocket)
        if initial is None:
            await websocket.send_json({"type": "error", "message": f"Không tìm thấy phòng Live '{code}'."})
            await websocket.close(code=4404)
            return
        try:
            await websocket.send_json({"type": "state", "data": initial.model_dump(mode="json")})
            while True:
                try:
                    msg = await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
                    if msg.strip().lower() == "ping":
                        await websocket.send_json({"type": "pong"})
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "ping"})
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            await live_session_manager.unregister_viewer(code, websocket)

    @application.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, Any]:
        return {"ok": True, "service": "tft-live-guide"}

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

        return _build_health_response(
            catalog,
            bundle,
            active.settings,
            sources_override=sources_override,
            synced_at=active.last_synced_at,
        )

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
            await active.refresh_all(force=True, refresh_static=True, refresh_pbe=True)
            catalog = await active.get_catalog()
            bundle = await active.get_bundle()
        except AllSourcesUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Refresh failed: {exc}") from exc

        return _build_health_response(
            catalog,
            bundle,
            active.settings,
            synced_at=active.last_synced_at,
            force_verify=True,
        )

    web_dir: Path = cfg.web_dir
    index_html = web_dir / "index.html"
    guide_html = web_dir / "tft-live-guide.html"
    static_dir = web_dir / "static"
    _spa_html_cache: tuple[int, int, str] | None = None

    def _serve_spa_html() -> HTMLResponse:
        nonlocal _spa_html_cache
        try:
            st = index_html.stat()
        except OSError as exc:
            raise HTTPException(404, "index.html not found") from exc
        cached = _spa_html_cache
        if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            raw = cached[2]
        else:
            raw = index_html.read_text(encoding="utf-8")
            if "<base " not in raw.lower() and "<head>" in raw:
                raw = raw.replace("<head>", '<head>\n  <base href="/">', 1)
            _spa_html_cache = (st.st_mtime_ns, st.st_size, raw)
        return HTMLResponse(
            content=raw,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @application.get("/tft-live-guide.html", include_in_schema=False)
    async def serve_guide_html() -> FileResponse:
        if not guide_html.is_file():
            raise HTTPException(404, "tft-live-guide.html not found")
        return FileResponse(guide_html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})

    @application.get("/tier-list", include_in_schema=False)
    @application.get("/tier-list/", include_in_schema=False)
    @application.get("/units", include_in_schema=False)
    @application.get("/units/", include_in_schema=False)
    @application.get("/items", include_in_schema=False)
    @application.get("/items/", include_in_schema=False)
    @application.get("/traits", include_in_schema=False)
    @application.get("/traits/", include_in_schema=False)
    @application.get("/explorer", include_in_schema=False)
    @application.get("/explorer/", include_in_schema=False)
    @application.get("/emblems", include_in_schema=False)
    @application.get("/emblems/", include_in_schema=False)
    @application.get("/unlocks", include_in_schema=False)
    @application.get("/unlocks/", include_in_schema=False)
    @application.get("/builder", include_in_schema=False)
    @application.get("/builder/", include_in_schema=False)
    @application.get("/patch-notes", include_in_schema=False)
    @application.get("/patch-notes/", include_in_schema=False)
    @application.get("/pbe", include_in_schema=False)
    @application.get("/pbe/", include_in_schema=False)
    @application.get("/player", include_in_schema=False)
    @application.get("/player/", include_in_schema=False)
    @application.get("/player/{rest:path}", include_in_schema=False)
    @application.get("/live", include_in_schema=False)
    @application.get("/live/", include_in_schema=False)
    @application.get("/live/{room_code}", include_in_schema=False)
    @application.get("/comp/{comp_id}", include_in_schema=False)
    @application.get("/comp/{comp_id}/", include_in_schema=False)
    async def serve_spa_route(
        comp_id: str | None = None,
        rest: str | None = None,
        room_code: str | None = None,
    ) -> HTMLResponse:
        _ = (comp_id, rest, room_code)
        return _serve_spa_html()

    if static_dir.is_dir():
        application.mount(
            "/static",
            CachedStaticFiles(directory=static_dir, immutable_assets=True),
            name="static",
        )

    if web_dir.is_dir():
        application.mount("/", CachedStaticFiles(directory=web_dir, html=True), name="web")

    return application


settings = get_settings()
app = create_app()
pipeline: CompsPipeline = app.state.pipeline
stats_engine: StatsEngine = app.state.stats_engine

__all__ = ["app", "create_app", "pipeline", "settings", "stats_engine"]
