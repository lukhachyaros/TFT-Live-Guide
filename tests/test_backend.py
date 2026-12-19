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

import app.static_data as static_data_mod
from app.adapters import get_all_adapters
from app.adapters.base import AdapterResult, CompSourceAdapter, RawComp
from app.config import Settings
from app.http_client import CaptchaBlockedError, PoliteHttpClient, UpstreamHttpError
from app.logging_config import JsonFormatter
from app.main import create_app
from app.merger import merge_adapter_results
from app.player import build_player_analysis, normalize_region, parse_riot_id
from app.schemas import (
    Augment,
    Champion,
    ChampionSkill,
    ChangeEntry,
    Comp,
    CompTraitSummary,
    DiffField,
    HealthResponse,
    Item,
    LevelStep,
    PatchNotesSection,
    PbeCatalogResponse,
    PbeChangesResponse,
    PbeDiffSection,
    SourceStatus,
    SuggestedComp,
    SuggestRequest,
    SuggestResponse,
    Trait,
)
from app.sources import AllSourcesUnavailableError, CompsBundle, CompsPipeline
from app.static_data import (
    StaticCatalog,
    ddragon_img_url,
    get_static_catalog,
    load_static_snapshot,
    save_static_snapshot,
)
from app.suggest import suggest_comps
from scripts.verify_assets import verify_assets_integrity

ROOT = Path(__file__).resolve().parent.parent
PATCH_RE = re.compile(r"^19\.\d+[a-z]?$")
TRUSTED_ONLINE_CDN_PREFIXES = (
    "https://ddragon.leagueoflegends.com/",
    "https://cdn.metatft.com/",
)
VALID_CHANGE_TYPES = {"added", "removed", "buffed", "nerfed", "adjusted"}
VALID_DIFF_DIRECTIONS = {"buff", "nerf", "added", "removed", "changed"}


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
            online_icon_url="https://cdn.metatft.com/file/metatft/traits/da_arcanist19.png",
            description="Bonus AP.",
        ),
        "DA_KDA19": Trait(
            id="DA_KDA19",
            name="K/DA",
            name_en="K/DA",
            name_vi="K/DA",
            breakpoints=[3, 5, 7],
            icon_url="/static/assets/traits/DA_KDA19.webp",
            online_icon_url="https://cdn.metatft.com/file/metatft/traits/da_kda19.png",
            description="Light hex bonuses.",
        ),
        "DA_Defender19": Trait(
            id="DA_Defender19",
            name="Vệ Binh",
            name_en="Defender",
            name_vi="Vệ Binh",
            breakpoints=[2, 4, 6],
            icon_url="/static/assets/traits/DA_Defender19.webp",
            online_icon_url="https://cdn.metatft.com/file/metatft/traits/da_defender19.png",
            description="Bonus Armor and MR.",
        ),
        "DA_Duelist19": Trait(
            id="DA_Duelist19",
            name="Song Đấu",
            name_en="Duelist",
            name_vi="Song Đấu",
            breakpoints=[2, 4, 6],
            icon_url="/static/assets/traits/DA_Duelist19.webp",
            online_icon_url="https://cdn.metatft.com/file/metatft/traits/da_duelist19.png",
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
            online_icon_url=f"https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-champion/{cid}.png",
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
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-item/DA_Component_BFSword.png",
            category="component",
        ),
        "DA_Component_TearOfTheGoddess": Item(
            id="DA_Component_TearOfTheGoddess",
            name="Nước Mắt Nữ Thần",
            name_en="Tear of the Goddess",
            name_vi="Nước Mắt Nữ Thần",
            icon_url="/static/assets/items/DA_Component_TearOfTheGoddess.webp",
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-item/DA_Component_TearOfTheGoddess.png",
            category="component",
        ),
        "DA_SpearOfShojin": Item(
            id="DA_SpearOfShojin",
            name="Ngọn Giáo Shojin",
            name_en="Spear of Shojin",
            name_vi="Ngọn Giáo Shojin",
            icon_url="/static/assets/items/DA_SpearOfShojin.webp",
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-item/DA_SpearOfShojin.png",
            components=["DA_Component_BFSword", "DA_Component_TearOfTheGoddess"],
            category="craftable",
        ),
        "DA_JeweledGauntlet": Item(
            id="DA_JeweledGauntlet",
            name="Găng Bảo Thạch",
            name_en="Jeweled Gauntlet",
            name_vi="Găng Bảo Thạch",
            icon_url="/static/assets/items/DA_JeweledGauntlet.webp",
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-item/DA_JeweledGauntlet.png",
            category="craftable",
        ),
        "DA_WarmogsArmor": Item(
            id="DA_WarmogsArmor",
            name="Giáp Máu Warmog",
            name_en="Warmog's Armor",
            name_vi="Giáp Máu Warmog",
            icon_url="/static/assets/items/DA_WarmogsArmor.webp",
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-item/DA_WarmogsArmor.png",
            category="craftable",
        ),
        "DA_GuinsoosRageblade": Item(
            id="DA_GuinsoosRageblade",
            name="Cuồng Đao Guinsoo",
            name_en="Guinsoo's Rageblade",
            name_vi="Cuồng Đao Guinsoo",
            icon_url="/static/assets/items/DA_GuinsoosRageblade.webp",
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-item/DA_GuinsoosRageblade.png",
            category="craftable",
        ),
    }

    augments = {
        "DA_Augment_JeweledLotus": Augment(
            id="DA_Augment_JeweledLotus",
            name="Hoa Sen Bảo Thạch",
            name_en="Jeweled Lotus",
            name_vi="Hoa Sen Bảo Thạch",
            tier="Gold",
            desc="Kỹ năng có thể chí mạng.",
            desc_en="Abilities can critically strike.",
            desc_vi="Kỹ năng có thể chí mạng.",
            rounds=["2-1", "3-2"],
            icon_url="/static/assets/augments/DA_Augment_JeweledLotus.webp",
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-augment/DA_Augment_JeweledLotus.png",
        ),
        "DA_Augment_DuelistCrest": Augment(
            id="DA_Augment_DuelistCrest",
            name="Ấn Song Đấu",
            name_en="Duelist Crest",
            name_vi="Ấn Song Đấu",
            tier="Gold",
            desc="Nhận 1 Ấn Song Đấu.",
            desc_en="Gain a Duelist Emblem.",
            desc_vi="Nhận 1 Ấn Song Đấu.",
            rounds=["2-1"],
            icon_url="/static/assets/augments/DA_Augment_DuelistCrest.webp",
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-augment/DA_Augment_DuelistCrest.png",
        ),
        "DA_AllThatShimmers+": Augment(
            id="DA_AllThatShimmers+",
            name="Kim Long Lấp Lánh+",
            name_en="All That Shimmers+",
            name_vi="Kim Long Lấp Lánh+",
            tier="Gold",
            desc="Chọn 1 Tạo Tác sinh vàng.",
            desc_en="Choose a gold-generating Artifact.",
            desc_vi="Chọn 1 Tạo Tác sinh vàng.",
            rounds=["3-2"],
            icon_url="/static/assets/augments/DA_AllThatShimmers_.webp",
            online_icon_url=ddragon_img_url("16.24.1", "tft-augment", "DA_AllThatShimmers+.png"),
        ),
        "DA_BundleOShrooms": Augment(
            id="DA_BundleOShrooms",
            name="Bó Nấm II",
            name_en="Bundle o' Shrooms II",
            name_vi="Bó Nấm II",
            tier="Gold",
            desc="Nhận 11 nấm.",
            desc_en="Gain 11 mushrooms.",
            desc_vi="Nhận 11 nấm.",
            rounds=["2-1"],
            icon_url="/static/assets/augments/DA_BundleOShrooms.webp",
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-augment/DA_BundleOShrooms.png",
            aliases=["Bundle O Shrooms Gold", "Bundle O Shrooms Silver"],
        ),
    }
    return StaticCatalog(
        champions=champions,
        traits=traits,
        items=items,
        augments=augments,
        patch="19.2",
        live_version="19.2.0",
        pbe_version="19.3.0",
        ddragon_version="16.24.1",
        ddragon_prev_version="16.23.1",
        synced_at="2026-12-16T12:00:00Z",
    )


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
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-item/DA_SpearOfShojin.png",
            components=["DA_Component_BFSword", "DA_Component_TearOfTheGoddess"],
        )
        augment = Augment(
            id="DA_AllThatShimmers+",
            name="Kim Long Lấp Lánh+",
            name_en="All That Shimmers+",
            name_vi="Kim Long Lấp Lánh+",
            tier="Gold",
            desc="Chọn 1 Tạo Tác sinh vàng.",
            desc_en="Choose a gold-generating Artifact.",
            desc_vi="Chọn 1 Tạo Tác sinh vàng.",
            rounds=["3-2"],
            icon_url="/static/assets/augments/DA_AllThatShimmers_.webp",
            online_icon_url=ddragon_img_url("16.24.1", "tft-augment", "DA_AllThatShimmers+.png"),
            aliases=[],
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
                    online_icon_url="https://cdn.metatft.com/file/metatft/traits/da_kda19.png",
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
            patch="19.2",
            fetched_at="2026-12-16T00:00:00Z",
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
            patch="19.2",
            level=8,
            board_count=1,
            over_level_limit=False,
            active_traits=comp.traits,
            total_candidates=1,
            results=[suggested],
        )
        health = HealthResponse(
            ok=True,
            patch="19.2",
            live_version="19.2.0",
            pbe_version="19.3.0",
            ddragon_version="16.24.1",
            ddragon_prev_version="16.23.1",
            synced_at="2026-12-16T00:00:00Z",
            auto_sync_interval_sec=900,
            updated_at="2026-12-16T00:00:00Z",
            cache_ttl_seconds=1800,
            using_snapshot=False,
            assets_verified=True,
            counts={"champions": 94, "traits": 50, "items": 176, "augments": 368, "comps": 1},
            sources={"metatft": SourceStatus(name="metatft", url="https://www.metatft.com/comps", ok=True, comps_count=1)},
        )
        change = ChangeEntry(
            id=champ.id,
            category="champions",
            name=champ.name,
            name_en=champ.name_en,
            name_vi=champ.name_vi,
            icon_url=champ.icon_url,
            online_icon_url="https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-champion/DA_19_Ahri.png",
            change_type="buffed",
            cost=4,
            notes_vi=["SMCK: 50 → 55"],
            diffs=[DiffField(field="damage", label="SMCK", before=50, after=55, direction="buff")],
        )
        pbe_changes = PbeChangesResponse(
            live_patch="19.2",
            live_version="19.2.0",
            pbe_version="19.3.0",
            ddragon_version="16.24.1",
            ddragon_prev_version="16.23.1",
            updated_at="2026-12-16T00:00:00Z",
            patch_notes=PatchNotesSection(patch="19.2", summary={"champions": 1, "total": 1}, champions=[change]),
            pbe_diff=PbeDiffSection(live_version="19.2.0", pbe_version="19.3.0", summary={"champions": 1, "total": 1}, champions=[change]),
        )
        pbe_catalog = PbeCatalogResponse(
            patch="19.3",
            version="19.3.0",
            ddragon_version="16.24.1",
            updated_at="2026-12-16T00:00:00Z",
            counts={"champions": 1, "traits": 1, "items": 1, "augments": 1},
            champions=[champ],
            traits=[trait],
            items=[item],
            augments=[augment],
        )
        self.assertEqual(resp.results[0].match_level, "high")
        self.assertTrue(health.assets_verified)
        self.assertIn("%2B", augment.online_icon_url)
        self.assertEqual(pbe_changes.patch_notes.patch, "19.2")
        self.assertEqual(pbe_catalog.env, "pbe")

    def test_settings_from_env_and_json_logging(self) -> None:
        # Default TFT_PATCH must be empty (auto-discover live patch, no hardcoded 19.1c)
        with mock.patch.dict(os.environ, {"TFT_PATCH": ""}, clear=False):
            default_cfg = Settings.from_env()
            self.assertEqual(default_cfg.tft_patch, "")
            self.assertGreaterEqual(default_cfg.auto_sync_interval_sec, 0)
            self.assertGreater(default_cfg.pbe_ttl_seconds, 0)

        with mock.patch.dict(
            os.environ,
            {
                "TFT_SET": "19",
                "TFT_PATCH": "19.2",
                "CACHE_TTL_SECONDS": "900",
                "AUTO_SYNC_INTERVAL_SEC": "300",
                "PBE_TTL_SECONDS": "1800",
                "CORS_ORIGINS": "http://localhost:8000,http://127.0.0.1:8000",
                "REFRESH_TOKEN": "secret-token",
            },
            clear=False,
        ):
            cfg = Settings.from_env()
            self.assertEqual(cfg.tft_set, 19)
            self.assertEqual(cfg.tft_patch, "19.2")
            self.assertEqual(cfg.cache_ttl_seconds, 900)
            self.assertEqual(cfg.auto_sync_interval_sec, 300)
            self.assertEqual(cfg.pbe_ttl_seconds, 1800)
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
            patch="19.2",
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
            patch="19.2",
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
            patch="19.2",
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
            patch="19.2",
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
            patch="19.2",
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
        self.assertIn("tier-calibrated baseline from Patch 19.2 telemetry", curated_comp.stats_formula)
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
    """Validate Set 19 static catalog counts, enriched augments, stale-cache invalidation, and local WebP integrity."""

    def test_static_snapshot_counts_disambiguation_and_authentic_icons(self) -> None:
        snap_path = ROOT / "data" / "snapshots" / "static_set19.json"
        self.assertTrue(snap_path.is_file(), f"Missing static snapshot at {snap_path}")
        catalog = load_static_snapshot(snap_path)

        self.assertEqual(len(catalog.champions), 94)
        self.assertEqual(len(catalog.traits), 50)
        self.assertGreaterEqual(len(catalog.items), 171)
        self.assertGreaterEqual(len(catalog.augments), 340)

        # Dynamic version metadata must be populated (no empty/hardcoded stale state)
        self.assertRegex(catalog.patch, PATCH_RE)
        self.assertTrue(catalog.live_version)
        self.assertTrue(catalog.pbe_version)
        self.assertTrue(catalog.ddragon_version)
        self.assertTrue(catalog.ddragon_prev_version)
        self.assertTrue(catalog.synced_at)

        # Disambiguated variants and unaccented Vietnamese resolution
        self.assertEqual(catalog.resolve_champion("Akali (K/DA)").id, "DA_AkaliKDA19")
        self.assertEqual(catalog.resolve_champion("Akali (True Damage)").id, "DA_Akali_TrueDamage19")
        self.assertEqual(catalog.resolve_champion("ngo khong").id, "DA_Wukong19")
        self.assertEqual(catalog.resolve_trait("bien dao").id, "DA_Choreographer19")
        self.assertIsNotNone(catalog.resolve_item("ngon giao shojin"))

        # All 4 entity kinds must use authentic local WebPs + trusted official CDN online_icon_url
        for group in (
            catalog.champions.values(),
            catalog.traits.values(),
            catalog.items.values(),
            catalog.augments.values(),
        ):
            for entity in group:
                self.assertTrue(
                    entity.icon_url.startswith("/static/assets/") and entity.icon_url.endswith(".webp"),
                    f"Expected local WebP icon_url on {entity.id}, got {entity.icon_url!r}",
                )
                self.assertTrue(
                    entity.online_icon_url.startswith(TRUSTED_ONLINE_CDN_PREFIXES),
                    f"Expected trusted official online_icon_url on {entity.id}, got {entity.online_icon_url!r}",
                )
                self.assertNotIn("raw.communitydragon.org/latest/cdragon/tft", entity.online_icon_url.lower())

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

    def test_enriched_augments_encoding_and_alias_resolution(self) -> None:
        snap_path = ROOT / "data" / "snapshots" / "static_set19.json"
        catalog = load_static_snapshot(snap_path)

        # Verify structured Augment objects carry all expected fields and rarities
        tiers_seen: set[str] = set()
        for aid, aug in catalog.augments.items():
            self.assertIsInstance(aug, Augment)
            self.assertEqual(aug.id, aid)
            self.assertTrue(aug.name_vi)
            self.assertTrue(aug.name_en)
            self.assertTrue(aug.icon_url.startswith("/static/assets/augments/"))
            self.assertTrue(aug.online_icon_url.startswith(TRUSTED_ONLINE_CDN_PREFIXES))
            if aug.tier:
                tiers_seen.add(aug.tier)
        self.assertTrue({"Silver", "Gold", "Prismatic"}.issubset(tiers_seen))

        # Verify %2B URL encoding and safe local WebP filename for DA_AllThatShimmers+
        encoded_url = ddragon_img_url("16.24.1", "tft-augment", "DA_AllThatShimmers+.png")
        self.assertEqual(
            encoded_url,
            "https://ddragon.leagueoflegends.com/cdn/16.24.1/img/tft-augment/DA_AllThatShimmers%2B.png",
        )
        shimmers = catalog.augments.get("DA_AllThatShimmers+")
        self.assertIsNotNone(shimmers)
        assert shimmers is not None
        self.assertEqual(shimmers.icon_url, "/static/assets/augments/DA_AllThatShimmers_.webp")
        self.assertIn("DA_AllThatShimmers%2B.png", shimmers.online_icon_url)
        self.assertNotIn("DA_AllThatShimmers+.png", shimmers.online_icon_url)
        self.assertTrue(shimmers.desc)
        shimmers_file = ROOT / "web" / "static" / "assets" / "augments" / "DA_AllThatShimmers_.webp"
        self.assertTrue(shimmers_file.is_file())
        self.assertTrue(shimmers_file.read_bytes().startswith(b"RIFF"))

        # Verify alias resolution for Bundle O Shrooms Gold / Silver -> DA_BundleOShrooms
        gold_hit = catalog.resolve_augment_obj("Bundle O Shrooms Gold")
        silver_hit = catalog.resolve_augment_obj("Bundle O Shrooms Silver")
        self.assertIsNotNone(gold_hit)
        self.assertIsNotNone(silver_hit)
        assert gold_hit is not None and silver_hit is not None
        self.assertEqual(gold_hit.id, "DA_BundleOShrooms")
        self.assertEqual(silver_hit.id, "DA_BundleOShrooms")
        self.assertEqual(gold_hit.icon_url, "/static/assets/augments/DA_BundleOShrooms.webp")
        self.assertTrue(gold_hit.desc)
        self.assertTrue(gold_hit.name_vi)
        self.assertTrue(gold_hit.name_en)

    def test_stale_cache_invalidation_refreshes_on_upstream_version_change(self) -> None:
        real_snap = ROOT / "data" / "snapshots" / "static_set19.json"
        self.assertTrue(real_snap.is_file())
        base_payload = json.loads(real_snap.read_text(encoding="utf-8"))

        stale_ts = "2026-12-16T00:00:00Z"  # Older than 120s cooldown
        with tempfile.TemporaryDirectory() as td:
            snap_dir = Path(td)
            snap_file = snap_dir / "static_set19.json"

            # Seed valid snapshot with older version & ETag
            seeded = dict(base_payload)
            seeded["ddragon_version"] = "16.23.1"
            seeded["live_etag"] = '"etag-v1"'
            seeded["patch"] = "19.1"
            seeded["synced_at"] = stale_ts
            seeded["updated_at"] = stale_ts
            snap_file.write_text(json.dumps(seeded, ensure_ascii=False), encoding="utf-8")

            refreshed_catalog = StaticCatalog.from_snapshot_dict(
                {
                    **base_payload,
                    "ddragon_version": "16.25.1",
                    "ddragon_prev_version": "16.24.1",
                    "live_etag": '"etag-v2"',
                    "patch": "19.3",
                    "live_version": "19.3.0",
                }
            )

            saved_cache = dict(static_data_mod._CATALOG_CACHE)
            try:
                with mock.patch.dict(os.environ, {"SNAPSHOT_DIR": str(snap_dir)}, clear=False):
                    # 1. Same upstream version + ETag -> reuse disk snapshot without remote rebuild
                    static_data_mod._CATALOG_CACHE.clear()
                    fp_same = {
                        "ddragon_version": "16.23.1",
                        "ddragon_prev_version": "16.22.1",
                        "live_etag": '"etag-v1"',
                        "live_last_modified": "",
                        "pbe_etag": "",
                        "pbe_last_modified": "",
                    }
                    with (
                        mock.patch.object(
                            static_data_mod,
                            "check_upstream_version_fingerprint",
                            new=mock.AsyncMock(return_value=fp_same),
                        ),
                        mock.patch.object(
                            static_data_mod,
                            "build_static_catalog_from_remote",
                            new=mock.AsyncMock(return_value=(refreshed_catalog, {})),
                        ) as mock_build_same,
                    ):
                        cat_cached = asyncio.run(
                            get_static_catalog(force_refresh=False, ttl_seconds=999999999.0, check_upstream=True)
                        )
                        self.assertEqual(cat_cached.ddragon_version, "16.23.1")
                        mock_build_same.assert_not_called()

                    # 2. Upstream DDragon version bumped -> triggers remote refresh and updates disk snapshot
                    static_data_mod._CATALOG_CACHE.clear()
                    fp_bumped = {
                        "ddragon_version": "16.25.1",
                        "ddragon_prev_version": "16.24.1",
                        "live_etag": '"etag-v1"',
                        "live_last_modified": "",
                        "pbe_etag": "",
                        "pbe_last_modified": "",
                    }
                    with (
                        mock.patch.object(
                            static_data_mod,
                            "check_upstream_version_fingerprint",
                            new=mock.AsyncMock(return_value=fp_bumped),
                        ),
                        mock.patch.object(
                            static_data_mod,
                            "build_static_catalog_from_remote",
                            new=mock.AsyncMock(return_value=(refreshed_catalog, {})),
                        ) as mock_build_bumped,
                    ):
                        cat_new = asyncio.run(
                            get_static_catalog(force_refresh=False, ttl_seconds=999999999.0, check_upstream=True)
                        )
                        self.assertEqual(cat_new.ddragon_version, "16.25.1")
                        self.assertEqual(cat_new.patch, "19.3")
                        mock_build_bumped.assert_awaited_once()
                        persisted = json.loads(snap_file.read_text(encoding="utf-8"))
                        self.assertEqual(persisted["ddragon_version"], "16.25.1")

                    # 3. Upstream MetaTFT ETag change (same DDragon version) -> also triggers refresh
                    seeded_etag = {
                        **base_payload,
                        "ddragon_version": "16.25.1",
                        "live_etag": '"etag-v2"',
                        "synced_at": stale_ts,
                        "updated_at": stale_ts,
                    }
                    snap_file.write_text(json.dumps(seeded_etag, ensure_ascii=False), encoding="utf-8")
                    static_data_mod._CATALOG_CACHE.clear()
                    fp_etag_changed = {
                        "ddragon_version": "16.25.1",
                        "ddragon_prev_version": "16.24.1",
                        "live_etag": '"etag-v3"',
                        "live_last_modified": "",
                        "pbe_etag": "",
                        "pbe_last_modified": "",
                    }
                    with (
                        mock.patch.object(
                            static_data_mod,
                            "check_upstream_version_fingerprint",
                            new=mock.AsyncMock(return_value=fp_etag_changed),
                        ),
                        mock.patch.object(
                            static_data_mod,
                            "build_static_catalog_from_remote",
                            new=mock.AsyncMock(return_value=(refreshed_catalog, {})),
                        ) as mock_build_etag,
                    ):
                        asyncio.run(
                            get_static_catalog(force_refresh=False, ttl_seconds=999999999.0, check_upstream=True)
                        )
                        mock_build_etag.assert_awaited_once()

                    # 4. Expired TTL -> refreshes even when check_upstream=False
                    snap_file.write_text(json.dumps(seeded, ensure_ascii=False), encoding="utf-8")
                    static_data_mod._CATALOG_CACHE.clear()
                    with mock.patch.object(
                        static_data_mod,
                        "build_static_catalog_from_remote",
                        new=mock.AsyncMock(return_value=(refreshed_catalog, {})),
                    ) as mock_build_ttl:
                        cat_ttl = asyncio.run(
                            get_static_catalog(force_refresh=False, ttl_seconds=60.0, check_upstream=False)
                        )
                        self.assertEqual(cat_ttl.ddragon_version, "16.25.1")
                        mock_build_ttl.assert_awaited_once()
            finally:
                static_data_mod._CATALOG_CACHE.clear()
                static_data_mod._CATALOG_CACHE.update(saved_cache)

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
        self.assertIn("368 augments", proc.stdout)


