"""Composition pipeline manager with TTL cache, atomic snapshots, and graceful degradation."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable, Generic, TypeVar

from pydantic import BaseModel, Field

from . import adapters as _adapters_pkg
from .adapters.base import AdapterResult, CompSourceAdapter
from .config import Settings, settings as default_settings
from .http_client import PoliteHttpClient
from .merger import merge_adapter_results
from .schemas import Comp, SourceStatus
from .static_data import StaticCatalog, get_static_catalog

log = logging.getLogger("tft.sources")

T = TypeVar("T")

# Preserved reference so tests can patch either app.sources.get_all_adapters
# or app.adapters.get_all_adapters seamlessly.
_ORIG_GET_ALL_ADAPTERS = _adapters_pkg.get_all_adapters
get_all_adapters = _ORIG_GET_ALL_ADAPTERS


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


class CompsBundle(BaseModel):
    """Persisted and cached Set 19 composition payload with per-source status."""

    set: int = 19
    set_name: str = "Prismatic Tour"
    patch: str = "19.1c"
    updated_at: str = Field(default_factory=_utc_now_iso)
    using_snapshot: bool = False
    sources: dict[str, SourceStatus] = Field(default_factory=dict)
    comps: list[Comp] = Field(default_factory=list)


class AllSourcesUnavailableError(RuntimeError):
    """Raised when every live comp adapter fails or yields zero Set 19 comps."""

    def __init__(self, message: str, sources: dict[str, SourceStatus]) -> None:
        super().__init__(message)
        self.sources = sources


class TTLStore(Generic[T]):
    """Async TTL cache with atomic snapshot persistence and cold-start offline fallback."""

    def __init__(
        self,
        name: str,
        loader: Callable[[], Awaitable[T]],
        ttl: float,
        snapshot_path: Path | None = None,
        secondary_path: Path | None = None,
        serializer: Callable[[T], str] | None = None,
        deserializer: Callable[[str], T] | None = None,
    ) -> None:
        self.name = name
        self.loader = loader
        self.ttl = max(0.0, float(ttl))
        self.snapshot_path = snapshot_path
        self.secondary_path = secondary_path
        self._serializer = serializer
        self._deserializer = deserializer
        self._value: T | None = None
        self._at: float = 0.0
        self._lock = asyncio.Lock()
        self.using_snapshot: bool = False
        self.last_error: str | None = None

    def _is_fresh(self) -> bool:
        return self._value is not None and (time.monotonic() - self._at) < self.ttl

    def _persist(self, value: T) -> None:
        if self._serializer is None:
            return
        payload = self._serializer(value)
        for path in (self.snapshot_path, self.secondary_path):
            if path is not None:
                _atomic_write_text(path, payload)

    def load_snapshot_from_disk(self) -> T | None:
        """Load the first valid snapshot from primary or secondary snapshot paths."""
        if self._deserializer is None:
            return None
        for path in (self.snapshot_path, self.secondary_path):
            if path is None or not path.is_file():
                continue
            try:
                raw = path.read_text(encoding="utf-8")
                return self._deserializer(raw)
            except Exception as exc:
                log.warning(
                    "failed to read snapshot",
                    extra={"store": self.name, "path": str(path), "error": str(exc)},
                )
        return None

    async def get(self, force: bool = False) -> T:
        """Return cached value when fresh, otherwise refresh or fall back to snapshot."""
        if not force and self._is_fresh():
            assert self._value is not None
            return self._value

        async with self._lock:
            if not force and self._is_fresh():
                assert self._value is not None
                return self._value

            try:
                value = await self.loader()
                self._value = value
                self._at = time.monotonic()
                self.using_snapshot = False
                self.last_error = None
                self._persist(value)
                return value
            except Exception as exc:
                self.last_error = str(exc)
                log.warning(
                    "live refresh failed; attempting fallback",
                    extra={"store": self.name, "error": str(exc)},
                )
                retry_at = time.monotonic() - max(0.0, self.ttl - 60.0)
                if self._value is not None:
                    self.using_snapshot = True
                    self._at = retry_at
                    return self._value

                loaded = self.load_snapshot_from_disk()
                if loaded is not None:
                    self._value = loaded
                    self._at = retry_at
                    self.using_snapshot = True
                    return loaded

                raise

    async def refresh(self) -> T:
        """Force an immediate refresh attempt."""
        return await self.get(force=True)


def _resolve_adapters(explicit_adapters: list[CompSourceAdapter] | None = None) -> list[CompSourceAdapter]:
    if explicit_adapters is not None:
        return list(explicit_adapters)
    if get_all_adapters is not _ORIG_GET_ALL_ADAPTERS:
        return list(get_all_adapters())
    return list(_adapters_pkg.get_all_adapters())


async def _run_single_adapter(
    adapter: CompSourceAdapter,
    client: PoliteHttpClient,
    catalog: StaticCatalog,
    overall_timeout: float,
) -> AdapterResult:
    t0 = time.perf_counter()
    fetched_at = _utc_now_iso()
    try:
        coro = adapter.fetch(client, catalog)
        result = await asyncio.wait_for(coro, timeout=overall_timeout)
        if result.ok and not result.comps:
            return result.model_copy(
                update={
                    "ok": False,
                    "error": result.error or "No Set 19 compositions returned",
                }
            )
        return result
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        log.warning(
            "adapter fetch failed",
            extra={"source": adapter.name, "url": adapter.source_url, "error": str(exc), "latency_ms": latency_ms},
        )
        return AdapterResult(
            source_name=adapter.name,
            source_url=adapter.source_url,
            ok=False,
            comps=[],
            patch="19.1c",
            fetched_at=fetched_at,
            latency_ms=latency_ms,
            error=str(exc),
        )


def _serialize_bundle(bundle: CompsBundle) -> str:
    clean = bundle.model_copy(update={"using_snapshot": False})
    return json.dumps(clean.model_dump(), ensure_ascii=False, indent=2)


def _deserialize_bundle(raw: str) -> CompsBundle:
    bundle = CompsBundle.model_validate_json(raw)
    if not bundle.comps:
        raise ValueError("Snapshot contains zero compositions")
    return bundle


class CompsPipeline:
    """Coordinates Set 19 static catalog + multi-source comps TTL cache & snapshots."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        adapters: list[CompSourceAdapter] | None = None,
        catalog_loader: Callable[[bool], Awaitable[StaticCatalog]] | None = None,
    ) -> None:
        self.settings = settings or default_settings
        self._explicit_adapters = adapters
        self._catalog_loader = catalog_loader or get_static_catalog
        self._catalog: StaticCatalog | None = None
        self._catalog_at: float = 0.0
        self._catalog_lock = asyncio.Lock()
        self._last_live_sources: dict[str, SourceStatus] | None = None

        snapshot_path = self.settings.snapshot_dir / f"comps_set{self.settings.tft_set}.json"
        self.comps_store: TTLStore[CompsBundle] = TTLStore(
            name=f"comps_set{self.settings.tft_set}",
            loader=self._load_live_bundle,
            ttl=float(self.settings.cache_ttl_seconds),
            snapshot_path=snapshot_path,
            secondary_path=self.settings.comps_file,
            serializer=_serialize_bundle,
            deserializer=_deserialize_bundle,
        )

    @property
    def snapshot_path(self) -> Path:
        assert self.comps_store.snapshot_path is not None
        return self.comps_store.snapshot_path

    async def get_catalog(self, force_refresh: bool = False) -> StaticCatalog:
        """Return cached Set 19 StaticCatalog, refreshing after static TTL."""
        ttl = float(self.settings.static_ttl_seconds)
        if not force_refresh and self._catalog is not None and (time.monotonic() - self._catalog_at) < ttl:
            return self._catalog

        async with self._catalog_lock:
            if not force_refresh and self._catalog is not None and (time.monotonic() - self._catalog_at) < ttl:
                return self._catalog
            catalog = await self._catalog_loader(force_refresh)
            self._catalog = catalog
            self._catalog_at = time.monotonic()
            return catalog

    async def _load_live_bundle(self) -> CompsBundle:
        catalog = await self.get_catalog(force_refresh=False)
        active_adapters = _resolve_adapters(self._explicit_adapters)
        per_adapter_timeout = max(self.settings.source_timeout_seconds * 3.0, 20.0)

        async with PoliteHttpClient(
            user_agent=self.settings.user_agent,
            min_interval=self.settings.rate_limit_seconds,
            timeout=self.settings.source_timeout_seconds,
        ) as client:
            results = await asyncio.gather(
                *[
                    _run_single_adapter(adapter, client, catalog, per_adapter_timeout)
                    for adapter in active_adapters
                ]
            )

        sources_status: dict[str, SourceStatus] = {}
        for res in results:
            sources_status[res.source_name] = SourceStatus(
                name=res.source_name,
                url=res.source_url,
                ok=bool(res.ok and res.comps),
                comps_count=len(res.comps),
                latency_ms=res.latency_ms,
                patch=res.patch or self.settings.tft_patch,
                fetched_at=res.fetched_at,
                error=res.error,
            )

        self._last_live_sources = sources_status
        merged = merge_adapter_results(list(results), catalog)
        if not merged:
            raise AllSourcesUnavailableError(
                "All live composition sources failed or returned zero Set 19 comps",
                sources=sources_status,
            )

        now_iso = _utc_now_iso()
        ok_sources = [name for name, st in sources_status.items() if st.ok]
        log.info(
            "merged live compositions",
            extra={
                "comps_count": len(merged),
                "ok_sources": ok_sources,
                "failed_sources": [name for name, st in sources_status.items() if not st.ok],
            },
        )
        return CompsBundle(
            set=self.settings.tft_set,
            set_name=catalog.set_name,
            patch=self.settings.tft_patch,
            updated_at=now_iso,
            using_snapshot=False,
            sources=sources_status,
            comps=merged,
        )

    async def get_bundle(self, force_refresh: bool = False) -> CompsBundle:
        """Return current Set 19 comps bundle (live or snapshot fallback)."""
        try:
            bundle = await self.comps_store.get(force=force_refresh)
        except AllSourcesUnavailableError:
            raise
        if self.comps_store.using_snapshot:
            sources = self._last_live_sources if self._last_live_sources is not None else bundle.sources
            return bundle.model_copy(update={"using_snapshot": True, "sources": sources})
        return bundle

    async def refresh_all(self, force: bool = True, refresh_static: bool = False) -> CompsBundle:
        """Refresh static catalog (optional) and all comp sources, saving snapshots."""
        if refresh_static:
            await self.get_catalog(force_refresh=True)
        return await self.get_bundle(force_refresh=force)


def create_pipeline(settings: Settings | None = None) -> CompsPipeline:
    """Factory creating a configured CompsPipeline."""
    return CompsPipeline(settings=settings or default_settings)


__all__ = [
    "AllSourcesUnavailableError",
    "CompsBundle",
    "CompsPipeline",
    "TTLStore",
    "create_pipeline",
    "get_all_adapters",
]
