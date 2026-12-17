"""Unit and API tests for Live Lobby Intelligence, Riot routing, and Real-Time Live Telemetry Rooms."""

from __future__ import annotations

import asyncio
import unittest

from fastapi.testclient import TestClient

from app.main import create_app
from app.player import (
    _PLATFORM_TO_ACCOUNT_REGIONAL,
    _PLATFORM_TO_REGIONAL,
    build_live_match_response,
)
from app.schemas import Comp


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