class LiveAdaptersIntegrationTests(unittest.TestCase):
    """Verify all 4 live Set 19 adapters return current dynamic patch and merge cleanly."""

    def test_all_four_adapters_return_set19_live_patch_and_merge_cleanly(self) -> None:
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
                self.assertRegex(
                    comp.patch,
                    PATCH_RE,
                    f"Unexpected Set 19 patch {comp.patch!r} from {res.source_name}",
                )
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
                self.assertTrue(tr.icon_url.startswith("/static/assets/"))
                if tr.online_icon_url:
                    self.assertTrue(tr.online_icon_url.startswith(TRUSTED_ONLINE_CDN_PREFIXES))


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
            patch="19.2",
            fetched_at="2026-12-16T12:00:00Z",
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
        patch="19.2",
        source=source,
        fetched_at="2026-12-16T12:00:00Z",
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
    """Verify all FastAPI endpoints, Live/PBE contracts, static mounts, validation, and refresh auth via TestClient."""

    def test_all_endpoints_and_validation(self) -> None:
        app = create_app()
        with TestClient(app) as client:
            health_resp = client.get("/api/health")
            self.assertEqual(health_resp.status_code, 200)
            health = health_resp.json()
            self.assertTrue(health["ok"])
            self.assertEqual(health["set"], 19)
            self.assertEqual(health["set_name"], "Prismatic Tour")
            self.assertRegex(health["patch"], PATCH_RE)
            self.assertTrue(health["live_version"])
            self.assertTrue(health["pbe_version"])
            self.assertTrue(health["ddragon_version"])
            self.assertTrue(health["ddragon_prev_version"])
            self.assertTrue(health["synced_at"])
            self.assertIsInstance(health["auto_sync_interval_sec"], int)
            self.assertGreaterEqual(health["auto_sync_interval_sec"], 0)
            self.assertTrue(health["assets_verified"])
            self.assertEqual(health["counts"]["champions"], 94)
            self.assertEqual(health["counts"]["traits"], 50)
            self.assertGreaterEqual(health["counts"]["items"], 171)
            self.assertGreaterEqual(health["counts"]["augments"], 340)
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
            self.assertIsInstance(augments, list)
            self.assertGreaterEqual(len(augments), 340)
            gold_augs = client.get("/api/augments", params={"tier": "Gold"}).json()
            self.assertGreater(len(gold_augs), 0)
            self.assertTrue(all(a["tier"] == "Gold" for a in gold_augs))
            shimmers = next((a for a in augments if a["id"] == "DA_AllThatShimmers+"), None)
            self.assertIsNotNone(shimmers)
            assert shimmers is not None
            self.assertEqual(shimmers["icon_url"], "/static/assets/augments/DA_AllThatShimmers_.webp")
            self.assertIn("DA_AllThatShimmers%2B.png", shimmers["online_icon_url"])
            self.assertTrue(shimmers["name_vi"])
            self.assertTrue(shimmers["name_en"])
            self.assertTrue(shimmers["desc"])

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
            self.assertEqual(suggest_data["patch"], health["patch"])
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

            # HTML & static asset endpoints (all 4 kinds including DA_AllThatShimmers_)
            root_html = client.get("/")
            self.assertEqual(root_html.status_code, 200)
            self.assertIn("text/html", root_html.headers.get("content-type", ""))

            guide_html = client.get("/tft-live-guide.html")
            self.assertEqual(guide_html.status_code, 200)
            self.assertIn("text/html", guide_html.headers.get("content-type", ""))

            for asset_url in (
                champs[0]["icon_url"],
                traits[0]["icon_url"],
                items[0]["icon_url"],
                augments[0]["icon_url"],
                "/static/assets/augments/DA_AllThatShimmers_.webp",
            ):
                asset_resp = client.get(asset_url)
                self.assertEqual(asset_resp.status_code, 200, f"Failed serving {asset_url}")
                self.assertTrue(asset_resp.content.startswith(b"RIFF"), f"Not WebP payload at {asset_url}")

    def test_live_and_pbe_catalog_endpoints(self) -> None:
        app = create_app()
        with TestClient(app) as client:
            for endpoint, min_count in (
                ("/api/champions", 94),
                ("/api/traits", 50),
                ("/api/items", 171),
                ("/api/augments", 340),
            ):
                live_resp = client.get(endpoint, params={"env": "live"})
                pbe_resp = client.get(endpoint, params={"env": "pbe"})
                bad_resp = client.get(endpoint, params={"env": "invalid"})
                self.assertEqual(live_resp.status_code, 200, f"{endpoint}?env=live failed")
                self.assertEqual(pbe_resp.status_code, 200, f"{endpoint}?env=pbe failed")
                self.assertEqual(bad_resp.status_code, 422, f"{endpoint}?env=invalid should return 422")
                self.assertGreaterEqual(len(live_resp.json()), min_count)
                self.assertGreaterEqual(len(pbe_resp.json()), min_count)

            pbe_cat_resp = client.get("/api/pbe/catalog")
            self.assertEqual(pbe_cat_resp.status_code, 200)
            pbe_cat = pbe_cat_resp.json()
            self.assertEqual(pbe_cat["env"], "pbe")
            self.assertEqual(pbe_cat["set"], 19)
            self.assertEqual(pbe_cat["set_name"], "Prismatic Tour")
            self.assertTrue(pbe_cat["version"])
            self.assertTrue(pbe_cat["ddragon_version"])
            self.assertEqual(pbe_cat["counts"]["champions"], len(pbe_cat["champions"]))
            self.assertEqual(pbe_cat["counts"]["traits"], len(pbe_cat["traits"]))
            self.assertEqual(pbe_cat["counts"]["items"], len(pbe_cat["items"]))
            self.assertEqual(pbe_cat["counts"]["augments"], len(pbe_cat["augments"]))
            self.assertGreaterEqual(pbe_cat["counts"]["champions"], 94)
            self.assertGreaterEqual(pbe_cat["counts"]["traits"], 50)
            self.assertGreaterEqual(pbe_cat["counts"]["items"], 171)
            self.assertGreaterEqual(pbe_cat["counts"]["augments"], 340)

    def test_pbe_changes_endpoint_contract_and_icons(self) -> None:
        app = create_app()
        with TestClient(app) as client:
            resp = client.get("/api/pbe-changes")
            self.assertEqual(resp.status_code, 200, resp.text)
            payload = resp.json()

            self.assertEqual(payload["set"], 19)
            self.assertEqual(payload["set_name"], "Prismatic Tour")
            self.assertRegex(payload["live_patch"], PATCH_RE)
            self.assertTrue(payload["live_version"])
            self.assertTrue(payload["pbe_version"])
            self.assertTrue(payload["ddragon_version"])
            self.assertTrue(payload["ddragon_prev_version"])

            patch_notes = payload["patch_notes"]
            pbe_diff = payload["pbe_diff"]
            self.assertRegex(patch_notes["patch"], PATCH_RE)
            self.assertGreater(patch_notes["summary"].get("total", 0), 0)
            self.assertGreater(len(patch_notes["champions"]), 0)
            self.assertGreater(len(patch_notes["augments"]), 0)

            self.assertTrue(pbe_diff["live_version"])
            self.assertTrue(pbe_diff["pbe_version"])
            self.assertIn("total", pbe_diff["summary"])

            # Validate authentic icon URLs, valid change_types, and valid diff directions across all entries
            for section_name, section in (("patch_notes", patch_notes), ("pbe_diff", pbe_diff)):
                for cat in ("champions", "traits", "items", "artifacts", "augments", "systems"):
                    for entry in section.get(cat, []):
                        self.assertIn(
                            entry["change_type"],
                            VALID_CHANGE_TYPES,
                            f"{section_name}.{cat}.{entry['id']} invalid change_type",
                        )
                        if cat != "systems":
                            icon_url = entry.get("icon_url") or ""
                            online_url = entry.get("online_icon_url") or ""
                            self.assertTrue(
                                icon_url.startswith("/static/assets/")
                                or icon_url.startswith(TRUSTED_ONLINE_CDN_PREFIXES),
                                f"{section_name}.{cat}.{entry['id']} missing/untrusted icon_url: {icon_url!r}",
                            )
                            self.assertFalse(icon_url.startswith("data:"))
                            self.assertTrue(
                                online_url.startswith(TRUSTED_ONLINE_CDN_PREFIXES),
                                f"{section_name}.{cat}.{entry['id']} missing/untrusted online_icon_url: {online_url!r}",
                            )
                        for diff in entry.get("diffs", []):
                            self.assertTrue(diff.get("field"))
                            self.assertTrue(diff.get("label"))
                            self.assertIn(diff.get("direction"), VALID_DIFF_DIRECTIONS)

    def test_refresh_token_auth_enforced(self) -> None:
        catalog = _build_synthetic_catalog()

        async def cat_loader(_: bool = False) -> StaticCatalog:
            return catalog

        c1 = _sample_raw_comp(
            "metatft", "K/DA Ahri", 15.2, ["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia"], "DA_19_Ahri", "DA_SpearOfShojin"
        )
        empty_changes = PbeChangesResponse(
            live_patch="19.2",
            live_version="19.2.0",
            pbe_version="19.3.0",
            ddragon_version="16.24.1",
            ddragon_prev_version="16.23.1",
            updated_at="2026-12-16T12:00:00Z",
            patch_notes=PatchNotesSection(patch="19.2", summary={"total": 0}),
            pbe_diff=PbeDiffSection(live_version="19.2.0", pbe_version="19.3.0", summary={"total": 0}),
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
                with (
                    mock.patch.object(
                        app.state.pipeline, "get_pbe_catalog", new=mock.AsyncMock(return_value=catalog)
                    ),
                    mock.patch.object(
                        app.state.pipeline, "get_pbe_changes", new=mock.AsyncMock(return_value=empty_changes)
                    ),
                    TestClient(app) as client,
                ):
                    unauth = client.post("/api/refresh")
                    self.assertEqual(unauth.status_code, 401)
                    wrong = client.post("/api/refresh", headers={"X-Refresh-Token": "wrong"})
                    self.assertEqual(wrong.status_code, 401)
                    ok = client.post("/api/refresh", headers={"X-Refresh-Token": "verify-secret-123"})
                    self.assertEqual(ok.status_code, 200)
                    body = ok.json()
                    self.assertEqual(body["counts"]["comps"], 1)
                    self.assertEqual(body["patch"], "19.2")
                    self.assertEqual(body["ddragon_version"], "16.24.1")

    def test_refresh_endpoint_with_mocked_pipeline(self) -> None:
        catalog = _build_synthetic_catalog()
        comp = Comp(
            id="kda-ahri",
            name="K/DA Ahri",
            tier="S",
            win_rate=15.5,
            top4_rate=59.0,
            avg_placement=3.9,
            pick_rate=2.0,
            champions=["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia"],
            core_items={"DA_19_Ahri": ["DA_SpearOfShojin"]},
            traits=catalog.compute_traits(["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia"]),
            augments_suggested=["Hoa Sen Bảo Thạch"],
            early_game="Play K/DA early.",
            early_champions=["DA_19_Lillia"],
            level_up_plan=[],
            positioning={"DA_19_Ahri": 24},
            source="metatft",
            sources_contributing=["metatft"],
            stats_formula="weighted",
            patch="19.2",
            fetched_at="2026-12-16T12:00:00Z",
        )
        bundle = CompsBundle(
            set=19,
            set_name="Prismatic Tour",
            patch="19.2",
            updated_at="2026-12-16T12:34:56Z",
            using_snapshot=False,
            sources={"metatft": SourceStatus(name="metatft", url="https://www.metatft.com/comps", ok=True, comps_count=1)},
            comps=[comp],
        )

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cfg = Settings(
                snapshot_dir=td_path / "snapshots",
                data_dir=td_path / "data",
                comps_file=td_path / "data" / "comps.json",
                web_dir=ROOT / "web",
                refresh_token=None,
                auto_sync_interval_sec=0,
                rate_limit_seconds=0.0,
            )
            with mock.patch.dict(os.environ, {"REFRESH_TOKEN": ""}, clear=False):
                app = create_app(cfg)
                pipe = app.state.pipeline
                pipe.last_synced_at = "2026-12-16T12:34:56Z"

                with (
                    mock.patch.object(pipe, "refresh_all", new=mock.AsyncMock(return_value=bundle)) as mock_refresh,
                    mock.patch.object(pipe, "get_catalog", new=mock.AsyncMock(return_value=catalog)),
                    mock.patch.object(pipe, "get_bundle", new=mock.AsyncMock(return_value=bundle)),
                    TestClient(app) as client,
                ):
                    resp = client.post("/api/refresh")
                    self.assertEqual(resp.status_code, 200)
                    mock_refresh.assert_awaited_once_with(force=True, refresh_static=True, refresh_pbe=True)
                    data = resp.json()
                    self.assertTrue(data["ok"])
                    self.assertEqual(data["patch"], "19.2")
                    self.assertEqual(data["live_version"], "19.2.0")
                    self.assertEqual(data["pbe_version"], "19.3.0")
                    self.assertEqual(data["ddragon_version"], "16.24.1")
                    self.assertEqual(data["ddragon_prev_version"], "16.23.1")
                    self.assertEqual(data["synced_at"], "2026-12-16T12:34:56Z")
                    self.assertEqual(data["counts"]["augments"], len(catalog.augments))
                    self.assertEqual(data["counts"]["comps"], 1)

                # When all live sources fail, POST /api/refresh must return 503
                with (
                    mock.patch.object(
                        pipe,
                        "refresh_all",
                        new=mock.AsyncMock(side_effect=AllSourcesUnavailableError("all down", sources={})),
                    ),
                    TestClient(app) as client,
                ):
                    fail_resp = client.post("/api/refresh")
                    self.assertEqual(fail_resp.status_code, 503)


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
            for snap_name in (
                "static_set19.json",
                "static_set19_pbe.json",
                "pbe_changes_set19.json",
                "comps_set19.json",
            ):
                src_file = ROOT / "data" / "snapshots" / snap_name
                if src_file.is_file():
                    shutil.copy2(src_file, snap_dir / snap_name)
            shutil.copy2(ROOT / "data" / "comps.json", data_dir / "comps.json")

            env = os.environ.copy()
            env["REFRESH_TOKEN"] = "uvicorn-live-token"
            env["AUTO_SYNC_INTERVAL_SEC"] = "0"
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
                        self.assertRegex(health["patch"], PATCH_RE)
                        self.assertTrue(health["live_version"])
                        self.assertTrue(health["pbe_version"])
                        self.assertTrue(health["ddragon_version"])
                        self.assertTrue(health["ddragon_prev_version"])
                        self.assertTrue(health["synced_at"])
                        self.assertTrue(health["assets_verified"])
                        self.assertGreaterEqual(health["counts"]["augments"], 340)

                        champs = client.get("/api/champions")
                        champs_pbe = client.get("/api/champions", params={"env": "pbe"})
                        traits = client.get("/api/traits")
                        items = client.get("/api/items")
                        augments = client.get("/api/augments")
                        comps = client.get("/api/comps")
                        pbe_cat = client.get("/api/pbe/catalog")
                        pbe_changes = client.get("/api/pbe-changes")
                        for name, resp in (
                            ("/api/champions", champs),
                            ("/api/champions?env=pbe", champs_pbe),
                            ("/api/traits", traits),
                            ("/api/items", items),
                            ("/api/augments", augments),
                            ("/api/comps", comps),
                            ("/api/pbe/catalog", pbe_cat),
                            ("/api/pbe-changes", pbe_changes),
                        ):
                            self.assertEqual(resp.status_code, 200, f"{name} returned {resp.status_code}")

                        self.assertEqual(len(champs.json()), 94)
                        self.assertGreaterEqual(len(champs_pbe.json()), 94)
                        self.assertEqual(len(traits.json()), 50)
                        self.assertGreaterEqual(len(items.json()), 171)
                        self.assertGreaterEqual(len(augments.json()), 340)
                        self.assertEqual(pbe_cat.json()["env"], "pbe")
                        self.assertIn("patch_notes", pbe_changes.json())
                        self.assertIn("pbe_diff", pbe_changes.json())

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
                        for asset_url in (
                            champs.json()[0]["icon_url"],
                            "/static/assets/augments/DA_AllThatShimmers_.webp",
                        ):
                            asset = client.get(asset_url)
                            self.assertEqual(asset.status_code, 200, f"Failed serving {asset_url}")
                            self.assertTrue(asset.content.startswith(b"RIFF"), f"Not WebP payload at {asset_url}")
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
    """Ensure zero TODO, FIXME, hardcoded 19.1c, fallbackSvg, mock comp fixtures, or legacy Set 18 URLs."""

    def test_zero_forbidden_tokens_or_mock_fixtures(self) -> None:
        forbidden_re = re.compile(r"\b(?:TODO|FIXME|NotImplementedError)\b")
        mock_re = re.compile(r"\b(?:mock_comps|MOCK_COMPS|dummy_comp|fake_comp)\b", re.IGNORECASE)
        cdragon_set18_re = re.compile(r"raw\.communitydragon\.org/latest/cdragon/tft", re.IGNORECASE)
        fallback_svg_re = re.compile(r"\b(?:fallbackSvg|svgFallbackCache)\b")
        hardcoded_191c_re = re.compile(r"""["']19\.1c["']""")
        anti_placeholder_re = re.compile(
            r"(?:non-placeholder|synthesizes placeholder|low-detail/placeholder)", re.IGNORECASE
        )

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
                    if fallback_svg_re.search(line):
                        violations.append(f"{rel}:{lineno}: synthetic fallbackSvg reference in {line.strip()!r}")
                    if hardcoded_191c_re.search(line):
                        is_docstring_example = rel == "app/adapters/base.py" and "patch_sort_key" in line or (
                            rel == "app/adapters/base.py" and "Comparable sort key" in line
                        )
                        if not is_docstring_example:
                            violations.append(f"{rel}:{lineno}: hardcoded 19.1c in {line.strip()!r}")
                    if "placeholder" in line.lower():
                        # Allow standard HTML input placeholder="..." attributes, CSS ::placeholder rules,
                        # and explicit anti-placeholder guardrails in asset fetch/verify scripts.
                        is_web_attr = rel.startswith("web/") and (
                            'placeholder="' in line or "::placeholder" in line
                        )
                        is_asset_guardrail = rel in (
                            "scripts/fetch_assets.py",
                            "scripts/verify_assets.py",
                        ) and bool(anti_placeholder_re.search(line))
                        if not (is_web_attr or is_asset_guardrail):
                            violations.append(f"{rel}:{lineno}: 'placeholder' found in {line.strip()!r}")

        self.assertEqual(violations, [], "Static hygiene violations:\n" + "\n".join(violations))


class MultiRouteAndTierListTests(unittest.TestCase):
    """Verify multi-branch SPA routing, hidden data source UI, and TFT Academy Tier List structure."""

    def test_spa_routes_serve_html_with_root_base_href(self) -> None:
        application = create_app()
        with TestClient(application) as client:
            for route in (
                "/tier-list",
                "/tier-list/",
                "/emblems",
                "/emblems/",
                "/builder",
                "/patch-notes",
                "/pbe",
                "/player",
                "/player/vn/baokho~2811",
                "/comp/ve-si-kennen",
                "/comp/ve-si-kennen/",
            ):
                resp = client.get(route)
                self.assertEqual(resp.status_code, 200, f"Route {route} failed")
                self.assertIn("text/html", resp.headers.get("content-type", ""))
                self.assertIn('<base href="/">', resp.text, f"Route {route} missing <base href='/'>")
                self.assertIn('id="panelTierList"', resp.text)
                self.assertIn('id="panelEmblems"', resp.text)
                self.assertIn('id="panelCompDetail"', resp.text)

    def test_ui_hides_data_source_panels_and_tags(self) -> None:
        index_html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        app_js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        for forbidden in (
            "healthPopover",
            "healthSourcesList",
            "Trạng thái nguồn dữ liệu",
            "Nguồn dữ liệu &amp; Công thức",
            "Nguồn đóng góp:",
            'class="source-tag"',
            "OP.GG và MetaTFT",
        ):
            self.assertNotIn(forbidden, index_html, f"Found visible source UI {forbidden!r} in index.html")
            self.assertNotIn(forbidden, app_js, f"Found visible source UI {forbidden!r} in app.js")

    def test_static_404_and_generated_route_pages(self) -> None:
        fallback_404 = ROOT / "web" / "404.html"
        self.assertTrue(fallback_404.is_file(), "Missing web/404.html GitHub Pages SPA redirector")
        text_404 = fallback_404.read_text(encoding="utf-8")
        self.assertIn("__route=", text_404)
        self.assertNotIn("http://", text_404)
        self.assertNotIn("https://", text_404)

        # Regression guard: index.html must NOT call history.replaceState in <head> before
        # relative ./styles.css and ./app.js are resolved (otherwise GitHub Pages 404 redirects
        # like /player/vn/Name~Tag resolve ./styles.css to /player/vn/styles.css -> 404 unstyled HTML).
        for html_name in ("index.html", "tft-live-guide.html"):
            html_body = (ROOT / "web" / html_name).read_text(encoding="utf-8")
            head_end = html_body.lower().find("</head>")
            self.assertGreater(head_end, 0)
            head_part = html_body[:head_end]
            self.assertNotIn(
                "replaceState",
                head_part,
                f"{html_name} must not rewrite history in <head> before styles.css/app.js load",
            )
            self.assertIn('href="./styles.css"', head_part)
            self.assertIn('src="./app.js"', html_body)

        app_js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("restoreRedirectedRouteFromQuery", app_js)

        for slug in ("tier-list", "units", "items", "traits", "explorer", "emblems", "builder", "patch-notes", "pbe", "player"):
            page = ROOT / "web" / slug / "index.html"
            if page.is_file():
                body = page.read_text(encoding="utf-8")
                self.assertRegex(body, r"""href=["']\.\./styles\.css(?:\?v=[0-9a-f]+)?["']""")
                self.assertRegex(body, r"""src=["']\.\./app\.js(?:\?v=[0-9a-f]+)?["']""")


class PlayerProfileAndCoachTests(unittest.TestCase):
    """Verify optional-#Tag lookup, autocomplete search, Tactics.tools metrics, and 5-axis AI Coach."""

    def test_parse_riot_id_and_region_validation(self) -> None:
        self.assertEqual(parse_riot_id("  baokho#2811 "), ("baokho", "2811"))
        self.assertEqual(parse_riot_id("toi se tro lai#2311"), ("toi se tro lai", "2311"))
        self.assertEqual(parse_riot_id("Iplay2134"), ("Iplay2134", ""))
        self.assertEqual(parse_riot_id("  baokho "), ("baokho", ""))
        self.assertEqual(normalize_region("VN"), "vn")
        self.assertEqual(normalize_region("auto"), "auto")

        for bad in ("", "   ", "#2811", "baokho#", "a#b#c", "baokho#28 11"):
            with self.assertRaises(ValueError):
                parse_riot_id(bad)

        with self.assertRaises(ValueError):
            normalize_region("invalid-region")

    def test_live_api_player_search_and_no_tag_lookup(self) -> None:
        cfg = Settings.from_env()
        app = create_app(cfg)
        with TestClient(app) as client:
            bad = client.get("/api/player", params={"riot_id": "baokho#", "region": "vn"})
            self.assertEqual(bad.status_code, 422)

            # Autocomplete search without #Tag
            s_resp = client.get("/api/player/search", params={"q": "Iplay2134", "region": "vn", "limit": 5})
            self.assertEqual(s_resp.status_code, 200, s_resp.text)
            cands = s_resp.json()
            self.assertGreaterEqual(len(cands), 1)
            self.assertEqual(cands[0]["game_name"].lower(), "iplay2134")
            self.assertTrue(cands[0]["tag_line"])
            self.assertTrue(cands[0]["profile_icon_url"].startswith(TRUSTED_ONLINE_CDN_PREFIXES))

            # Direct player lookup WITHOUT #Tag resolves full profile + 5-axis radar + LP history + Flex Playbook
            p_resp = client.get("/api/player", params={"riot_id": "Iplay2134", "region": "vn"})
            self.assertEqual(p_resp.status_code, 200, p_resp.text)
            pdata = p_resp.json()
            self.assertEqual(pdata["game_name"].lower(), "iplay2134")
            self.assertTrue(pdata["tag_line"])
            self.assertEqual(pdata["region"], "vn")
            self.assertGreater(pdata["stats_summary"]["games"], 15)
            self.assertIsNotNone(pdata["server_percentile"])
            self.assertIsNotNone(pdata["top_carry"])
            self.assertGreaterEqual(len(pdata["rating_history"]), 2)
            self.assertEqual(len(pdata["radar_axes"]), 5)
            self.assertEqual(
                [ax["key"] for ax in pdata["radar_axes"]],
                ["compositions", "econ", "flexibility", "execution", "items"],
            )
            for ax in pdata["radar_axes"]:
                self.assertIn(ax["grade"], {"S++", "S+", "S", "A", "B", "C", "D"})
                self.assertTrue(ax["how_measured"])
                self.assertTrue(ax["diagnosis"])
                self.assertTrue(ax["action_plan"])
            self.assertGreaterEqual(len(pdata["most_played"]["champions"]), 1)
            self.assertGreaterEqual(len(pdata["flex_profile"]["pivot_branches"]), 3)
            self.assertGreaterEqual(len(pdata["flex_profile"]["level_timeline"]), 4)

            # Exact Name#Tag lookup still works identically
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

            # Primary icon_urls must remain local WebPs; any online URLs must strictly be trusted official CDNs
            for body_txt in (p_resp.text, resp.text):
                self.assertNotIn("http://", body_txt)
                self.assertNotIn("data:image/svg", body_txt.lower())
                for url in re.findall(r"""https?://[^\s"'<>]+""", body_txt):
                    self.assertTrue(
                        url.startswith(TRUSTED_ONLINE_CDN_PREFIXES),
                        f"Untrusted external URL in /api/player response: {url}",
                    )
            for rec in payload["recommended_comps"]:
                for tr in rec["comp"].get("traits", []):
                    self.assertTrue(tr["icon_url"].startswith("/static/assets/"))

            # Verify live Top 1-8 match detail endpoint using the first match returned for Iplay2134
            self.assertEqual(client.get("/api/match/bad-match!!").status_code, 422)
            live_matches = pdata.get("matches") or []
            if live_matches:
                first_m = live_matches[0]
                m_resp = client.get(
                    f"/api/match/{first_m['id']}",
                    params={
                        "region": "vn",
                        "focus_riot_id": pdata["riot_id"],
                        "shard": first_m.get("match_data_shard", ""),
                    },
                )
                self.assertEqual(m_resp.status_code, 200, m_resp.text)
                md = m_resp.json()
                self.assertEqual(md["match_id"], first_m["id"])
                parts = md["participants"]
                self.assertEqual(len(parts), 8)
                self.assertEqual([pt["placement"] for pt in parts], [1, 2, 3, 4, 5, 6, 7, 8])
                self.assertTrue(any(pt["is_focused_player"] for pt in parts))
                code_re = re.compile(r"^02[0-9a-f]{30}TFTSet19$")
                for pt in parts:
                    self.assertTrue(pt["riot_id"])
                    self.assertGreaterEqual(len(pt["units"]), 1)
                    self.assertRegex(pt["team_planner_code"], code_re)
                    self.assertGreaterEqual(pt["team_cost"], 1)

            # Verify Roman numeral division parsing (IV/III/II/I) does not misparse IV as I
            from app.player import _localize_rating_text, _parse_rating_text

            self.assertEqual(_parse_rating_text("PLATINUM IV 41 LP"), ("PLATINUM", "IV", 41))
            self.assertEqual(_parse_rating_text("GOLD III 88 LP"), ("GOLD", "III", 88))
            self.assertEqual(_parse_rating_text("EMERALD II 12 LP"), ("EMERALD", "II", 12))
            self.assertEqual(_parse_rating_text("MASTER 310 LP"), ("MASTER", None, 310))
            self.assertEqual(_localize_rating_text("PLATINUM IV 41 LP"), "Bạch Kim IV · 41 LP")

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
            patch="19.2",
            fetched_at="2026-12-16T10:00:00Z",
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
            patch="19.2",
            fetched_at="2026-12-16T10:00:00Z",
        )
        raw_bundle = {
            "riot_id": "TestCoach#VN",
            "game_name": "TestCoach",
            "tag_line": "VN",
            "region": "vn",
            "summoner_level": 80,
            "profile_icon_id": 29,
            "updated_at": "2026-12-16T15:00:00Z",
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
                    "played_at": "2026-12-16T14:00:00Z",
                    "placement": 7,
                    "level": 7,
                    "last_round": 29,
                    "gold_left": 34,
                    "damage_dealt": 50,
                    "duration_seconds": 1700,
                    "queue_name": "Xếp hạng",
                    "patch": "19.2",
                    "units": [
                        {"key": "DA_19_Ahri", "name": "Ahri", "cost": 4, "star": 2, "items": ["DA_SpearOfShojin", "DA_JeweledGauntlet"]},
                        {"key": "DA_19_Neeko", "name": "Neeko", "cost": 3, "star": 2, "items": ["DA_WarmogsArmor"]},
                        {"key": "DA_19_Lillia", "name": "Lillia", "cost": 1, "star": 2, "items": []},
                    ],
                    "traits": [],
                    "augments": ["DA_AllThatShimmers+", "Bundle O Shrooms Gold"],
                },
                {
                    "id": "VN2_2",
                    "played_at": "2026-12-16T13:00:00Z",
                    "placement": 8,
                    "level": 7,
                    "last_round": 26,
                    "gold_left": 28,
                    "damage_dealt": 40,
                    "duration_seconds": 1500,
                    "queue_name": "Xếp hạng",
                    "patch": "19.2",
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
                    "played_at": "2026-12-16T12:00:00Z",
                    "placement": 2,
                    "level": 8,
                    "last_round": 35,
                    "gold_left": 2,
                    "damage_dealt": 120,
                    "duration_seconds": 2100,
                    "queue_name": "Xếp hạng",
                    "patch": "19.2",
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
        self.assertEqual(len(analysis.radar_axes), 5)
        for metric in analysis.playstyle_metrics:
            self.assertGreaterEqual(metric.score, 0.0)
            self.assertLessEqual(metric.score, 100.0)
        self.assertTrue(any("vàng" in tip.title.lower() and tip.severity == "critical" for tip in analysis.coaching_tips))
        self.assertTrue(any(rec.category == "comfort" for rec in analysis.recommended_comps))
        self.assertTrue(any(rec.category == "remedy" for rec in analysis.recommended_comps))
        self.assertEqual(analysis.matches[0].matched_comp_id, "kda-ahri")
        self.assertEqual(analysis.matches[0].bis_alignment, 100.0)
        self.assertEqual(analysis.matches[0].round_label, "5-4")
        self.assertGreater(analysis.matches[0].team_cost, 0)
        self.assertGreater(analysis.matches[0].avg_star, 1.0)
        self.assertEqual(analysis.matches[0].augment_ids, ["DA_AllThatShimmers+", "DA_BundleOShrooms"])
        self.assertIn("champions", analysis.most_played)
        self.assertIn("pivot_branches", analysis.flex_profile)
        self.assertEqual(analysis.stats_summary["avg_damage"], 70.0)
        for m in analysis.matches:
            for u in m.units:
                self.assertTrue(u.icon_url.startswith("/static/assets/"))
                self.assertTrue(u.online_icon_url.startswith(TRUSTED_ONLINE_CDN_PREFIXES))
                for icon in u.item_icons:
                    self.assertTrue(icon.startswith("/static/assets/"))
                for online_icon in u.item_online_icons:
                    self.assertTrue(online_icon.startswith(TRUSTED_ONLINE_CDN_PREFIXES))

    def test_live_match_scout_endpoint_and_lobby_builder(self) -> None:
        from app.player import build_live_match_response, estimate_tft_stage

        # 1. Stage estimation pacing
        self.assertIn("1-1", estimate_tft_stage(30))
        self.assertIn("2-1", estimate_tft_stage(180))
        self.assertIn("4-1", estimate_tft_stage(900))
        self.assertIn("6-1", estimate_tft_stage(1650))

        # 2. Endpoint gracefully reports riot_key_required when RIOT_API_KEY is unset
        cfg = Settings.from_env()
        cfg.riot_api_key = None
        application = create_app(cfg)
        with TestClient(application) as client:
            resp = client.get("/api/player/live", params={"riot_id": "Iplay2134#1737", "region": "vn"})
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["status"], "riot_key_required")
            self.assertFalse(body["in_game"])
            self.assertFalse(body["riot_api_configured"])

        # 3. Deterministic 8-player Spectator v5 lobby scout builder (incl. Streamer Mode + contention)
        catalog = load_static_snapshot()
        comp_kda = Comp(
            id="kda-ahri",
            name="K/DA Ahri",
            tier="S",
            avg_placement=3.7,
            top4_rate=60.0,
            win_rate=16.0,
            pick_rate=1.2,
            champions=["DA_19_Ahri", "DA_Neeko19", "DA_Lillia19", "DA_Seraphine19_Indie"],
            core_items={"DA_19_Ahri": ["DA_SpearOfShojin"]},
            augments_suggested=[],
            early_game="K/DA opener",
            level_up_plan=[],
            traits=[],
            source="test",
            sources=["test"],
            fetched_at="2026-12-17T00:00:00Z",
        )
        active_game = {
            "gameId": 9988776655,
            "gameQueueConfigId": 1100,
            "gameStartTime": 1_760_000_000_000,
            "gameLength": 870,
            "participants": [
                {"puuid": "p-focus", "riotId": "Iplay2134#1737", "profileIconId": 4860, "teamId": 100},
                {"puuid": "p-opp1", "riotId": "ChallengerOne#VN2", "profileIconId": 29, "teamId": 100},
                {"puuid": "p-opp2", "riotId": "FlexPlayer#VN2", "profileIconId": 29, "teamId": 100},
                {"puuid": "", "riotId": "", "profileIconId": 29, "teamId": 100},
            ],
        }
        kda_mt_profile = {
            "ranked": {"rating_text": "DIAMOND II 45 LP", "rating_numeric": 2645},
            "matches": [
                {
                    "placement": 2,
                    "summary": {
                        "units": [
                            {"character_id": "DA_19_Ahri", "tier": 2, "itemNames": ["DA_SpearOfShojin", "DA_JeweledGauntlet"]},
                            {"character_id": "DA_Neeko19", "tier": 2, "itemNames": ["DA_WarmogsArmor"]},
                            {"character_id": "DA_Lillia19", "tier": 2, "itemNames": []},
                        ]
                    },
                }
                for _ in range(5)
            ],
        }
        live_res = build_live_match_response(
            active_game,
            participant_profiles={"p-focus": kda_mt_profile, "p-opp1": kda_mt_profile},
            comps=[comp_kda],
            catalog=catalog,
            region="vn",
            platform="VN2",
            focus_riot_id="Iplay2134#1737",
            focus_puuid="p-focus",
            now_epoch_sec=1_760_000_920.0,
        )
        self.assertTrue(live_res.in_game)
        self.assertEqual(live_res.status, "in_game")
        self.assertEqual(len(live_res.participants), 4)
        self.assertTrue(live_res.participants[0].is_focused_player)
        self.assertEqual(live_res.participants[0].riot_id, "Iplay2134#1737")
        self.assertTrue(any(pt.is_streamer_mode for pt in live_res.participants))
        self.assertTrue(any(c.comp_name == "K/DA Ahri" and c.contesters == 2 for c in live_res.contested_comps))
        self.assertTrue(any(u.champion_id == "DA_19_Ahri" and u.contesters == 2 for u in live_res.contested_units))
        self.assertIn("4-1", live_res.estimated_stage)

        # 4. Frontend wiring check for Spectator 4x7 & Auto-Watch containers
        html_body = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="watchPlayerBtn"', html_body)
        self.assertIn('id="playerLiveMatchCard"', html_body)
        self.assertIn('id="playerSpectatorCard"', html_body)

    def test_fetch_live_match_scout_riot_key_puuid_and_riotid_enrichment(self) -> None:
        import app.player as player_mod

        catalog = load_static_snapshot()
        comp_kda = Comp(
            id="kda-ahri",
            name="K/DA Ahri",
            tier="S",
            avg_placement=3.7,
            top4_rate=60.0,
            win_rate=16.0,
            pick_rate=1.2,
            champions=["DA_Ahri19", "DA_Neeko19", "DA_Lillia19", "DA_Seraphine19_Indie"],
            core_items={"DA_Ahri19": ["DA_SpearOfShojin"]},
            augments_suggested=[],
            early_game="K/DA opener",
            level_up_plan=[],
            traits=[],
            source="test",
            sources_contributing=["test"],
            fetched_at="2026-12-17T00:00:00Z",
        )
        comp_beach = Comp(
            id="beach-pop",
            name="Beach Pop Graves",
            tier="S+",
            avg_placement=3.5,
            top4_rate=64.0,
            win_rate=18.0,
            pick_rate=1.4,
            champions=["DA_Taric19", "DA_Ashe19", "DA_Renekton19", "DA_Graves19", "DA_Taliyah19"],
            core_items={"DA_Graves19": ["DA_HandOfJustice"]},
            augments_suggested=[],
            early_game="Beach Pop opener",
            level_up_plan=[],
            traits=[],
            source="test",
            sources_contributing=["test"],
            fetched_at="2026-12-17T00:00:00Z",
        )

        riot_calls: list[str] = []
        metatft_riotid_calls: list[tuple[str, str, str]] = []
        metatft_puuid_calls: list[str] = []

        foreign_puuid = "FOREIGN-METATFT-ENCRYPTED-PUUID-NEVER-USE"
        riot_key_puuid = "RIOT-KEY-SCOPED-PUUID-RFN6M"

        active_game_payload = {
            "gameId": 1675999999,
            "gameQueueConfigId": 1100,
            "gameStartTime": int((time.time() - 900) * 1000),
            "gameLength": 900,
            "participants": [
                {"puuid": riot_key_puuid, "riotId": "RF N6M#139", "profileIconId": 4491, "teamId": 100},
                {"puuid": "RIOT-OPP-1", "riotId": "CoachTFT Castro#168", "profileIconId": 29, "teamId": 100},
                {"puuid": "RIOT-OPP-2", "riotId": "SoloBeach#VN2", "profileIconId": 29, "teamId": 100},
                {"puuid": "", "riotId": "", "profileIconId": 29, "teamId": 100},
            ],
        }

        def _make_mt_profile(rating_text: str, rating_num: int, unit_ids: list[str]) -> dict[str, object]:
            return {
                "summoner": {"riot_id": "ok#vn2"},
                "ranked": {"rating_text": rating_text, "rating_numeric": rating_num},
                "matches": [
                    {
                        "placement": 2,
                        "summary": {
                            "units": [
                                {"character_id": uid, "tier": 2, "itemNames": ["DA_SpearOfShojin", "DA_JeweledGauntlet"]}
                                for uid in unit_ids
                            ]
                        },
                    }
                    for _ in range(5)
                ],
            }

        kda_prof = _make_mt_profile("GRANDMASTER I 631 LP", 3431, ["DA_Ahri19", "DA_Neeko19", "DA_Lillia19"])
        beach_prof = _make_mt_profile("MASTER I 210 LP", 3010, ["DA_Taric19", "DA_Ashe19", "DA_Graves19"])

        def _riot_handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            riot_calls.append(url_str)
            self.assertEqual(request.headers.get("X-Riot-Token"), "RGAPI-test-unit-key")
            self.assertNotIn(foreign_puuid, url_str)
            if "/riot/account/v1/accounts/by-riot-id/" in url_str:
                return httpx.Response(200, json={"puuid": riot_key_puuid, "gameName": "RF N6M", "tagLine": "139"})
            if f"/lol/spectator/tft/v5/active-games/by-puuid/{riot_key_puuid}" in url_str:
                return httpx.Response(200, json=active_game_payload)
            if "/lol/spectator/tft/v5/active-games/by-puuid/NOT-IN-GAME-PUUID" in url_str:
                return httpx.Response(404, json={"status": {"status_code": 404}})
            return httpx.Response(404, json={})

        async def _fake_fetch_metatft_player(client, name: str, tag: str, metatft_server: str, force_refresh: bool = False):
            metatft_riotid_calls.append((name, tag, metatft_server))
            if name == "SoloBeach":
                return beach_prof
            return kda_prof

        async def _fail_if_puuid_lookup(*args, **kwargs):
            metatft_puuid_calls.append(str(args))
            raise AssertionError("fetch_live_match_scout must enrich via lookup_by_riotid, not lookup_by_puuid")

        cfg = Settings.from_env()
        cfg.riot_api_key = "RGAPI-test-unit-key"
        cfg.live_match_cache_ttl_seconds = 25

        orig_live_cache = dict(player_mod._LIVE_MATCH_CACHE)
        orig_puuid_cache = dict(player_mod._RIOT_PUUID_CACHE)
        try:
            player_mod._LIVE_MATCH_CACHE.clear()
            player_mod._RIOT_PUUID_CACHE.clear()

            with (
                mock.patch.object(player_mod, "make_async_transport", return_value=httpx.MockTransport(_riot_handler)),
                mock.patch.object(player_mod, "fetch_metatft_player", side_effect=_fake_fetch_metatft_player),
                mock.patch.object(player_mod, "fetch_metatft_player_by_puuid", side_effect=_fail_if_puuid_lookup),
            ):
                # 1. Passing foreign MetaTFT PUUID MUST NOT bypass account-v1 or crash PoliteHttpClient
                res = asyncio.run(
                    player_mod.fetch_live_match_scout(
                        riot_id="RF N6M#139",
                        region="vn",
                        comps=[comp_kda, comp_beach],
                        catalog=catalog,
                        puuid=foreign_puuid,
                        refresh=True,
                        settings=cfg,
                    )
                )

                self.assertTrue(res.in_game)
                self.assertEqual(res.status, "in_game")
                self.assertEqual(res.puuid, riot_key_puuid)
                self.assertEqual(len(res.participants), 4)
                self.assertEqual(metatft_puuid_calls, [])
                self.assertEqual(
                    metatft_riotid_calls,
                    [("RF N6M", "139", "VN2"), ("CoachTFT Castro", "168", "VN2"), ("SoloBeach", "VN2", "VN2")],
                )
                self.assertTrue(any("/riot/account/v1/accounts/by-riot-id/RF%20N6M/139" in u for u in riot_calls))
                self.assertTrue(any(f"/active-games/by-puuid/{riot_key_puuid}" in u for u in riot_calls))

                # Enriched lobby players carry MetaTFT ranks & likely comps; Streamer Mode preserved
                focus_pt = next(p for p in res.participants if p.is_focused_player)
                self.assertEqual(focus_pt.riot_id, "RF N6M#139")
                self.assertIn("Đại Cao Thủ", focus_pt.rank_text)
                self.assertIn("K/DA Ahri", focus_pt.likely_comps)
                self.assertTrue(any(p.is_streamer_mode for p in res.participants))

                # contested_comps strictly requires >= 2 contesters (K/DA Ahri has 2; Beach Pop Graves has only 1)
                contested_names = {c.comp_name for c in res.contested_comps}
                self.assertIn("K/DA Ahri", contested_names)
                self.assertNotIn("Beach Pop Graves", contested_names)

                # 2. Cached RIOT_PUUID_CACHE avoids redundant account-v1 call on refresh=True
                acc_calls_before = sum(1 for u in riot_calls if "/riot/account/v1/" in u)
                res_again = asyncio.run(
                    player_mod.fetch_live_match_scout(
                        riot_id="RF N6M#139",
                        region="vn",
                        comps=[comp_kda, comp_beach],
                        catalog=catalog,
                        puuid=foreign_puuid,
                        refresh=True,
                        settings=cfg,
                    )
                )
                self.assertTrue(res_again.in_game)
                acc_calls_after = sum(1 for u in riot_calls if "/riot/account/v1/" in u)
                self.assertEqual(acc_calls_after, acc_calls_before)

                # 3. Name-only query (no #Tag) resolves via search_players_by_name
                fake_cand = [
                    player_mod.PlayerSearchCandidate(
                        riot_id="RF N6M#139",
                        game_name="RF N6M",
                        tag_line="139",
                        region="vn",
                    )
                ]
                with mock.patch.object(player_mod, "search_players_by_name", return_value=fake_cand):
                    res_notag = asyncio.run(
                        player_mod.fetch_live_match_scout(
                            riot_id="RF N6M",
                            region="vn",
                            comps=[comp_kda, comp_beach],
                            catalog=catalog,
                            refresh=False,
                            settings=cfg,
                        )
                    )
                    self.assertTrue(res_notag.in_game)
                    self.assertEqual(res_notag.riot_id, "RF N6M#139")

            # 4. _LIVE_MATCH_CACHE_MAX eviction is enforced on 404 (not_in_game) inserts too
            player_mod._LIVE_MATCH_CACHE.clear()
            for idx in range(player_mod._LIVE_MATCH_CACHE_MAX):
                player_mod._LIVE_MATCH_CACHE[f"VN2:seed{idx}#vn2"] = (
                    float(idx),
                    player_mod.LiveMatchResponse(status="not_in_game"),
                )

            def _not_in_game_handler(request: httpx.Request) -> httpx.Response:
                if "/riot/account/v1/" in str(request.url):
                    return httpx.Response(200, json={"puuid": "NOT-IN-GAME-PUUID"})
                return httpx.Response(404, json={})

            with mock.patch.object(
                player_mod,
                "make_async_transport",
                return_value=httpx.MockTransport(_not_in_game_handler),
            ):
                res_404 = asyncio.run(
                    player_mod.fetch_live_match_scout(
                        riot_id="IdlePlayer#VN2",
                        region="vn",
                        comps=[],
                        catalog=catalog,
                        refresh=True,
                        settings=cfg,
                    )
                )
            self.assertEqual(res_404.status, "not_in_game")
            self.assertLessEqual(len(player_mod._LIVE_MATCH_CACHE), player_mod._LIVE_MATCH_CACHE_MAX)
            self.assertNotIn("VN2:seed0#vn2", player_mod._LIVE_MATCH_CACHE)
        finally:
            player_mod._LIVE_MATCH_CACHE.clear()
            player_mod._LIVE_MATCH_CACHE.update(orig_live_cache)
            player_mod._RIOT_PUUID_CACHE.clear()
            player_mod._RIOT_PUUID_CACHE.update(orig_puuid_cache)

    def test_build_match_detail_preserves_emblem_traits_and_core_ordering(self) -> None:
        from app.player import build_match_detail_response

        catalog = load_static_snapshot()
        raw_match = {
            "info": {
                "game_datetime": 1_766_000_000_000,
                "game_length": 2150.0,
                "queue_id": 1100,
                "participants": [
                    {
                        "placement": 1,
                        "puuid": "p1",
                        "riotIdGameName": "CoachTFT Castro",
                        "riotIdTagline": "168",
                        "level": 9,
                        "last_round": 37,
                        "time_eliminated": 2145.0,
                        "gold_left": 5,
                        "units": [
                            {"character_id": "DA_Rell19", "tier": 2, "itemNames": ["DA_Jazz19_Emblem"]},
                            {"character_id": "DA_Rakan19", "tier": 2, "itemNames": ["DA_Jazz19_Emblem", "DA_Juggernaut19_Emblem"]},
                        ],
                        "traits": [
                            {"name": "DA_Jazz19", "num_units": 4, "style": 4, "tier_current": 3, "tier_total": 3},
                            {"name": "DA_EDM19", "num_units": 2, "style": 4, "tier_current": 1, "tier_total": 1},
                            {"name": "DA_Nunu19_UniqueTrait", "num_units": 1, "style": 3, "tier_current": 1, "tier_total": 1},
                            {"name": "DA_Rell19_UniqueTrait", "num_units": 1, "style": 3, "tier_current": 1, "tier_total": 1},
                            {"name": "DA_Zeri19_UniqueTrait", "num_units": 1, "style": 3, "tier_current": 1, "tier_total": 1},
                            {"name": "DA_DrMundo19_UniqueTrait", "num_units": 1, "style": 3, "tier_current": 1, "tier_total": 1},
                            {"name": "DA_Rakan19_UniqueTrait", "num_units": 1, "style": 3, "tier_current": 1, "tier_total": 1},
                            {"name": "DA_Bodyguard19", "num_units": 2, "style": 1, "tier_current": 1, "tier_total": 3},
                            {"name": "DA_Frontman19", "num_units": 2, "style": 1, "tier_current": 1, "tier_total": 3},
                            {"name": "DA_Juggernaut19", "num_units": 2, "style": 1, "tier_current": 1, "tier_total": 3},
                            {"name": "DA_Manager19", "num_units": 2, "style": 1, "tier_current": 1, "tier_total": 3},
                            {"name": "DA_Swiftstriker19", "num_units": 2, "style": 1, "tier_current": 1, "tier_total": 4},
                            {"name": "DA_Arcanist19", "num_units": 1, "style": 0, "tier_current": 0, "tier_total": 3},
                        ],
                    },
                    {
                        "placement": 6,
                        "puuid": "p6",
                        "riotIdGameName": "RF N6M",
                        "riotIdTagline": "139",
                        "level": 9,
                        "last_round": 28,
                        "time_eliminated": 1635.0,
                        "gold_left": 2,
                        "units": [
                            {"character_id": "DA_Taric19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Ashe19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Renekton19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Graves19", "tier": 2, "itemNames": ["DA_HandOfJustice"]},
                            {"character_id": "DA_Zac19", "tier": 2, "itemNames": ["TFT_Emblem_CHANGEME"]},
                            {"character_id": "DA_Taliyah19", "tier": 2, "itemNames": ["DA_IllBeats19_Emblem"]},
                            {"character_id": "DA_Yuumi19", "tier": 2, "itemNames": ["DA_Oceansong19_Emblem"]},
                            {"character_id": "DA_Illaoi19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Braum19", "tier": 2, "itemNames": []},
                        ],
                        "traits": [
                            {"name": "DA_OceanSong19", "num_units": 7, "style": 4, "tier_current": 3, "tier_total": 3},
                            {"name": "DA_Illbeats19", "num_units": 4, "style": 4, "tier_current": 3, "tier_total": 3},
                            {"name": "DA_Juggernaut19", "num_units": 3, "style": 1, "tier_current": 1, "tier_total": 3},
                        ],
                    },
                    {
                        # Participant without raw rp["traits"] -> fallback MUST still fold equipped emblems
                        "placement": 7,
                        "puuid": "p7",
                        "riotIdGameName": "FallbackEmblem",
                        "riotIdTagline": "VN2",
                        "level": 9,
                        "last_round": 27,
                        "time_eliminated": 1590.0,
                        "gold_left": 0,
                        "units": [
                            {"character_id": "DA_Taric19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Ashe19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Renekton19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Graves19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Zac19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Taliyah19", "tier": 2, "itemNames": ["DA_IllBeats19_Emblem"]},
                            {"character_id": "DA_Yuumi19", "tier": 2, "itemNames": ["DA_Oceansong19_Emblem"]},
                            {"character_id": "DA_Illaoi19", "tier": 2, "itemNames": []},
                            {"character_id": "DA_Braum19", "tier": 2, "itemNames": []},
                        ],
                        "traits": [],
                    },
                ],
            },
            "_metatft": {"patch": "19.2", "participant_info": []},
        }

        md = build_match_detail_response(
            "VN2_1675299113",
            raw_match,
            comps=[],
            catalog=catalog,
            region="vn",
            focus_riot_id="RF N6M#139",
        )
        p1 = next(p for p in md.participants if p.placement == 1)
        p1_map = {t.id: t for t in p1.traits}
        self.assertEqual(p1_map["DA_Jazz19"].count, 4)
        self.assertEqual(p1_map["DA_Jazz19"].style, 4)
        self.assertEqual(p1_map["DA_Juggernaut19"].count, 2)
        for core_tid in ("DA_Bodyguard19", "DA_Frontman19", "DA_Manager19", "DA_Swiftstriker19"):
            self.assertIn(core_tid, p1_map, f"Core trait {core_tid} was pushed off [:8] by unique traits")
        self.assertNotIn("DA_Arcanist19", p1_map)

        p6 = next(p for p in md.participants if p.placement == 6)
        p6_map = {t.id: t for t in p6.traits}
        self.assertTrue(p6.is_focused_player)
        self.assertEqual(p6_map["DA_OceanSong19"].count, 7)
        self.assertEqual(p6_map["DA_OceanSong19"].style, 4)
        self.assertEqual(p6_map["DA_Illbeats19"].count, 4)
        self.assertEqual(p6_map["DA_Illbeats19"].style, 4)

        p7 = next(p for p in md.participants if p.placement == 7)
        p7_map = {t.id: t for t in p7.traits}
        self.assertEqual(p7_map["DA_OceanSong19"].count, 7)
        self.assertEqual(p7_map["DA_Illbeats19"].count, 4)

    def test_search_players_filters_out_pbe1_and_invalid_regions(self) -> None:
        import app.player as player_mod

        fake_search_payload = {
            "data": [
                {
                    "riot_id": "RF N6M#139",
                    "region": "vn2",
                    "profile_icon_id": 4491,
                    "summoner_level": 504,
                    "rating": "GRANDMASTER I 631 LP",
                    "rating_numeric": 3431,
                    "rating_num_played": 263,
                },
                {
                    "riot_id": "RF N6M#139",
                    "region": "pbe1",
                    "profile_icon_id": 29,
                    "summoner_level": 30,
                    "rating": None,
                    "rating_numeric": None,
                    "rating_num_played": None,
                },
                {
                    "riot_id": "RF N6M#999",
                    "region": "xyz9",
                    "profile_icon_id": 29,
                    "summoner_level": 10,
                },
            ]
        }

        class _StubSearchClient:
            async def get_json(self, url: str) -> dict[str, object]:
                return fake_search_payload

        orig_search_cache = dict(player_mod._SEARCH_CACHE)
        try:
            player_mod._SEARCH_CACHE.clear()
            cands = asyncio.run(
                player_mod._search_candidates_with_client(_StubSearchClient(), "RF N6M", region="vn", limit=8)  # type: ignore[arg-type]
            )
            self.assertEqual(len(cands), 1)
            self.assertEqual(cands[0].riot_id, "RF N6M#139")
            self.assertEqual(cands[0].region, "vn")
            self.assertFalse(any(c.region == "pb" or "pbe" in c.region for c in cands))
        finally:
            player_mod._SEARCH_CACHE.clear()
            player_mod._SEARCH_CACHE.update(orig_search_cache)

    def test_opgg_rsc_item_pointers_resolved_and_sanitized(self) -> None:
        from app.player import (
            _extract_opgg_summoner_data,
            _normalize_raw_matches_and_ranks,
            build_match_detail_response,
        )

        # 1. Next.js Flight RSC stream with React element tuple ["$", "$L86", null, {"data": ...}]
        #    and deduplicated $47:1:props:... item pointer + broken unresolvable $99:... pointer
        flight_payload = [
            "$L84",
            [
                "$",
                "$L86",
                None,
                {
                    "data": {
                        "profile": {"puuid": "opgg-puuid-1", "gameName": "RF N6M", "tagLine": "139", "level": 504},
                        "matches": {
                            "matches": [
                                {
                                    "id": "VN2_1001",
                                    "set": 19,
                                    "placement": 1,
                                    "level": 9,
                                    "playedAt": "2026-12-17T08:00:00Z",
                                    "units": [
                                        {
                                            "key": "DA_19_Ahri",
                                            "name": "Ahri",
                                            "cost": 4,
                                            "star": 2,
                                            "items": [{"key": "DA_SpearOfShojin", "name": "Shojin"}],
                                        }
                                    ],
                                    "traits": [],
                                },
                                {
                                    "id": "VN2_1002",
                                    "set": 19,
                                    "placement": 2,
                                    "level": 8,
                                    "playedAt": "2026-12-17T07:00:00Z",
                                    "units": [
                                        {
                                            "key": "DA_19_Ahri",
                                            "name": "Ahri",
                                            "cost": 4,
                                            "star": 2,
                                            "items": [
                                                "$47:1:props:data:matches:matches:0:units:0:items:0",
                                                "$99:1:props:missing:items:9",
                                            ],
                                        }
                                    ],
                                    "traits": [],
                                },
                            ]
                        },
                    }
                },
            ],
        ]
        rsc_line = f"47:{json.dumps(flight_payload)}\n"
        html_doc = f"<script>self.__next_f.push([1,{json.dumps(rsc_line)}])</script>"
        extracted = _extract_opgg_summoner_data(html_doc)
        self.assertIsNotNone(extracted)
        assert extracted is not None
        m2_items = extracted["matches"]["matches"][1]["units"][0]["items"]
        self.assertIsInstance(m2_items[0], dict)
        self.assertEqual(m2_items[0]["key"], "DA_SpearOfShojin")
        self.assertIsNone(m2_items[1])

        # 2. _normalize_raw_matches_and_ranks prefers clean MetaTFT itemNames and drops any raw $ pointer
        corrupt_opgg = {
            "profile": {"puuid": "opgg-p", "gameName": "RF N6M", "tagLine": "139", "level": 504},
            "matches": {
                "matches": [
                    {
                        "id": "VN2_2001",
                        "set": 19,
                        "placement": 1,
                        "level": 9,
                        "playedAt": "2026-12-17T08:00:00Z",
                        "units": [
                            {
                                "key": "DA_19_Ahri",
                                "name": "Ahri",
                                "cost": 4,
                                "star": 2,
                                "items": ["$47:1:props:data:matches:matches:0:units:7:items:1"],
                            }
                        ],
                        "traits": [],
                    },
                    {
                        "id": "VN2_2002",
                        "set": 19,
                        "placement": 3,
                        "level": 8,
                        "playedAt": "2026-12-17T07:00:00Z",
                        "units": [
                            {
                                "key": "DA_19_Ahri",
                                "name": "Ahri",
                                "cost": 4,
                                "star": 2,
                                "items": ["DA_WarmogsArmor", "$47:1:props:data:matches:matches:0:units:4:items:0"],
                            }
                        ],
                        "traits": [],
                    },
                ]
            },
        }
        clean_metatft = {
            "summoner": {"puuid": "mt-p", "riot_id": "RF N6M#139", "summoner_level": 504},
            "matches": [
                {
                    "riot_match_id": "VN2_2001",
                    "tft_set": "TFTSet19",
                    "placement": 1,
                    "match_timestamp": 1_766_000_000_000,
                    "summary": {
                        "level": 9,
                        "units": [
                            {
                                "character_id": "DA_19_Ahri",
                                "tier": 2,
                                "itemNames": ["DA_SpearOfShojin", "DA_JeweledGauntlet"],
                            }
                        ],
                    },
                }
            ],
        }
        norm = _normalize_raw_matches_and_ranks(corrupt_opgg, clean_metatft, "vn", "RF N6M", "139")
        by_id = {m["id"]: m for m in norm["matches"]}
        self.assertEqual(by_id["VN2_2001"]["units"][0]["items"], ["DA_SpearOfShojin", "DA_JeweledGauntlet"])
        self.assertEqual(by_id["VN2_2002"]["units"][0]["items"], ["DA_WarmogsArmor"])

        # 3. Direct defense-in-depth inside build_player_analysis & build_match_detail_response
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
            core_items={"DA_19_Ahri": ["DA_SpearOfShojin", "DA_JeweledGauntlet"]},
            traits=catalog.compute_traits(["DA_19_Ahri", "DA_19_Neeko", "DA_19_Lillia", "DA_19_Seraphine", "DA_19_Lux"]),
            augments_suggested=[],
            early_game="",
            level_up_plan=[],
            source="test",
            sources_contributing=["test"],
            patch="19.2",
            fetched_at="2026-12-17T00:00:00Z",
        )
        dirty_bundle = {
            **norm,
            "matches": [
                {
                    "id": "VN2_3001",
                    "played_at": "2026-12-17T08:00:00Z",
                    "placement": 1,
                    "level": 8,
                    "last_round": 35,
                    "units": [
                        {
                            "key": "DA_19_Ahri",
                            "name": "Ahri",
                            "cost": 4,
                            "star": 2,
                            "items": [
                                "DA_SpearOfShojin",
                                "$47:1:props:data:matches:matches:0:units:7:items:1",
                                "DA_JeweledGauntlet",
                            ],
                        },
                        {"key": "DA_19_Neeko", "name": "Neeko", "cost": 3, "star": 2, "items": []},
                        {"key": "DA_19_Lillia", "name": "Lillia", "cost": 1, "star": 2, "items": []},
                    ],
                    "traits": [],
                    "augments": ["$47:1:props:aug:0"],
                }
            ],
        }
        analysis = asyncio.run(build_player_analysis(dirty_bundle, [comp_kda], catalog))
        ahri_u = analysis.matches[0].units[0]
        self.assertEqual(ahri_u.items, ["DA_SpearOfShojin", "DA_JeweledGauntlet"])
        self.assertFalse(any("$" in x for x in ahri_u.items + ahri_u.item_names + ahri_u.item_icons))
        self.assertEqual(analysis.matches[0].bis_alignment, 100.0)
        self.assertEqual(analysis.matches[0].augments, [])

        md = build_match_detail_response(
            "VN2_3001",
            {
                "info": {
                    "participants": [
                        {
                            "placement": 1,
                            "puuid": "p1",
                            "riotIdGameName": "RF N6M",
                            "riotIdTagline": "139",
                            "level": 8,
                            "units": [
                                {
                                    "character_id": "DA_19_Ahri",
                                    "tier": 2,
                                    "itemNames": ["DA_SpearOfShojin", "$47:1:props:data:bad"],
                                }
                            ],
                            "traits": [],
                        }
                    ]
                }
            },
            comps=[comp_kda],
            catalog=catalog,
        )
        self.assertEqual(md.participants[0].units[0].items, ["DA_SpearOfShojin"])


