"""Unit and API tests for Live Lobby Intelligence, Riot routing, and Real-Time Live Telemetry Rooms."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import unicodedata
import unittest
from unittest import mock

from fastapi.testclient import TestClient

import companion.tft_live_bridge as bridge_mod
from app.config import Settings
from app.live_session import analyze_live_telemetry_state
from app.main import create_app
from app.player import (
    _PLATFORM_TO_ACCOUNT_REGIONAL,
    _PLATFORM_TO_REGIONAL,
    _online_status_from_signals,
    _resolve_riot_match_end_time,
    build_live_match_response,
    fetch_live_match_scout,
    parse_riot_id,
)
from app.schemas import (
    Comp,
    LiveSessionState,
    LiveTelemetryBoardUnit,
    LiveTelemetryItem,
    LiveTelemetryLobbyRow,
    RiotLiveStanding,
)


class TestLiveTelemetryAndLobby(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_app()
        cls.catalog = asyncio.run(cls.app.state.pipeline.get_catalog())

    def test_riot_account_v1_uses_asia_not_sea(self) -> None:
        for platform in ("VN2", "SG2", "TW2", "PH2", "TH2", "OC1", "KR", "JP1"):
            self.assertEqual(_PLATFORM_TO_ACCOUNT_REGIONAL[platform], "asia")
        for platform in ("VN2", "SG2", "TW2", "OC1"):
            self.assertEqual(_PLATFORM_TO_REGIONAL[platform], "sea")
        self.assertEqual(_PLATFORM_TO_ACCOUNT_REGIONAL["NA1"], "americas")
        self.assertEqual(_PLATFORM_TO_ACCOUNT_REGIONAL["EUW1"], "europe")

    def test_build_live_match_response_win_probabilities_and_timeline(self) -> None:
        now_sec = 1797507000.0
        start_ms = int((now_sec - 600) * 1000)  # 10 min into match (Stage 3-2)
        active_game = {
            "gameId": 987654321,
            "gameQueueConfigId": 1100,
            "gameStartTime": start_ms,
            "gameLength": 595,
            "observers": {"encryptionKey": "FAKE_ENC_KEY_TEST"},
            "participants": [
                {"puuid": f"puuid-{i}", "riotId": f"Player{i}#VN2", "profileIconId": 29, "teamId": i}
                for i in range(1, 9)
            ],
        }
        profiles = {}
        for i in range(1, 9):
            pls = [1, 2, 1, 3, 2] if i == 1 else [4, 5, 6, 4, 5]
            profiles[f"puuid-{i}"] = {
                "ranked": {"rating_text": "CHALLENGER 900 LP" if i == 1 else "DIAMOND I 50 LP", "rating_numeric": 2800 if i == 1 else 2100},
                "matches": [
                    {
                        "placement": pl,
                        "summary": {
                            "augments": ["TFT19_Augment_RichGetRicher"],
                            "units": [
                                {"character_id": "TFT19_Viego", "itemNames": ["TFT_Item_Bloodthirster", "TFT_Item_InfinityEdge"]},
                                {"character_id": "TFT19_Yorick", "itemNames": ["TFT_Item_GargoyleStoneplate"]},
                                {"character_id": "TFT19_Karthus", "itemNames": ["TFT_Item_JeweledGauntlet"]},
                            ],
                        },
                    }
                    for pl in pls
                ],
            }
        sample_comp = Comp(
            id="pentakill-viego",
            name="Pentakill Viego",
            tier="S",
            patch="19.2",
            source="unit-test",
            fetched_at="2026-12-17T00:00:00Z",
            champions=["TFT19_Viego", "TFT19_Yorick", "TFT19_Karthus"],
            core_items={},
            augments_suggested=[],
            early_game="Def máu Pentakill đầu trận",
            level_up_plan=[],
            traits=[],
            avg_placement=3.8,
            win_rate=18.5,
            top4_rate=58.0,
            pick_rate=0.9,
        )
        res = build_live_match_response(
            active_game,
            participant_profiles=profiles,
            comps=[sample_comp],
            catalog=self.catalog,
            region="vn",
            platform="VN2",
            focus_riot_id="Player1#VN2",
            focus_puuid="puuid-1",
            now_epoch_sec=now_sec,
        )
        self.assertTrue(res.in_game)
        self.assertEqual(res.online_status, "in_game")
        self.assertEqual(res.spectator_encryption_key, "FAKE_ENC_KEY_TEST")
        self.assertTrue(res.started_at_vn)
        self.assertGreaterEqual(len(res.stage_timeline), 8)
        self.assertTrue(any(m.state == "current" for m in res.stage_timeline))
        self.assertTrue(res.lobby_coach_tips)
        self.assertEqual(len(res.participants), 8)

        total_win_prob = sum(p.predicted_win_chance or 0.0 for p in res.participants)
        self.assertAlmostEqual(total_win_prob, 100.0, delta=0.8)
        focus = res.participants[0]
        self.assertTrue(focus.is_focused_player)
        self.assertEqual(focus.projected_rank, 1)
        self.assertEqual(focus.win_rate, 40.0)
        self.assertEqual(focus.recent_placements, [1, 2, 1, 3, 2])

    def test_riot_match_end_time_uses_game_datetime_without_future_drift(self) -> None:
        # Reproduce exact VN2_1675510570 payload: gameCreation = 12:08:24Z, game_length = 2219.7s,
        # game_datetime (actual match end) = 12:45:27Z, checked 10m22s later at 12:55:49Z.
        creation_ms = int(datetime(2026, 12, 17, 12, 8, 24, tzinfo=timezone.utc).timestamp() * 1000)
        end_ms = int(datetime(2026, 12, 17, 12, 45, 27, tzinfo=timezone.utc).timestamp() * 1000)
        now_sec = datetime(2026, 12, 17, 12, 55, 49, tzinfo=timezone.utc).timestamp()

        ended_iso, mins_ago = _resolve_riot_match_end_time(
            {"gameCreation": creation_ms, "game_datetime": end_ms, "game_length": 2219.70},
            now_sec=now_sec,
        )
        self.assertEqual(ended_iso, "2026-12-17T12:45:27Z")
        self.assertEqual(mins_ago, 10)

        # When only game_datetime is present, it is STILL match end (do not add game_length)
        ended_iso_only, mins_only = _resolve_riot_match_end_time(
            {"game_datetime": end_ms, "game_length": 2219.70},
            now_sec=now_sec,
        )
        self.assertEqual(ended_iso_only, "2026-12-17T12:45:27Z")
        self.assertEqual(mins_only, 10)

        # When game_datetime equals gameCreation (within 60s), treat it as start time and add game_length
        ended_iso_same, mins_same = _resolve_riot_match_end_time(
            {"gameCreation": creation_ms, "game_datetime": creation_ms + 5000, "game_length": 2223.0},
            now_sec=now_sec,
        )
        self.assertEqual(ended_iso_same, "2026-12-17T12:45:27Z")
        self.assertEqual(mins_same, 10)

        # When only gameCreation is present, add game_length
        ended_iso_cre, mins_cre = _resolve_riot_match_end_time(
            {"gameCreation": creation_ms, "game_length": 2223.0},
            now_sec=now_sec,
        )
        self.assertEqual(ended_iso_cre, "2026-12-17T12:45:27Z")
        self.assertEqual(mins_cre, 10)

        # Clock-skew / future timestamp is clamped to <= now_sec (never in the future)
        future_ms = int((now_sec + 1800) * 1000)
        clamped_iso, clamped_mins = _resolve_riot_match_end_time(
            {"game_datetime": future_ms, "game_length": 1800.0},
            now_sec=now_sec,
        )
        self.assertEqual(clamped_iso, "2026-12-17T12:55:49Z")
        self.assertEqual(clamped_mins, 0)

    def test_anti_spoof_unverified_room_does_not_override_online_presence(self) -> None:
        # Direct signal helper check
        standing_recent = RiotLiveStanding(last_match_minutes_ago=12)
        st_unverified, lbl_unverified = _online_status_from_signals(
            "in_game", standing_recent, telemetry_verified=False
        )
        self.assertEqual(st_unverified, "recently_active")
        self.assertIn("12 phút", lbl_unverified)

        st_verified, lbl_verified = _online_status_from_signals(
            "in_game", standing_recent, telemetry_verified=True
        )
        self.assertEqual(st_verified, "in_game")
        self.assertIn("ĐANG TRONG TRẬN", lbl_verified)

        # End-to-end with live_session_manager + fetch_live_match_scout
        with TestClient(self.app) as client:
            c1 = client.post(
                "/api/live-session/create",
                json={"riot_id": "TIKTOK BỐGIÀTFT#HEHE", "region": "vn", "is_public": True},
            ).json()
            code1, tok1 = c1["room_code"], c1["host_token"]
            try:
                # Spoofer pushes in_game WITHOUT companion_connected=True
                p1 = client.post(
                    f"/api/live-session/{code1}/push",
                    headers={"X-Host-Token": tok1},
                    json={"client_phase": "in_game", "companion_connected": False},
                )
                self.assertEqual(p1.status_code, 200)

                no_key_cfg = Settings(riot_api_key="")
                res_unverified = asyncio.run(
                    fetch_live_match_scout(
                        "TIKTOK BỐGIÀTFT#HEHE",
                        "vn2",
                        [],
                        self.catalog,
                        refresh=True,
                        settings=no_key_cfg,
                    )
                )
                self.assertFalse(res_unverified.in_game)
                self.assertFalse(res_unverified.telemetry_verified)
                self.assertEqual(res_unverified.telemetry_room_code, code1)
                self.assertEqual(res_unverified.online_status, "offline_or_unknown")

                # Real PC Companion connects -> now verified presence promotes online/in_game
                p2 = client.post(
                    f"/api/live-session/{code1}/push",
                    headers={"X-Host-Token": tok1},
                    json={"client_phase": "in_game", "companion_connected": True, "companion_source": "PC Bridge"},
                )
                self.assertEqual(p2.status_code, 200)

                # Even if another unverified spoof room is created AFTER, verified room wins priority!
                c2 = client.post(
                    "/api/live-session/create",
                    json={"riot_id": "TIKTOK BỐGIÀTFT#HEHE", "region": "vn", "is_public": True},
                ).json()
                code2, tok2 = c2["room_code"], c2["host_token"]
                try:
                    res_verified = asyncio.run(
                        fetch_live_match_scout(
                            "TIKTOK BỐGIÀTFT#HEHE",
                            "vn2",
                            [],
                            self.catalog,
                            refresh=True,
                            settings=no_key_cfg,
                        )
                    )
                    self.assertTrue(res_verified.in_game)
                    self.assertTrue(res_verified.telemetry_verified)
                    self.assertEqual(res_verified.telemetry_room_code, code1)
                    self.assertEqual(res_verified.online_status, "in_game")
                finally:
                    client.delete(f"/api/live-session/{code2}", headers={"X-Host-Token": tok2})
            finally:
                client.delete(f"/api/live-session/{code1}", headers={"X-Host-Token": tok1})

    def test_slayer_do_te_early_trap_fires_for_all_set19_slayer_units(self) -> None:
        slayer_ids = [
            cid
            for cid, ch in self.catalog.champions.items()
            if "DA_Mosher19" in ch.traits
        ]
        self.assertEqual(len(slayer_ids), 8)
        for cid in slayer_ids:
            ch = self.catalog.champions[cid]
            st = LiveSessionState(
                room_code="TFT-SLYR",
                riot_id="Tester#VN2",
                client_phase="in_game",
                stage_round="2-5",
                hp=84,
                gold=20,
                level=5,
                board_units=[
                    LiveTelemetryBoardUnit(
                        champion_id=cid,
                        name=ch.name_vi or ch.name,
                        cost=ch.cost,
                        star=2,
                        hex_index=3,
                        items=["DA_GuinsoosRageblade"],
                    )
                ],
            )
            summary = analyze_live_telemetry_state(st, [], self.catalog)
            titles = " | ".join(a.title for a in summary.alerts)
            self.assertIn("Bẫy tốc đánh đầu trận", titles, f"Expected Slayer trap alert for {cid}")

        # Non-Slayer unit (K'Sante) should NOT trigger Slayer early trap
        non_slayer_state = LiveSessionState(
            room_code="TFT-NOSL",
            riot_id="Tester#VN2",
            client_phase="in_game",
            stage_round="2-5",
            hp=84,
            gold=20,
            level=5,
            board_units=[
                LiveTelemetryBoardUnit(
                    champion_id="DA_KSante19",
                    name="K'Sante",
                    cost=3,
                    star=2,
                    hex_index=3,
                    items=["DA_GuinsoosRageblade"],
                )
            ],
        )
        ns_titles = " | ".join(a.title for a in analyze_live_telemetry_state(non_slayer_state, [], self.catalog).alerts)
        self.assertNotIn("Bẫy tốc đánh đầu trận", ns_titles)

    def test_vietnamese_unicode_nfc_nfd_normalization(self) -> None:
        nfc_rid = unicodedata.normalize("NFC", "TIKTOK BỐGIÀTFT#HEHE")
        nfd_rid = unicodedata.normalize("NFD", "TIKTOK BỐGIÀTFT#HEHE")
        self.assertNotEqual(nfc_rid, nfd_rid)

        # parse_riot_id produces identical NFC output from both NFC and NFD inputs
        self.assertEqual(parse_riot_id(nfc_rid), parse_riot_id(nfd_rid))
        self.assertEqual(parse_riot_id(nfd_rid)[0], unicodedata.normalize("NFC", "TIKTOK BỐGIÀTFT"))

        with TestClient(self.app) as client:
            created = client.post(
                "/api/live-session/create",
                json={"riot_id": nfd_rid, "region": "vn", "is_public": True},
            ).json()
            code, token = created["room_code"], created["host_token"]
            try:
                # Room stores canonical NFC Riot ID
                self.assertEqual(created["riot_id"], nfc_rid)
                # Both NFC and NFD lookups find the room identically
                r_nfc = client.get("/api/live-session/by-player", params={"riot_id": nfc_rid})
                r_nfd = client.get("/api/live-session/by-player", params={"riot_id": nfd_rid})
                self.assertEqual(r_nfc.status_code, 200)
                self.assertEqual(r_nfd.status_code, 200)
                self.assertEqual(r_nfc.json()["room_code"], code)
                self.assertEqual(r_nfd.json()["room_code"], code)

                # Different tag should NOT match the same name when both specify #Tag
                r_other_tag = client.get("/api/live-session/by-player", params={"riot_id": "TIKTOK BỐGIÀTFT#OTHER"})
                self.assertEqual(r_other_tag.status_code, 200)
                self.assertIsNone(r_other_tag.json())
            finally:
                client.delete(f"/api/live-session/{code}", headers={"X-Host-Token": token})

    def test_neutral_pregame_lobby_scoring_and_real_live_board_scoring(self) -> None:
        with TestClient(self.app) as client:
            created = client.post(
                "/api/live-session/create",
                json={"riot_id": "PreGameTest#VN2", "region": "vn", "is_public": False},
            ).json()
            code, token = created["room_code"], created["host_token"]
            try:
                room = client.get(f"/api/live-session/{code}").json()
                ai = room["ai_summary"]
                self.assertTrue(ai["is_pregame"])
                self.assertEqual(ai["board_power"], 0)
                self.assertEqual(ai["econ_grade"], "A")
                self.assertEqual(ai["top4_rate_est"], 50.0)
                self.assertEqual(ai["win_rate_est"], 12.5)
                self.assertTrue(ai["alerts"])
                self.assertIn("Chờ vào trận", ai["alerts"][0]["title"])

                # Stage 1-2 in_game with 0 units also stays neutral pre-game
                p_empty = client.post(
                    f"/api/live-session/{code}/push",
                    headers={"X-Host-Token": token},
                    json={"client_phase": "in_game", "stage_round": "1-2", "board_units": []},
                ).json()
                self.assertTrue(p_empty["ai_summary"]["is_pregame"])
                self.assertEqual(p_empty["ai_summary"]["top4_rate_est"], 50.0)

                # Pushing real active board (BỐ GIÀ TFT's 6-unit Lv.6 board) activates full logistic scoring
                p_live = client.post(
                    f"/api/live-session/{code}/push",
                    headers={"X-Host-Token": token},
                    json={
                        "client_phase": "in_game",
                        "stage_round": "3-5",
                        "hp": 47,
                        "gold": 59,
                        "level": 6,
                        "streak": -2,
                        "board_units": [
                            {"champion_id": "DA_Kennen19", "star": 2, "hex_index": 1},
                            {"champion_id": "DA_Lillia19", "star": 2, "hex_index": 2},
                            {"champion_id": "DA_Jax19", "star": 2, "hex_index": 3},
                            {"champion_id": "DA_Nasus19", "star": 2, "hex_index": 4},
                            {"champion_id": "DA_Tibbers19", "star": 1, "hex_index": 5},
                            {"champion_id": "DA_Seraphine19_Indie", "star": 2, "hex_index": 22},
                        ],
                    },
                ).json()
                ai_live = p_live["ai_summary"]
                self.assertFalse(ai_live["is_pregame"])
                self.assertGreater(ai_live["board_power"], 0)
                active_traits = ai_live["active_traits"]
                trait_by_id = {t["id"]: t for t in active_traits}
                self.assertEqual(trait_by_id["DA_Seraphine19_IndieTrait"]["count"], 1)
                self.assertEqual(trait_by_id["DA_Seraphine19_IndieTrait"]["style"], 5)
                self.assertEqual(trait_by_id["DA_Bodyguard19"]["count"], 5)
                self.assertEqual(trait_by_id["DA_Bodyguard19"]["style"], 2)
                self.assertEqual(trait_by_id["DA_KDA19"]["count"], 2)
                self.assertEqual(trait_by_id["DA_KDA19"]["style"], 0)
                # Indie (style=5) sorts first, then Vệ Sĩ (style=2), then K/DA (count=2, style=0)
                self.assertEqual(
                    [t["id"] for t in active_traits[:3]],
                    ["DA_Seraphine19_IndieTrait", "DA_Bodyguard19", "DA_KDA19"],
                )
            finally:
                client.delete(f"/api/live-session/{code}", headers={"X-Host-Token": token})

    def test_kda_star_counting_trait_styles_and_consumable_exclusion(self) -> None:
        # 1. K/DA star-level counting: Lillia 2★ + duplicate Lillia 1★ -> max_star=2 (2★/3★, inactive)
        st_kda2 = LiveSessionState(
            room_code="TFT-KDA2",
            riot_id="Tester#VN2",
            client_phase="in_game",
            stage_round="3-2",
            hp=70,
            gold=30,
            level=6,
            board_units=[
                LiveTelemetryBoardUnit(champion_id="DA_Lillia19", name="Lillia", cost=1, star=2, hex_index=1),
                LiveTelemetryBoardUnit(champion_id="DA_Lillia19", name="Lillia", cost=1, star=1, hex_index=2),
            ],
        )
        t_kda2 = {t.id: t for t in analyze_live_telemetry_state(st_kda2, [], self.catalog).active_traits}
        self.assertEqual(t_kda2["DA_KDA19"].count, 2)
        self.assertEqual(t_kda2["DA_KDA19"].style, 0)

        # 2. Lillia 2★ + Neeko 1★ -> 3★ K/DA activates Bronze (style=1)
        st_kda3 = st_kda2.model_copy(
            update={
                "board_units": [
                    LiveTelemetryBoardUnit(champion_id="DA_Lillia19", name="Lillia", cost=1, star=2, hex_index=1),
                    LiveTelemetryBoardUnit(champion_id="DA_Neeko19", name="Neeko", cost=1, star=1, hex_index=2),
                ]
            }
        )
        t_kda3 = {t.id: t for t in analyze_live_telemetry_state(st_kda3, [], self.catalog).active_traits}
        self.assertEqual(t_kda3["DA_KDA19"].count, 3)
        self.assertEqual(t_kda3["DA_KDA19"].style, 1)

        # 3. K/DA Emblem on non-K/DA 3★ holder adds holder's star level (Lillia 2★ + Jax 3★ Emblem -> 5★, Silver style=2)
        st_kda_emb = st_kda2.model_copy(
            update={
                "board_units": [
                    LiveTelemetryBoardUnit(champion_id="DA_Lillia19", name="Lillia", cost=1, star=2, hex_index=1),
                    LiveTelemetryBoardUnit(
                        champion_id="DA_Jax19",
                        name="Jax",
                        cost=2,
                        star=3,
                        hex_index=2,
                        items=["DA_KDA19_Emblem"],
                    ),
                ]
            }
        )
        t_kda_emb = {t.id: t for t in analyze_live_telemetry_state(st_kda_emb, [], self.catalog).active_traits}
        self.assertEqual(t_kda_emb["DA_KDA19"].count, 5)
        self.assertEqual(t_kda_emb["DA_KDA19"].style, 2)

        # 4. EDM 2/2 resolves style=3 (Gold) from breakpoint_styles rather than naive min(4, idx+1)=1
        st_edm = st_kda2.model_copy(
            update={
                "board_units": [
                    LiveTelemetryBoardUnit(champion_id="DA_Jax19", name="Jax", cost=2, star=2, hex_index=1),
                    LiveTelemetryBoardUnit(champion_id="DA_Vi19", name="Vi", cost=5, star=1, hex_index=2),
                ]
            }
        )
        t_edm = {t.id: t for t in analyze_live_telemetry_state(st_edm, [], self.catalog).active_traits}
        self.assertEqual(t_edm["DA_EDM19"].count, 2)
        self.assertEqual(t_edm["DA_EDM19"].style, 3)

        # 5. Consumables (DA_Reforger, Champion Duplicator) are NOT counted as uncombined components
        st_reforger = LiveSessionState(
            room_code="TFT-RFRG",
            riot_id="Tester#VN2",
            client_phase="in_game",
            stage_round="3-5",
            hp=47,
            gold=59,
            level=6,
            board_units=[
                LiveTelemetryBoardUnit(champion_id="DA_Seraphine19_Indie", name="Seraphine", cost=2, star=2, hex_index=22),
            ],
            item_bench=[
                LiveTelemetryItem(id="DA_Component_TearOfTheGoddess", name="Nước Mắt Nữ Thần", is_component=True),
                LiveTelemetryItem(id="DA_Component_TearOfTheGoddess", name="Nước Mắt Nữ Thần", is_component=True),
                LiveTelemetryItem(id="DA_Component_BFSword", name="Kiếm B.F.", is_component=True),
                LiveTelemetryItem(id="DA_Reforger", name="Búa Rèn", is_component=False),
                LiveTelemetryItem(id="DA_Consumable_ChampionDuplicator", name="Máy Sao Chép Tướng", is_component=False),
            ],
        )
        reforger_alerts = " | ".join(a.title for a in analyze_live_telemetry_state(st_reforger, [], self.catalog).alerts)
        self.assertNotIn("mảnh đồ chưa ghép", reforger_alerts)

        # Adding a 4th true component triggers the slam alert with exact count=4 (not 6!)
        st_four_comps = st_reforger.model_copy(
            update={
                "item_bench": [
                    *st_reforger.item_bench,
                    LiveTelemetryItem(id="DA_Component_ChainVest", name="Giáp Lưới", is_component=True),
                ]
            }
        )
        four_alerts = " | ".join(a.title for a in analyze_live_telemetry_state(st_four_comps, [], self.catalog).alerts)
        self.assertIn("4 mảnh đồ chưa ghép", four_alerts)

        # Pushing DA_Reforger through REST resolves is_component=False even if client sends is_component=True
        with TestClient(self.app) as client:
            created = client.post(
                "/api/live-session/create",
                json={"riot_id": "ReforgerCheck#VN2", "region": "vn", "is_public": False},
            ).json()
            code, token = created["room_code"], created["host_token"]
            try:
                pushed = client.post(
                    f"/api/live-session/{code}/push",
                    headers={"X-Host-Token": token},
                    json={
                        "client_phase": "in_game",
                        "stage_round": "3-5",
                        "item_bench": [
                            {"id": "DA_Component_TearOfTheGoddess", "name": "Nước Mắt Nữ Thần"},
                            {"id": "DA_Component_TearOfTheGoddess", "name": "Nước Mắt Nữ Thần"},
                            {"id": "DA_Reforger", "name": "Búa Rèn", "is_component": True},
                        ],
                    },
                ).json()
                self.assertTrue(pushed["item_bench"][0]["is_component"])
                self.assertTrue(pushed["item_bench"][1]["is_component"])
                self.assertFalse(pushed["item_bench"][2]["is_component"])
            finally:
                client.delete(f"/api/live-session/{code}", headers={"X-Host-Token": token})

    def test_companion_bridge_and_schema_nullable_lobby_hp(self) -> None:
        fake_allgamedata = {
            "gameData": {"gameTime": 612.4},
            "activePlayer": {"riotId": "TIKTOK BỐGIÀTFT#HEHE"},
            "allPlayers": [
                {"riotId": "TIKTOK BỐGIÀTFT#HEHE", "level": 6, "isDead": False},
                {"riotId": "OpponentElim#VN2", "level": 5, "isDead": True},
            ],
        }
        with mock.patch.object(bridge_mod, "_http_get_json", return_value=fake_allgamedata):
            polled = bridge_mod.poll_live_client_api()
        self.assertIsNotNone(polled)
        assert polled is not None
        rows = polled["lobby_players"]
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]["hp"])
        self.assertFalse(rows[0]["eliminated"])
        self.assertEqual(rows[1]["hp"], 0)
        self.assertTrue(rows[1]["eliminated"])

        # Validate schema and push through backend without TypeError in avg_lobby_hp
        row_obj = LiveTelemetryLobbyRow(riot_id="TIKTOK BỐGIÀTFT#HEHE", level=6, hp=None, eliminated=False)
        self.assertIsNone(row_obj.hp)

        with TestClient(self.app) as client:
            created = client.post(
                "/api/live-session/create",
                json={"riot_id": "NullableHp#VN2", "region": "vn", "is_public": False},
            ).json()
            code, token = created["room_code"], created["host_token"]
            try:
                pushed = client.post(
                    f"/api/live-session/{code}/push",
                    headers={"X-Host-Token": token},
                    json={
                        "client_phase": "in_game",
                        "stage_round": "3-5",
                        "hp": 47,
                        "gold": 59,
                        "level": 6,
                        "companion_connected": True,
                        "lobby_players": rows,
                    },
                )
                self.assertEqual(pushed.status_code, 200)
                body = pushed.json()
                self.assertIsNone(body["lobby_players"][0]["hp"])
                self.assertEqual(body["lobby_players"][1]["hp"], 0)
                self.assertFalse(body["ai_summary"]["is_pregame"])
            finally:
                client.delete(f"/api/live-session/{code}", headers={"X-Host-Token": token})

    def test_live_telemetry_room_rest_websocket_and_ai_mistakes(self) -> None:
        with TestClient(self.app) as client:
            # 1. Create room
            c_resp = client.post(
                "/api/live-session/create",
                json={"riot_id": "Stillness1#0910", "region": "vn", "queue_name": "Xếp hạng", "is_public": True},
            )
            self.assertEqual(c_resp.status_code, 200)
            created = c_resp.json()
            code = created["room_code"]
            token = created["host_token"]
            self.assertTrue(code.startswith("TFT-"))
            self.assertTrue(token)

            # 2. Invalid host token rejected with 403
            bad_push = client.post(
                f"/api/live-session/{code}/push",
                headers={"X-Host-Token": "wrong-token"},
                json={"hp": 50},
            )
            self.assertEqual(bad_push.status_code, 403)

            # 3. Connect WebSocket viewer and verify push broadcasts live with Set 19 KB mistake alerts
            with client.websocket_connect(f"/ws/live-session/{code}") as ws:
                init_msg = ws.receive_json()
                self.assertEqual(init_msg["type"], "state")
                self.assertEqual(init_msg["data"]["room_code"], code)

                push_resp = client.post(
                    f"/api/live-session/{code}/push",
                    headers={"X-Host-Token": token},
                    json={
                        "client_phase": "in_game",
                        "stage_round": "4-2",
                        "hp": 28,
                        "gold": 49,
                        "level": 8,
                        "streak": -3,
                        "companion_connected": True,
                        "companion_source": "Unit Test Bridge",
                        "item_bench": [
                            {"id": "DA_BFSword", "name": "Kiếm B.F.", "is_component": True},
                            {"id": "DA_RecurveBow", "name": "Cung Gỗ", "is_component": True},
                            {"id": "DA_ChainVest", "name": "Giáp Lưới", "is_component": True},
                            {"id": "DA_GiantsBelt", "name": "Đai Khổng Lồ", "is_component": True},
                        ],
                        "board_units": [
                            {"champion_id": "Sona", "star": 2, "hex_index": 21, "items": ["DA_SpearOfShojin"]},
                            {"champion_id": "Alistar", "star": 2, "hex_index": 3, "items": ["DA_GargoyleStoneplate"]},
                        ],
                        "round_entry": {
                            "stage_round": "4-2",
                            "result": "L",
                            "opponent": "Opponent#VN2",
                            "hp_after": 28,
                            "hp_delta": -14,
                            "gold_after": 49,
                            "level": 8,
                            "streak": -3,
                            "note": "Chưa roll xuống 20g",
                        },
                    },
                )
                self.assertEqual(push_resp.status_code, 200)
                pushed = push_resp.json()
                alert_titles = " | ".join(a["title"] for a in pushed["ai_summary"]["alerts"])
                self.assertIn("50g", alert_titles)
                self.assertIn("Máu đỏ", alert_titles)
                self.assertIn("4 mảnh đồ", alert_titles)
                self.assertIn("Sona", alert_titles)
                self.assertEqual(len(pushed["rounds"]), 1)

                ws_msg = ws.receive_json()
                self.assertEqual(ws_msg["type"], "state")
                self.assertEqual(ws_msg["data"]["gold"], 49)
                self.assertEqual(ws_msg["data"]["hp"], 28)

            # 4. Lookup by player Riot ID finds the active room
            by_pl = client.get("/api/live-session/by-player", params={"riot_id": "Stillness1#0910"})
            self.assertEqual(by_pl.status_code, 200)
            self.assertEqual(by_pl.json()["room_code"], code)

            # 5. Download PC Companion script endpoint works
            sc = client.get("/api/live-session/companion-script")
            self.assertEqual(sc.status_code, 200)
            self.assertIn("poll_live_client_api", sc.text)

            # 6. Delete room cleans up cleanly
            del_resp = client.delete(f"/api/live-session/{code}", headers={"X-Host-Token": token})
            self.assertEqual(del_resp.status_code, 200)
            self.assertEqual(client.get(f"/api/live-session/{code}").status_code, 404)

            # 7. Lightweight /healthz and Render/GitHub Pages CORS headers
            hz = client.get("/healthz", headers={"Origin": "https://lukhachyaros.github.io"})
            self.assertEqual(hz.status_code, 200)
            self.assertTrue(hz.json()["ok"])
            self.assertEqual(
                hz.headers.get("access-control-allow-origin"),
                "https://lukhachyaros.github.io",
            )
            hz_render = client.get("/healthz", headers={"Origin": "https://tft-live-guide-api.onrender.com"})
            self.assertEqual(hz_render.status_code, 200)
            self.assertEqual(
                hz_render.headers.get("access-control-allow-origin"),
                "https://tft-live-guide-api.onrender.com",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
