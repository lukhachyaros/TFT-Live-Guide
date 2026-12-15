"""Backend, static asset, adapter, merger, suggestion, and HTTP verification suite."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.adapters import get_all_adapters
from app.adapters.base import AdapterResult, CompSourceAdapter, RawComp
from app.config import Settings
from app.http_client import CaptchaBlockedError, PoliteHttpClient, UpstreamHttpError
from app.logging_config import JsonFormatter
from app.main import create_app
from app.merger import merge_adapter_results
from app.player import build_player_analysis, normalize_region, parse_riot_id
from app.schemas import (
    Champion,
    ChampionSkill,
    Comp,
    CompTraitSummary,
    HealthResponse,
    Item,
    LevelStep,
    SourceStatus,
    SuggestedComp,
    SuggestRequest,
    SuggestResponse,
    Trait,
)
from app.sources import AllSourcesUnavailableError, CompsPipeline
from app.static_data import StaticCatalog, load_static_snapshot
from app.suggest import suggest_comps
from scripts.verify_assets import verify_assets_integrity

ROOT = Path(__file__).resolve().parent.parent


def _build_synthetic_catalog() -> StaticCatalog:
    """Create a minimal Set 19-shaped StaticCatalog for deterministic unit tests."""
    traits = {
        "DA_Arcanist19": Trait(
            id="DA_Arcanist19",
            name="Pháp Sư",
            name_en="Arcanist",
            name_vi="Pháp Sư",
            breakpoints=[2, 4, 6],
            icon_url="/static/assets/traits/DA_Arcanist19.webp",
            description="Bonus AP.",
        ),
        "DA_KDA19": Trait(
            id="DA_KDA19",
            name="K/DA",
            name_en="K/DA",
            name_vi="K/DA",
            breakpoints=[3, 5, 7],
            icon_url="/static/assets/traits/DA_KDA19.webp",
            description="Light hex bonuses.",
        ),
        "DA_Defender19": Trait(
            id="DA_Defender19",
            name="Vệ Binh",
            name_en="Defender",
            name_vi="Vệ Binh",
            breakpoints=[2, 4, 6],
            icon_url="/static/assets/traits/DA_Defender19.webp",
            description="Bonus Armor and MR.",
        ),
        "DA_Duelist19": Trait(
            id="DA_Duelist19",
            name="Song Đấu",
            name_en="Duelist",
            name_vi="Song Đấu",
            breakpoints=[2, 4, 6],
            icon_url="/static/assets/traits/DA_Duelist19.webp",
            description="Attack speed per stack.",
        ),
    }

    def _champ(
        cid: str,
        name_vi: str,
        name_en: str,
        cost: int,
        trait_ids: list[str],
        role: str = "Magic Caster",
        rng: int = 4,
    ) -> Champion:
        return Champion(
            id=cid,
            name=name_vi,
            name_en=name_en,
            name_vi=name_vi,
            cost=cost,
            traits=trait_ids,
            trait_names=[traits[t].name for t in trait_ids],
            icon_url=f"/static/assets/champions/{cid}.webp",
            role=role,
            range=rng,
            skill=ChampionSkill(name=f"{name_en} Skill", desc="Deals damage.", mana_start=0, mana_max=60),
        )

    champions = {
        "DA_19_Ahri": _champ("DA_19_Ahri", "Ahri", "Ahri", 4, ["DA_KDA19", "DA_Arcanist19"]),
        "DA_19_Neeko": _champ("DA_19_Neeko", "Neeko", "Neeko", 3, ["DA_KDA19", "DA_Defender19"], "Magic Tank", 1),
        "DA_19_Lillia": _champ("DA_19_Lillia", "Lillia", "Lillia", 1, ["DA_KDA19", "DA_Defender19"], "Magic Tank", 1),
        "DA_19_Seraphine": _champ("DA_19_Seraphine", "Seraphine", "Seraphine", 2, ["DA_KDA19", "DA_Arcanist19"]),
        "DA_19_Lux": _champ("DA_19_Lux", "Lux", "Lux", 4, ["DA_Arcanist19"]),
        "DA_19_Garen": _champ("DA_19_Garen", "Garen", "Garen", 2, ["DA_Defender19"], "Attack Tank", 1),
        "DA_19_Yasuo": _champ("DA_19_Yasuo", "Yasuo", "Yasuo", 1, ["DA_Duelist19"], "Attack Fighter", 1),
        "DA_19_Vayne": _champ("DA_19_Vayne", "Vayne", "Vayne", 2, ["DA_Duelist19"], "Attack Marksman", 4),
        "DA_19_Irelia": _champ("DA_19_Irelia", "Irelia", "Irelia", 3, ["DA_Duelist19", "DA_Defender19"], "Attack Fighter", 1),
        "DA_19_Tristana": _champ("DA_19_Tristana", "Tristana", "Tristana", 1, ["DA_Duelist19"], "Attack Marksman", 4),
        "DA_19_Zed": _champ("DA_19_Zed", "Zed", "Zed", 4, ["DA_Duelist19"], "Attack Fighter", 1),
        "DA_19_Qiyana": _champ("DA_19_Qiyana", "Qiyana", "Qiyana", 5, ["DA_Duelist19"], "Attack Fighter", 1),
        "DA_19_Kayle": _champ("DA_19_Kayle", "Kayle", "Kayle", 3, ["DA_Arcanist19"], "Magic Marksman", 4),
    }

    items = {
        "DA_Component_BFSword": Item(
            id="DA_Component_BFSword",
            name="Kiếm B.F.",
            name_en="B.F. Sword",
            name_vi="Kiếm B.F.",
            icon_url="/static/assets/items/DA_Component_BFSword.webp",
            category="component",
        ),
        "DA_Component_TearOfTheGoddess": Item(
            id="DA_Component_TearOfTheGoddess",
            name="Nước Mắt Nữ Thần",
            name_en="Tear of the Goddess",
            name_vi="Nước Mắt Nữ Thần",
            icon_url="/static/assets/items/DA_Component_TearOfTheGoddess.webp",
            category="component",
        ),
        "DA_SpearOfShojin": Item(
            id="DA_SpearOfShojin",
            name="Ngọn Giáo Shojin",
            name_en="Spear of Shojin",
            name_vi="Ngọn Giáo Shojin",
            icon_url="/static/assets/items/DA_SpearOfShojin.webp",
            components=["DA_Component_BFSword", "DA_Component_TearOfTheGoddess"],
            category="craftable",
        ),
        "DA_JeweledGauntlet": Item(
            id="DA_JeweledGauntlet",
            name="Găng Bảo Thạch",
            name_en="Jeweled Gauntlet",
            name_vi="Găng Bảo Thạch",
            icon_url="/static/assets/items/DA_JeweledGauntlet.webp",
            category="craftable",
        ),
        "DA_WarmogsArmor": Item(
            id="DA_WarmogsArmor",
            name="Giáp Máu Warmog",
            name_en="Warmog's Armor",
            name_vi="Giáp Máu Warmog",
            icon_url="/static/assets/items/DA_WarmogsArmor.webp",
            category="craftable",
        ),
        "DA_GuinsoosRageblade": Item(
            id="DA_GuinsoosRageblade",
            name="Cuồng Đao Guinsoo",
            name_en="Guinsoo's Rageblade",
            name_vi="Cuồng Đao Guinsoo",
            icon_url="/static/assets/items/DA_GuinsoosRageblade.webp",
            category="craftable",
        ),
    }

    augments = {
        "DA_Augment_JeweledLotus": "Hoa Sen Bảo Thạch",
        "DA_Augment_DuelistCrest": "Ấn Song Đấu",
    }
    return StaticCatalog(champions=champions, traits=traits, items=items, augments=augments)


class SchemaAndConfigTests(unittest.TestCase):
    """Validate Pydantic v2 contracts, settings loading, and structured JSON logs."""

    def test_suggest_request_validation_limits(self) -> None:
        valid = SuggestRequest(champions=["Ahri", "Lulu"], items=["Guinsoo"], augments=[], level=8, min_match_score=25.0)
        self.assertEqual(valid.level, 8)
        self.assertEqual(valid.min_match_score, 25.0)

        with self.assertRaises(ValidationError):
            SuggestRequest(level=99)

        with self.assertRaises(ValidationError):
            SuggestRequest(level=0)

        with self.assertRaises(ValidationError):
            SuggestRequest(champions=[f"Champ{i}" for i in range(29)])

        with self.assertRaises(ValidationError):
            SuggestRequest(min_match_score=101.0)

    def test_domain_models_construct_cleanly(self) -> None:
        champ = Champion(
            id="DA_19_Ahri",
            name="Ahri",
            name_en="Ahri",
            name_vi="Ahri",
            cost=4,
            traits=["DA_KDA19", "DA_Arcanist19"],
            trait_names=["K/DA", "Pháp Sư"],
            icon_url="/static/assets/champions/DA_19_Ahri.webp",
            role="Magic Caster",
            range=4,
            skill=ChampionSkill(name="Orb of Deception", desc="Deals magic damage.", mana_start=0, mana_max=60),
        )
        trait = Trait(
            id="DA_KDA19",
            name="K/DA",
            name_en="K/DA",
            name_vi="K/DA",
            breakpoints=[3, 5, 7, 10],
            icon_url="/static/assets/traits/DA_KDA19.webp",
            description="K/DA champions gain bonus stats.",
        )
        item = Item(
            id="DA_SpearOfShojin",
            name="Ngọn Giáo Shojin",
            name_en="Spear of Shojin",
            name_vi="Ngọn Giáo Shojin",
            icon_url="/static/assets/items/DA_SpearOfShojin.webp",
            components=["DA_Component_BFSword", "DA_Component_TearOfTheGoddess"],
        )
        comp = Comp(
            id="comp-ahri",
            name="K/DA Arcanist",
            tier="S",
            win_rate=16.5,
            top4_rate=56.2,
            avg_placement=3.9,
            pick_rate=1.8,
            champions=[champ.id],
            core_items={champ.id: [item.id]},
            traits=[
                CompTraitSummary(
                    id=trait.id,
                    name=trait.name,
                    count=3,
                    active_breakpoint=3,
                    breakpoints=trait.breakpoints,
                    icon_url=trait.icon_url,
                )
            ],
            augments_suggested=["Jeweled Lotus"],
            early_game="Play 3 K/DA early.",
            early_champions=[champ.id],
            level_up_plan=[LevelStep(level="4", stage="2-1", gold_plan="10+", notes="Standard tempo")],
            positioning={champ.id: 24},
            source="metatft",
            sources_contributing=["metatft"],
            stats_formula="weighted by max(pick_rate, 0.1)",
            fetched_at="2026-12-15T00:00:00Z",
        )
        suggested = SuggestedComp(
            **comp.model_dump(),
            match_score=85.0,
            match_level="high",
            match_breakdown={"champions": 45.0, "traits": 20.0, "level_fit": 15.0, "items_augments_pivot": 5.0},
            reasons=["Đã có 1/1 tướng"],
            owned_champions=[champ.id],
            missing_champions=[],
        )
        resp = SuggestResponse(
            patch="19.1c",
            level=8,
            board_count=1,
            over_level_limit=False,
            active_traits=comp.traits,
            total_candidates=1,
            results=[suggested],
        )
        health = HealthResponse(
            ok=True,
            updated_at="2026-12-15T00:00:00Z",
            cache_ttl_seconds=1800,
            using_snapshot=False,
            assets_verified=True,
            counts={"champions": 94, "traits": 50, "items": 171, "comps": 1},
            sources={"metatft": SourceStatus(name="metatft", url="https://www.metatft.com/comps", ok=True, comps_count=1)},
        )
        self.assertEqual(resp.results[0].match_level, "high")
        self.assertTrue(health.assets_verified)

    def test_settings_from_env_and_json_logging(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "TFT_SET": "19",
                "TFT_PATCH": "19.1c",
                "CACHE_TTL_SECONDS": "900",
                "CORS_ORIGINS": "http://localhost:8000,http://127.0.0.1:8000",
                "REFRESH_TOKEN": "secret-token",
            },
            clear=False,
        ):
            cfg = Settings.from_env()
            self.assertEqual(cfg.tft_set, 19)
            self.assertEqual(cfg.tft_patch, "19.1c")
            self.assertEqual(cfg.cache_ttl_seconds, 900)
            self.assertNotIn("*", cfg.cors_origins)
            self.assertEqual(cfg.refresh_token, "secret-token")

        formatter = JsonFormatter()
        record = logging.LogRecord(
            name="tft.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello world",
            args=(),
            exc_info=None,
        )
        record.source = "metatft"
        formatted = json.loads(formatter.format(record))
        self.assertEqual(formatted["level"], "INFO")
        self.assertEqual(formatted["logger"], "tft.test")
        self.assertEqual(formatted["message"], "hello world")
        self.assertEqual(formatted["source"], "metatft")


class PoliteHttpClientTests(unittest.TestCase):
    """Verify User-Agent, per-host rate limiting, retries, and CAPTCHA refusal."""

    def test_user_agent_and_429_retry_then_success(self) -> None:
        seen_headers: list[str] = []
        attempts = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            seen_headers.append(request.headers.get("User-Agent", ""))
            if attempts == 1:
                return httpx.Response(429, headers={"Retry-After": "0.01"}, json={"retry": True})
            return httpx.Response(200, json={"ok": True})

        async def run_case() -> dict[str, bool]:
            transport = httpx.MockTransport(handler)
            async with PoliteHttpClient(
                user_agent="TFT-Live-Guide-Test/2.0",
                min_interval=0.0,
                max_retries=2,
                backoff_base=0.1,
                transport=transport,
            ) as client:
                return await client.get_json("https://example.test/api/comps")

        data = asyncio.run(run_case())
        self.assertEqual(data, {"ok": True})
        self.assertEqual(attempts, 2)
        self.assertEqual(seen_headers, ["TFT-Live-Guide-Test/2.0", "TFT-Live-Guide-Test/2.0"])

    def test_per_host_rate_limit_enforced(self) -> None:
        timestamps: list[float] = []

        def handler(_: httpx.Request) -> httpx.Response:
            timestamps.append(time.monotonic())
            return httpx.Response(200, text="ok")

        async def run_case() -> None:
            transport = httpx.MockTransport(handler)
            async with PoliteHttpClient(min_interval=0.08, max_retries=0, transport=transport) as client:
                await client.get_text("https://rate.example.test/a")
                await client.get_text("https://rate.example.test/b")

        asyncio.run(run_case())
        self.assertEqual(len(timestamps), 2)
        self.assertGreaterEqual(timestamps[1] - timestamps[0], 0.065)

    def test_captcha_page_raises_without_bypass(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                403,
                headers={"Content-Type": "text/html"},
                text="<html><body><div class='cf-turnstile'>Verify you are human</div></body></html>",
            )

        async def run_case() -> None:
            transport = httpx.MockTransport(handler)
            async with PoliteHttpClient(min_interval=0.0, max_retries=2, transport=transport) as client:
                await client.get_text("https://blocked.example.test/")

        with self.assertRaises(CaptchaBlockedError):
            asyncio.run(run_case())

    def test_404_raises_upstream_http_error(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(404, text="not found")

        async def run_case() -> None:
            transport = httpx.MockTransport(handler)
            async with PoliteHttpClient(min_interval=0.0, max_retries=1, transport=transport) as client:
                await client.get_text("https://missing.example.test/")

        with self.assertRaises(UpstreamHttpError) as ctx:
            asyncio.run(run_case())
        self.assertEqual(ctx.exception.status_code, 404)


class MergerTests(unittest.TestCase):
    """Verify multi-source comp deduplication, weighted aggregation, traits, and sorting."""

    def test_deduplication_weighted_aggregation_and_calibration(self) -> None:
        catalog = _build_synthetic_catalog()
        now = "2026-12-15T10:00:00Z"

        # Source 1 & 2 share 4/5 units (Jaccard 0.67 >= 0.60) and same primary carry Ahri
        comp_metatft = RawComp(
            name="K/DA Arcanist",
            tier="S",
            win_rate=16.0,
            top4_rate=60.0,
            avg_placement=3.80,
            pick_rate=2.0,
            champions=["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia", "DA_19_Seraphine", "DA_19_Lux"],
            core_items={"DA_19_Ahri": ["DA_SpearOfShojin", "DA_JeweledGauntlet"], "DA_19_Neeko": ["DA_WarmogsArmor"]},
            augments_suggested=["Hoa Sen Bảo Thạch"],
            early_game="",
            early_champions=["DA_19_Lillia"],
            level_up_plan=[],
            positioning={"DA_19_Ahri": 24, "DA_19_Neeko": 3},
            patch="19.1c",
            source="metatft",
            fetched_at=now,
        )
        comp_opgg = RawComp(
            name="Ahri K/DA Pháp Sư",
            tier="S",
            win_rate=10.0,
            top4_rate=50.0,
            avg_placement=4.40,
            pick_rate=1.0,
            champions=["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia", "DA_19_Seraphine", "DA_19_Garen"],
            core_items={"DA_19_Ahri": ["DA_SpearOfShojin"]},
            augments_suggested=[],
            early_game="Giữ máu bằng 3 K/DA đầu trận.",
            early_champions=["DA_19_Lillia", "DA_19_Seraphine"],
            level_up_plan=[LevelStep(level="8", stage="4-2", gold_plan="30g", notes="Roll Ahri 2*")],
            positioning={},
            patch="19.1c",
            source="opgg",
            fetched_at=now,
        )
        # Source 3 matches >= 0.50 Jaccard with same primary carry Ahri (4/7 = 0.571 >= 0.50) and is curated only
        comp_tftacademy = RawComp(
            name="Ahri Fast 8",
            tier="S",
            win_rate=None,
            top4_rate=None,
            avg_placement=None,
            pick_rate=None,
            champions=["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia", "DA_19_Lux", "DA_19_Garen", "DA_19_Irelia"],
            core_items={"DA_19_Ahri": ["DA_SpearOfShojin", "DA_JeweledGauntlet"]},
            augments_suggested=["Hoa Sen Bảo Thạch"],
            early_game="Play K/DA + Defender opener.",
            early_champions=["DA_19_Lillia"],
            level_up_plan=[LevelStep(level="8", stage="4-2", gold_plan="Roll 30+", notes="Stabilize board")],
            positioning={"DA_19_Ahri": 27},
            patch="19.1c",
            source="tftacademy",
            fetched_at=now,
        )
        # Distinct Duelist comp from curated source only -> uses tier-calibrated baseline from S/A telemetry
        comp_duelist_curated = RawComp(
            name="Duelist Reroll",
            tier="S",
            win_rate=None,
            top4_rate=None,
            avg_placement=None,
            pick_rate=None,
            champions=["DA_19_Yasuo", "DA_19_Vayne", "DA_19_Irelia", "DA_19_Tristana"],
            core_items={"DA_19_Vayne": ["DA_GuinsoosRageblade"]},
            augments_suggested=["Ấn Song Đấu"],
            early_game="Slow roll at 6.",
            early_champions=["DA_19_Yasuo", "DA_19_Tristana"],
            level_up_plan=[],
            positioning={},
            patch="19.1c",
            source="tftactics",
            fetched_at=now,
        )
        # Higher win-rate distinct comp to verify descending sort
        comp_high_wr = RawComp(
            name="High Cap Flex",
            tier="S+",
            win_rate=18.5,
            top4_rate=64.0,
            avg_placement=3.55,
            pick_rate=1.2,
            champions=["DA_19_Zed", "DA_19_Qiyana", "DA_19_Kayle", "DA_19_Garen"],
            core_items={"DA_19_Qiyana": ["DA_WarmogsArmor"]},
            augments_suggested=[],
            early_game="",
            early_champions=[],
            level_up_plan=[],
            positioning={},
            patch="19.1c",
            source="metatft",
            fetched_at=now,
        )

        results = [
            AdapterResult(
                source_name="metatft",
                source_url="https://www.metatft.com/comps",
                ok=True,
                comps=[comp_metatft, comp_high_wr],
                fetched_at=now,
                latency_ms=120,
            ),
            AdapterResult(
                source_name="opgg",
                source_url="https://op.gg/vi/tft/meta-trends/comps",
                ok=True,
                comps=[comp_opgg],
                fetched_at=now,
                latency_ms=150,
            ),
            AdapterResult(
                source_name="tftacademy",
                source_url="https://tftacademy.com/tierlist/comps",
                ok=True,
                comps=[comp_tftacademy],
                fetched_at=now,
                latency_ms=110,
            ),
            AdapterResult(
                source_name="tftactics",
                source_url="https://tftactics.gg/tierlist/team-comps/",
                ok=True,
                comps=[comp_duelist_curated],
                fetched_at=now,
                latency_ms=130,
            ),
        ]

        merged = merge_adapter_results(results, catalog)
        self.assertEqual(len(merged), 3)

        # Sorted strictly by win_rate descending
        win_rates = [c.win_rate for c in merged]
        self.assertEqual(win_rates, sorted(win_rates, reverse=True))
        self.assertEqual(merged[0].name, "High Cap Flex")

        ahri_comp = next(c for c in merged if "Ahri" in c.name)
        self.assertEqual(set(ahri_comp.sources_contributing), {"metatft", "opgg", "tftacademy"})
        # Weighted average over metatft (pick=2.0, wr=16.0, avg=3.80) and opgg (pick=1.0, wr=10.0, avg=4.40)
        expected_wr = round((2.0 * 16.0 + 1.0 * 10.0) / 3.0, 2)
        expected_avg = round((2.0 * 3.80 + 1.0 * 4.40) / 3.0, 2)
        expected_pick = round((2.0 + 1.0) / 2.0, 2)
        self.assertEqual(ahri_comp.win_rate, expected_wr)
        self.assertEqual(ahri_comp.avg_placement, expected_avg)
        self.assertEqual(ahri_comp.pick_rate, expected_pick)
        self.assertIn("max(pick_rate_i, 0.1)", ahri_comp.stats_formula)
        self.assertTrue(ahri_comp.traits)
        self.assertTrue(any(t.id == "DA_KDA19" and t.active_breakpoint == 3 for t in ahri_comp.traits))

        curated_comp = next(c for c in merged if c.name == "Duelist Reroll")
        self.assertIn("tier-calibrated baseline from Patch 19.1c telemetry", curated_comp.stats_formula)
        self.assertTrue(any(t.id == "DA_Duelist19" and t.active_breakpoint == 4 for t in curated_comp.traits))


class SuggestEngineTests(unittest.TestCase):
    """Verify board matching scores, Vietnamese explanations, filtering, and win-rate sort."""

    def setUp(self) -> None:
        self.catalog = _build_synthetic_catalog()
        self.comp_kda = Comp(
            id="kda-ahri",
            name="K/DA Pháp Sư",
            tier="S",
            win_rate=14.2,
            top4_rate=58.0,
            avg_placement=3.95,
            pick_rate=2.1,
            champions=["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia", "DA_19_Seraphine", "DA_19_Lux"],
            core_items={"DA_19_Ahri": ["DA_SpearOfShojin", "DA_JeweledGauntlet"], "DA_19_Neeko": ["DA_WarmogsArmor"]},
            traits=self.catalog.compute_traits(
                ["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia", "DA_19_Seraphine", "DA_19_Lux"]
            ),
            augments_suggested=["Hoa Sen Bảo Thạch"],
            early_game="Giữ máu với K/DA + Vệ Binh.",
            early_champions=["DA_19_Lillia", "DA_19_Seraphine"],
            level_up_plan=[LevelStep(level="8", stage="4-2", gold_plan="30+", notes="Roll Ahri 2*")],
            positioning={"DA_19_Ahri": 24, "DA_19_Neeko": 3},
            source="metatft",
            sources_contributing=["metatft"],
            stats_formula="weighted",
            fetched_at="2026-12-15T10:00:00Z",
        )
        self.comp_duelist = Comp(
            id="duelist-reroll",
            name="Song Đấu Reroll",
            tier="S+",
            win_rate=16.8,
            top4_rate=61.5,
            avg_placement=3.72,
            pick_rate=1.9,
            champions=["DA_19_Yasuo", "DA_19_Vayne", "DA_19_Irelia", "DA_19_Tristana"],
            core_items={"DA_19_Vayne": ["DA_GuinsoosRageblade"]},
            traits=self.catalog.compute_traits(
                ["DA_19_Yasuo", "DA_19_Vayne", "DA_19_Irelia", "DA_19_Tristana"]
            ),
            augments_suggested=["Ấn Song Đấu"],
            early_game="Roll ở cấp 6.",
            early_champions=["DA_19_Yasuo", "DA_19_Tristana"],
            level_up_plan=[LevelStep(level="6", stage="3-2", gold_plan="50g", notes="Slow roll")],
            positioning={"DA_19_Vayne": 27, "DA_19_Irelia": 2},
            source="opgg",
            sources_contributing=["opgg"],
            stats_formula="weighted",
            fetched_at="2026-12-15T10:00:00Z",
        )

    def test_core_carry_traits_level_items_and_vietnamese_reasons(self) -> None:
        req = SuggestRequest(
            champions=["Ahri", "Neeko", "Lillia"],
            items=["Spear of Shojin", "Warmog's Armor"],
            augments=["Hoa Sen Bảo Thạch"],
            level=8,
            min_match_score=0.0,
        )
        resp = suggest_comps(req, [self.comp_kda, self.comp_duelist], self.catalog)

        self.assertEqual(resp.board_count, 3)
        self.assertFalse(resp.over_level_limit)
        self.assertEqual(resp.total_candidates, 2)

        # Returned results MUST be sorted by win_rate descending even if K/DA has higher match_score
        self.assertEqual([r.id for r in resp.results], ["duelist-reroll", "kda-ahri"])

        kda_res = next(r for r in resp.results if r.id == "kda-ahri")
        duelist_res = next(r for r in resp.results if r.id == "duelist-reroll")

        self.assertGreater(kda_res.match_score, duelist_res.match_score)
        self.assertEqual(kda_res.match_level, "high")
        self.assertEqual(duelist_res.match_level, "none")
        self.assertEqual(set(kda_res.owned_champions), {"DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia"})
        self.assertEqual(set(kda_res.missing_champions), {"DA_19_Seraphine", "DA_19_Lux"})

        joined_reasons = " | ".join(kda_res.reasons)
        self.assertIn("3/5 tướng", joined_reasons)
        self.assertIn("2 chủ lực cốt lõi", joined_reasons)
        self.assertIn("K/DA", joined_reasons)
        self.assertIn("Shojin", joined_reasons)
        self.assertIn("Phù hợp cấp 8", joined_reasons)

    def test_missing_champions_prioritize_core_carries_and_min_score_filters(self) -> None:
        # Own only Lillia (non-core); missing core carries Ahri & Neeko must come before Seraphine & Lux
        req = SuggestRequest(
            champions=["Lillia", "Seraphine", "Yasuo", "Garen"],
            items=[],
            augments=[],
            level=3,
            min_match_score=25.0,
        )
        resp = suggest_comps(req, [self.comp_kda, self.comp_duelist], self.catalog)

        self.assertTrue(resp.over_level_limit)
        self.assertEqual(resp.board_count, 4)
        self.assertTrue(all(r.match_score >= 25.0 for r in resp.results))

        # Check core-first missing champion ordering at min_match_score=0
        full_resp = suggest_comps(
            SuggestRequest(champions=["Lillia"], level=8, min_match_score=0.0),
            [self.comp_kda],
            self.catalog,
        )
        kda_only = full_resp.results[0]
        # Ahri and Neeko are in core_items, Lux and Seraphine are not
        self.assertEqual(kda_only.missing_champions[:2], ["DA_19_Ahri", "DA_19_Neeko"])

    def test_level_odds_favor_reroll_at_level_6_and_fast8_at_level_8(self) -> None:
        low_lvl = suggest_comps(
            SuggestRequest(champions=["Yasuo"], level=6, min_match_score=0.0),
            [self.comp_duelist],
            self.catalog,
        ).results[0]
        high_lvl = suggest_comps(
            SuggestRequest(champions=["Yasuo"], level=9, min_match_score=0.0),
            [self.comp_duelist],
            self.catalog,
        ).results[0]
        self.assertGreater(low_lvl.match_breakdown["level_fit"], high_lvl.match_breakdown["level_fit"])


class StaticCatalogAndAssetTests(unittest.TestCase):
    """Validate Set 19 static catalog counts, unaccented resolution, and local WebP integrity."""

    def test_static_snapshot_counts_disambiguation_and_zero_external_urls(self) -> None:
        snap_path = ROOT / "data" / "snapshots" / "static_set19.json"
        self.assertTrue(snap_path.is_file(), f"Missing static snapshot at {snap_path}")
        catalog = load_static_snapshot(snap_path)

        self.assertEqual(len(catalog.champions), 94)
        self.assertEqual(len(catalog.traits), 50)
        self.assertGreaterEqual(len(catalog.items), 171)
        self.assertGreater(len(catalog.augments), 300)

        # Disambiguated variants and unaccented Vietnamese resolution
        self.assertEqual(catalog.resolve_champion("Akali (K/DA)").id, "DA_AkaliKDA19")
        self.assertEqual(catalog.resolve_champion("Akali (True Damage)").id, "DA_Akali_TrueDamage19")
        self.assertEqual(catalog.resolve_champion("ngo khong").id, "DA_Wukong19")
        self.assertEqual(catalog.resolve_trait("bien dao").id, "DA_Choreographer19")
        self.assertIsNotNone(catalog.resolve_item("ngon giao shojin"))

        for group in (catalog.champions.values(), catalog.traits.values(), catalog.items.values()):
            for entity in group:
                self.assertFalse(
                    entity.icon_url.startswith(("http://", "https://")),
                    f"External icon_url found on {entity.id}: {entity.icon_url}",
                )
                self.assertTrue(entity.icon_url.startswith("/static/assets/"))
                self.assertTrue(entity.icon_url.endswith(".webp"))

        ok, errors = verify_assets_integrity(catalog)
        self.assertTrue(ok, f"verify_assets_integrity errors: {errors}")

        # Also validate every champion & core_items reference in persisted comps snapshots
        for comps_file in (ROOT / "data" / "snapshots" / "comps_set19.json", ROOT / "data" / "comps.json"):
            self.assertTrue(comps_file.is_file(), f"Missing comps snapshot {comps_file}")
            payload = json.loads(comps_file.read_text(encoding="utf-8"))
            comps = payload.get("comps") or []
            self.assertGreater(len(comps), 0, f"Empty comps in {comps_file}")
            ok_comps, comp_errors = verify_assets_integrity(catalog, comps=comps)
            self.assertTrue(ok_comps, f"Asset integrity error against {comps_file.name}: {comp_errors}")

    def test_verify_assets_cli_passes(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "verify_assets.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"verify_assets.py failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("94 champions, 50 traits", proc.stdout)


class LiveAdaptersIntegrationTests(unittest.TestCase):
    """Verify all 4 live Set 19 (19.1c) adapters and multi-source merge."""

    def test_all_four_adapters_return_set19_19_1c_and_merge_cleanly(self) -> None:
        catalog = load_static_snapshot(ROOT / "data" / "snapshots" / "static_set19.json")
        adapters = get_all_adapters()
        self.assertEqual({a.name for a in adapters}, {"metatft", "opgg", "tftacademy", "tftactics"})

        async def fetch_all() -> list[AdapterResult]:
            async with PoliteHttpClient(min_interval=0.5, timeout=20.0, max_retries=2) as client:
                return await asyncio.gather(*(adapter.fetch(client, catalog) for adapter in adapters))

        results = asyncio.run(fetch_all())
        for res in results:
            self.assertTrue(res.ok, f"Adapter {res.source_name} failed: {res.error}")
            self.assertGreater(len(res.comps), 0, f"Adapter {res.source_name} returned 0 comps")
            for comp in res.comps:
                self.assertTrue(comp.patch.startswith("19.1"), f"Unexpected patch {comp.patch!r} from {res.source_name}")
                self.assertGreater(len(comp.champions), 0)
                for cid in comp.champions:
                    self.assertIn(cid, catalog.champions)
                for cid, items in comp.core_items.items():
                    self.assertIn(cid, catalog.champions)
                    for iid in items:
                        self.assertIn(iid, catalog.items)

        merged = merge_adapter_results(results, catalog)
        self.assertGreaterEqual(len(merged), 20)
        win_rates = [c.win_rate for c in merged]
        self.assertEqual(win_rates, sorted(win_rates, reverse=True))
        for comp in merged:
            self.assertTrue(comp.traits)
            self.assertTrue(comp.stats_formula)
            for tr in comp.traits:
                self.assertFalse(tr.icon_url.startswith(("http://", "https://")))


class _StubAdapter(CompSourceAdapter):
    """Deterministic in-memory CompSourceAdapter used to test pipeline degradation."""

    def __init__(
        self,
        name: str,
        *,
        comps: list[RawComp] | None = None,
        ok: bool = True,
        raise_exc: Exception | None = None,
    ) -> None:
        self.name = name
        self.source_url = f"https://{name}.example.test/comps"
        self._comps = comps or []
        self._ok = ok
        self._raise_exc = raise_exc

    async def fetch(self, client: PoliteHttpClient, catalog: StaticCatalog) -> AdapterResult:
        if self._raise_exc is not None:
            raise self._raise_exc
        return AdapterResult(
            source_name=self.name,
            source_url=self.source_url,
            ok=self._ok,
            comps=list(self._comps),
            patch="19.1c",
            fetched_at="2026-12-15T12:00:00Z",
            latency_ms=15,
            error=None if self._ok else f"{self.name} unavailable",
        )


def _sample_raw_comp(source: str, name: str, win_rate: float, champs: list[str], carry: str, item: str) -> RawComp:
    return RawComp(
        name=name,
        tier="S",
        win_rate=win_rate,
        top4_rate=55.0,
        avg_placement=4.0,
        pick_rate=1.5,
        champions=champs,
        core_items={carry: [item]},
        augments_suggested=["Hoa Sen Bảo Thạch"],
        early_game="Play core early traits.",
        early_champions=champs[:2],
        level_up_plan=[LevelStep(level="8", stage="4-2", gold_plan="30g", notes="Roll carry")],
        positioning={carry: 24},
        patch="19.1c",
        source=source,
        fetched_at="2026-12-15T12:00:00Z",
    )


class GracefulDegradationAndSnapshotTests(unittest.TestCase):
    """Verify pipeline survival when 1, 2, or all 4 adapters fail and offline cold-start fallback."""

    def _temp_settings(self, tmpdir: Path) -> Settings:
        snap_dir = tmpdir / "snapshots"
        data_dir = tmpdir / "data"
        snap_dir.mkdir(parents=True, exist_ok=True)
        data_dir.mkdir(parents=True, exist_ok=True)
        return Settings(
            snapshot_dir=snap_dir,
            data_dir=data_dir,
            comps_file=data_dir / "comps.json",
            web_dir=ROOT / "web",
            cache_ttl_seconds=1800,
            static_ttl_seconds=21600,
            source_timeout_seconds=5.0,
            rate_limit_seconds=0.0,
        )

    def test_one_and_two_adapters_down_surviving_sources_merge(self) -> None:
        catalog = _build_synthetic_catalog()

        async def cat_loader(_: bool = False) -> StaticCatalog:
            return catalog

        c1 = _sample_raw_comp(
            "metatft", "K/DA Ahri", 15.2, ["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia"], "DA_19_Ahri", "DA_SpearOfShojin"
        )
        c2 = _sample_raw_comp(
            "opgg", "Duelist Carry", 13.8, ["DA_19_Yasuo", "DA_19_Vayne", "DA_19_Irelia"], "DA_19_Vayne", "DA_GuinsoosRageblade"
        )
        c3 = _sample_raw_comp(
            "tftacademy", "Flex Zed", 12.1, ["DA_19_Zed", "DA_19_Qiyana", "DA_19_Garen"], "DA_19_Qiyana", "DA_WarmogsArmor"
        )

        with tempfile.TemporaryDirectory() as td:
            cfg = self._temp_settings(Path(td))
            # 1 of 4 fails
            pipeline_1_down = CompsPipeline(
                cfg,
                adapters=[
                    _StubAdapter("metatft", comps=[c1]),
                    _StubAdapter("opgg", comps=[c2]),
                    _StubAdapter("tftacademy", comps=[c3]),
                    _StubAdapter("tftactics", raise_exc=RuntimeError("503 upstream")),
                ],
                catalog_loader=cat_loader,
            )
            bundle1 = asyncio.run(pipeline_1_down.get_bundle())
            self.assertFalse(bundle1.using_snapshot)
            self.assertFalse(bundle1.sources["tftactics"].ok)
            self.assertTrue(bundle1.sources["metatft"].ok)
            self.assertEqual(len(bundle1.comps), 3)
            self.assertEqual([c.win_rate for c in bundle1.comps], sorted([c.win_rate for c in bundle1.comps], reverse=True))

            # 2 of 4 fail
            pipeline_2_down = CompsPipeline(
                cfg,
                adapters=[
                    _StubAdapter("metatft", comps=[c1]),
                    _StubAdapter("opgg", ok=False),
                    _StubAdapter("tftacademy", comps=[c3]),
                    _StubAdapter("tftactics", raise_exc=RuntimeError("timeout")),
                ],
                catalog_loader=cat_loader,
            )
            bundle2 = asyncio.run(pipeline_2_down.get_bundle(force_refresh=True))
            self.assertFalse(bundle2.using_snapshot)
            self.assertEqual(sum(1 for s in bundle2.sources.values() if s.ok), 2)
            self.assertEqual(sum(1 for s in bundle2.sources.values() if not s.ok), 2)
            self.assertEqual(len(bundle2.comps), 2)

    def test_all_four_adapters_down_loads_comps_set19_snapshot_cleanly(self) -> None:
        real_catalog = load_static_snapshot(ROOT / "data" / "snapshots" / "static_set19.json")
        real_snap = ROOT / "data" / "snapshots" / "comps_set19.json"
        self.assertTrue(real_snap.is_file())

        async def cat_loader(_: bool = False) -> StaticCatalog:
            return real_catalog

        with tempfile.TemporaryDirectory() as td:
            cfg = self._temp_settings(Path(td))
            shutil.copy2(real_snap, cfg.snapshot_dir / "comps_set19.json")

            failing_adapters = [
                _StubAdapter("metatft", raise_exc=RuntimeError("down")),
                _StubAdapter("opgg", raise_exc=RuntimeError("down")),
                _StubAdapter("tftacademy", ok=False),
                _StubAdapter("tftactics", ok=False),
            ]
            pipeline = CompsPipeline(cfg, adapters=failing_adapters, catalog_loader=cat_loader)
            bundle = asyncio.run(pipeline.get_bundle())
            self.assertTrue(bundle.using_snapshot)
            self.assertGreater(len(bundle.comps), 0)
            self.assertEqual(len(bundle.sources), 4)
            self.assertTrue(all(not st.ok for st in bundle.sources.values()))

            # Without any snapshot on disk, 0 surviving sources raises AllSourcesUnavailableError
            cfg_empty = self._temp_settings(Path(td) / "empty")
            pipeline_empty = CompsPipeline(cfg_empty, adapters=failing_adapters, catalog_loader=cat_loader)
            with self.assertRaises(AllSourcesUnavailableError):
                asyncio.run(pipeline_empty.get_bundle())


class FastAPITestClientTests(unittest.TestCase):
    """Verify all FastAPI endpoints, static mounts, validation, and refresh auth via TestClient."""

    def test_all_endpoints_and_validation(self) -> None:
        app = create_app()
        with TestClient(app) as client:
            health_resp = client.get("/api/health")
            self.assertEqual(health_resp.status_code, 200)
            health = health_resp.json()
            self.assertTrue(health["ok"])
            self.assertEqual(health["set"], 19)
            self.assertEqual(health["set_name"], "Prismatic Tour")
            self.assertEqual(health["patch"], "19.1c")
            self.assertTrue(health["assets_verified"])
            self.assertEqual(health["counts"]["champions"], 94)
            self.assertEqual(health["counts"]["traits"], 50)
            self.assertGreaterEqual(health["counts"]["items"], 171)
            self.assertGreater(health["counts"]["comps"], 0)
            self.assertEqual(set(health["sources"].keys()), {"metatft", "opgg", "tftacademy", "tftactics"})

            champs = client.get("/api/champions").json()
            self.assertEqual(len(champs), 94)
            wukong = client.get("/api/champions", params={"q": "ngo khong"}).json()
            self.assertTrue(any(c["id"] == "DA_Wukong19" for c in wukong))
            filtered_trait = client.get("/api/champions", params={"trait": "bien dao", "cost": 2}).json()
            self.assertTrue(all(c["cost"] == 2 and "DA_Choreographer19" in c["traits"] for c in filtered_trait))

            traits = client.get("/api/traits").json()
            self.assertEqual(len(traits), 50)

            items = client.get("/api/items").json()
            self.assertGreaterEqual(len(items), 171)

            augments = client.get("/api/augments").json()
            self.assertGreater(len(augments), 300)

            comps = client.get("/api/comps").json()
            self.assertGreater(len(comps), 0)
            win_rates = [c["win_rate"] for c in comps]
            self.assertEqual(win_rates, sorted(win_rates, reverse=True))

            # Suggest with real Set 19 champions from top comp
            sample_comp = comps[0]
            seed_champs = sample_comp["champions"][:3]
            seed_items: list[str] = []
            for item_list in (sample_comp.get("core_items") or {}).values():
                seed_items.extend(item_list[:2])
                if len(seed_items) >= 2:
                    break

            suggest_ok = client.post(
                "/api/suggest",
                json={"champions": seed_champs, "items": seed_items, "augments": [], "level": 8, "min_match_score": 0.0},
            )
            self.assertEqual(suggest_ok.status_code, 200)
            suggest_data = suggest_ok.json()
            self.assertEqual(suggest_data["patch"], "19.1c")
            self.assertEqual(suggest_data["board_count"], len(seed_champs))
            self.assertFalse(suggest_data["over_level_limit"])
            res_win_rates = [r["win_rate"] for r in suggest_data["results"]]
            self.assertEqual(res_win_rates, sorted(res_win_rates, reverse=True))

            seeded_res = next(r for r in suggest_data["results"] if r["id"] == sample_comp["id"])
            self.assertGreater(seeded_res["match_score"], 0.0)
            self.assertTrue(seeded_res["reasons"])
            self.assertEqual(set(seeded_res["owned_champions"]), set(seed_champs))
            self.assertEqual(
                set(seeded_res["missing_champions"]),
                set(sample_comp["champions"]) - set(seed_champs),
            )

            empty_suggest = client.post(
                "/api/suggest",
                json={"champions": [], "items": [], "augments": [], "level": 8, "min_match_score": 0.0},
            ).json()
            empty_seeded = next(r for r in empty_suggest["results"] if r["id"] == sample_comp["id"])
            self.assertGreater(seeded_res["match_score"], empty_seeded["match_score"])

            filtered_suggest = client.post(
                "/api/suggest",
                json={"champions": seed_champs, "items": seed_items, "level": 8, "min_match_score": 99.9},
            ).json()
            self.assertTrue(all(r["match_score"] >= 99.9 for r in filtered_suggest["results"]))
            self.assertLess(len(filtered_suggest["results"]), filtered_suggest["total_candidates"])

            # Validation errors -> 422
            bad_level = client.post("/api/suggest", json={"champions": [], "level": 99})
            self.assertEqual(bad_level.status_code, 422)

            too_many_champs = client.post(
                "/api/suggest",
                json={"champions": [champs[0]["id"]] * 29, "level": 8},
            )
            self.assertEqual(too_many_champs.status_code, 422)

            # HTML & static asset endpoints
            root_html = client.get("/")
            self.assertEqual(root_html.status_code, 200)
            self.assertIn("text/html", root_html.headers.get("content-type", ""))

            guide_html = client.get("/tft-live-guide.html")
            self.assertEqual(guide_html.status_code, 200)
            self.assertIn("text/html", guide_html.headers.get("content-type", ""))

            for asset_url in (champs[0]["icon_url"], traits[0]["icon_url"], items[0]["icon_url"]):
                asset_resp = client.get(asset_url)
                self.assertEqual(asset_resp.status_code, 200, f"Failed serving {asset_url}")
                self.assertTrue(asset_resp.content.startswith(b"RIFF"), f"Not WebP payload at {asset_url}")

    def test_refresh_token_auth_enforced(self) -> None:
        catalog = _build_synthetic_catalog()

        async def cat_loader(_: bool = False) -> StaticCatalog:
            return catalog

        c1 = _sample_raw_comp(
            "metatft", "K/DA Ahri", 15.2, ["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia"], "DA_19_Ahri", "DA_SpearOfShojin"
        )
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cfg = Settings(
                snapshot_dir=td_path / "snapshots",
                data_dir=td_path / "data",
                comps_file=td_path / "data" / "comps.json",
                web_dir=ROOT / "web",
                refresh_token="verify-secret-123",
                rate_limit_seconds=0.0,
            )
            with mock.patch.dict(os.environ, {"REFRESH_TOKEN": "verify-secret-123"}, clear=False):
                app = create_app(cfg)
                app.state.pipeline._explicit_adapters = [_StubAdapter("metatft", comps=[c1])]
                app.state.pipeline._catalog_loader = cat_loader
                with TestClient(app) as client:
                    unauth = client.post("/api/refresh")
                    self.assertEqual(unauth.status_code, 401)
                    wrong = client.post("/api/refresh", headers={"X-Refresh-Token": "wrong"})
                    self.assertEqual(wrong.status_code, 401)
                    ok = client.post("/api/refresh", headers={"X-Refresh-Token": "verify-secret-123"})
                    self.assertEqual(ok.status_code, 200)
                    self.assertEqual(ok.json()["counts"]["comps"], 1)


class LiveUvicornHttpTests(unittest.TestCase):
    """Boot a real uvicorn server on an ephemeral localhost port and verify all live HTTP routes."""

    @staticmethod
    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def test_live_uvicorn_all_routes(self) -> None:
        port = self._free_port()
        base_url = f"http://127.0.0.1:{port}"
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            snap_dir = td_path / "snapshots"
            data_dir = td_path / "data"
            snap_dir.mkdir(parents=True, exist_ok=True)
            data_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "data" / "snapshots" / "static_set19.json", snap_dir / "static_set19.json")
            shutil.copy2(ROOT / "data" / "snapshots" / "comps_set19.json", snap_dir / "comps_set19.json")
            shutil.copy2(ROOT / "data" / "comps.json", data_dir / "comps.json")

            env = os.environ.copy()
            env["REFRESH_TOKEN"] = "uvicorn-live-token"
            env["SNAPSHOT_DIR"] = str(snap_dir)
            env["DATA_DIR"] = str(data_dir)
            env["COMPS_FILE"] = str(data_dir / "comps.json")
            env["WEB_DIR"] = str(ROOT / "web")

            log_path = td_path / "uvicorn.log"
            with log_path.open("w", encoding="utf-8") as log_file:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                    cwd=str(ROOT),
                    env=env,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                try:
                    with httpx.Client(base_url=base_url, timeout=60.0) as client:
                        deadline = time.monotonic() + 20.0
                        health_resp: httpx.Response | None = None
                        while time.monotonic() < deadline:
                            if proc.poll() is not None:
                                log_text = log_path.read_text(encoding="utf-8", errors="replace")
                                self.fail(f"uvicorn exited early ({proc.returncode}):\n{log_text}")
                            try:
                                r = client.get("/api/health")
                                if r.status_code == 200:
                                    health_resp = r
                                    break
                            except httpx.HTTPError:
                                pass
                            time.sleep(0.25)

                        self.assertIsNotNone(health_resp, "uvicorn failed to respond on /api/health within 20s")
                        assert health_resp is not None
                        health = health_resp.json()
                        self.assertTrue(health["ok"])
                        self.assertEqual(health["patch"], "19.1c")
                        self.assertTrue(health["assets_verified"])

                        champs = client.get("/api/champions")
                        traits = client.get("/api/traits")
                        items = client.get("/api/items")
                        comps = client.get("/api/comps")
                        self.assertEqual(champs.status_code, 200)
                        self.assertEqual(traits.status_code, 200)
                        self.assertEqual(items.status_code, 200)
                        self.assertEqual(comps.status_code, 200)
                        self.assertEqual(len(champs.json()), 94)
                        self.assertEqual(len(traits.json()), 50)
                        self.assertGreaterEqual(len(items.json()), 171)

                        comps_data = comps.json()
                        self.assertGreater(len(comps_data), 0)
                        suggest = client.post(
                            "/api/suggest",
                            json={"champions": comps_data[0]["champions"][:2], "level": 8, "min_match_score": 0.0},
                        )
                        self.assertEqual(suggest.status_code, 200)
                        self.assertGreater(len(suggest.json()["results"]), 0)

                        bad_suggest = client.post("/api/suggest", json={"level": 99})
                        self.assertEqual(bad_suggest.status_code, 422)

                        refresh_denied = client.post("/api/refresh")
                        self.assertEqual(refresh_denied.status_code, 401)
                        refresh_ok = client.post("/api/refresh", headers={"X-Refresh-Token": "uvicorn-live-token"})
                        self.assertEqual(refresh_ok.status_code, 200)
                        self.assertTrue(refresh_ok.json()["ok"])

                        self.assertEqual(client.get("/").status_code, 200)
                        self.assertEqual(client.get("/tft-live-guide.html").status_code, 200)
                        asset = client.get(champs.json()[0]["icon_url"])
                        self.assertEqual(asset.status_code, 200)
                        self.assertTrue(asset.content.startswith(b"RIFF"))
                finally:
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                            check=False,
                            capture_output=True,
                        )
                    else:
                        proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)


class StaticCodeHygieneTests(unittest.TestCase):
    """Ensure zero TODO, FIXME, placeholder, NotImplementedError, or mock comp fixtures in app/scripts/web."""

    def test_zero_forbidden_tokens_or_mock_fixtures(self) -> None:
        forbidden_re = re.compile(r"\b(?:TODO|FIXME|NotImplementedError)\b")
        mock_re = re.compile(r"\b(?:mock_comps|MOCK_COMPS|dummy_comp|fake_comp)\b", re.IGNORECASE)
        cdragon_set18_re = re.compile(r"raw\.communitydragon\.org/latest/cdragon/tft", re.IGNORECASE)

        violations: list[str] = []
        for folder in ("app", "scripts", "web"):
            for path in sorted((ROOT / folder).rglob("*")):
                if not path.is_file() or path.suffix.lower() not in (".py", ".js", ".html", ".css"):
                    continue
                rel = path.relative_to(ROOT).as_posix()
                for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    if forbidden_re.search(line):
                        violations.append(f"{rel}:{lineno}: forbidden token in {line.strip()!r}")
                    if mock_re.search(line):
                        violations.append(f"{rel}:{lineno}: mock comp fixture in {line.strip()!r}")
                    if cdragon_set18_re.search(line):
                        violations.append(f"{rel}:{lineno}: Set 18 CommunityDragon URL in {line.strip()!r}")
                    if "placeholder" in line.lower():
                        # Allow standard HTML input placeholder="..." attributes and CSS ::placeholder rules in web/
                        is_web_attr = rel.startswith("web/") and (
                            'placeholder="' in line or "::placeholder" in line
                        )
                        if not is_web_attr:
                            violations.append(f"{rel}:{lineno}: 'placeholder' found in {line.strip()!r}")

        self.assertEqual(violations, [], "Static hygiene violations:\n" + "\n".join(violations))


class PlayerProfileAndCoachTests(unittest.TestCase):
    """Verify Riot#ID validation, live baokho#2811 lookup, and multi-match coaching analysis."""

    def test_parse_riot_id_and_region_validation(self) -> None:
        self.assertEqual(parse_riot_id("  baokho#2811 "), ("baokho", "2811"))
        self.assertEqual(parse_riot_id("toi se tro lai#2311"), ("toi se tro lai", "2311"))
        self.assertEqual(normalize_region("VN"), "vn")
        self.assertEqual(normalize_region("auto"), "auto")

        for bad in ("baokho", "#2811", "baokho#", "a#b#c", "baokho#28 11"):
            with self.assertRaises(ValueError):
                parse_riot_id(bad)

        with self.assertRaises(ValueError):
            normalize_region("invalid-region")

    def test_live_api_player_baokho_2811_and_422_validation(self) -> None:
        cfg = Settings.from_env()
        app = create_app(cfg)
        with TestClient(app) as client:
            bad = client.get("/api/player", params={"riot_id": "baokho", "region": "vn"})
            self.assertEqual(bad.status_code, 422)

            resp = client.get("/api/player", params={"riot_id": "baokho#2811", "region": "vn"})
            self.assertEqual(resp.status_code, 200, resp.text)
            payload = resp.json()
            self.assertEqual(payload["riot_id"], "baokho#2811")
            self.assertEqual(payload["game_name"], "baokho")
            self.assertEqual(payload["tag_line"], "2811")
            self.assertEqual(payload["region"], "vn")
            self.assertTrue(payload["sources_used"])
            self.assertGreaterEqual(len(payload["coaching_tips"]), 3)
            self.assertGreaterEqual(len(payload["recommended_comps"]), 1)
            self.assertNotIn("http://", resp.text)
            self.assertNotIn("https://", resp.text)

    def test_build_player_analysis_multi_match_coach_and_recommendations(self) -> None:
        catalog = _build_synthetic_catalog()
        comp_kda = Comp(
            id="kda-ahri",
            name="K/DA Pháp Sư",
            tier="S",
            win_rate=15.5,
            top4_rate=60.0,
            avg_placement=3.85,
            pick_rate=2.4,
            champions=["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia", "DA_19_Seraphine", "DA_19_Lux"],
            core_items={"DA_19_Ahri": ["DA_SpearOfShojin", "DA_JeweledGauntlet"], "DA_19_Neeko": ["DA_WarmogsArmor"]},
            traits=catalog.compute_traits(["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia", "DA_19_Seraphine", "DA_19_Lux"]),
            augments_suggested=["Hoa Sen Bảo Thạch"],
            early_game="Giữ máu K/DA.",
            early_champions=["DA_19_Lillia"],
            level_up_plan=[],
            positioning={"DA_19_Ahri": 24, "DA_19_Neeko": 3},
            source="metatft",
            sources_contributing=["metatft"],
            stats_formula="weighted",
            fetched_at="2026-12-15T10:00:00Z",
        )
        comp_duelist = Comp(
            id="duelist-vayne",
            name="Song Đấu Vayne",
            tier="S+",
            win_rate=17.2,
            top4_rate=62.5,
            avg_placement=3.65,
            pick_rate=2.1,
            champions=["DA_19_Yasuo", "DA_19_Vayne", "DA_19_Irelia", "DA_19_Tristana"],
            core_items={"DA_19_Vayne": ["DA_GuinsoosRageblade"]},
            traits=catalog.compute_traits(["DA_19_Yasuo", "DA_19_Vayne", "DA_19_Irelia", "DA_19_Tristana"]),
            augments_suggested=[],
            early_game="Slow roll.",
            early_champions=[],
            level_up_plan=[],
            positioning={},
            source="metatft",
            sources_contributing=["metatft"],
            stats_formula="weighted",
            fetched_at="2026-12-15T10:00:00Z",
        )
        raw_bundle = {
            "riot_id": "TestCoach#VN",
            "game_name": "TestCoach",
            "tag_line": "VN",
            "region": "vn",
            "summoner_level": 80,
            "profile_icon_id": 29,
            "updated_at": "2026-12-15T15:00:00Z",
            "sources_used": ["opgg", "metatft"],
            "ranks": [
                {
                    "queue_type": "RANKED_TFT",
                    "queue_label": "Xếp hạng Đơn/Đôi",
                    "tier": "DIAMOND",
                    "division": "II",
                    "lp": 54,
                    "games": 40,
                    "top4_count": 19,
                    "win_count": 3,
                    "win_rate": 7.5,
                    "top4_rate": 47.5,
                    "avg_placement": 4.45,
                }
            ],
            "previous_seasons": [],
            "season_summary": {
                "games": 40,
                "placements": [3, 5, 5, 6, 5, 5, 6, 5],
            },
            "matches": [
                {
                    "id": "VN2_1",
                    "played_at": "2026-12-15T14:00:00Z",
                    "placement": 7,
                    "level": 7,
                    "last_round": 29,
                    "gold_left": 34,
                    "damage_dealt": 50,
                    "duration_seconds": 1700,
                    "queue_name": "Xếp hạng",
                    "patch": "19.1c",
                    "units": [
                        {"key": "DA_19_Ahri", "name": "Ahri", "cost": 4, "star": 2, "items": ["DA_SpearOfShojin", "DA_JeweledGauntlet"]},
                        {"key": "DA_19_Neeko", "name": "Neeko", "cost": 3, "star": 2, "items": ["DA_WarmogsArmor"]},
                        {"key": "DA_19_Lillia", "name": "Lillia", "cost": 1, "star": 2, "items": []},
                    ],
                    "traits": [],
                    "augments": [],
                },
                {
                    "id": "VN2_2",
                    "played_at": "2026-12-15T13:00:00Z",
                    "placement": 8,
                    "level": 7,
                    "last_round": 26,
                    "gold_left": 28,
                    "damage_dealt": 40,
                    "duration_seconds": 1500,
                    "queue_name": "Xếp hạng",
                    "patch": "19.1c",
                    "units": [
                        {"key": "DA_19_Ahri", "name": "Ahri", "cost": 4, "star": 1, "items": ["DA_WarmogsArmor"]},
                        {"key": "DA_19_Lux", "name": "Lux", "cost": 3, "star": 2, "items": []},
                        {"key": "DA_19_Seraphine", "name": "Seraphine", "cost": 2, "star": 2, "items": []},
                    ],
                    "traits": [],
                    "augments": [],
                },
                {
                    "id": "VN2_3",
                    "played_at": "2026-12-15T12:00:00Z",
                    "placement": 2,
                    "level": 8,
                    "last_round": 35,
                    "gold_left": 2,
                    "damage_dealt": 120,
                    "duration_seconds": 2100,
                    "queue_name": "Xếp hạng",
                    "patch": "19.1c",
                    "units": [
                        {"key": "DA_19_Ahri", "name": "Ahri", "cost": 4, "star": 2, "items": ["DA_SpearOfShojin"]},
                        {"key": "DA_19_Neeko", "name": "Neeko", "cost": 3, "star": 2, "items": ["DA_WarmogsArmor"]},
                        {"key": "DA_19_Lillia", "name": "Lillia", "cost": 1, "star": 2, "items": []},
                        {"key": "DA_19_Seraphine", "name": "Seraphine", "cost": 2, "star": 2, "items": []},
                        {"key": "DA_19_Lux", "name": "Lux", "cost": 3, "star": 2, "items": []},
                    ],
                    "traits": [],
                    "augments": [],
                },
            ],
        }
        analysis = asyncio.run(build_player_analysis(raw_bundle, [comp_kda, comp_duelist], catalog))
        self.assertEqual(len(analysis.playstyle_metrics), 5)
        for metric in analysis.playstyle_metrics:
            self.assertGreaterEqual(metric.score, 0.0)
            self.assertLessEqual(metric.score, 100.0)
        self.assertTrue(any("vàng" in tip.title.lower() and tip.severity == "critical" for tip in analysis.coaching_tips))
        self.assertTrue(any(rec.category == "comfort" for rec in analysis.recommended_comps))
        self.assertTrue(any(rec.category == "remedy" for rec in analysis.recommended_comps))
        self.assertEqual(analysis.matches[0].matched_comp_id, "kda-ahri")
        self.assertEqual(analysis.matches[0].bis_alignment, 100.0)
        for m in analysis.matches:
            for u in m.units:
                self.assertTrue(u.icon_url.startswith("/static/assets/"))
                for icon in u.item_icons:
                    self.assertTrue(icon.startswith("/static/assets/"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