class EmblemAdvisorTests(unittest.TestCase):
    """Verify unlimited emblem advisor endpoints, TFT holder rules, vertical focus, and Builder integration."""

    def test_emblems_catalog_and_advisor_unlimited_emblems(self) -> None:
        application = create_app()
        with TestClient(application) as client:
            emb_resp = client.get("/api/emblems")
            self.assertEqual(emb_resp.status_code, 200, emb_resp.text)
            emblems = emb_resp.json()
            self.assertGreaterEqual(len(emblems), 20)
            emblem_by_id = {e["id"]: e for e in emblems}
            self.assertIn("DA_Manager19_Emblem", emblem_by_id)
            self.assertIn("TFT_Emblem_CHANGEME", emblem_by_id)
            self.assertEqual(emblem_by_id["TFT_Emblem_CHANGEME"]["trait_id"], "DA_Prodigy19")
            self.assertEqual(emblem_by_id["DA_Oceansong19_Emblem"]["trait_id"], "DA_OceanSong19")
            self.assertEqual(emblem_by_id["DA_IllBeats19_Emblem"]["trait_id"], "DA_Illbeats19")

            # Fetch champion catalog for strict native-trait conflict verification
            champs_resp = client.get("/api/champions")
            self.assertEqual(champs_resp.status_code, 200)
            champ_traits = {c["id"]: set(c["traits"]) for c in champs_resp.json()}

            # Validation boundaries: 0 emblems or unknown emblem -> 422 (NO upper emblem cap!)
            self.assertEqual(client.post("/api/emblem-advisor", json={"emblems": []}).status_code, 422)
            self.assertEqual(
                client.post(
                    "/api/emblem-advisor",
                    json={"emblems": ["NON_EXISTENT_EMBLEM_XYZ"]},
                ).status_code,
                422,
            )

            scenarios = [
                # 1 emblem unlocking emblem-gated 4 Manager prismatic breakpoint
                (["DA_Manager19_Emblem"], 8, "optimal", "DA_Manager19", 4),
                # 2 stacked K/DA emblems -> 7+ K/DA or 10 K/DA prismatic chase
                (["DA_KDA19_Emblem", "DA_KDA19_Emblem"], 8, "vertical", "DA_KDA19", 7),
                # 2 mixed emblems -> focused duo-vertical using bridge unit Viego
                (["DA_Pentakill19_Emblem", "DA_Mosher19_Emblem"], 8, "optimal", "DA_Pentakill19", 5),
                # 3 stacked Ionic Spark emblems -> 10 Ionic Spark prismatic chase
                (["DA_IonicSpark19_Emblem"] * 3, 9, "optimal", "DA_IonicSpark19", 7),
                # 6 stacked K/DA emblems (beyond old cap of 5!) -> hits 7+ or 10 K/DA cleanly
                (["DA_KDA19_Emblem"] * 6, 8, "optimal", "DA_KDA19", 7),
                # 8 mixed emblems across 4 traits -> clean holder allocation without cap error
                (
                    [
                        "DA_KDA19_Emblem",
                        "DA_KDA19_Emblem",
                        "DA_Arcanist19_Emblem",
                        "DA_Arcanist19_Emblem",
                        "DA_Bodyguard19_Emblem",
                        "DA_Bodyguard19_Emblem",
                        "DA_Manager19_Emblem",
                        "TFT_Emblem_CHANGEME",
                    ],
                    9,
                    "optimal",
                    "DA_KDA19",
                    5,
                ),
                # 10 stacked Bodyguard emblems on Lv.8 board -> places max valid holders cleanly
                (["DA_Bodyguard19_Emblem"] * 10, 8, "vertical", "DA_Bodyguard19", 6),
            ]

            for emb_ids, lvl, mode, expected_tid, min_bp in scenarios:
                resp = client.post(
                    "/api/emblem-advisor",
                    json={
                        "emblems": emb_ids,
                        "target_level": lvl,
                        "focus_mode": mode,
                        "max_results": 6,
                    },
                )
                self.assertEqual(resp.status_code, 200, f"Scenario {emb_ids} failed: {resp.text}")
                payload = resp.json()
                self.assertEqual(len(payload["selected_emblems"]), len(emb_ids))
                self.assertGreaterEqual(len(payload["results"]), 1, f"No results for {emb_ids}")

                top = payload["results"][0]
                prog_by_tid = {p["trait_id"]: p for p in top["emblem_trait_progress"]}
                self.assertIn(expected_tid, prog_by_tid)
                self.assertGreaterEqual(prog_by_tid[expected_tid]["active_breakpoint"] or 0, min_bp)

                # Enforce strict TFT emblem holder & positioning rules across EVERY recommendation
                for rec in payload["results"]:
                    pos_vals = list(rec["positioning"].values())
                    self.assertEqual(len(pos_vals), len(set(pos_vals)), f"Duplicate hex slot in {rec['name']}")
                    for slot in pos_vals:
                        self.assertTrue(0 <= slot < 28)

                    for holder in rec["emblem_holders"]:
                        cid = holder["champion_id"]
                        self.assertIn(cid, rec["champions"])
                        eids = holder["emblem_ids"]
                        self.assertLessEqual(len(eids), 3)
                        self.assertEqual(len(eids), len(set(eids)), f"Duplicate identical emblem on {cid}")
                        for eid in eids:
                            tid = emblem_by_id[eid]["trait_id"]
                            self.assertNotIn(
                                tid,
                                champ_traits.get(cid, set()),
                                f"Holder {cid} already natively has trait {tid}",
                            )

            # Verify Builder /api/suggest also folds owned emblems into active_traits
            sug_resp = client.post(
                "/api/suggest",
                json={
                    "champions": ["DA_Alune19", "DA_Leona19", "DA_DrMundo19", "DA_Ahri19"],
                    "items": ["DA_Manager19_Emblem"],
                    "level": 8,
                },
            )
            self.assertEqual(sug_resp.status_code, 200, sug_resp.text)
            active_by_id = {t["id"]: t for t in sug_resp.json()["active_traits"]}
            self.assertIn("DA_Manager19", active_by_id)
            self.assertEqual(active_by_id["DA_Manager19"]["count"], 4)
            self.assertEqual(active_by_id["DA_Manager19"]["active_breakpoint"], 4)

    def test_emblem_advisor_enforces_tank_and_carry_balance(self) -> None:
        """Every recommended emblem comp must balance true frontline tanks and damage carries."""
        from app.emblem_advisor import (
            _build_trait_progress,
            _compute_traits_with_emblems,
            _score_emblem_recommendation,
            list_emblem_infos,
            resolve_emblem_ref,
        )
        from collections import Counter

        application = create_app()
        with TestClient(application) as client:
            champs = client.get("/api/champions").json()
            role_by_id = {c["id"]: (c.get("role") or "").lower() for c in champs}

            balance_scenarios = [
                # Exact user-reported offensive 3-emblem combo (previously produced 0 tanks / 8 carries!)
                (["DA_Hitmaker19_Emblem", "DA_Renegade19_Emblem", "DA_TrueDamage19_Emblem"], 8),
                (["DA_Hitmaker19_Emblem", "DA_Renegade19_Emblem", "DA_TrueDamage19_Emblem"], 7),
                # Single offensive traits with 0 native tanks
                (["DA_Hitmaker19_Emblem"], 8),
                (["DA_Renegade19_Emblem"], 8),
                (["DA_Swiftstriker19_Emblem"], 8),
                (["DA_Mosher19_Emblem"], 8),
                (["DA_TrueDamage19_Emblem"], 8),
                # Multi-offensive combos
                (["DA_Hitmaker19_Emblem", "DA_Swiftstriker19_Emblem"], 8),
                # Pure tank emblems must still retain real carries
                (["DA_Bodyguard19_Emblem"], 8),
                (["DA_Bodyguard19_Emblem"] * 5, 8),
                (["DA_Juggernaut19_Emblem"] * 3, 8),
            ]

            for emb_ids, lvl in balance_scenarios:
                resp = client.post(
                    "/api/emblem-advisor",
                    json={"emblems": emb_ids, "target_level": lvl, "focus_mode": "optimal", "max_results": 5},
                )
                self.assertEqual(resp.status_code, 200, f"Balance test {emb_ids} failed: {resp.text}")
                recs = resp.json()["results"]
                self.assertGreaterEqual(len(recs), 1)
                for rec in recs:
                    tanks = [cid for cid in rec["champions"] if "tank" in role_by_id.get(cid, "")]
                    carries = [cid for cid in rec["champions"] if "tank" not in role_by_id.get(cid, "")]
                    self.assertGreaterEqual(
                        len(tanks),
                        2,
                        f"Unbalanced frontline (<2 true tanks) for {emb_ids} -> {rec['name']}: {rec['champions']}",
                    )
                    self.assertGreaterEqual(
                        len(carries),
                        2,
                        f"Unbalanced damage (<2 carries) for {emb_ids} -> {rec['name']}: {rec['champions']}",
                    )
                    # Never describe a melee fighter/assassin/tank as a backline marksman
                    for holder in rec["emblem_holders"]:
                        h_role = role_by_id.get(holder["champion_id"], "")
                        if any(tok in h_role for tok in ("tank", "fighter", "assassin")):
                            self.assertNotIn(
                                "Xạ thủ/chủ lực tuyến sau",
                                holder.get("reason", ""),
                                f"Misleading Hitmaker reason on melee/tank {holder}",
                            )

        # Direct scoring safeguard: 0-tank glass-cannon board can NEVER earn S+/S/A
        catalog = load_static_snapshot(Settings.from_env().snapshot_dir / "static_set19.json", env="live")
        all_embs = list_emblem_infos(catalog)
        sel = [
            resolve_emblem_ref(ref, all_embs)
            for ref in ("DA_Hitmaker19_Emblem", "DA_Renegade19_Emblem", "DA_TrueDamage19_Emblem")
        ]
        sel_valid = [e for e in sel if e is not None]
        emb_counts = Counter(e.trait_id for e in sel_valid)
        glass_cannon = [
            "DA_Senna19",
            "DA_Qiyana19",
            "DA_MissFortune19",
            "DA_Jinx19",
            "DA_Pyke19",
            "DA_Graves19",
            "DA_Aurora19",
            "DA_Gwen19",
        ]
        traits_gc = _compute_traits_with_emblems(glass_cannon, emb_counts, catalog)
        prog_gc = _build_trait_progress(glass_cannon, emb_counts, catalog, 8)
        score_gc, tier_gc = _score_emblem_recommendation(
            progress_list=prog_gc,
            traits_after=traits_gc,
            placed_emblems=3,
            total_emblems=3,
            holders=[],
            champ_ids=glass_cannon,
            catalog=catalog,
            focus_mode="optimal",
            meta_comp=None,
        )
        self.assertNotIn(tier_gc, {"S+", "S", "A"}, f"0-tank board must be capped at B/C, got {tier_gc} ({score_gc})")
        self.assertLess(score_gc, 70.0)

    def test_emblem_advisor_early_defense_all_emblems(self) -> None:
        """Every synthesized and adapted meta emblem rec must include a legal, cheap Stage 2-5 early_defense plan."""
        application = create_app()
        with TestClient(application) as client:
            champs = {c["id"]: c for c in client.get("/api/champions").json()}
            emblems = client.get("/api/emblems").json()
            emb_by_id = {e["id"]: e for e in emblems}
            self.assertGreaterEqual(len(emblems), 20)

            combos: list[list[str]] = [[e["id"]] for e in emblems] + [
                ["DA_KDA19_Emblem", "DA_KDA19_Emblem"],
                ["DA_Bodyguard19_Emblem", "DA_Arcanist19_Emblem"],
                ["DA_Jazz19_Emblem", "DA_Renegade19_Emblem"],
            ]
            for emb_ids in combos:
                resp = client.post(
                    "/api/emblem-advisor",
                    json={"emblems": emb_ids, "target_level": 8, "focus_mode": "optimal", "max_results": 4},
                )
                self.assertEqual(resp.status_code, 200, f"Failed for {emb_ids}: {resp.text}")
                results = resp.json()["results"]
                self.assertGreaterEqual(len(results), 1)
                for rec in results:
                    ed = rec.get("early_defense")
                    self.assertIsNotNone(ed, f"Missing early_defense on {rec['id']} for {emb_ids}")
                    self.assertEqual(ed["target_level"], 5)
                    self.assertEqual(len(ed["champions"]), 5)
                    self.assertEqual(len(set(ed["positioning"].values())), 5)
                    self.assertTrue(ed["team_planner_code"].startswith("02"))
                    self.assertGreaterEqual(len(ed["tips"]), 2)
                    self.assertGreaterEqual(ed["total_gold_cost"], 5)
                    self.assertLessEqual(ed["total_gold_cost"], 15)
                    for cid in ed["champions"]:
                        ch = champs[cid]
                        self.assertLessEqual(ch["cost"], 3, f"Early def used high-cost unit {cid}")
                        self.assertFalse(ch.get("is_unlockable"), f"Early def used unlockable unit {cid}")
                    for slot in ed["positioning"].values():
                        self.assertTrue(0 <= slot < 28)
                    for holder in ed["emblem_holders"]:
                        self.assertIn(holder["champion_id"], ed["champions"])
                        for eid in holder["emblem_ids"]:
                            tid = emb_by_id[eid]["trait_id"]
                            self.assertNotIn(tid, champs[holder["champion_id"]]["traits"])
                    for tp in ed["transfer_plan"]:
                        self.assertIn(tp["early_champ"], ed["champions"])
                        self.assertIn(tp["emblem_id"], emb_by_id)

    def test_web_app_js_has_no_undefined_client_helper_calls(self) -> None:
        """Guard static-mode parity in web/app.js against undefined *Client() helper typos."""
        src = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        defs = set(re.findall(r"\b(?:function|const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*Client)\b", src))
        refs = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*Client)\s*\(", src))
        missing = sorted(refs - defs)
        self.assertEqual(missing, [], f"Undefined *Client() helper calls in web/app.js: {missing}")
        self.assertNotIn("isTankOrFrontlineClient", src)


class TeamPlannerCodeTests(unittest.TestCase):
    """Verify official Riot Set 19 Team Planner v2 codes (02 + 10x3hex + TFTSet19)."""

    def test_live_champions_comps_and_emblem_recs_have_valid_team_planner_codes(self) -> None:
        code_re = re.compile(r"^02[0-9a-f]{30}TFTSet19$")
        hex_re = re.compile(r"^[0-9a-f]{3}$")

        application = create_app()
        with TestClient(application) as client:
            champs_resp = client.get("/api/champions")
            self.assertEqual(champs_resp.status_code, 200)
            champs = champs_resp.json()
            self.assertGreaterEqual(len(champs), 94)
            for ch in champs:
                self.assertRegex(
                    ch.get("team_planner_code", ""),
                    hex_re,
                    f"Missing/invalid 3-hex team_planner_code for {ch['id']}",
                )

            comps_resp = client.get("/api/comps")
            self.assertEqual(comps_resp.status_code, 200)
            comps = comps_resp.json()
            self.assertGreaterEqual(len(comps), 10)
            for comp in comps:
                tp = comp.get("team_planner_code", "")
                self.assertRegex(tp, code_re, f"Invalid team_planner_code for comp {comp['id']}: {tp!r}")
                self.assertEqual(len(tp), 40)

            emb_resp = client.post(
                "/api/emblem-advisor",
                json={"emblems": ["DA_KDA19_Emblem"], "target_level": 8, "focus_mode": "optimal"},
            )
            self.assertEqual(emb_resp.status_code, 200)
            for rec in emb_resp.json()["results"]:
                tp = rec.get("team_planner_code", "")
                self.assertRegex(tp, code_re, f"Invalid team_planner_code for emblem rec {rec['id']}: {tp!r}")

    def test_team_planner_code_dedup_and_10_slot_padding(self) -> None:
        catalog = load_static_snapshot(Settings.from_env().snapshot_dir / "static_set19.json", env="live")
        # Duplicate + fewer than 10 units pads with 000 to exactly 40 chars
        c_small = catalog.build_team_planner_code(["DA_19_Ahri", "DA_19_Ahri", "DA_Amumu19"])
        self.assertTrue(c_small.startswith("02"))
        self.assertTrue(c_small.endswith("TFTSet19"))
        self.assertEqual(len(c_small), 40)
        self.assertEqual(c_small[8:32], "000" * 8)

        # More than 10 units caps cleanly at 10 unique 3-hex slots
        twelve_ids = list(catalog.champions.keys())[:12]
        c_max = catalog.build_team_planner_code(twelve_ids)
        self.assertEqual(len(c_max), 40)
        self.assertNotIn("000", c_max[2:32])


class KnowledgeBaseTests(unittest.TestCase):
    """Verify Set 19 Knowledge Base completeness, canonical IDs, API/JSON export, player & board AI engines."""

    REQUIRED_TOP_KEYS = (
        "set",
        "set_name_vi",
        "patch",
        "item_meta_changes",
        "item_tier_list",
        "item_rules",
        "champion_item_synergies",
        "unlock_rules",
        "tempo_hacks",
        "augment_artifact_synergies",
        "comp_archetypes",
        "flex_tanks",
        "positioning_rules",
        "counter_positioning",
        "champion_bis",
    )

    def _load_real_catalog(self) -> StaticCatalog:
        return load_static_snapshot(Settings.from_env().snapshot_dir / "static_set19.json", env="live")

    def test_kb_all_five_sections_canonical_ids_icons_and_hygiene(self) -> None:
        from app.knowledge_base import build_kb_export_payload

        catalog = self._load_real_catalog()
        kb = build_kb_export_payload(catalog)

        for key in self.REQUIRED_TOP_KEYS:
            self.assertIn(key, kb, f"Missing top-level KB key: {key}")

        self.assertEqual(kb["set"], 19)
        self.assertEqual(kb["set_name_vi"], "Nhạc Hội Muôn Màu")
        self.assertEqual(len(kb["item_meta_changes"]), 6)
        self.assertEqual(
            {tier: len(rows) for tier, rows in kb["item_tier_list"].items()},
            {"S": 8, "A": 9, "B": 10, "C": 8},
        )
        self.assertGreaterEqual(len(kb["item_rules"]), 8)
        self.assertGreaterEqual(len(kb["champion_item_synergies"]), 6)
        self.assertEqual(len(kb["unlock_rules"]), 6)
        self.assertEqual(len(kb["tempo_hacks"]), 6)
        self.assertGreaterEqual(len(kb["augment_artifact_synergies"]), 10)
        self.assertEqual(len(kb["comp_archetypes"]), 14)
        self.assertEqual(len(kb["flex_tanks"]["top_flex"]), 5)
        self.assertEqual(len(kb["flex_tanks"]["traps"]), 2)
        self.assertEqual(len(kb["positioning_rules"]), 19)
        self.assertEqual(len(kb["counter_positioning"]), 4)
        self.assertEqual(len(kb["champion_bis"]), len(catalog.champions))

        # Verify every single referenced ID resolves to a canonical Set 19 entity
        for entry in kb["item_meta_changes"]:
            self.assertIn(entry["item_id"], catalog.items)
            self.assertTrue(entry["icon_url"].startswith("/static/assets/"))
        for rows in kb["item_tier_list"].values():
            for row in rows:
                self.assertIn(row["item_id"], catalog.items)
                self.assertTrue(row["icon_url"].startswith("/static/assets/"))
        for syn in kb["champion_item_synergies"]:
            self.assertIn(syn["champion_id"], catalog.champions)
            for it in syn["recommended_items"] + syn["avoid_items"]:
                self.assertIn(it["item_id"], catalog.items)
        for u in kb["unlock_rules"]:
            if u["champion_id"]:
                self.assertIn(u["champion_id"], catalog.champions)
            for cid in u["related_champion_ids"]:
                self.assertIn(cid, catalog.champions)
            for tid in u["related_trait_ids"]:
                self.assertIn(tid, catalog.traits)
        for syn in kb["augment_artifact_synergies"]:
            for aid in syn["augment_ids"]:
                self.assertIn(aid, catalog.augments)
            for iid in syn["item_ids"]:
                self.assertIn(iid, catalog.items)
            for cid in syn["champion_ids"]:
                self.assertIn(cid, catalog.champions)
            for tid in syn["trait_ids"]:
                self.assertIn(tid, catalog.traits)
        for arch in kb["comp_archetypes"]:
            for cid in arch["key_champion_ids"]:
                self.assertIn(cid, catalog.champions)
            for tid in arch["key_trait_ids"]:
                self.assertIn(tid, catalog.traits)
        for group in ("top_flex", "traps"):
            for t in kb["flex_tanks"][group]:
                self.assertIn(t["champion_id"], catalog.champions)
        for p in kb["positioning_rules"]:
            for cid in p["champion_ids"]:
                self.assertIn(cid, catalog.champions)
            for tid in p["trait_ids"]:
                self.assertIn(tid, catalog.traits)
        for cid, bis in kb["champion_bis"].items():
            self.assertIn(cid, catalog.champions)
            for it in bis["items"] + bis["alt_items"] + bis["avoid_items"]:
                self.assertIn(it["item_id"], catalog.items)

        # Specific critical Set 19 mechanics must be encoded accurately
        sona_bis = kb["champion_bis"]["DA_Sona19"]
        sona_avoid_ids = {it["item_id"] for it in sona_bis["avoid_items"]}
        self.assertEqual(sona_avoid_ids, {"DA_SpearOfShojin", "DA_NashorsTooth"})

        karthus_avoid_ids = {it["item_id"] for it in kb["champion_bis"]["DA_Karthus19"]["avoid_items"]}
        self.assertEqual(karthus_avoid_ids, {"DA_SpearOfShojin", "DA_BlueBuff"})

        qiyana_items = [it["item_id"] for it in kb["champion_bis"]["DA_Qiyana19"]["items"]]
        self.assertIn("DA_Deathblade", qiyana_items)

        # Strict guardrails: zero data-source mentions or data:image URIs in KB text
        serialized = json.dumps(kb, ensure_ascii=False)
        self.assertNotIn("data:image/", serialized.lower())
        self.assertNotIn("http://", serialized.lower())
        text_no_urls = re.sub(r"https?://[^\s\"<>]+", "", serialized).lower()
        for forbidden in (
            "metatft",
            "op.gg",
            "tftacademy",
            "tftactics",
            "tactics.tools",
            "ddragon",
            "data dragon",
            "nguồn dữ liệu",
        ):
            self.assertNotIn(forbidden, text_no_urls, f"Forbidden visible source word in KB: {forbidden}")

    def test_api_knowledge_and_static_json_export(self) -> None:
        kb_json_path = ROOT / "web" / "data" / "knowledge_base.json"
        self.assertTrue(kb_json_path.is_file(), "web/data/knowledge_base.json must be generated by scripts/build_data.py")
        file_payload = json.loads(kb_json_path.read_text(encoding="utf-8"))

        application = create_app()
        with TestClient(application) as client:
            resp = client.get("/api/knowledge")
            self.assertEqual(resp.status_code, 200, resp.text)
            api_payload = resp.json()

        for key in self.REQUIRED_TOP_KEYS:
            self.assertIn(key, api_payload)
            self.assertIn(key, file_payload)
        self.assertEqual(api_payload["set"], 19)
        self.assertEqual(len(api_payload["comp_archetypes"]), 14)
        self.assertEqual(len(api_payload["positioning_rules"]), 19)
        self.assertEqual(len(api_payload["counter_positioning"]), 4)
        self.assertEqual(len(file_payload["champion_bis"]), len(api_payload["champion_bis"]))

    def test_player_kb_analysis_detects_sona_antiheal_slayer_traps_and_bis_fallback(self) -> None:
        from app.knowledge_base import build_gemini_kb_context

        catalog = self._load_real_catalog()
        # Use a minimal comps list so DA_Sona19 has < 3 comp votes and triggers Section 5 BiS fallback
        sample_comp = Comp(
            id="sona-test",
            name="Sona Max Cap",
            tier="S",
            win_rate=18.0,
            top4_rate=62.0,
            avg_placement=3.6,
            pick_rate=1.2,
            champions=["DA_Sona19", "DA_Viego19", "DA_Shyvana19", "DA_Alistar19", "DA_Locke19"],
            core_items={"DA_Sona19": ["DA_BlueBuff"]},
            traits=catalog.compute_traits(["DA_Sona19", "DA_Viego19", "DA_Shyvana19", "DA_Alistar19", "DA_Locke19"]),
            augments_suggested=[],
            early_game="",
            early_champions=[],
            level_up_plan=[],
            positioning={},
            source="test",
            sources_contributing=["test"],
            stats_formula="weighted",
            patch="19.2",
            fetched_at="2026-12-16T10:00:00Z",
        )
        raw_bundle = {
            "riot_id": "KBTest#VN",
            "game_name": "KBTest",
            "tag_line": "VN",
            "region": "vn",
            "summoner_level": 90,
            "profile_icon_id": 29,
            "updated_at": "2026-12-16T15:00:00Z",
            "sources_used": ["metatft"],
            "ranks": [],
            "previous_seasons": [],
            "season_summary": {"games": 3, "placements": [0, 0, 0, 0, 1, 1, 1, 0]},
            "matches": [
                {
                    "id": "VN2_KB_1",
                    "played_at": "2026-12-16T14:00:00Z",
                    "placement": 6,
                    "level": 9,
                    "last_round": 31,
                    "gold_left": 5,
                    "damage_dealt": 60,
                    "duration_seconds": 1800,
                    "queue_name": "Xếp hạng",
                    "patch": "19.2",
                    "units": [
                        {"key": "DA_Sona19", "name": "Sona", "cost": 7, "star": 2, "items": ["DA_SpearOfShojin", "DA_NashorsTooth", "DA_JeweledGauntlet"]},
                        {"key": "DA_Viego19", "name": "Viego", "cost": 3, "star": 2, "items": ["DA_GuinsoosRageblade", "DA_Quicksilver"]},
                        {"key": "DA_Shyvana19", "name": "Shyvana", "cost": 4, "star": 2, "items": ["DA_GargoyleStoneplate", "DA_DragonsClaw"]},
                        {"key": "DA_Alistar19", "name": "Alistar", "cost": 4, "star": 2, "items": []},
                    ],
                    "traits": [],
                    "augments": [],
                },
                {
                    "id": "VN2_KB_2",
                    "played_at": "2026-12-16T13:00:00Z",
                    "placement": 7,
                    "level": 9,
                    "last_round": 29,
                    "gold_left": 4,
                    "damage_dealt": 50,
                    "duration_seconds": 1700,
                    "queue_name": "Xếp hạng",
                    "patch": "19.2",
                    "units": [
                        {"key": "DA_Sona19", "name": "Sona", "cost": 7, "star": 1, "items": ["DA_SpearOfShojin", "DA_AdaptiveHelm"]},
                        {"key": "DA_Shyvana19", "name": "Shyvana", "cost": 4, "star": 2, "items": ["DA_WarmogsArmor", "DA_BrambleVest"]},
                        {"key": "DA_Locke19", "name": "Locke", "cost": 4, "star": 2, "items": ["DA_EdgeOfNight"]},
                    ],
                    "traits": [],
                    "augments": [],
                },
                {
                    "id": "VN2_KB_3",
                    "played_at": "2026-12-16T12:00:00Z",
                    "placement": 5,
                    "level": 8,
                    "last_round": 30,
                    "gold_left": 2,
                    "damage_dealt": 75,
                    "duration_seconds": 1750,
                    "queue_name": "Xếp hạng",
                    "patch": "19.2",
                    "units": [
                        {"key": "DA_Sona19", "name": "Sona", "cost": 7, "star": 2, "items": ["DA_NashorsTooth", "DA_JeweledGauntlet"]},
                        {"key": "DA_Alistar19", "name": "Alistar", "cost": 4, "star": 2, "items": ["DA_GargoyleStoneplate"]},
                    ],
                    "traits": [],
                    "augments": [],
                },
            ],
        }

        analysis = asyncio.run(build_player_analysis(raw_bundle, [sample_comp], catalog))
        kb_ins = analysis.flex_profile.get("kb_insights")
        self.assertIsNotNone(kb_ins)
        audit = kb_ins["item_audit"]
        self.assertEqual(audit["total_games"], 3)
        self.assertEqual(audit["anti_heal_games"], 0)
        self.assertGreater(audit["c_tier_count"], 0)

        warn_titles = [w["title"] for w in audit["warnings"]]
        self.assertTrue(any("Sona" in t for t in warn_titles), f"Expected Sona warning, got {warn_titles}")
        self.assertTrue(any("Giảm Hồi Máu" in t for t in warn_titles), f"Expected anti-heal warning, got {warn_titles}")
        self.assertTrue(any("Đồ Tể" in t for t in warn_titles), f"Expected Slayer AS trap warning, got {warn_titles}")
        self.assertTrue(any("Shyvana" in t for t in warn_titles), f"Expected Shyvana solo tank trap warning, got {warn_titles}")
        self.assertTrue(
            any(t["champion_id"] == "DA_Shyvana19" for t in kb_ins["flex_tank_notes"]["detected_traps"]),
            "Expected Shyvana in detected_traps",
        )

        # Coaching tips must include injected KB tips
        self.assertTrue(
            any(tip.category == "Cẩm Nang Mùa 19" and "Sona" in tip.title for tip in analysis.coaching_tips),
            f"Expected KB Sona coaching tip in {[t.title for t in analysis.coaching_tips]}",
        )

        # Top carry BiS enrichment & fallback to Section 5 BiS (< 3 comp votes)
        tc_bis = analysis.flex_profile["top_carry_bis"]
        self.assertIsNotNone(tc_bis)
        self.assertEqual(tc_bis["champion"]["id"], "DA_Sona19")
        self.assertEqual(len(tc_bis["meta_bis_items"]), 3)
        self.assertEqual(len(tc_bis["kb_bis_items"]), 3)
        self.assertEqual({it["id"] for it in tc_bis["kb_avoid_items"]}, {"DA_SpearOfShojin", "DA_NashorsTooth"})
        self.assertIn("Shojin", tc_bis["kb_note"])

        # AP opener branch uses Set 19 S-tier items (NOT DA_NashorsTooth)
        ap_branch = next(b for b in analysis.flex_profile["pivot_branches"] if b["key"] == "ap")
        ap_item_ids = [it["id"] for it in ap_branch["opener_items"]]
        self.assertEqual(ap_item_ids, ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"])

        # Positioning checklist matched played units (Alistar, Locke) & all 4 counters present
        pos_ids = {p["id"] for p in kb_ins["positioning_checklist"]}
        self.assertIn("pos_alistar", pos_ids)
        self.assertIn("pos_locke", pos_ids)
        self.assertEqual(len(kb_ins["counter_positioning"]), 4)

        # Gemini KB context helper produces clean compact text
        ctx = build_gemini_kb_context(kb_ins, "DA_Sona19", ["Sona Max Cap"], catalog)
        self.assertIn("Sona", ctx)
        self.assertNotIn("MetaTFT", ctx)

        # 0-game starter player still gets populated starter kb_insights
        zero_bundle = {**raw_bundle, "season_summary": {}, "matches": []}
        starter = asyncio.run(build_player_analysis(zero_bundle, [sample_comp], catalog))
        starter_kb = starter.flex_profile.get("kb_insights")
        self.assertIsNotNone(starter_kb)
        self.assertTrue(starter_kb["summary"])
        self.assertGreaterEqual(len(starter_kb["champion_bis_guides"]), 4)
        self.assertGreaterEqual(len(starter_kb["positioning_checklist"]), 4)
        self.assertEqual(len(starter_kb["counter_positioning"]), 4)
        self.assertEqual(len(starter_kb["flex_tank_notes"]["top_flex"]), 5)
        self.assertEqual(len(starter_kb["flex_tank_notes"]["traps"]), 2)

    def test_suggest_endpoint_returns_kb_board_insights(self) -> None:
        application = create_app()
        with TestClient(application) as client:
            resp = client.post(
                "/api/suggest",
                json={
                    "champions": [
                        "DA_Sona19",
                        "DA_Alistar19",
                        "DA_Locke19",
                        "DA_Janna19",
                        "DA_Graves19",
                        "DA_Shyvana19",
                        "DA_Viego19",
                    ],
                    "items": [
                        "DA_SpearOfShojin",
                        "DA_GuinsoosRageblade",
                        "DA_GargoyleStoneplate",
                    ],
                    "augments": ["DA_JeweledLotus_I"],
                    "level": 8,
                    "min_match_score": 0.0,
                },
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            payload = resp.json()

        insights = payload.get("kb_board_insights")
        self.assertIsInstance(insights, list)
        self.assertGreaterEqual(len(insights), 5)

        ids = {ins["id"] for ins in insights}
        self.assertIn("board_warn_sona_bad_items", ids)
        self.assertIn("board_warn_slayer_as", ids)
        self.assertIn("board_warn_no_antiheal", ids)
        self.assertIn("board_trap_shyvana", ids)
        self.assertIn("board_pos_alistar", ids)
        self.assertIn("board_pos_locke", ids)
        self.assertIn("board_pos_janna", ids)

        alistar_card = next(ins for ins in insights if ins["id"] == "board_pos_alistar")
        self.assertEqual(alistar_card["hex_hint"], "A2 / A6")
        janna_card = next(ins for ins in insights if ins["id"] == "board_pos_janna")
        self.assertEqual(janna_card["hex_hint"], "C2 / C6")


class Wave2EnrichmentAndSortingTests(unittest.TestCase):
    """Verify Wave 2 Champion/Trait/Comp enrichments, canonical trait style sorting, and legacy backward compatibility."""

    def test_champion_enrichment_cdragon_and_offline_fallback(self) -> None:
        from app.static_data import (
            derive_damage_type,
            enrich_champion_stats,
            format_role_vi,
            parse_champion_skill_rich,
        )

        raw_desc = (
            '<Bright>Nội Tại:</> Nhận <TFTCurveTable format="p" style="colorStat" row="PassiveOmnivamp"/> Hút Máu Toàn Phần.\r\n\r\n'
            '<Bright>Kích Hoạt:</> Nhận <TFTAttribute style="colorStat" icon="icon.AP" attributeID="TFTCalculationAttributes.ShieldCalc1"/> '
            'Lá Chắn trong <TFTCurveTable row="ShieldDuration"/> giây và gây '
            '<TFTConditionalStyle tag="X" inactiveStyle="hide"><TFTAttribute style="colorMagic" icon="icon.AP" attributeID="TFTCalculationAttributes.MagicDamageCalc1"/></>'
            '<TFTConditionalStyle tag="X" activeStyle="hide"><TFTAttribute style="Rules" icon="icon.AP" attributeID="TFTCalculationAttributes.MagicDamageCalc1"/></> '
            'sát thương phép cùng <keyword>Mê Hoặc</> kẻ địch.'
        )
        desc, desc_rich, passive, active, scalings = parse_champion_skill_rich(
            raw_desc,
            curve_table={"PassiveOmnivamp": [[1, 0.3], [2, 0.3], [3, 1.0]], "ShieldDuration": [[1, 4], [3, 4]]},
            attr_values={
                "TFTCalculationAttributes.ShieldCalc1": [300, 400, 600],
                "TFTCalculationAttributes.MagicDamageCalc1": [200, 300, 1200],
            },
        )
        self.assertNotIn("<", desc)
        self.assertNotIn("<", desc_rich)
        self.assertIn("[hp]30%/30%/100%[/hp]", desc_rich)
        self.assertIn("[shield]300/400/600[/shield]", desc_rich)
        self.assertIn("[ap]200/300/1200[/ap]", desc_rich)
        self.assertNotIn("[shield]4[/shield]", desc_rich)
        self.assertNotIn("200/300/1200200/300/1200", desc_rich)
        self.assertIn("[kw]Mê Hoặc[/kw]", desc_rich)
        self.assertIn("30%/30%/100%", passive)
        self.assertIn("200/300/1200", active)
        self.assertEqual([s["type"] for s in scalings], ["hp", "shield", "ap"])
        self.assertEqual(scalings[0]["unit"], "%")
        self.assertEqual(scalings[0]["values"], [30, 30, 100])
        self.assertEqual(scalings[1]["values"], [300, 400, 600])
        self.assertEqual(scalings[2]["values"], [200, 300, 1200])

        # Roles & damage types
        self.assertEqual(format_role_vi("DA_Role_MagicCaster"), "Pháp Sư Phép")
        self.assertEqual(format_role_vi("Attack Marksman"), "Xạ Thủ Vật Lý")
        self.assertEqual(format_role_vi("Hybrid Specialist"), "Đặc Thù Hỗn Hợp")
        self.assertEqual(derive_damage_type("Attack Marksman", "", "Gây 100/150/250 sát thương vật lý."), "physical")
        self.assertEqual(derive_damage_type("Magic Caster", "", "Gây 200/300/500 sát thương phép."), "magic")
        self.assertEqual(derive_damage_type("Attack Fighter", "", "Gây sát thương vật lý và sát thương phép."), "hybrid")
        self.assertEqual(derive_damage_type("Magic Tank", "", "Gây 150/225/350 sát thương chuẩn."), "true")

        # Stats enrichment
        st = enrich_champion_stats({"hp": 850, "damage": 60, "attackSpeed": 0.8, "armor": 40})
        self.assertEqual(st["ap"], 100)
        self.assertEqual(st["hp_by_star"], [850, 1530, 2754])
        self.assertEqual(st["ad_by_star"], [60, 90, 135])
        self.assertEqual(st["dps"], 48.0)
        self.assertEqual(st["dps_by_star"], [48.0, 72.0, 108.0])
        self.assertEqual(st["armor"], 40)

        # Offline legacy snapshot loading populates all Wave 2 champion & trait fields automatically
        legacy_payload = {
            "set": 19,
            "patch": "19.2",
            "champions": [
                {
                    "id": "DA_LegacyCarry19",
                    "name": "LegacyCarry",
                    "name_en": "LegacyCarry",
                    "name_vi": "LegacyCarry",
                    "cost": 4,
                    "traits": ["DA_LegacyTrait19", "DA_LegacyUnique19"],
                    "trait_names": ["LegacyTrait", "LegacyUnique"],
                    "icon_url": "/static/assets/champions/DA_19_Ahri.webp",
                    "role": "Attack Marksman",
                    "range": 4,
                    "skill": {
                        "name": "Power Shot",
                        "desc": "Nội Tại: Tăng tốc.\n\nKích Hoạt: Bắn gây 120/180/450 sát thương vật lý và Thiêu Đốt mục tiêu.",
                        "mana_start": 10,
                        "mana_max": 60,
                    },
                    "stats": {"hp": 800, "damage": 70, "attackSpeed": 0.8},
                }
            ],
            "traits": [
                {
                    "id": "DA_LegacyTrait19",
                    "name": "LegacyTrait",
                    "name_en": "LegacyTrait",
                    "name_vi": "LegacyTrait",
                    "breakpoints": [2, 4, 6],
                    "icon_url": "/static/assets/traits/DA_Arcanist19.webp",
                },
                {
                    "id": "DA_LegacyUnique19",
                    "name": "LegacyUnique",
                    "name_en": "LegacyUnique",
                    "name_vi": "LegacyUnique",
                    "breakpoints": [1],
                    "icon_url": "/static/assets/traits/DA_Sona19_UniqueTrait.webp",
                },
            ],
            "items": [],
            "augments": [],
        }
        offline_cat = StaticCatalog.from_snapshot_dict(legacy_payload)
        champ = offline_cat.champions["DA_LegacyCarry19"]
        self.assertEqual(champ.damage_type, "physical")
        self.assertEqual(champ.role_vi, "Xạ Thủ Vật Lý")
        self.assertEqual(champ.stats["ap"], 100)
        self.assertEqual(champ.stats["hp_by_star"], [800, 1440, 2592])
        self.assertEqual(champ.stats["ad_by_star"], [70, 105, 158])
        self.assertEqual(champ.stats["dps"], 56.0)
        self.assertIn("[ad]120/180/450[/ad]", champ.skill.desc_rich)
        self.assertIn("[kw]Thiêu Đốt[/kw]", champ.skill.desc_rich)
        self.assertTrue(champ.skill.passive)
        self.assertTrue(champ.skill.active)
        self.assertEqual(champ.skill.scalings[0]["values"], [120, 180, 450])

        legacy_trait = offline_cat.traits["DA_LegacyTrait19"]
        self.assertEqual(legacy_trait.breakpoint_styles, {"2": 1, "4": 2, "6": 3})
        self.assertFalse(legacy_trait.is_unique)
        legacy_unique = offline_cat.traits["DA_LegacyUnique19"]
        self.assertEqual(legacy_unique.breakpoint_styles, {"1": 5})
        self.assertTrue(legacy_unique.is_unique)

    def test_trait_cdragon_styles_and_canonical_sort_order(self) -> None:
        from app.static_data import extract_trait_breakpoint_styles, sort_trait_summaries

        # CDragon raw styles: 1=bronze, 3=silver, 4=gold, 5=prismatic, 6=unique
        styles_ionic, uniq_ionic = extract_trait_breakpoint_styles(
            [
                {"minUnits": 3, "style": 1},
                {"minUnits": 5, "style": 3},
                {"minUnits": 7, "style": 4},
                {"minUnits": 10, "style": 5},
            ],
            [3, 5, 7, 10],
            trait_id="DA_IonicSpark19",
        )
        self.assertEqual(styles_ionic, {"3": 1, "5": 2, "7": 3, "10": 4})
        self.assertFalse(uniq_ionic)

        # Duplicate minUnits with Gold baseline (4) + Prismatic quest (5) stays Gold (3)
        styles_hs, _ = extract_trait_breakpoint_styles(
            [
                {"minUnits": 1, "style": 1},
                {"minUnits": 3, "style": 3},
                {"minUnits": 7, "style": 4},
                {"minUnits": 7, "style": 5},
            ],
            [1, 3, 7],
            trait_id="DA_Heartsteel19",
        )
        self.assertEqual(styles_hs, {"1": 1, "3": 2, "7": 3})

        styles_uniq, is_uniq = extract_trait_breakpoint_styles(
            [{"minUnits": 1, "style": 6}],
            [1],
            trait_id="DA_Sona19_UniqueTrait",
        )
        self.assertEqual(styles_uniq, {"1": 5})
        self.assertTrue(is_uniq)

        # Canonical sort: Prismatic(4) > Gold(3) > Silver(2) > Bronze(1) > Unique(5) > Inactive(0 by progress DESC)
        items = [
            CompTraitSummary(id="inact_low", name="Zeta", count=1, active_breakpoint=None, breakpoints=[3, 5], style=0, icon_url=""),
            CompTraitSummary(id="inact_high", name="Beta", count=2, active_breakpoint=None, breakpoints=[3, 5], style=0, icon_url=""),
            CompTraitSummary(id="uniq", name="Alpha", count=1, active_breakpoint=1, breakpoints=[1], style=5, icon_url=""),
            CompTraitSummary(id="bronze", name="Delta", count=2, active_breakpoint=2, breakpoints=[2, 4, 6], style=1, icon_url=""),
            CompTraitSummary(id="silver", name="Gamma", count=4, active_breakpoint=4, breakpoints=[2, 4, 6], style=2, icon_url=""),
            CompTraitSummary(id="gold_low", name="Omega", count=2, active_breakpoint=2, breakpoints=[2], style=3, icon_url=""),
            CompTraitSummary(id="gold_high", name="Kappa", count=6, active_breakpoint=6, breakpoints=[2, 4, 6], style=3, icon_url=""),
            CompTraitSummary(id="prism", name="Sigma", count=10, active_breakpoint=10, breakpoints=[3, 5, 7, 10], style=4, icon_url=""),
        ]
        ordered = [t.id for t in sort_trait_summaries(items)]
        self.assertEqual(
            ordered,
            ["prism", "gold_high", "gold_low", "silver", "bronze", "uniq", "inact_high", "inact_low"],
        )

    def test_comp_enrichment_idempotency_boards_damage_and_utility(self) -> None:
        from app.merger import enrich_comp

        catalog = asyncio.run(get_static_catalog())
        raw_comp_dict = {
            "id": "test-legacy-comp",
            "name": "Cổ Phong Xayah",
            "tier": "S",
            "win_rate": 14.2,
            "top4_rate": 58.1,
            "avg_placement": 4.05,
            "pick_rate": 1.8,
            "champions": [
                "DA_Xayah19",
                "DA_Wukong19",
                "DA_LeeSin19",
                "DA_Janna19",
                "DA_Annie19",
                "DA_Vladimir19",
                "DA_Lux19",
                "DA_Amumu19",
            ],
            "core_items": {
                "DA_Xayah19": ["DA_InfinityEdge", "DA_LastWhisper", "DA_SpearOfShojin"],
                "DA_Wukong19": ["DA_SunfireCape", "DA_Evenshroud", "DA_WarmogsArmor"],
                "DA_Janna19": ["DA_IonicSpark"],
            },
            "traits": [],
            "augments_suggested": ["DA_JeweledLotus_I"],
            "early_game": "Fast 8 chuẩn nhịp, giữ máu lên cấp 8 tại 4-2.",
            "early_champions": ["DA_Kennen19", "DA_Lillia19", "DA_Yunara19", "DA_Zoe19"],
            "level_up_plan": [],
            "positioning": {"DA_Wukong19": 3, "DA_Xayah19": 27},
            "source": "metatft",
            "sources_contributing": ["metatft"],
            "patch": "19.2",
            "fetched_at": "2026-12-17T00:00:00Z",
        }

        legacy_comp = Comp.model_validate(raw_comp_dict)
        enriched = enrich_comp(legacy_comp, catalog)
        enriched_twice = enrich_comp(enriched, catalog)
        self.assertEqual(enriched.model_dump(), enriched_twice.model_dump())

        # Damage profile sums to 100 and reflects valid tag
        dp = enriched.damage_profile
        self.assertEqual(dp["physical"] + dp["magic"] + dp["true"], 100)
        self.assertIn(dp["tag"], {"ad", "ap", "hybrid"})

        # Playstyle & difficulty
        self.assertIn(enriched.playstyle, {"Fast 8", "Fast 9", "Reroll Lv5", "Reroll Lv6", "Reroll Lv7", "Tempo"})
        self.assertEqual(enriched.playstyle, "Fast 8")
        self.assertIn(enriched.difficulty, {"Dễ", "Trung bình", "Khó"})

        # Stage boards: valid 0..27, zero overlapping hexes, frontline rows 0-1 & backline rows 2-3
        for board_name, board in (("early_board", enriched.early_board), ("mid_board", enriched.mid_board)):
            self.assertGreaterEqual(len(board), 4, f"{board_name} too small")
            self.assertEqual(len(set(board.values())), len(board), f"{board_name} has overlapping hexes")
            for cid, cell in board.items():
                self.assertTrue(0 <= cell <= 27, f"{board_name} invalid cell {cell}")
                champ = catalog.champions[cid]
                if "tank" in champ.role.lower() or champ.range <= 2:
                    self.assertLessEqual(cell, 13, f"{board_name} frontline {cid} placed in backline cell {cell}")
                else:
                    self.assertGreaterEqual(cell, 14, f"{board_name} ranged {cid} placed in frontline cell {cell}")

        # Item holders, carousel priority, when_to_play, augment_priority
        self.assertGreaterEqual(len(enriched.item_holders), 2)
        for holder in enriched.item_holders:
            self.assertIn("early_champ", holder)
            self.assertIn("target_carry", holder)
            self.assertTrue(holder["items"])
            self.assertTrue(holder["note"])
        self.assertGreaterEqual(len(enriched.carousel_priority), 3)
        self.assertTrue(all(cid in catalog.items for cid in enriched.carousel_priority))
        self.assertGreaterEqual(len(enriched.when_to_play), 3)
        self.assertLessEqual(len(enriched.when_to_play), 4)
        self.assertEqual(len(enriched.augment_priority), 3)
        self.assertEqual(set(enriched.augment_priority), {"Kinh Tế", "Trang Bị", "Chiến Đấu"})

        # Utility coverage: detects items + unit abilities while avoiding Vladimir/Lux false positives
        util = enriched.utility_coverage
        self.assertTrue(util["shred"])
        self.assertTrue(util["sunder"])
        self.assertTrue(util["wounds"])
        self.assertFalse(any("Vladimir" in s for s in util["shred_sources"] + util["sunder_sources"] + util["wounds_sources"]))
        self.assertFalse(any("Lux" in s for s in util["sunder_sources"]))
        self.assertTrue(any("Annie" in s for s in util["wounds_sources"]))
        self.assertTrue(any("Xayah" in s for s in util["sunder_sources"]))

        # Canonical sorted traits with styles populated
        self.assertTrue(enriched.traits)
        self.assertTrue(any(t.style > 0 for t in enriched.traits))
        self.assertTrue(all(isinstance(t.breakpoint_styles, dict) for t in enriched.traits))

    def test_api_endpoints_serve_wave2_enriched_payloads(self) -> None:
        from app.static_data import TRAIT_STYLE_RANK

        application = create_app()
        with TestClient(application) as client:
            champs = client.get("/api/champions").json()
            self.assertEqual(len(champs), 94)
            for c in champs:
                self.assertIn(c["damage_type"], {"physical", "magic", "hybrid", "true"})
                self.assertTrue(c["role_vi"])
                self.assertEqual(c["stats"].get("ap"), 100)
                if c["stats"].get("hp"):
                    self.assertEqual(len(c["stats"]["hp_by_star"]), 3)
                if c["stats"].get("damage") and c["stats"].get("attackSpeed"):
                    self.assertIn("dps", c["stats"])
                    self.assertEqual(len(c["stats"]["dps_by_star"]), 3)
                self.assertIn("desc_rich", c["skill"])
                self.assertIsInstance(c["skill"]["scalings"], list)

            traits = client.get("/api/traits").json()
            self.assertEqual(len(traits), 50)
            for t in traits:
                self.assertIsInstance(t["breakpoint_styles"], dict)
                self.assertIsInstance(t["is_unique"], bool)
                if t["breakpoints"]:
                    self.assertTrue(t["breakpoint_styles"])

            comps = client.get("/api/comps").json()
            self.assertGreater(len(comps), 0)
            for comp in comps[:15]:
                dp = comp["damage_profile"]
                self.assertEqual(dp["physical"] + dp["magic"] + dp["true"], 100)
                self.assertIn(dp["tag"], {"ad", "ap", "hybrid"})
                self.assertIn(comp["playstyle"], {"Fast 8", "Fast 9", "Reroll Lv5", "Reroll Lv6", "Reroll Lv7", "Tempo"})
                self.assertIn(comp["difficulty"], {"Dễ", "Trung bình", "Khó"})
                self.assertTrue(comp["early_board"])
                self.assertTrue(comp["mid_board"])
                self.assertEqual(len(set(comp["early_board"].values())), len(comp["early_board"]))
                self.assertEqual(len(set(comp["mid_board"].values())), len(comp["mid_board"]))
                self.assertGreaterEqual(len(comp["when_to_play"]), 3)
                self.assertEqual(len(comp["augment_priority"]), 3)
                self.assertIn("shred", comp["utility_coverage"])
                # Verify canonical trait sort order on every comp
                ranks = [
                    (
                        0 if (tr["active_breakpoint"] is not None or tr["style"] > 0) else 1,
                        -(TRAIT_STYLE_RANK.get(tr["style"], 0) if (tr["active_breakpoint"] is not None or tr["style"] > 0) else 0),
                        -tr["count"],
                    )
                    for tr in comp["traits"]
                ]
                self.assertEqual(ranks, sorted(ranks), f"Traits not canonically sorted on {comp['id']}")

            # Verify /api/suggest and /api/emblem-advisor carry trait style & enriched comp fields
            sug = client.post(
                "/api/suggest",
                json={"champions": comps[0]["champions"][:4], "items": [], "level": 8, "min_match_score": 0.0},
            )
            self.assertEqual(sug.status_code, 200)
            sug_body = sug.json()
            self.assertTrue(all("style" in tr and "breakpoint_styles" in tr for tr in sug_body["active_traits"]))
            self.assertIn("damage_profile", sug_body["results"][0])
            self.assertIn("early_board", sug_body["results"][0])

            emblems = client.get("/api/emblems").json()
            self.assertTrue(emblems)
            emb_resp = client.post(
                "/api/emblem-advisor",
                json={"emblems": [emblems[0]["id"]], "target_level": 8, "focus_mode": "optimal", "max_results": 5},
            )
            self.assertEqual(emb_resp.status_code, 200)
            emb_body = emb_resp.json()
            self.assertTrue(emb_body["results"])
            self.assertTrue(
                all("style" in tr and "breakpoint_styles" in tr for tr in emb_body["results"][0]["traits"])
            )


class UnlockCompatibilityAndPlannerTests(unittest.TestCase):
    """Regression suite for Set 19 unlock legality in Emblem Advisor and Unlock & Collab Planner."""

    def test_screenshot_combo_never_combines_mordekaiser_and_teemo(self) -> None:
        from collections import Counter

        from app.emblem_advisor import _is_true_tank, list_emblem_infos, recommend_emblem_comps
        from app.schemas import Comp, EmblemAdvisorRequest
        from app.static_data import load_static_snapshot
        from app.unlock_rules import check_board_unlock_compatibility

        catalog = load_static_snapshot(ROOT / "data" / "snapshots" / "static_set19.json", env="live")
        raw_comps = json.loads((ROOT / "web" / "data" / "comps.json").read_text(encoding="utf-8"))
        comps = [Comp.model_validate(c) for c in (raw_comps["comps"] if isinstance(raw_comps, dict) else raw_comps)]
        emb_by_id = {e.id: e.trait_id for e in list_emblem_infos(catalog)}

        # Exact bug reported in user screenshot: Biên Đạo + Hyperpop + Illbeats
        screenshot_embs = ["DA_Choreographer19_Emblem", "DA_GlitterBomb19_Emblem", "DA_IllBeats19_Emblem"]
        ec = Counter(emb_by_id[e] for e in screenshot_embs if e in emb_by_id)
        for lvl in (8, 9):
            res = recommend_emblem_comps(
                EmblemAdvisorRequest(emblems=screenshot_embs, target_level=lvl, focus_mode="optimal", max_results=12),
                comps,
                catalog,
            )
            self.assertTrue(res.results)
            for rec in res.results:
                self.assertFalse(
                    "DA_Mordekaiser19" in rec.champions and "DA_Teemo19" in rec.champions,
                    f"Illegal Mordekaiser+Teemo combo on {rec.name} at Lv.{lvl}",
                )
                ok, issues = check_board_unlock_compatibility(rec.champions, ec, lvl, catalog)
                self.assertTrue(ok, f"Unlock violation on {rec.name} (Lv.{lvl}): {issues}")
                tanks = sum(1 for cid in rec.champions if _is_true_tank(catalog.champions[cid]))
                self.assertGreaterEqual(tanks, 2, f"Too few tanks on {rec.name}")

    def test_conflicting_emblem_pairs_stay_unlock_legal_and_balanced(self) -> None:
        from collections import Counter

        from app.emblem_advisor import _is_true_tank, list_emblem_infos, recommend_emblem_comps
        from app.schemas import Comp, EmblemAdvisorRequest
        from app.static_data import load_static_snapshot
        from app.unlock_rules import check_board_unlock_compatibility

        catalog = load_static_snapshot(ROOT / "data" / "snapshots" / "static_set19.json", env="live")
        raw_comps = json.loads((ROOT / "web" / "data" / "comps.json").read_text(encoding="utf-8"))
        comps = [Comp.model_validate(c) for c in (raw_comps["comps"] if isinstance(raw_comps, dict) else raw_comps)]
        emb_by_id = {e.id: e.trait_id for e in list_emblem_infos(catalog)}

        conflicting_pairs = [
            ["DA_Pentakill19_Emblem", "DA_GlitterBomb19_Emblem"],
            ["DA_KDA19_Emblem", "DA_TrueDamage19_Emblem"],
            ["DA_IonicSpark19_Emblem", "DA_GlitterBomb19_Emblem"],
            ["DA_Virtuosos19_Emblem", "DA_Oceansong19_Emblem"],
        ]
        for pair in conflicting_pairs:
            ec = Counter(emb_by_id[e] for e in pair if e in emb_by_id)
            res = recommend_emblem_comps(
                EmblemAdvisorRequest(emblems=pair, target_level=8, focus_mode="optimal", max_results=10),
                comps,
                catalog,
            )
            self.assertTrue(res.results, f"No recommendations for {pair}")
            for rec in res.results:
                ok, issues = check_board_unlock_compatibility(rec.champions, ec, 8, catalog)
                self.assertTrue(ok, f"Unlock violation for {pair} on {rec.name}: {issues}")
                tanks = sum(1 for cid in rec.champions if _is_true_tank(catalog.champions[cid]))
                dmg = len(rec.champions) - tanks
                self.assertGreaterEqual(tanks, 2, f"Low tanks ({tanks}) for {pair} on {rec.name}")
                self.assertGreaterEqual(dmg, 2, f"Low damage ({dmg}) for {pair} on {rec.name}")

    def test_unlocks_catalog_and_planner_endpoints(self) -> None:
        application = create_app()
        with TestClient(application) as client:
            # GET /api/unlocks
            cat_resp = client.get("/api/unlocks")
            self.assertEqual(cat_resp.status_code, 200)
            cat = cat_resp.json()
            self.assertEqual(len(cat["unlock_rules"]), 32)
            self.assertEqual(len(cat["collab_groups"]), 40)
            self.assertEqual(len(cat["targets"]), 14)
            self.assertEqual(len(cat["smeech_blueprints"]), 4)

            # SPA /unlocks route + static web/data/unlocks.json + web/unlocks/index.html
            spa_resp = client.get("/unlocks")
            self.assertEqual(spa_resp.status_code, 200)
            self.assertIn("panelUnlocks", spa_resp.text)
            self.assertTrue((ROOT / "web" / "data" / "unlocks.json").is_file())
            self.assertTrue((ROOT / "web" / "unlocks" / "index.html").is_file())

            # POST /api/unlock-planner: Smeech (0 emblems & with emblems)
            sm0 = client.post("/api/unlock-planner", json={"target": "smeech", "target_level": 9})
            self.assertEqual(sm0.status_code, 200)
            sm0_body = sm0.json()
            self.assertEqual(len(sm0_body["plans"]), 4)
            for p in sm0_body["plans"]:
                self.assertGreaterEqual(p["non_unique_count"], 9, f"{p['id']} below 9 non-unique traits")
                self.assertGreaterEqual(p["tank_count"], 3)
                self.assertTrue(p["team_planner_code"].startswith("02"))

            sm_emb = client.post(
                "/api/unlock-planner",
                json={"target": "smeech", "emblems": ["DA_Jazz19_Emblem", "DA_Arcanist19_Emblem"], "target_level": 9},
            )
            self.assertEqual(sm_emb.status_code, 200)
            sm_emb_body = sm_emb.json()
            self.assertEqual(sm_emb_body["plans"][0]["id"], "smeech-dynamic-custom")
            self.assertGreaterEqual(sm_emb_body["plans"][0]["non_unique_count"], 9)

            # POST /api/unlock-planner: Collab -> Sona (Preset #19 + Preset #27 + Custom 5 Collab)
            g19 = client.post("/api/unlock-planner", json={"target": "sona_collab", "collab_group_id": 19})
            self.assertEqual(g19.status_code, 200)
            g19_body = g19.json()
            self.assertEqual(len(g19_body["plans"]), 3)
            self.assertEqual(g19_body["plans"][0]["target_level"], 6)
            self.assertEqual(len(g19_body["plans"][0]["final_board"]), 6)
            self.assertEqual(g19_body["plans"][1]["target_level"], 9)
            self.assertEqual(g19_body["plans"][2]["target_level"], 10)
            self.assertIn("DA_Sona19", g19_body["plans"][2]["final_board"])
            self.assertTrue(g19_body["plans"][2]["producer_tip"])
            self.assertEqual(g19_body["plans"][0]["producer_tip"], "")
            self.assertGreaterEqual(g19_body["plans"][0]["tank_count"], 2)
            self.assertNotIn("DA_SpearOfShojin", g19_body["plans"][2]["core_items"].get("DA_Sona19", []))
            self.assertNotIn("DA_NashorsTooth", g19_body["plans"][2]["core_items"].get("DA_Sona19", []))

            g27 = client.post("/api/unlock-planner", json={"target": "sona_collab", "collab_group_id": 27})
            self.assertEqual(g27.status_code, 200)
            g27_body = g27.json()
            self.assertEqual(len(g27_body["plans"]), 3)
            # Group #27 (Graves/Draven): Primary Lv.10 is Exodia Sona Full Flex (Sona + Smeech), Secondary is 3 Collab Optional!
            self.assertIn("DA_Sona19", g27_body["plans"][2]["final_board"])
            self.assertIn("DA_Smeech19", g27_body["plans"][2]["final_board"])
            self.assertNotIn("Illbeats", g27_body["plans"][2]["producer_tip"])
            self.assertIn("DA_Graves19", g27_body["plans"][2]["unlock_board"])

            cust = client.post(
                "/api/unlock-planner",
                json={
                    "target": "sona_collab",
                    "collab_champions": ["DA_Garen19", "DA_19_Ahri", "DA_Braum19", "DA_Zeri19", "DA_Lucian19"],
                },
            )
            self.assertEqual(cust.status_code, 200)
            self.assertEqual(len(cust.json()["plans"]), 3)
            self.assertIn("DA_Sona19", cust.json()["plans"][2]["final_board"])

            # POST /api/unlock-planner: Baron, Rakan, Mordekaiser, Teemo, Gu Feng
            for tgt_id in ("baron", "rakan", "mordekaiser", "teemo", "gufeng"):
                resp = client.post("/api/unlock-planner", json={"target": tgt_id})
                self.assertEqual(resp.status_code, 200, f"Target {tgt_id} failed")
                body = resp.json()
                self.assertTrue(body["plans"], f"Empty plans for {tgt_id}")
                self.assertGreaterEqual(body["plans"][0]["tank_count"], 2)
                self.assertTrue(body["plans"][0]["team_planner_code"].startswith("02"))

    def test_collab_sona_all_40_groups_shop_odds_exodia_flex_and_producer_bands(self) -> None:
        from collections import Counter

        from app.static_data import load_static_snapshot
        from app.unlock_rules import (
            check_board_unlock_compatibility,
            list_collab_groups,
            solve_collab_sona_boards,
        )

        catalog = load_static_snapshot(ROOT / "data" / "snapshots" / "static_set19.json", env="live")
        groups = list_collab_groups(catalog)
        self.assertEqual(len(groups), 40)

        for grp in groups:
            solved = solve_collab_sona_boards(grp["champions"], Counter(), catalog, grp["label"])
            cset = set(grp["champions"])

            # Stage 1A (Lv.6 Early Def): 6 units, strictly <= 3 cost, balanced Tank/Dame, unlock-legal
            b6 = solved["early_def_lv6"]
            self.assertEqual(len(b6), 6, f"Group #{grp['id']} Lv.6 size != 6")
            self.assertTrue(
                all(catalog.champions[c].cost <= 3 for c in b6),
                f"Group #{grp['id']} Lv.6 contains >3g unit: {[(c, catalog.champions[c].cost) for c in b6]}",
            )
            t6 = sum(1 for c in b6 if "tank" in (catalog.champions[c].role or "").lower())
            self.assertGreaterEqual(t6, 2, f"Group #{grp['id']} Lv.6 too few tanks ({t6})")
            self.assertGreaterEqual(6 - t6, 2, f"Group #{grp['id']} Lv.6 too few carries")
            ok6, iss6 = check_board_unlock_compatibility(b6, Counter(), 6, catalog, allow_collab_ids=cset)
            self.assertTrue(ok6, f"Group #{grp['id']} Lv.6 unlock violation: {iss6}")

            # Stage 1B (Lv.7 Early Print): 7 units, zero 5-costs, unlock-legal
            b7 = solved["early_print_lv7"]
            self.assertEqual(len(b7), 7)
            self.assertTrue(all(catalog.champions[c].cost <= 4 for c in b7))
            ok7, iss7 = check_board_unlock_compatibility(b7, Counter(), 7, catalog, allow_collab_ids=cset)
            self.assertTrue(ok7, f"Group #{grp['id']} Lv.7 unlock violation: {iss7}")

            # Stage 2A (Lv.8 Mid Stabilize): 8 units, strictly <= 4 cost, unlock-legal
            b8 = solved["mid_lv8_board"]
            self.assertEqual(len(b8), 8)
            self.assertTrue(all(catalog.champions[c].cost <= 4 for c in b8))
            ok8, iss8 = check_board_unlock_compatibility(b8, Counter(), 8, catalog, allow_collab_ids=cset)
            self.assertTrue(ok8, f"Group #{grp['id']} Lv.8 unlock violation: {iss8}")

            # Stage 2B (Lv.9 Fast-10 Bridge): 9 units, unlock-legal
            b9 = solved["mid_lv9_board"]
            self.assertEqual(len(b9), 9)
            ok9, iss9 = check_board_unlock_compatibility(b9, Counter(), 9, catalog, allow_collab_ids=cset)
            self.assertTrue(ok9, f"Group #{grp['id']} Lv.9 unlock violation: {iss9}")

            # Stage 3 (Lv.10 Exodia Flex Primary & Secondary): 10 units, Sona present, unlock-legal, valid Producer bands only
            for key in ("primary_lv10", "secondary_lv10"):
                b10 = solved[key]
                self.assertEqual(len(b10), 10)
                self.assertIn("DA_Sona19", b10)
                ok10, iss10 = check_board_unlock_compatibility(
                    b10, Counter(), 10, catalog, allow_targets={"DA_Sona19"}, allow_collab_ids=cset
                )
                self.assertTrue(ok10, f"Group #{grp['id']} {key} unlock violation: {iss10}")

            for invalid_band in ("Illbeats", "Ocean", "Beach Pop", "Cổ Điển", "Virtuoso"):
                self.assertNotIn(
                    invalid_band,
                    solved["producer_tip"],
                    f"Group #{grp['id']} recommended invalid Producer band {invalid_band}: {solved['producer_tip']}",
                )

        # Natural Exodia 3-Collab groups (#33 Mel/K'Sante, #36 Dr. Mundo/Galio) get 3 Collab naturally on Exodia Lv.10!
        for natural_gid in (33, 36):
            s_nat = solve_collab_sona_boards(groups[natural_gid - 1]["champions"], Counter(), catalog)
            self.assertTrue(s_nat["natural_3collab_in_exodia"])
            self.assertIn("DA_Smeech19", s_nat["primary_lv10"])
            self.assertIn("DA_Rakan19", s_nat["secondary_lv10"])


class Round2AugmentAndGearEnrichmentTests(unittest.TestCase):
    """Verify Round-2 augment desc_rich, 94/94 champion recommended_items, and 82/82 comp augment fallback."""

    ALLOWED_AUG_TAGS: frozenset[str] = frozenset(
        {"gold", "ad", "ap", "hp", "shield", "armor", "mr", "as", "mana", "crit", "true", "kw", "stat"}
    )

    def _assert_clean_rich_tags(self, aug_id: str, plain_vi: str, desc_rich: str) -> None:
        self.assertTrue(desc_rich, f"{aug_id}: desc_rich must be non-empty")
        self.assertNotIn("\xa0", desc_rich, f"{aug_id}: NBSP remained in desc_rich")

        # Normalize expected plain text identically (NBSP -> space, trim lines, preserve \n\n)
        norm = plain_vi.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
        lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in norm.split("\n")]
        collapsed: list[str] = []
        for ln in lines:
            if ln or (collapsed and collapsed[-1] != ""):
                collapsed.append(ln)
        expected_plain = "\n".join(collapsed).strip()

        if "\n\n" in expected_plain:
            self.assertIn("\n\n", desc_rich, f"{aug_id}: lost \\n\\n paragraph break")

        # Verify balanced, non-nested semantic tags
        tag_tokens = re.findall(r"\[(/?)([a-z]+)\]", desc_rich)
        stack: list[str] = []
        for slash, tag in tag_tokens:
            self.assertIn(tag, self.ALLOWED_AUG_TAGS, f"{aug_id}: unexpected rich tag [{tag}]")
            if not slash:
                self.assertEqual(stack, [], f"{aug_id}: nested tag [{tag}] inside {stack}")
                stack.append(tag)
            else:
                self.assertTrue(stack and stack[-1] == tag, f"{aug_id}: unbalanced closing [/{tag}]")
                stack.pop()
        self.assertEqual(stack, [], f"{aug_id}: unclosed tags {stack}")

        # Stripping semantic bracket tags must recover exact normalized text with zero lost characters
        strip_re = re.compile(r"\[/?(?:" + "|".join(sorted(self.ALLOWED_AUG_TAGS)) + r")\]")
        stripped = strip_re.sub("", desc_rich)
        self.assertEqual(stripped, expected_plain, f"{aug_id}: lost or altered text in desc_rich")
        self.assertNotIn("[", stripped, f"{aug_id}: stray '[' left in desc_rich")
        self.assertNotIn("]", stripped, f"{aug_id}: stray ']' left in desc_rich")

    def test_all_368_augments_have_clean_desc_rich_and_offline_enrichment(self) -> None:
        from app.static_data import format_augment_desc_rich

        snap_path = Settings.from_env().snapshot_dir / "static_set19.json"
        catalog = load_static_snapshot(snap_path, env="live")
        self.assertGreaterEqual(len(catalog.augments), 368)

        tagged_count = 0
        for aid, aug in catalog.augments.items():
            self.assertNotIn("\xa0", aug.desc, f"{aid}: NBSP in aug.desc")
            self.assertNotIn("\xa0", aug.desc_vi, f"{aid}: NBSP in aug.desc_vi")
            self._assert_clean_rich_tags(aid, aug.desc_vi or aug.desc, aug.desc_rich)
            if "[" in aug.desc_rich:
                tagged_count += 1
        self.assertGreaterEqual(tagged_count, 250)

        # Spot-check iconic augments, NBSP cleanup, compound stats, keywords, and item-name guardrails
        slay = catalog.augments["DA_19_HundredPercentChanceOfSlay"]
        self.assertIn("[crit]3% Tỉ Lệ Chí Mạng[/crit]", slay.desc_rich)
        self.assertIn("[hp]12% Máu[/hp]", slay.desc_rich)

        retrib = catalog.augments["DA_Retribution"]
        self.assertIn("[kw]Chuẩn Xác[/kw]", retrib.desc_rich)
        self.assertIn("\n\n", retrib.desc_rich)

        baron_lair = catalog.augments["DA_BaronsLair"]
        self.assertIn("[ad]4% Sức Mạnh Công Kích[/ad] và [ap]Sức Mạnh Phép Thuật[/ap]", baron_lair.desc_rich)
        self.assertIn("\n\n", baron_lair.desc_rich)

        trade = catalog.augments["DA_TradeSector"]
        self.assertIn("[gold]1 lượt đổi Cửa Hàng[/gold]", trade.desc_rich)
        self.assertIn("[gold]2 vàng[/gold]", trade.desc_rich)

        aligned = catalog.augments["DA_IonicSpark19_OurHeartsAligned"]
        self.assertIn("[mana]650 Năng Lượng[/mana]", aligned.desc_rich)
        self.assertIn("[shield]Lá Chắn[/shield]", aligned.desc_rich)
        self.assertIn("[hp]10% Máu tối đa[/hp]", aligned.desc_rich)
        self.assertIn("[stat]6 giây[/stat]", aligned.desc_rich)

        # Item names containing "Giáp" must NOT be falsely wrapped as [armor]
        golden_dragon = catalog.augments["DA_TheGoldenDragon"]
        self.assertNotIn("[armor]1 Giáp[/armor]", golden_dragon.desc_rich)
        mgmt_track = catalog.augments["DA_Augment19_Manager_ManagementTrack"]
        self.assertNotIn("[armor]1 Giáp[/armor]", mgmt_track.desc_rich)

        # Legacy offline snapshot without desc_rich auto-enriches via _ensure_enriched_entities()
        legacy_payload = {
            "set": 19,
            "patch": "19.2",
            "champions": [],
            "traits": [],
            "items": [],
            "augments": [
                {
                    "id": "DA_LegacyTestAug",
                    "name": "Test Aug",
                    "name_en": "Test Aug",
                    "name_vi": "Test Aug",
                    "tier": "Gold",
                    "desc": "Nhận 12\xa0vàng và 20 Giáp & Kháng Phép.\n\nChuẩn Xác: Kỹ năng có thể chí mạng.",
                    "desc_vi": "Nhận 12\xa0vàng và 20 Giáp & Kháng Phép.\n\nChuẩn Xác: Kỹ năng có thể chí mạng.",
                    "icon_url": "/static/assets/augments/DA_TradeSector.webp",
                }
            ],
        }
        offline_cat = StaticCatalog.from_snapshot_dict(legacy_payload)
        enriched_aug = offline_cat.augments["DA_LegacyTestAug"]
        self.assertIn("[gold]12 vàng[/gold]", enriched_aug.desc_rich)
        self.assertIn("[armor]20 Giáp[/armor] & [mr]Kháng Phép[/mr]", enriched_aug.desc_rich)
        self.assertIn("[kw]Chuẩn Xác[/kw]", enriched_aug.desc_rich)
        self.assertIn("\n\n", enriched_aug.desc_rich)
        self.assertEqual(format_augment_desc_rich(""), "")

        # Verify API and exported web/data/augments.json include desc_rich
        application = create_app()
        with TestClient(application) as client:
            api_augs = client.get("/api/augments").json()
        self.assertGreaterEqual(len(api_augs), 368)
        self.assertTrue(all(a.get("desc_rich") for a in api_augs))

        augs_json = ROOT / "web" / "data" / "augments.json"
        if augs_json.is_file():
            exported_augs = json.loads(augs_json.read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(exported_augs), 368)
            self.assertTrue(all(a.get("desc_rich") for a in exported_augs))

    def test_all_94_champions_have_valid_recommended_gear_groups(self) -> None:
        from app.emblem_advisor import resolve_emblem_trait
        from app.knowledge_base import (
            _AUTO_ATTACK_ARTIFACT_IDS,
            _MANA_ARTIFACT_IDS,
            build_kb_export_payload,
        )

        snap_path = Settings.from_env().snapshot_dir / "static_set19.json"
        catalog = load_static_snapshot(snap_path, env="live")
        kb = build_kb_export_payload(catalog)

        champ_bis = kb["champion_bis"]
        self.assertEqual(len(champ_bis), len(catalog.champions))
        self.assertEqual(len(champ_bis), 94)

        for cid, entry in champ_bis.items():
            champ = catalog.champions[cid]
            # Backward-compatible keys preserved
            for legacy_key in ("items", "alt_items", "avoid_items", "note"):
                self.assertIn(legacy_key, entry, f"{cid}: missing legacy key {legacy_key}")

            rec = entry.get("recommended_items")
            self.assertIsInstance(rec, dict, f"{cid}: missing recommended_items")
            avoid_ids = {it["item_id"] for it in entry["avoid_items"]}

            core = rec["core"]
            artifacts = rec["artifacts"]
            emblems = rec["emblems"]

            # Core: 4-6 valid craftables, none in avoid_items
            self.assertGreaterEqual(len(core), 4, f"{cid}: core has <4 items")
            self.assertLessEqual(len(core), 6, f"{cid}: core has >6 items")
            core_ids = [x["id"] for x in core]
            self.assertEqual(len(core_ids), len(set(core_ids)), f"{cid}: duplicate core items")
            for row in core:
                item = catalog.items.get(row["id"])
                self.assertIsNotNone(item, f"{cid}: unknown core item {row['id']}")
                assert item is not None
                self.assertEqual(item.category, "craftable", f"{cid}: non-craftable core item {row['id']}")
                self.assertNotIn(row["id"], avoid_ids, f"{cid}: core item in avoid_items {row['id']}")
                self.assertTrue(row.get("reason"), f"{cid}: empty core reason")

            # Artifacts: 3-4 valid Set 19 artifacts respecting manaless/ammo/Sona rules
            self.assertGreaterEqual(len(artifacts), 3, f"{cid}: artifacts has <3 items")
            self.assertLessEqual(len(artifacts), 4, f"{cid}: artifacts has >4 items")
            art_ids = [x["id"] for x in artifacts]
            self.assertEqual(len(art_ids), len(set(art_ids)), f"{cid}: duplicate artifacts")
            is_manaless_or_ammo = champ.skill.mana_max is None or champ.skill.mana_max <= 10
            for row in artifacts:
                item = catalog.items.get(row["id"])
                self.assertIsNotNone(item, f"{cid}: unknown artifact {row['id']}")
                assert item is not None
                self.assertEqual(item.category, "artifact", f"{cid}: non-artifact item {row['id']}")
                self.assertTrue(row.get("reason"), f"{cid}: empty artifact reason")
                if is_manaless_or_ammo or cid == "DA_Karthus19":
                    self.assertNotIn(
                        row["id"],
                        _MANA_ARTIFACT_IDS,
                        f"{cid}: manaless/non-mana unit given mana artifact {row['id']}",
                    )
                if cid == "DA_Sona19":
                    self.assertNotIn(
                        row["id"],
                        _AUTO_ATTACK_ARTIFACT_IDS,
                        f"{cid}: Sona given auto-attack artifact {row['id']}",
                    )

            # Emblems: 3 valid emblems, strictly non-native traits
            self.assertEqual(len(emblems), 3, f"{cid}: expected 3 emblems, got {len(emblems)}")
            emb_ids = [x["id"] for x in emblems]
            self.assertEqual(len(emb_ids), len(set(emb_ids)), f"{cid}: duplicate emblems")
            for row in emblems:
                item = catalog.items.get(row["id"])
                self.assertIsNotNone(item, f"{cid}: unknown emblem {row['id']}")
                assert item is not None
                self.assertEqual(item.category, "emblem", f"{cid}: non-emblem item {row['id']}")
                trait = resolve_emblem_trait(item, catalog)
                self.assertIsNotNone(trait, f"{cid}: emblem {row['id']} has no resolved trait")
                assert trait is not None
                self.assertNotIn(
                    trait.id,
                    champ.traits,
                    f"{cid}: recommended native trait emblem {row['id']} ({trait.id})",
                )
                self.assertTrue(row.get("reason"), f"{cid}: empty emblem reason")

        # Spot-check curated Set 19 synergies
        graves_rec = champ_bis["DA_Graves19"]["recommended_items"]
        self.assertIn("DA_Artifact_HellfireHatchet", [x["id"] for x in graves_rec["artifacts"]])
        self.assertEqual(graves_rec["emblems"][0]["id"], "DA_Swiftstriker19_Emblem")
        self.assertIn("DA_Artifact_RapidFireCannon", [x["id"] for x in champ_bis["DA_Jax19"]["recommended_items"]["artifacts"]])
        self.assertIn("DA_Artifact_Manazane", [x["id"] for x in champ_bis["DA_Sona19"]["recommended_items"]["artifacts"]])
        self.assertEqual(champ_bis["DA_Amumu19"]["recommended_items"]["emblems"][0]["id"], "TFT_Emblem_CHANGEME")

        # Verify API and exported web/data/knowledge_base.json serve recommended_items for all 94 champions
        application = create_app()
        with TestClient(application) as client:
            api_kb = client.get("/api/knowledge").json()
        self.assertEqual(len(api_kb["champion_bis"]), 94)
        self.assertTrue(all("recommended_items" in v for v in api_kb["champion_bis"].values()))

        kb_json = ROOT / "web" / "data" / "knowledge_base.json"
        if kb_json.is_file():
            file_kb = json.loads(kb_json.read_text(encoding="utf-8"))
            self.assertEqual(len(file_kb["champion_bis"]), 94)
            self.assertTrue(all("recommended_items" in v for v in file_kb["champion_bis"].values()))

    def test_all_82_enriched_comps_have_resolvable_augments_suggested(self) -> None:
        from app.merger import enrich_comp, enrich_comps

        cfg = Settings.from_env()
        catalog = load_static_snapshot(cfg.snapshot_dir / "static_set19.json", env="live")

        raw_payload = json.loads((ROOT / "data" / "comps.json").read_text(encoding="utf-8"))
        raw_list = raw_payload["comps"] if isinstance(raw_payload, dict) else raw_payload
        raw_models = [Comp.model_validate(c) for c in raw_list]
        self.assertGreaterEqual(len(raw_models), 60)

        enriched = enrich_comps(raw_models, catalog)
        self.assertEqual(len(enriched), len(raw_models))

        for orig, comp in zip(raw_models, enriched):
            self.assertTrue(comp.augments_suggested, f"{comp.id}: augments_suggested is empty after enrich_comp")
            if orig.augments_suggested:
                if comp.hero_augment and comp.hero_augment.get("augment_name"):
                    ha_name = comp.hero_augment["augment_name"]
                    self.assertEqual(comp.augments_suggested[0], ha_name)
                    if ha_name in orig.augments_suggested:
                        self.assertEqual(
                            comp.augments_suggested,
                            [ha_name, *[a for a in orig.augments_suggested if a != ha_name]],
                        )
                    else:
                        self.assertEqual(comp.augments_suggested, [ha_name, *orig.augments_suggested])
                else:
                    self.assertEqual(comp.augments_suggested, orig.augments_suggested)
            else:
                self.assertGreaterEqual(len(comp.augments_suggested), 4, f"{comp.id}: fallback < 4 augments")
                self.assertLessEqual(len(comp.augments_suggested), 7, f"{comp.id}: fallback > 7 augments")
            for aug_ref in comp.augments_suggested:
                resolved = catalog.resolve_augment_obj(aug_ref)
                self.assertIsNotNone(resolved, f"{comp.id}: unresolved augment {aug_ref!r}")
            # Verify idempotency
            self.assertEqual(comp.model_dump(), enrich_comp(comp, catalog).model_dump())

        # Verify /api/comps returns non-empty resolvable augments on all comps
        application = create_app()
        with TestClient(application) as client:
            api_comps = client.get("/api/comps").json()
        self.assertGreaterEqual(len(api_comps), 60)
        for comp in api_comps:
            self.assertTrue(comp.get("augments_suggested"), f"/api/comps {comp['id']} missing augments_suggested")
            for aug_ref in comp["augments_suggested"]:
                self.assertIsNotNone(catalog.resolve_augment_obj(aug_ref))

    def test_star_levels_across_unlocks_comps_and_emblems(self) -> None:
        cfg = Settings.from_env()
        catalog = load_static_snapshot(cfg.snapshot_dir / "static_set19.json", env="live")

        application = create_app()
        with TestClient(application) as client:
            # 1. All /api/comps carry complete 1..3 star_levels matching champions & star_targets
            api_comps = client.get("/api/comps").json()
            self.assertGreaterEqual(len(api_comps), 60)
            for comp in api_comps:
                star_levels = comp.get("star_levels") or {}
                self.assertTrue(star_levels, f"/api/comps {comp['id']} missing star_levels")
                for cid in comp["champions"]:
                    self.assertIn(cid, star_levels, f"{comp['id']} missing star level for {cid}")
                    self.assertIn(star_levels[cid], (1, 2, 3))
                for st_cid in comp.get("star_targets") or []:
                    if st_cid in star_levels:
                        self.assertEqual(star_levels[st_cid], 3, f"{comp['id']} star_target {st_cid} not 3★")

            # 2. Unlock Planner: Mordekaiser >= 9★ Pentakill, Akali K/DA >= 12★ K/DA, Aphelios 2★ Yone/Alune, Seraphine 4x 3★, Smeech 1★ ok
            morde = client.post("/api/unlock-planner", json={"target": "mordekaiser"}).json()
            m_plan = morde["plans"][0]
            pk_sum = sum(
                m_plan["unlock_star_levels"][cid]
                for cid in m_plan["unlock_board"]
                if "DA_Pentakill19" in catalog.champions[cid].traits
            )
            self.assertGreaterEqual(pk_sum, 9, f"Mordekaiser unlock board Pentakill stars {pk_sum} < 9")
            self.assertIn("9★", m_plan["star_requirement_summary"])
            self.assertGreaterEqual(len(m_plan["star_requirement_units"]), 5)
            for cid in m_plan["final_board"]:
                self.assertIn(m_plan["star_levels"][cid], (1, 2, 3))

            akali_kda = client.post("/api/unlock-planner", json={"target": "akali_kda"}).json()
            k_plan = akali_kda["plans"][0]
            kda_sum = sum(
                k_plan["unlock_star_levels"][cid]
                for cid in k_plan["unlock_board"]
                if "DA_KDA19" in catalog.champions[cid].traits
            )
            self.assertGreaterEqual(kda_sum, 12, f"Akali K/DA unlock board K/DA stars {kda_sum} < 12")
            self.assertIn("12★", k_plan["star_requirement_summary"])

            aphelios = client.post("/api/unlock-planner", json={"target": "aphelios"}).json()
            a_plan = aphelios["plans"][0]
            self.assertEqual(a_plan["unlock_star_levels"]["DA_Yone19"], 2)
            self.assertEqual(a_plan["unlock_star_levels"]["DA_Alune19"], 2)

            seraphine = client.post("/api/unlock-planner", json={"target": "seraphine"}).json()
            s_plan = seraphine["plans"][0]
            three_stars = [cid for cid, st in s_plan["star_levels"].items() if st == 3]
            self.assertGreaterEqual(len(three_stars), 4)

            smeech = client.post("/api/unlock-planner", json={"target": "smeech"}).json()
            sm_plan = smeech["plans"][0]
            self.assertIn(1, sm_plan["unlock_star_levels"].values())
            self.assertEqual(sm_plan["star_levels"]["DA_Smeech19"], 2)

            # 3. Emblem Advisor recommendations include complete star_levels
            emb = client.post("/api/emblem-advisor", json={"emblems": ["DA_Pentakill19_Emblem"], "target_level": 8}).json()
            self.assertGreater(len(emb["results"]), 0)
            for rec in emb["results"]:
                self.assertEqual(set(rec["star_levels"].keys()), set(rec["champions"]))
                for st in rec["star_levels"].values():
                    self.assertIn(st, (1, 2, 3))

        # 4. Exported web/data/comps.json and web/data/unlocks.json carry star fields for GitHub Pages offline mode
        web_comps = json.loads((ROOT / "web" / "data" / "comps.json").read_text(encoding="utf-8"))
        web_comps_list = web_comps["comps"] if isinstance(web_comps, dict) else web_comps
        self.assertTrue(all(len(c.get("star_levels") or {}) == len(c["champions"]) for c in web_comps_list))

        web_unlocks = json.loads((ROOT / "web" / "data" / "unlocks.json").read_text(encoding="utf-8"))
        morde_bp = web_unlocks["curated_blueprints"]["mordekaiser"][0]
        self.assertGreaterEqual(len(morde_bp.get("unlock_star_levels") or {}), 8)
        self.assertGreaterEqual(len(morde_bp.get("star_levels") or {}), 8)
        self.assertIn("9★", morde_bp.get("star_requirement_summary", ""))


class Round3TraitAndItemTooltipTests(unittest.TestCase):
    """Verify Round-3 piecewise-linear curve parser, all 50 traits, and all 176 items with base stats."""

    ALLOWED_RICH_TAGS: frozenset[str] = frozenset(
        {"gold", "ad", "ap", "hp", "shield", "armor", "mr", "as", "mana", "crit", "true", "kw", "stat"}
    )

    def _assert_clean_tooltip_text(self, label: str, plain: str, rich: str) -> None:
        self.assertTrue(plain, f"{label}: plain text must be non-empty")
        self.assertTrue(rich, f"{label}: desc_rich must be non-empty")
        for bad_label, pat in (
            ("brace leak", r"\{|\}"),
            ("at-var leak", r"@[A-Za-z0-9_]+@"),
            ("xml tag leak", r"<[^>]+>"),
            ("NBSP leak", r"\xa0"),
        ):
            self.assertIsNone(re.search(pat, plain), f"{label}: {bad_label} in {plain!r}")
            self.assertIsNone(re.search(pat, rich), f"{label}: {bad_label} in {rich!r}")

        tag_re = re.compile(r"\[(/?)(" + "|".join(sorted(self.ALLOWED_RICH_TAGS)) + r")\]")
        stack: list[str] = []
        for slash, tag in tag_re.findall(rich):
            if not slash:
                self.assertEqual(stack, [], f"{label}: nested tag [{tag}] inside {stack}")
                stack.append(tag)
            else:
                self.assertTrue(stack and stack[-1] == tag, f"{label}: unbalanced [/{tag}]")
                stack.pop()
        self.assertEqual(stack, [], f"{label}: unclosed rich tags {stack}")
        self.assertEqual(tag_re.sub("", rich), plain, f"{label}: stripped desc_rich drifted from plain text")

    def test_curve_interpolation_formats_icons_and_legacy_enrichment(self) -> None:
        from app.static_data import (
            _extract_curve_series,
            _format_number,
            clean_tft_text,
            parse_item_stats,
        )

        # Piecewise-linear interpolation between knots & endpoint clamping
        self.assertAlmostEqual(_extract_curve_series({"A": [[0, 0], [2, 0.5], [3, 0.8]]}, None, "A", column=1)[0], 0.25)
        self.assertAlmostEqual(_extract_curve_series({"R": [[1, 0.15], [3, 0.25], [4, 0.35]]}, None, "R", column=2)[0], 0.20)
        self.assertAlmostEqual(_extract_curve_series({"D": [[1, 0.12], [3, 0.20], [4, 0.22]]}, None, "D", column=2)[0], 0.16)
        self.assertAlmostEqual(_extract_curve_series({"G": [[0, 0], [1, 2], [3, 4]]}, None, "G", column=2)[0], 3.0)
        self.assertAlmostEqual(_extract_curve_series({"H": [[0, 0], [1, 100], [3, 200], [4, 350]]}, None, "H", column=2)[0], 150.0)
        self.assertAlmostEqual(_extract_curve_series({"S": [[0, 0], [1, 0.05], [2, 0.08], [4, 0.22]]}, None, "S", column=3)[0], 0.15)
        self.assertAlmostEqual(_extract_curve_series({"E": [[0, 0], [2, 0.5]]}, None, "E", column=1)[0], 0.25)
        self.assertAlmostEqual(_extract_curve_series({"M": [[0, 0], [2, 2]]}, None, "M", column=1)[0], 1.0)
        # Baron Nashor 1/2/3-star series without explicit column
        baron_series = _extract_curve_series({"Steal": [[1, 0.05], [3, 0.3], [4, 0.3]]}, None, "Steal")
        self.assertEqual([round(x, 4) for x in baron_series], [0.05, 0.175, 0.3])
        # Case-insensitive curveTable precedence over stale curveValues
        self.assertEqual(
            _extract_curve_series({"ArmorForTanksandFighters": [[1, 35]]}, {"ArmorForTanksAndFighters": [[1, 85]]}, "ArmorForTanksAndFighters", column=1),
            [35.0],
        )

        # Formats: minus1, percentMinusOne, invertedPercent
        self.assertEqual(_format_number(1.25, "minus1"), "25%")
        self.assertEqual(_format_number(1.08, "percentMinusOne"), "8%")
        self.assertEqual(_format_number(0.9, "invertedPercent"), "10%")
        self.assertEqual(_format_number(0.82, "invertedPercent"), "18%")

        # Icon preservation without double-printing & range deduplication
        jug_txt = clean_tft_text(
            '(2) <TFTCurveTable row="Min" format="percent" column="1" icon="icon.Dura"/> - <TFTCurveTable row="Max" format="percent" column="1" icon="icon.Dura"/>',
            curve_table={"Min": [[1, 0.18]], "Max": [[1, 0.25]]},
        )
        self.assertEqual(jug_txt, "(2) 18% - 25% Chống Chịu")

        bg_txt = clean_tft_text(
            '(2) <TFTCurveTable row="Def" column="1" icon="icon.Armor, icon.MR"/>',
            curve_table={"Def": [[1, 22]]},
        )
        self.assertEqual(bg_txt, "(2) 22 Giáp & Kháng Phép")

        comp_txt = clean_tft_text(
            '<img id="Icon.AD"/> +<TFTCurveTable row="AD" format="percent"/> Sức Mạnh Công Kích',
            curve_table={"AD": [[1, 0.1]]},
        )
        self.assertEqual(comp_txt, "+10% Sức Mạnh Công Kích")

        # Runtime counter & template brace cleanup
        mf_clean = clean_tft_text(
            'Ghi nhận sát thương.\n\nĐiểm Hiện Tại: <TFTAttribute attributeID="TFTTraitAttributes.Stack"/>\n'
            '{Set19.Unit.MissFortune.Tooltip.NextBreakpoint}\nVàng đã thu được: <TFTAttribute attributeId="TFTItemAttributes.Stack"/>\n'
            'Hồi Máu Đồng Minh: <TFTAttribute attributeID="TFTCalculationAttributes.HealthCalc1"/>',
        )
        self.assertEqual(mf_clean, "Ghi nhận sát thương.")

        # Item statLine parsing (attributeValues + invertedPercent + percentMinusOne)
        parsed_stats = parse_item_stats(
            '<TFTAttribute attributeId="TFTCalculationAttributes.HealthCalc1" icon="icon.Health" fallbackRow="Base_Health"/> '
            '<TFTCurveTable row="IncomingDmgMod" icon="icon.Dura" format="invertedPercent"/> '
            '<TFTCurveTable row="DamageAmp" icon="icon.DamageAmp" format="percentMinusOne"/>',
            curve_table={"Base_Health": [[1, 300]], "IncomingDmgMod": [[1, 0.9]], "DamageAmp": [[1, 1.08]]},
            attr_values={"TFTCalculationAttributes.HealthCalc1": [300, 300, 300, 300]},
        )
        self.assertEqual([(s["key"], s["value"]) for s in parsed_stats], [("hp", "+300"), ("dura", "+10%"), ("dmgamp", "+8%")])

        # Legacy snapshot without desc_rich / is_unique / associated_traits enriches cleanly
        legacy_cat = StaticCatalog.from_snapshot_dict(
            {
                "set": 19,
                "patch": "19.2",
                "champions": [],
                "traits": [
                    {
                        "id": "DA_Arcanist19",
                        "name": "Pháp Sư",
                        "name_en": "Arcanist",
                        "name_vi": "Pháp Sư",
                        "breakpoints": [2, 4, 6],
                        "icon_url": "/static/assets/traits/DA_Arcanist19.webp",
                        "description": "Nhận 25%\xa0SMPT.",
                        "description_vi": "Nhận 25%\xa0SMPT.",
                        "effects": [{"min_units": 2, "style": 1, "label": "2", "desc_vi": "12% SMPT"}],
                    }
                ],
                "items": [
                    {
                        "id": "DA_Arcanist19_Emblem",
                        "name": "Ấn Pháp Sư",
                        "name_en": "Arcanist Emblem",
                        "name_vi": "Ấn Pháp Sư",
                        "icon_url": "/static/assets/items/DA_Arcanist19_Emblem.webp",
                        "desc": "Chủ sở hữu nhận thêm tộc/hệ Pháp Sư.\n\nDuy nhất - chỉ 1 mỗi tướng",
                        "desc_vi": "Chủ sở hữu nhận thêm tộc/hệ Pháp Sư.\n\nDuy nhất - chỉ 1 mỗi tướng",
                        "category": "emblem",
                    },
                    {
                        "id": "DA_RadiantLuckyItemChest",
                        "name": "Rương Ánh Sáng",
                        "name_en": "Radiant Lucky Item Chest",
                        "name_vi": "Rương Ánh Sáng",
                        "icon_url": "/static/assets/items/DA_RadiantLuckyItemChest.webp",
                        "desc": "Mở rương.",
                        "desc_vi": "Mở rương.",
                        "category": "radiant",
                    },
                ],
                "augments": [],
            }
        )
        tr = legacy_cat.traits["DA_Arcanist19"]
        self.assertIn("[ap]25% SMPT[/ap]", tr.desc_rich)
        self.assertIn("[ap]12% SMPT[/ap]", tr.effects[0].desc_rich)
        emb = legacy_cat.items["DA_Arcanist19_Emblem"]
        self.assertTrue(emb.is_unique)
        self.assertEqual(emb.associated_traits, ["DA_Arcanist19"])
        self.assertTrue(emb.desc_rich)
        self.assertEqual(legacy_cat.items["DA_RadiantLuckyItemChest"].category, "consumable")

    def test_all_50_traits_have_complete_breakpoint_rows_and_clean_descriptions(self) -> None:
        snap_path = Settings.from_env().snapshot_dir / "static_set19.json"
        catalog = load_static_snapshot(snap_path, env="live")
        self.assertEqual(len(catalog.traits), 50)

        for tid, trait in catalog.traits.items():
            self._assert_clean_tooltip_text(f"trait:{tid}", trait.description_vi, trait.desc_rich)
            if len(trait.breakpoints) >= 2:
                self.assertTrue(trait.effects, f"{tid}: multi-breakpoint trait missing effects[]")
            for idx, eff in enumerate(trait.effects):
                self.assertGreater(eff.min_units, 0, f"{tid}: eff[{idx}] min_units <= 0")
                self.assertTrue(eff.label, f"{tid}: eff[{idx}] missing label")
                self._assert_clean_tooltip_text(f"trait:{tid}:eff[{idx}]", eff.desc_vi, eff.desc_rich)
                self.assertNotIn("chuck it in", eff.desc_vi.lower())

        # Verify exact interpolated & special Set 19 trait breakpoints
        jug = catalog.traits["DA_Juggernaut19"]
        self.assertEqual([e.desc_vi for e in jug.effects], ["18% - 25% Chống Chịu", "28% - 35% Chống Chịu", "35% - 48% Chống Chịu"])

        arc = catalog.traits["DA_Arcanist19"]
        self.assertIn("25% SMPT", arc.effects[0].desc_vi)
        self.assertIn("50% SMPT", arc.effects[1].desc_vi)
        self.assertIn("80% SMPT", arc.effects[2].desc_vi)

        ren = catalog.traits["DA_Renegade19"]
        self.assertIn("15% Tỉ Lệ Chí Mạng", ren.effects[0].desc_vi)
        self.assertIn("20% Tỉ Lệ Chí Mạng", ren.effects[1].desc_vi)
        self.assertIn("16% Sát Thương Chí Mạng", ren.effects[1].desc_vi)
        self.assertIn("25% Tỉ Lệ Chí Mạng", ren.effects[2].desc_vi)
        self.assertIn("35% Tỉ Lệ Chí Mạng", ren.effects[3].desc_vi)
        self.assertIn("10% Chống Chịu", ren.effects[3].desc_vi)

        bg = catalog.traits["DA_Bodyguard19"]
        self.assertEqual([e.desc_vi for e in bg.effects], ["22 Giáp & Kháng Phép", "55 Giáp & Kháng Phép", "105 Giáp & Kháng Phép"])

        kda = catalog.traits["DA_KDA19"]
        self.assertEqual(len(kda.effects), 7)
        self.assertEqual(kda.effects[3].label, "10★")
        self.assertIn("25%", kda.effects[3].desc_vi)

        beach = catalog.traits["DA_OceanSong19"]
        self.assertEqual([e.min_units for e in beach.effects], [3, 5, 7])
        self.assertIn("25% Tốc Độ Đánh", beach.effects[0].desc_vi)
        self.assertIn("5 Năng Lượng", beach.effects[0].desc_vi)
        self.assertIn("45% Tốc Độ Đánh", beach.effects[1].desc_vi)
        self.assertIn("20% Máu", beach.effects[2].desc_vi)
        self.assertIn("30 Năng Lượng", beach.effects[2].desc_vi)

        hs = catalog.traits["DA_Heartsteel19"]
        self.assertEqual([e.min_units for e in hs.effects], [1, 3, 5, 7, 7])
        self.assertEqual([e.style for e in hs.effects[-2:]], [3, 4])
        self.assertEqual(
            [mb.key for mb in hs.member_bonuses],
            ["sett", "kayn", "ezreal", "ksante", "alune", "yone", "aphelios", "emblem", "sona"],
        )
        for snippet in (
            "Sett (+75 Máu)",
            "Kayn (+7% SMCK)",
            "Ezreal (+10% Tỉ Lệ Chí Mạng)",
            "K'Sante (+8 Giáp & Kháng Phép)",
            "Alune (+7% SMPT)",
            "Yone (+5% Hút Máu Toàn Phần)",
            "Aphelios (+6% Tốc Độ Đánh)",
            "Ấn Heartsteel (+3% Chống Chịu)",
            "Sona (+5% Hồi Máu & Lá Chắn)",
        ):
            self.assertIn(snippet, hs.description_vi)

        pk = catalog.traits["DA_Pentakill19"]
        self.assertEqual([e.min_units for e in pk.effects], [3, 5, 7, 7])
        self.assertIn("3 kẻ địch", pk.effects[1].desc_vi)

        td = catalog.traits["DA_TrueDamage19"]
        self.assertEqual(len(td.effects), 6)
        self.assertIn("18% sát thương chuẩn", td.effects[0].desc_vi)
        self.assertIn("2 Hào Nhoáng", td.effects[0].desc_vi)
        self.assertIn("10% Hào Nhoáng", td.effects[1].desc_vi)

        self.assertIn("150 Máu", catalog.traits["DA_GlitterBomb19"].effects[1].desc_vi)
        self.assertIn("15% Tốc Độ Đánh", catalog.traits["DA_GlitterBomb19"].effects[1].desc_vi)
        self.assertIn("15% Tốc Độ Đánh", catalog.traits["DA_Swiftstriker19"].effects[2].desc_vi)
        self.assertIn("25%", catalog.traits["DA_Encore19"].effects[0].desc_vi)
        self.assertIn("1 Tai To Mặt Lớn", catalog.traits["DA_Hitmaker19"].effects[0].desc_vi)
        self.assertEqual(catalog.traits["DA_Collab19"].effects[0].desc_vi, "12% SMCK & SMPT")
        self.assertIn("70%/105%/500%", catalog.traits["DA_Rell19_UniqueTrait"].description_vi)
        self.assertIn("5%/17.5%/30%", catalog.traits["DA_BaronNashor19_UniqueTrait"].description_vi)
        self.assertIn("2500", catalog.traits["DA_Teemo19_UniqueTrait"].description_vi)
        self.assertIn("50.000", catalog.traits["DA_MissFortune19_UniqueTrait"].description_vi)

        # Verify API and exported web/data/traits.json match
        application = create_app()
        with TestClient(application) as client:
            api_traits = client.get("/api/traits").json()
        self.assertEqual(len(api_traits), 50)
        self.assertTrue(all(t.get("description_vi") and t.get("desc_rich") for t in api_traits))

        traits_json = ROOT / "web" / "data" / "traits.json"
        if traits_json.is_file():
            exported = json.loads(traits_json.read_text(encoding="utf-8"))
            self.assertEqual(len(exported), 50)
            self.assertTrue(all(t.get("description_vi") and t.get("desc_rich") for t in exported))

    def test_all_176_items_have_clean_descriptions_and_complete_base_stats(self) -> None:
        snap_path = Settings.from_env().snapshot_dir / "static_set19.json"
        catalog = load_static_snapshot(snap_path, env="live")
        self.assertEqual(len(catalog.items), 176)

        items_with_stats = 0
        emblems_checked = 0
        for iid, item in catalog.items.items():
            self._assert_clean_tooltip_text(f"item:{iid}", item.desc_vi, item.desc_rich)
            if item.stats:
                items_with_stats += 1
                for st in item.stats:
                    for field in ("key", "label", "short", "value", "token"):
                        self.assertTrue(st.get(field), f"{iid}: stat missing {field}: {st}")
                    self.assertTrue(st["value"].startswith(("+", "-")), f"{iid}: unsigned stat {st}")
                    self.assertNotIn(st["value"], ("+0", "+0%"), f"{iid}: zero stat {st}")
            if item.category == "emblem":
                emblems_checked += 1
                self.assertTrue(item.associated_traits, f"{iid}: emblem missing associated_traits")
                for tid in item.associated_traits:
                    self.assertIn(tid, catalog.traits, f"{iid}: unknown associated trait {tid}")

        self.assertGreaterEqual(items_with_stats, 140)
        self.assertEqual(emblems_checked, 22)

        # Spot-check tricky base stats, units, stage scaling, unique items, and category fixes
        def stat_map(item_id: str) -> dict[str, str]:
            return {s["key"]: s["value"] for s in catalog.items[item_id].stats}

        self.assertEqual(stat_map("DA_Artifact_RapidFireCannon").get("dmgamp"), "+8%")
        self.assertEqual(stat_map("DA_Artifact_RapidFireCannon").get("as"), "+55%")
        self.assertEqual(stat_map("DA_SteadfastHeart").get("hp"), "+300")
        self.assertEqual(stat_map("DA_SteadfastHeartRadiant").get("hp"), "+500")
        self.assertEqual(stat_map("DA_SpiritVisage").get("dura"), "+10%")
        self.assertEqual(stat_map("DA_SpiritVisage_Radiant").get("dura"), "+18%")
        self.assertEqual(stat_map("DA_Artifact_VoidGauntlet").get("dura"), "+10%")
        self.assertEqual(stat_map("DA_Manager19_Emblem").get("mana"), "+2")
        self.assertEqual(stat_map("DA_Artifact_TheIndomitable").get("armor"), "+20")

        self.assertIn("35 Giáp và Kháng Phép", catalog.items["DA_AdaptiveHelm"].desc_vi)
        self.assertIn("85 Giáp và Kháng Phép", catalog.items["DA_AdaptiveHelm_Radiant"].desc_vi)
        self.assertIn("175/275/375/475/575", catalog.items["DA_Artifact_LichBane"].desc_vi)
        self.assertIn("25/45/65/85/100", catalog.items["DA_Artifact_WitsEnd"].desc_vi)
        self.assertIn("12/22/33/42/50", catalog.items["DA_Swiftstriker19_Emblem"].desc_vi)
        self.assertIn("20% Giáp", catalog.items["DA_Artifact_AegisOfDawn"].desc_vi)
        self.assertIn("21★", catalog.items["DA_KDA19_PrismaticQuestItem"].desc_vi)
        self.assertEqual(catalog.items["DA_RadiantLuckyItemChest"].category, "consumable")
        self.assertEqual(catalog.items["TFT_Emblem_CHANGEME"].associated_traits, ["DA_Prodigy19"])

        # Consumables recovered from armory_items + runtime counter lines stripped
        self.assertTrue(catalog.items["DA_Reforger"].desc_vi)
        self.assertTrue(catalog.items["DA_Consumable_ChampionDuplicator"].desc_vi)
        self.assertNotIn("Hồi Máu Đồng Minh", catalog.items["DA_HextechGunblade"].desc_vi)
        self.assertNotIn("Vàng đã thu được", catalog.items["DA_Artifact_GoldCollector"].desc_vi)
        self.assertNotIn("Số vàng đã tạo ra", catalog.items["DA_Artifact_MogulsMail"].desc_vi)
        self.assertTrue(catalog.items["DA_Artifact_GoldCollector"].is_unique)
        self.assertTrue(catalog.items["DA_Artifact_ZhonyasParadox"].is_unique)
        self.assertFalse(catalog.items["DA_InfinityEdge"].is_unique)

        # Verify API and exported web/data/items.json match
        application = create_app()
        with TestClient(application) as client:
            api_items = client.get("/api/items").json()
        self.assertEqual(len(api_items), 176)
        self.assertTrue(all(i.get("desc_vi") and i.get("desc_rich") for i in api_items))
        self.assertGreaterEqual(sum(1 for i in api_items if i.get("stats")), 140)

        items_json = ROOT / "web" / "data" / "items.json"
        if items_json.is_file():
            exported = json.loads(items_json.read_text(encoding="utf-8"))
            self.assertEqual(len(exported), 176)
            self.assertTrue(all(i.get("desc_vi") and i.get("desc_rich") for i in exported))
            self.assertGreaterEqual(sum(1 for i in exported if i.get("stats")), 140)

    def test_player_nfc_riot_id_and_riot_match_end_timestamp(self) -> None:
        import unicodedata
        from datetime import datetime, timezone
        from app.player import _resolve_riot_match_end_time, build_match_detail_response

        nfc_id = unicodedata.normalize("NFC", "TIKTOK BỐGIÀTFT#HEHE")
        nfd_id = unicodedata.normalize("NFD", "TIKTOK BỐGIÀTFT#HEHE")
        self.assertEqual(parse_riot_id(nfd_id), parse_riot_id(nfc_id))

        # Match end time uses game_datetime directly and clamps <= now
        end_ms = int(datetime(2026, 12, 17, 12, 45, 27, tzinfo=timezone.utc).timestamp() * 1000)
        now_ts = datetime(2026, 12, 17, 12, 55, 27, tzinfo=timezone.utc).timestamp()
        ended_iso, mins_ago = _resolve_riot_match_end_time(
            {"game_datetime": end_ms, "game_length": 2220.0},
            now_sec=now_ts,
        )
        self.assertEqual(ended_iso, "2026-12-17T12:45:27Z")
        self.assertEqual(mins_ago, 10)

        # Match detail focus matching works across NFC vs NFD Riot IDs
        catalog = _build_synthetic_catalog()
        raw_match = {
            "info": {
                "game_datetime": end_ms,
                "game_length": 2220.0,
                "queue_id": 1100,
                "participants": [
                    {
                        "puuid": "p-focus",
                        "riotIdGameName": unicodedata.normalize("NFC", "TIKTOK BỐGIÀTFT"),
                        "riotIdTagline": "HEHE",
                        "placement": 3,
                        "level": 10,
                        "last_round": 34,
                        "units": [],
                        "traits": [],
                        "augments": [],
                    }
                ],
            }
        }
        detail = build_match_detail_response(
            "VN2_1675510570",
            raw_match,
            [],
            catalog,
            region="vn",
            focus_riot_id=nfd_id,
        )
        self.assertEqual(len(detail.participants), 1)
        self.assertTrue(detail.participants[0].is_focused_player)


class HeroAugmentAndAbilityIconsTests(unittest.TestCase):
    """Verify authentic Set 19 champion ability icons, Riot scaling icons, 7 Hero Augments, and comp attachment."""

    def test_all_94_champions_have_authentic_ability_icons_and_riot_scaling_icons(self) -> None:
        cfg = Settings.from_env()
        catalog = load_static_snapshot(cfg.snapshot_dir / "static_set19.json", env="live")
        self.assertGreaterEqual(len(catalog.champions), 94)

        for cid, champ in catalog.champions.items():
            self.assertTrue(
                champ.skill.icon_url.startswith("/static/assets/abilities/"),
                f"{cid} missing local authentic ability icon_url: {champ.skill.icon_url!r}",
            )
            local_file = ROOT / "web" / champ.skill.icon_url.lstrip("/")
            self.assertTrue(local_file.is_file(), f"{cid} ability WebP missing on disk: {local_file}")
            self.assertTrue(
                champ.skill.online_icon_url.startswith("https://cdn.metatft.com/"),
                f"{cid} missing trusted online ability icon URL: {champ.skill.online_icon_url!r}",
            )
            for sc in champ.skill.scalings:
                self.assertIn("icons", sc, f"{cid} scaling missing icons list: {sc}")

        # Garen preserves dual Health+AP heal scaling & AD physical damage wave scaling
        garen = catalog.champions["DA_Garen19"]
        self.assertIn("[ico:hp][ico:ap]", garen.skill.desc_rich)
        self.assertIn("[ico:ad]", garen.skill.desc_rich)
        self.assertNotIn("[ico:", garen.skill.desc)
        self.assertEqual(garen.skill.scalings[0]["icons"], ["hp", "ap"])
        self.assertEqual(garen.skill.scalings[1]["icons"], ["ad"])

        # Rell preserves dual Armor+MR scaling icons
        rell = catalog.champions["DA_Rell19"]
        self.assertIn("[ico:armor][ico:mr]", rell.skill.desc_rich)

    def test_all_7_set19_hero_augment_champions_have_complete_override_data(self) -> None:
        cfg = Settings.from_env()
        catalog = load_static_snapshot(cfg.snapshot_dir / "static_set19.json", env="live")

        expected_heroes = {
            "DA_Annie19": ("DA_Annie19_HeroAugment", "Gold", "Magic Caster", 8),
            "DA_Elise19": ("DA_Elise19_HeroAugment", "Silver", "Magic Assassin", 1),
            "DA_Kennen19": ("DA_Kennen19_HeroAugment", "Silver", "Magic Assassin", 1),
            "DA_Lillia19": ("DA_Lillia19_HeroAugment", "Silver", "Magic Fighter", 1),
            "DA_Olaf19": ("DA_Olaf19_HeroAugment", "Silver", "Attack Marksman", 4),
            "DA_Renekton19": ("DA_Renekton19_HeroAugment", "Gold", "Attack Fighter", 1),
            "DA_Sett19": ("DA_Sett19_HeroAugment", "Silver", "Attack Fighter", 1),
        }
        actual_hero_ids = {cid for cid, c in catalog.champions.items() if c.hero_augment is not None}
        self.assertEqual(actual_hero_ids, set(expected_heroes.keys()))

        for cid, (aug_id, tier, role, rng) in expected_heroes.items():
            ha = catalog.champions[cid].hero_augment
            self.assertIsNotNone(ha)
            assert ha is not None
            self.assertEqual(ha.augment_id, aug_id)
            self.assertEqual(ha.tier, tier)
            self.assertEqual(ha.role, role)
            self.assertEqual(ha.range, rng)
            self.assertTrue(ha.icon_url.startswith("/static/assets/augments/"))
            self.assertTrue(ha.skill.icon_url.startswith("/static/assets/abilities/"))
            self.assertTrue((ROOT / "web" / ha.skill.icon_url.lstrip("/")).is_file())
            self.assertTrue(ha.skill.desc_rich)
            self.assertGreaterEqual(len(ha.skill.scalings), 1)
            self.assertGreaterEqual(len(ha.recommended_items), 4)
            self.assertGreaterEqual(len(ha.recommended_artifacts), 2)

    def test_hero_augment_comp_detection_precision_and_no_false_positives(self) -> None:
        from app.merger import enrich_comps

        cfg = Settings.from_env()
        catalog = load_static_snapshot(cfg.snapshot_dir / "static_set19.json", env="live")
        raw_payload = json.loads((ROOT / "data" / "comps.json").read_text(encoding="utf-8"))
        raw_list = raw_payload["comps"] if isinstance(raw_payload, dict) else raw_payload
        enriched = enrich_comps([Comp.model_validate(c) for c in raw_list], catalog)
        by_id = {c.id: c for c in enriched}

        expected_hero_comps = {
            "ionic-spark-elise": ("DA_Elise19_HeroAugment", "DA_Elise19"),
            "k-da-lillia": ("DA_Lillia19_HeroAugment", "DA_Lillia19"),
            "beach-pop-renekton": ("DA_Renekton19_HeroAugment", "DA_Renekton19"),
            "heartsteel-sett": ("DA_Sett19_HeroAugment", "DA_Sett19"),
            "he-s-electric-kennen": ("DA_Kennen19_HeroAugment", "DA_Kennen19"),
            "dung-si-olaf": ("DA_Olaf19_HeroAugment", "DA_Olaf19"),
            "ionic-spark-annie": ("DA_Annie19_HeroAugment", "DA_Annie19"),
            "toc-kich-renekton": ("DA_Renekton19_HeroAugment", "DA_Renekton19"),
            "lifeguard-on-duty": ("DA_Renekton19_HeroAugment", "DA_Renekton19"),
        }
        detected = [c for c in enriched if c.hero_augment]
        self.assertGreaterEqual(len(detected), len(expected_hero_comps))

        for comp_id, (aug_id, champ_id) in expected_hero_comps.items():
            if comp_id not in by_id:
                continue
            comp = by_id[comp_id]
            ha = comp.hero_augment
            self.assertIsNotNone(ha, f"{comp_id} missing expected hero_augment")
            assert ha is not None
            self.assertEqual(ha["augment_id"], aug_id)
            self.assertEqual(ha["champion_id"], champ_id)
            self.assertEqual(comp.augments_suggested[0], ha["augment_name"])
            self.assertEqual(comp.star_levels.get(champ_id), 3)
            self.assertIn(ha["augment_name"], comp.when_to_play[0])

        # Every detected Hero Augment comp (including newly scraped live clusters) must be consistent
        for comp in detected:
            ha = comp.hero_augment
            assert ha is not None
            self.assertIn(ha["champion_id"], comp.champions)
            self.assertEqual(comp.augments_suggested[0], ha["augment_name"])
            self.assertEqual(comp.star_levels.get(ha["champion_id"]), 3)
            self.assertIn(ha["augment_name"], comp.when_to_play[0])

        # Verify normal comps that merely field a Hero Augment champion are NOT falsely tagged
        for non_hero_id in ("ve-si-kennen", "ve-si-jax", "ionic-spark", "k-da-ahri", "beach-pop-ashe"):
            if non_hero_id in by_id:
                self.assertIsNone(by_id[non_hero_id].hero_augment, f"{non_hero_id} should NOT be tagged as Hero Augment comp")

        # Synthetic precision guardrail: tank Lillia with Hero Augment buried at slot #5 must NOT trigger
        template = enriched[0]
        non_hero_tank = template.model_copy(
            update={
                "id": "synthetic-kda-ahri",
                "name": "K/DA Ahri Flex",
                "tier": "A",
                "champions": ["DA_Ahri19", "DA_Lillia19", "DA_Neeko19", "DA_Evelynn19", "DA_Seraphine19_Indie", "DA_Ekko19", "DA_Leona19", "DA_AkaliKDA19"],
                "core_items": {
                    "DA_Ahri19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_StrikersFlail"],
                    "DA_Lillia19": ["DA_GargoyleStoneplate", "DA_WarmogsArmor"],
                },
                "augments_suggested": ["Vé Kim Cương", "Mũ Tử Thần", "Cốc Sức Mạnh", "Thợ Rèn Gậy", "Nhảy Múa Tung Tăng"],
                "star_levels": {},
                "hero_augment": None,
            }
        )
        # Synthetic positive: Lillia 3-star carry with Hero Augment BiS + explicit Hero Augment MUST trigger
        hero_carry = template.model_copy(
            update={
                "id": "synthetic-kda-lillia-hero",
                "name": "K/DA Reroll",
                "tier": "A",
                "champions": ["DA_Ahri19", "DA_Lillia19", "DA_Neeko19", "DA_Evelynn19", "DA_Seraphine19_Indie", "DA_Ekko19", "DA_Leona19", "DA_AkaliKDA19"],
                "core_items": {
                    "DA_Lillia19": ["DA_ArchangelsStaff", "DA_HextechGunblade", "DA_TitansResolve"],
                },
                "augments_suggested": ["Nhảy Múa Tung Tăng", "Vé Kim Cương"],
                "star_levels": {},
                "hero_augment": None,
            }
        )
        synth_enriched = {c.id: c for c in enrich_comps([non_hero_tank, hero_carry], catalog)}
        self.assertIsNone(synth_enriched["synthetic-kda-ahri"].hero_augment)
        self.assertIsNotNone(synth_enriched["synthetic-kda-lillia-hero"].hero_augment)
        assert synth_enriched["synthetic-kda-lillia-hero"].hero_augment is not None
        self.assertEqual(synth_enriched["synthetic-kda-lillia-hero"].hero_augment["augment_id"], "DA_Lillia19_HeroAugment")


class StatsAndExplorerTests(unittest.TestCase):
    """Verify Set 19 Stats Engine (/units, /items, /traits), on-demand details, Explorer queries, fallback, and SPA routes."""

    def test_new_stats_and_explorer_spa_routes(self) -> None:
        application = create_app()
        with TestClient(application) as client:
            for route in (
                "/units",
                "/units/",
                "/items",
                "/items/",
                "/traits",
                "/traits/",
                "/explorer",
                "/explorer/",
            ):
                resp = client.get(route)
                self.assertEqual(resp.status_code, 200, f"SPA route {route} failed")
                self.assertIn("text/html", resp.headers.get("content-type", ""))
                self.assertIn('<base href="/">', resp.text, f"SPA route {route} missing <base href='/'>")

    def test_stats_units_items_traits_and_detail_endpoints(self) -> None:
        application = create_app()
        with TestClient(application) as client:
            # 1. GET /api/stats/units
            u_resp = client.get("/api/stats/units")
            self.assertEqual(u_resp.status_code, 200, u_resp.text)
            u_data = u_resp.json()
            self.assertEqual(u_data["set"], 19)
            self.assertEqual(u_data["rank"], "diamond_plus")
            self.assertEqual(u_data["rank_label"], "Kim Cương+")
            self.assertGreater(u_data["total_games"], 1000)
            self.assertEqual(len(u_data["units"]), 94)
            units_with_stats = [u for u in u_data["units"] if u["has_stats"]]
            self.assertEqual(len(units_with_stats), 94)
            units_with_3star = [u for u in u_data["units"] if "3" in (u.get("star_stats") or {})]
            self.assertGreaterEqual(len(units_with_3star), 70)
            for u in u_data["units"]:
                self.assertTrue(u["icon_url"].startswith("/static/assets/"))
                self.assertEqual(len(u["places"]), 8)
                self.assertGreaterEqual(u["avg_place"], 1.0)
                self.assertLessEqual(u["avg_place"], 8.0)

            # 2. GET /api/stats/units/{unit_id} (valid + 404)
            ud_resp = client.get("/api/stats/units/DA_19_Ahri")
            self.assertEqual(ud_resp.status_code, 200, ud_resp.text)
            ud = ud_resp.json()
            self.assertEqual(ud["unit_id"], "DA_19_Ahri")
            self.assertGreater(ud["games"], 100)
            self.assertTrue({"1", "2", "3"}.issubset(set(ud["levels"].keys())))
            self.assertGreaterEqual(len(ud["items"]), 5)
            self.assertGreaterEqual(len(ud["builds"]), 3)
            self.assertEqual(len(ud["position"]), 28)
            self.assertEqual(client.get("/api/stats/units/NonExistentChamp999").status_code, 404)

            # 3. GET /api/stats/items
            i_resp = client.get("/api/stats/items")
            self.assertEqual(i_resp.status_code, 200, i_resp.text)
            i_data = i_resp.json()
            self.assertEqual(len(i_data["items"]), 176)
            items_with_stats = [i for i in i_data["items"] if i["has_stats"]]
            self.assertGreaterEqual(len(items_with_stats), 130)
            items_with_holders = [i for i in items_with_stats if i["best_holders"]]
            self.assertGreaterEqual(len(items_with_holders), 80)
            for item in items_with_stats[:20]:
                self.assertTrue(item["icon_url"].startswith("/static/assets/"))
                self.assertEqual(len(item["places"]), 8)

            # 4. GET /api/stats/items/{item_id} (valid + 404)
            id_resp = client.get("/api/stats/items/DA_SpearOfShojin")
            self.assertEqual(id_resp.status_code, 200, id_resp.text)
            id_data = id_resp.json()
            self.assertEqual(id_data["item_id"], "DA_SpearOfShojin")
            self.assertGreater(id_data["games"], 100)
            self.assertGreaterEqual(len(id_data["best_holders"]), 10)
            self.assertEqual(client.get("/api/stats/items/NonExistentItem999").status_code, 404)

            # 5. GET /api/stats/traits
            t_resp = client.get("/api/stats/traits")
            self.assertEqual(t_resp.status_code, 200, t_resp.text)
            t_data = t_resp.json()
            unique_trait_ids = {row["trait_id"] for row in t_data["tiers"]}
            self.assertEqual(len(unique_trait_ids), 50)
            self.assertGreaterEqual(len(t_data["tiers"]), 115)
            by_trait: dict[str, list[dict[str, Any]]] = {}
            for row in t_data["tiers"]:
                by_trait.setdefault(row["trait_id"], []).append(row)
            self.assertEqual(len(by_trait["DA_Heartsteel19"]), 5)
            self.assertEqual(len(by_trait["DA_Pentakill19"]), 4)
            self.assertEqual(len(by_trait["DA_TrueDamage19"]), 6)
            self.assertEqual(len(by_trait["DA_MysticInstrument19"]), 1)

    def test_explorer_query_live_and_local_fallback(self) -> None:
        from app.schemas import ExplorerQueryRequest, ExplorerTraitFilter, ExplorerUnitItemFilter
        from app.stats_engine import StatsEngine

        application = create_app()
        with TestClient(application) as client:
            # 1. Unfiltered Explorer query
            r_base = client.post("/api/explorer/query", json={"tab": "units"})
            self.assertEqual(r_base.status_code, 200, r_base.text)
            d_base = r_base.json()
            self.assertEqual(d_base["mode"], "live")
            self.assertGreater(d_base["total_games"], 10000)
            self.assertAlmostEqual(d_base["summary"]["avg_place"], 4.5, places=1)
            self.assertEqual(len(d_base["rows"]), 94)

            # 2. Include + Exclude (!unit) filter
            r_filt = client.post(
                "/api/explorer/query",
                json={
                    "rank": "diamond_plus",
                    "days": 2,
                    "include_units": ["DA_19_Ahri"],
                    "exclude_units": ["DA_KSante19"],
                    "min_games": 10,
                    "tab": "items",
                },
            )
            self.assertEqual(r_filt.status_code, 200, r_filt.text)
            d_filt = r_filt.json()
            self.assertEqual(d_filt["mode"], "live")
            self.assertGreater(d_filt["summary"]["games"], 100)
            self.assertIsNotNone(d_filt["summary"]["avg_level"])
            self.assertGreater(len(d_filt["rows"]), 10)
            for row in d_filt["rows"][:10]:
                self.assertGreaterEqual(row["games"], 10)
                self.assertAlmostEqual(
                    row["delta"],
                    round(row["avg_place"] - d_filt["summary"]["avg_place"], 2),
                    places=2,
                )

            # 3. Off-meta unit combo + trait/unit_item tabs
            r_off = client.post(
                "/api/explorer/query",
                json={
                    "include_units": ["DA_Draven19", "DA_19_Ahri"],
                    "tab": "units",
                },
            )
            self.assertEqual(r_off.status_code, 200, r_off.text)
            d_off = r_off.json()
            self.assertEqual(d_off["mode"], "live")
            self.assertGreaterEqual(d_off["summary"]["games"], 1)

            r_builds = client.post(
                "/api/explorer/query",
                json={
                    "include_traits": [{"trait_id": "DA_KDA19", "tier_index": 2}],
                    "include_unit_items": [{"unit_id": "DA_19_Ahri", "item_id": "DA_SpearOfShojin"}],
                    "tab": "unit_builds",
                },
            )
            self.assertEqual(r_builds.status_code, 200, r_builds.text)
            self.assertGreater(r_builds.json()["summary"]["games"], 10)

        # 4. Honest offline local_fallback & comp-based stats fallback (no network required)
        class _OfflineClient:
            async def __aenter__(self) -> "_OfflineClient":
                return self

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
                return None

            async def get_json(self, url: str, **kwargs: Any) -> Any:
                raise RuntimeError(f"offline test transport blocked {url}")

            async def get_text(self, url: str, **kwargs: Any) -> str:
                raise RuntimeError(f"offline test transport blocked {url}")

        catalog = load_static_snapshot()
        raw_comps = json.loads((ROOT / "data" / "snapshots" / "comps_set19.json").read_text(encoding="utf-8"))
        comps = [Comp.model_validate(c) for c in raw_comps["comps"]]

        with tempfile.TemporaryDirectory() as tmpdir:
            offline_cfg = Settings.from_env()
            offline_cfg.snapshot_dir = Path(tmpdir) / "empty_snaps"
            offline_cfg.web_dir = Path(tmpdir) / "empty_web"
            offline_engine = StatsEngine(settings=offline_cfg, client_factory=_OfflineClient)

            fb_bundle = asyncio.run(offline_engine.get_all_stats(catalog, comps))
            self.assertEqual(len(fb_bundle.units.units), 94)
            self.assertEqual(len(fb_bundle.items.items), 176)
            self.assertEqual(len({t.trait_id for t in fb_bundle.traits.tiers}), 50)

            fb_q1 = asyncio.run(
                offline_engine.query_explorer(
                    ExplorerQueryRequest(include_units=["DA_19_Ahri"], tab="units"),
                    catalog,
                    comps,
                )
            )
            self.assertEqual(fb_q1.mode, "local_fallback")
            self.assertGreaterEqual(len(fb_q1.rows), 1)

            # Impossible/ultra-niche off-meta combo offline reports games=0 honestly (never fabricated)
            fb_q_zero = asyncio.run(
                offline_engine.query_explorer(
                    ExplorerQueryRequest(
                        include_units=["DA_Draven19", "DA_19_Ahri", "DA_BaronNashor19"],
                        include_traits=[ExplorerTraitFilter(trait_id="DA_Heartsteel19", tier_index=4)],
                        include_unit_items=[ExplorerUnitItemFilter(unit_id="DA_Draven19", item_id="DA_RabadonsDeathcap")],
                        tab="units",
                    ),
                    catalog,
                    comps,
                )
            )
            self.assertEqual(fb_q_zero.mode, "local_fallback")
            self.assertEqual(fb_q_zero.summary.games, 0)

    def test_exported_stats_and_explorer_static_json_bundles(self) -> None:
        data_dir = ROOT / "web" / "data"
        expected_files = (
            "stats_units.json",
            "stats_items.json",
            "stats_traits.json",
            "explorer_dataset.json",
        )
        for fname in expected_files:
            path = data_dir / fname
            self.assertTrue(path.is_file(), f"Missing exported static stats bundle: {path}")

        units_js = json.loads((data_dir / "stats_units.json").read_text(encoding="utf-8"))
        items_js = json.loads((data_dir / "stats_items.json").read_text(encoding="utf-8"))
        traits_js = json.loads((data_dir / "stats_traits.json").read_text(encoding="utf-8"))
        exp_js = json.loads((data_dir / "explorer_dataset.json").read_text(encoding="utf-8"))

        self.assertEqual(len(units_js["units"]), 94)
        self.assertEqual(len(items_js["items"]), 176)
        self.assertGreaterEqual(sum(1 for i in items_js["items"] if i["has_stats"]), 130)
        self.assertEqual(len({t["trait_id"] for t in traits_js["tiers"]}), 50)
        for key in ("total_games", "baseline_avg", "summary", "units", "unit_tier", "items", "traits", "unit_items", "unit_builds", "level", "comps"):
            self.assertIn(key, exp_js)
        self.assertGreaterEqual(len(exp_js["unit_tier"]), 200)

    def test_explorer_v2_star_tiers_elo_curve_or_groups_and_placement_slices(self) -> None:
        application = create_app()
        with TestClient(application) as client:
            # 1. Star-level breakdown (unit_tier) with 95% CI, worst_case & summary volatility
            r_stars = client.post(
                "/api/explorer/query",
                json={"include_units": ["DA_Jax19"], "tab": "unit_tier"},
            )
            self.assertEqual(r_stars.status_code, 200, r_stars.text)
            d_stars = r_stars.json()
            self.assertEqual(d_stars["mode"], "live")
            self.assertIsNotNone(d_stars["summary"]["std_dev"])
            self.assertIsNotNone(d_stars["summary"]["ci95"])
            self.assertIsNotNone(d_stars["summary"]["top2_rate"])
            self.assertIsNotNone(d_stars["summary"]["bot2_rate"])
            jax_tiers = {r["star"]: r for r in d_stars["rows"] if r["id"] == "DA_Jax19"}
            self.assertTrue({1, 2, 3}.issubset(jax_tiers.keys()))
            self.assertLess(jax_tiers[3]["avg_place"], jax_tiers[2]["avg_place"])
            self.assertIsNotNone(jax_tiers[3]["ci95"])
            self.assertIsNotNone(jax_tiers[3]["worst_case"])

            # 2. ELO Skill Curve (Platinum -> Challenger) via tab="rank"
            r_rank = client.post(
                "/api/explorer/query",
                json={"include_units": ["DA_Jax19"], "tab": "rank"},
            )
            self.assertEqual(r_rank.status_code, 200, r_rank.text)
            d_rank = r_rank.json()
            self.assertEqual(d_rank["mode"], "live")
            rk_ids = [r["id"] for r in d_rank["rows"]]
            self.assertIn("DIAMOND", rk_ids)
            self.assertIn("CHALLENGER", rk_ids)

            # 3. Boolean OR group + Multi-level OR + Placement Top-1 slice
            r_or = client.post(
                "/api/explorer/query",
                json={
                    "rank": "master_plus",
                    "days": 1,
                    "or_units": [["DA_Garen19", "DA_Alistar19"]],
                    "levels": [8, 9],
                    "placement": "1",
                    "min_games": 10,
                    "tab": "items",
                },
            )
            self.assertEqual(r_or.status_code, 200, r_or.text)
            d_or = r_or.json()
            self.assertEqual(d_or["mode"], "live")
            self.assertGreater(d_or["summary"]["games"], 50)
            self.assertAlmostEqual(d_or["summary"]["avg_place"], 1.0, places=2)
            self.assertGreater(len(d_or["rows"]), 5)

    def test_riot_standing_top4_label_spectator_scroll_and_live_hero_copy(self) -> None:
        from unittest.mock import patch
        import app.player as player_mod

        def _riot_handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "/tft/league/v1/by-puuid/" in url_str:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "queueType": "RANKED_TFT",
                            "tier": "MASTER",
                            "rank": "I",
                            "leaguePoints": 319,
                            "wins": 104,
                            "losses": 78,
                            "hotStreak": True,
                        }
                    ],
                )
            if "/tft/match/v1/matches/by-puuid/" in url_str:
                return httpx.Response(200, json=["NA1_5700643636"])
            if "/tft/match/v1/matches/NA1_5700643636" in url_str:
                now_ms = int((time.time() - 720) * 1000)
                return httpx.Response(200, json={"info": {"game_datetime": now_ms, "game_length": 1800.0}})
            if "/riot/account/v1/accounts/by-riot-id/" in url_str:
                return httpx.Response(200, json={"puuid": "RIOT-PUUID-ROBIN", "gameName": "robinsongz", "tagLine": "888"})
            if "/lol/spectator/tft/v5/active-games/by-puuid/" in url_str:
                return httpx.Response(403, json={"status": {"status_code": 403}})
            return httpx.Response(404, json={})

        async def _run_standing() -> tuple[object, object]:
            transport = httpx.MockTransport(_riot_handler)
            async with httpx.AsyncClient(transport=transport) as client:
                standing = await player_mod._fetch_riot_live_standing(client, "NA1", "RIOT-PUUID-ROBIN")

            cfg = Settings.from_env()
            cfg.riot_api_key = "RGAPI-test-top4-key"
            orig_client_cls = player_mod.httpx.AsyncClient

            def _mock_client_factory(*args, **kwargs):
                kwargs["transport"] = httpx.MockTransport(_riot_handler)
                return orig_client_cls(*args, **kwargs)

            orig_live_cache = dict(player_mod._LIVE_MATCH_CACHE)
            orig_puuid_cache = dict(player_mod._RIOT_PUUID_CACHE)
            try:
                player_mod._LIVE_MATCH_CACHE.clear()
                player_mod._RIOT_PUUID_CACHE.clear()
                with patch.object(player_mod.httpx, "AsyncClient", side_effect=_mock_client_factory):
                    live_res = await player_mod.fetch_live_match_scout(
                        "robinsongz#888",
                        "na",
                        [],
                        load_static_snapshot(),
                        refresh=True,
                        settings=cfg,
                    )
            finally:
                player_mod._LIVE_MATCH_CACHE.clear()
                player_mod._LIVE_MATCH_CACHE.update(orig_live_cache)
                player_mod._RIOT_PUUID_CACHE.clear()
                player_mod._RIOT_PUUID_CACHE.update(orig_puuid_cache)
            return standing, live_res

        standing, live_res = asyncio.run(_run_standing())
        self.assertIsNotNone(standing)
        self.assertEqual(standing.wins, 104)
        self.assertEqual(standing.losses, 78)
        self.assertAlmostEqual(standing.top4_rate, 57.1, places=1)
        self.assertAlmostEqual(standing.win_rate, 57.1, places=1)
        self.assertIn("319 LP", standing.rank_label)

        self.assertEqual(live_res.status, "dev_key_limited")
        self.assertIsNotNone(live_res.riot_standing)
        self.assertAlmostEqual(live_res.riot_standing.top4_rate, 57.1, places=1)
        self.assertAlmostEqual(live_res.riot_standing.win_rate, 57.1, places=1)
        self.assertIn("tỉ lệ Top 4", live_res.note)
        self.assertNotIn("Win Rate", live_res.note)

        # Frontend UX fixes contract checks
        app_js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Top 4 <strong>${formatPercent(standingTop4Rate, 1)}</strong>", app_js)
        self.assertNotIn('<span class="live-standing-chip">Win Rate', app_js)
        self.assertIn("scrollSpectatorCardIntoView(dom.playerSpectatorCard)", app_js)
        self.assertIn("getStickyTopClearance", app_js)

        styles_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("#playerSpectatorCard,\n.player-spectator-card {\n  scroll-margin-top:", styles_css)

        index_html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        guide_html = (ROOT / "web" / "tft-live-guide.html").read_text(encoding="utf-8")
        self.assertEqual(index_html, guide_html)
        self.assertIn("tft_live_bridge.py", index_html)
        self.assertIn("Host Dock", index_html)
        self.assertIn("--state-file", index_html)

    def test_unit_item_combo_deltas_and_clean_multi_item_builds(self) -> None:
        # 1. Verify live GET /api/stats/units/{id} returns fair 1+/3-item baselines & multi-item build deltas
        application = create_app()
        with TestClient(application) as client:
            r = client.get("/api/stats/units/DA_Jax19")
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertEqual(d["mode"], "live")
            self.assertIsNotNone(d["item_avg_place"])
            self.assertIsNotNone(d["three_item_avg_place"])
            self.assertGreaterEqual(len(d["items"]), 20)
            self.assertGreaterEqual(len(d["builds"]), 8)
            for b in d["builds"]:
                self.assertGreaterEqual(len(b["items"]), 2, f"Expected multi-item build, got {b['items']}")
                self.assertFalse(any("Component" in iid for iid in b["items"]), f"Component leaked into build: {b['items']}")
                expected_base = d["three_item_avg_place"] if len(b["items"]) >= 3 else d["item_avg_place"]
                self.assertAlmostEqual(b["delta"], round(b["avg_place"] - expected_base, 2), places=2)
                self.assertIsNotNone(b["delta_overall"])

        # 2. Verify exported web/data/stats_units.json has multi-item builds without single-component pollution
        units_js = json.loads((ROOT / "web" / "data" / "stats_units.json").read_text(encoding="utf-8"))
        with_three_base = 0
        with_multi_builds = 0
        for u in units_js["units"]:
            if u.get("three_item_avg_place") is not None:
                with_three_base += 1
            builds = u.get("top_builds") or []
            if builds:
                with_multi_builds += 1
                for b in builds:
                    self.assertGreaterEqual(len(b["items"]), 2, f"{u['id']} leaked <2-item build: {b['items']}")
                    self.assertFalse(any("Component" in iid for iid in b["items"]), f"{u['id']} leaked component build: {b['items']}")
        self.assertGreaterEqual(with_three_base, 50)
        self.assertGreaterEqual(with_multi_builds, 55)


class CreativeSmeechJazzSolverTests(unittest.TestCase):
    """Comprehensive verification for Creative Combinatorial Smeech + Jazz Planner."""

    def test_compute_jazz_bonus_exact_math(self) -> None:
        from app.unlock_rules import compute_jazz_bonus

        b0 = compute_jazz_bonus(10, 0)
        self.assertEqual(b0["tier"], 0)
        self.assertEqual(b0["team_hp_pct"], 0.0)
        self.assertEqual(b0["jazz_amp_pct"], 0.0)

        b2 = compute_jazz_bonus(10, 2)
        self.assertEqual(b2["tier"], 2)
        self.assertEqual(b2["team_hp_pct"], 10.0)
        self.assertEqual(b2["team_amp_pct"], 10.0)
        self.assertEqual(b2["jazz_hp_pct"], 10.0)
        self.assertEqual(b2["jazz_amp_pct"], 10.0)

        b3 = compute_jazz_bonus(10, 3)
        self.assertEqual(b3["tier"], 3)
        self.assertEqual(b3["team_hp_pct"], 15.0)
        self.assertEqual(b3["team_amp_pct"], 15.0)
        self.assertEqual(b3["jazz_hp_pct"], 15.0)
        self.assertEqual(b3["jazz_amp_pct"], 15.0)

        b4 = compute_jazz_bonus(10, 4)
        self.assertEqual(b4["tier"], 4)
        self.assertEqual(b4["team_hp_pct"], 15.0)
        self.assertEqual(b4["team_amp_pct"], 15.0)
        self.assertEqual(b4["jazz_hp_pct"], 22.5)
        self.assertEqual(b4["jazz_amp_pct"], 22.5)

        b4_11 = compute_jazz_bonus(11, 4)
        self.assertEqual(b4_11["team_hp_pct"], 16.5)
        self.assertEqual(b4_11["jazz_hp_pct"], 24.75)

    def test_default_creative_plans_diverse_and_novel_and_alias_endpoint(self) -> None:
        from app.unlock_rules import SMEECH_PROVEN_BLUEPRINTS

        blueprint_sets = [frozenset(bp["unlock_board"]) for bp in SMEECH_PROVEN_BLUEPRINTS]
        application = create_app()
        with TestClient(application) as client:
            resp = client.post("/api/unlock-planner", json={"target": "smeech", "target_level": 9})
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            plans = body["plans"]
            self.assertEqual(len(plans), 4)

            unlock_sets: list[frozenset[str]] = []
            for p in plans:
                u_set = frozenset(p["unlock_board"])
                unlock_sets.append(u_set)
                self.assertEqual(p["target_level"], 9)
                self.assertEqual(len(p["unlock_board"]), 9)
                self.assertEqual(len(p["final_board"]), 9)
                self.assertIn("DA_Smeech19", p["final_board"])
                self.assertGreaterEqual(p["non_unique_count"], 9)
                self.assertGreaterEqual(p["tank_count"], 3)
                self.assertLessEqual(p["meta_overlap_max"], 5, f"{p['id']} overlaps too much with meta comps")
                self.assertTrue(p["team_planner_code"].startswith("02"))
                self.assertTrue(p["creative_web_label"])
                self.assertTrue(p["novelty_badge"])
                self.assertGreater(p["total_gold_cost"], 0)
                self.assertIn("unlock", p["jazz_bonus"])
                self.assertIn("final", p["jazz_bonus"])
                self.assertIn(1, p["unlock_star_levels"].values())
                self.assertEqual(p["star_levels"]["DA_Smeech19"], 2)
                self.assertNotIn(u_set, blueprint_sets, "Must synthesize fresh boards, never copy static blueprints")

            # Pairwise diversity across the 4 returned plans
            self.assertEqual(len(set(unlock_sets)), 4)
            for i in range(len(unlock_sets)):
                for j in range(i + 1, len(unlock_sets)):
                    shared = len(unlock_sets[i] & unlock_sets[j])
                    self.assertLessEqual(shared, 6, f"Plans {i} and {j} share too many units ({shared})")

            # POST /api/unlocks/smeech alias forces target="smeech"
            alias_resp = client.post(
                "/api/unlocks/smeech",
                json={"target": "baron", "target_level": 9, "max_plans": 2},
            )
            self.assertEqual(alias_resp.status_code, 200)
            alias_body = alias_resp.json()
            self.assertEqual(alias_body["target"], "smeech")
            self.assertEqual(alias_body["champion_id"], "DA_Smeech19")
            self.assertEqual(len(alias_body["plans"]), 2)
            self.assertEqual(alias_body["plans"][0]["unlock_board"], plans[0]["unlock_board"])

    def test_jazz_modes_none_jazz2_jazz3_jazz4_and_jazz_emblem(self) -> None:
        from app.unlock_rules import JAZZ_TRAIT_ID

        catalog = load_static_snapshot(ROOT / "data" / "snapshots" / "static_set19.json", env="live")
        application = create_app()
        with TestClient(application) as client:
            # jazz_mode="none": strictly 0 Jazz units on unlock_board
            r_none = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 9, "jazz_mode": "none", "max_plans": 4},
            )
            self.assertEqual(r_none.status_code, 200)
            for p in r_none.json()["plans"]:
                u_jazz = sum(1 for cid in p["unlock_board"] if JAZZ_TRAIT_ID in catalog.champions[cid].traits)
                self.assertEqual(u_jazz, 0, f"jazz_mode=none included Jazz unit on {p['id']}")
                self.assertEqual(p["jazz_bonus"]["unlock"]["count"], 0)
                self.assertEqual(p["jazz_bonus"]["unlock"]["tier"], 0)

            # jazz_mode="jazz2": >= 2 Jazz on unlock and final with exact bonus math
            r_j2 = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 9, "jazz_mode": "jazz2", "max_plans": 3},
            )
            self.assertEqual(r_j2.status_code, 200)
            for p in r_j2.json()["plans"]:
                ub = p["jazz_bonus"]["unlock"]
                fb = p["jazz_bonus"]["final"]
                self.assertGreaterEqual(ub["count"], 2)
                self.assertGreaterEqual(ub["tier"], 2)
                self.assertGreaterEqual(fb["tier"], 2)
                expected_u_pct = round((1.5 if ub["tier"] >= 3 else 1.0) * ub["non_unique_count"], 2)
                self.assertEqual(ub["team_hp_pct"], expected_u_pct)

            # jazz_mode="jazz3": >= 3 Jazz on unlock -> 4 Jazz on final with Smeech
            r_j3 = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 9, "jazz_mode": "jazz3", "max_plans": 3},
            )
            self.assertEqual(r_j3.status_code, 200)
            for p in r_j3.json()["plans"]:
                ub = p["jazz_bonus"]["unlock"]
                fb = p["jazz_bonus"]["final"]
                self.assertGreaterEqual(ub["count"], 3)
                self.assertEqual(ub["tier"], 3)
                self.assertEqual(ub["team_hp_pct"], round(1.5 * ub["non_unique_count"], 2))
                self.assertEqual(fb["tier"], 4)
                self.assertEqual(fb["jazz_hp_pct"], round(2.25 * fb["non_unique_count"], 2))

            # jazz_mode="jazz4" (0 emblems): 3 Jazz on unlock -> 4 Jazz on final (Lucian+Bard+Galio+Smeech)
            r_j4 = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 9, "jazz_mode": "jazz4", "max_plans": 3},
            )
            self.assertEqual(r_j4.status_code, 200)
            for p in r_j4.json()["plans"]:
                fb = p["jazz_bonus"]["final"]
                self.assertEqual(p["jazz_tier"], 4)
                self.assertGreaterEqual(fb["count"], 4)
                self.assertEqual(fb["tier"], 4)
                self.assertEqual(fb["team_amp_pct"], round(1.5 * fb["non_unique_count"], 2))
                self.assertEqual(fb["jazz_amp_pct"], round(2.25 * fb["non_unique_count"], 2))

            # jazz_mode="jazz4" + DA_Jazz19_Emblem: >= 4 Jazz ALREADY on unlock_board AND plans[0].id == smeech-dynamic-custom
            r_j4_emb = client.post(
                "/api/unlocks/smeech",
                json={
                    "target_level": 9,
                    "jazz_mode": "jazz4",
                    "emblems": ["DA_Jazz19_Emblem"],
                    "max_plans": 3,
                },
            )
            self.assertEqual(r_j4_emb.status_code, 200)
            plans_emb = r_j4_emb.json()["plans"]
            self.assertEqual(plans_emb[0]["id"], "smeech-dynamic-custom")
            for p in plans_emb:
                ub = p["jazz_bonus"]["unlock"]
                fb = p["jazz_bonus"]["final"]
                self.assertGreaterEqual(ub["count"], 4)
                self.assertEqual(ub["tier"], 4)
                self.assertEqual(ub["jazz_hp_pct"], round(2.25 * ub["non_unique_count"], 2))
                self.assertEqual(fb["tier"], 4)

    def test_goals_levels_pin_ban_and_seed_shuffle(self) -> None:
        from app.unlock_rules import SET19_UNLOCK_RULES

        catalog = load_static_snapshot(ROOT / "data" / "snapshots" / "static_set19.json", env="live")
        application = create_app()
        with TestClient(application) as client:
            # goal="cheap" minimizes total gold cost
            r_cheap = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 9, "goal": "cheap", "max_plans": 3},
            )
            self.assertEqual(r_cheap.status_code, 200)
            cheap_plans = r_cheap.json()["plans"]
            self.assertEqual(len(cheap_plans), 3)
            self.assertLessEqual(cheap_plans[0]["total_gold_cost"], 22)
            for p in cheap_plans:
                self.assertGreaterEqual(p["non_unique_count"], 9)
                self.assertEqual(
                    p["total_gold_cost"],
                    sum(catalog.champions[cid].cost for cid in p["unlock_board"]),
                )

            # goal="max_traits" hits >= 10 non-unique traits
            r_max = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 9, "goal": "max_traits", "max_plans": 4},
            )
            self.assertEqual(r_max.status_code, 200)
            for p in r_max.json()["plans"]:
                self.assertGreaterEqual(p["non_unique_count"], 10)

            # goal="no_5cost_no_unlock": 0 5-cost units & 0 unlockables on unlock_board
            r_no5 = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 9, "goal": "no_5cost_no_unlock", "max_plans": 4},
            )
            self.assertEqual(r_no5.status_code, 200)
            for p in r_no5.json()["plans"]:
                self.assertGreaterEqual(p["non_unique_count"], 9)
                for cid in p["unlock_board"]:
                    self.assertLessEqual(catalog.champions[cid].cost, 4, f"5-cost {cid} in no_5cost_no_unlock")
                    self.assertNotIn(cid, SET19_UNLOCK_RULES, f"Unlockable {cid} in no_5cost_no_unlock")

            # target_level=8 (8 units on unlock_board, NOT clamped to 9!)
            r_lv8 = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 8, "max_plans": 3},
            )
            self.assertEqual(r_lv8.status_code, 200)
            for p in r_lv8.json()["plans"]:
                self.assertEqual(p["target_level"], 8)
                self.assertEqual(len(p["unlock_board"]), 8)
                self.assertEqual(len(p["final_board"]), 9)
                self.assertIn("DA_Smeech19", p["final_board"])
                self.assertIsNone(p["swap_out"])

            # target_level=6 (6 units on unlock_board & final_board, strictly <= 3 cost)
            r_lv6 = client.post(
                "/api/unlocks/smeech",
                json={"target_level": 6, "max_plans": 3},
            )
            self.assertEqual(r_lv6.status_code, 200)
            for p in r_lv6.json()["plans"]:
                self.assertEqual(p["target_level"], 6)
                self.assertEqual(len(p["unlock_board"]), 6)
                self.assertEqual(len(p["final_board"]), 6)
                self.assertTrue(all(catalog.champions[cid].cost <= 3 for cid in p["unlock_board"]))

            # anchor_champions + exclude_champions
            r_pin_ban = client.post(
                "/api/unlocks/smeech",
                json={
                    "target_level": 9,
                    "anchor_champions": ["DA_Illaoi19", "DA_Jhin19"],
                    "exclude_champions": ["DA_Galio19", "DA_Mel19"],
                    "max_plans": 3,
                },
            )
            self.assertEqual(r_pin_ban.status_code, 200)
            pin_plans = r_pin_ban.json()["plans"]
            self.assertEqual(len(pin_plans), 3)
            for p in pin_plans:
                self.assertIn("DA_Illaoi19", p["unlock_board"])
                self.assertIn("DA_Jhin19", p["unlock_board"])
                self.assertNotIn("DA_Galio19", p["unlock_board"])
                self.assertNotIn("DA_Mel19", p["unlock_board"])
                self.assertNotIn("DA_Galio19", p["final_board"])
                self.assertNotIn("DA_Mel19", p["final_board"])

            # variant_seed shuffle produces fresh boards and is deterministic for same seed
            r_s0 = client.post("/api/unlocks/smeech", json={"target_level": 9, "variant_seed": 0, "max_plans": 4})
            r_s1 = client.post("/api/unlocks/smeech", json={"target_level": 9, "variant_seed": 1, "max_plans": 4})
            r_s1_repeat = client.post("/api/unlocks/smeech", json={"target_level": 9, "variant_seed": 1, "max_plans": 4})
            self.assertEqual(r_s0.status_code, 200)
            self.assertEqual(r_s1.status_code, 200)
            boards_s0 = [p["unlock_board"] for p in r_s0.json()["plans"]]
            boards_s1 = [p["unlock_board"] for p in r_s1.json()["plans"]]
            boards_s1_rep = [p["unlock_board"] for p in r_s1_repeat.json()["plans"]]
            self.assertNotEqual(boards_s0, boards_s1)
            self.assertEqual(boards_s1, boards_s1_rep)


if __name__ == "__main__":
    unittest.main(verbosity=2)
