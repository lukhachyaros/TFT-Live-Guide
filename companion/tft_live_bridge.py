#!/usr/bin/env python3
"""TFT Live Guide — Lightweight Zero-Dependency PC Companion Live Bridge.

Reads ONLY official local Riot Client interfaces (read-only; no memory reading
or game file modification):
  1. Riot / League Client local LCU API (lockfile) -> detects real-time
     Online / Lobby / Matchmaking / In-Game / End-of-Game phase and Riot ID.
  2. Official Riot Live Client Data API (https://127.0.0.1:2999/liveclientdata)
     -> streams live match elapsed clock & active players during a match.
  3. Optional --state-file JSON watcher -> merges round-by-round gold, HP,
     augments, items, and 4x7 board updates from local helpers or overlays.

Zero third-party packages required (Python 3.9+ standard library only).

Quick start:
  python tft_live_bridge.py --server https://YOUR-CLOUD-RUN-URL --create --riot-id "Name#Tag"
  python tft_live_bridge.py --server https://YOUR-CLOUD-RUN-URL --room TFT-XXXX --token YOUR_HOST_TOKEN
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Local Riot endpoints (127.0.0.1) use Riot's self-signed localhost certificate.
_LOCAL_SSL_CTX = ssl.create_default_context()
_LOCAL_SSL_CTX.check_hostname = False
_LOCAL_SSL_CTX.verify_mode = ssl.CERT_NONE

_LCU_PHASE_MAP: dict[str, str] = {
    "None": "lobby",
    "Lobby": "lobby",
    "Matchmaking": "matchmaking",
    "ReadyCheck": "matchmaking",
    "ChampSelect": "loading",
    "GameStart": "loading",
    "InProgress": "in_game",
    "Reconnect": "in_game",
    "WaitingForStats": "end_of_game",
    "PreEndOfGame": "end_of_game",
    "EndOfGame": "end_of_game",
}


def _candidate_lockfiles(explicit: str = "") -> list[Path]:
    paths: list[Path] = []
    if explicit:
        paths.append(Path(explicit).expanduser())
    sys_name = platform.system().lower()
    if sys_name == "windows":
        for drive in ("C:", "D:", "E:", "F:"):
            paths.append(Path(f"{drive}/Riot Games/League of Legends/lockfile"))
            paths.append(Path(f"{drive}/Games/Riot Games/League of Legends/lockfile"))
        local_app = os.getenv("LOCALAPPDATA")
        if local_app:
            paths.append(Path(local_app) / "Riot Games" / "Riot Client" / "Config" / "lockfile")
    elif sys_name == "darwin":
        paths.append(Path("/Applications/League of Legends.app/Contents/LoL/lockfile"))
        paths.append(Path.home() / "Applications/League of Legends.app/Contents/LoL/lockfile")
    else:
        paths.append(Path.home() / "Games/league-of-legends/drive_c/Riot Games/League of Legends/lockfile")
    return paths


def read_lcu_lockfile(explicit: str = "") -> tuple[int, str, str] | None:
    """Return (port, password, protocol) from the active League Client lockfile, if running."""
    for candidate in _candidate_lockfiles(explicit):
        try:
            if not candidate.is_file():
                continue
            raw = candidate.read_text(encoding="utf-8", errors="ignore").strip()
            parts = raw.split(":")
            if len(parts) >= 5:
                return int(parts[2]), parts[3], parts[4]
        except Exception:
            continue
    return None


def _http_get_json(url: str, headers: dict[str, str] | None = None, *, local_tls: bool = False, timeout: float = 2.5) -> Any:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    ctx = _LOCAL_SSL_CTX if local_tls else None
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: float = 8.0) -> Any:
    body = json.dumps(payload).encode("utf-8")
    merged = {"Content-Type": "application/json", "Accept": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=body, headers=merged, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def poll_lcu(lockfile_path: str = "") -> dict[str, Any]:
    """Query local League Client LCU for live Online/Lobby/InGame phase and Riot ID."""
    creds = read_lcu_lockfile(lockfile_path)
    if not creds:
        return {"connected": False, "client_phase": "offline"}
    port, password, protocol = creds
    auth = base64.b64encode(f"riot:{password}".encode("utf-8")).decode("ascii")
    headers = {"Authorization": f"Basic {auth}", "Accept": "application/json"}
    base = f"{protocol}://127.0.0.1:{port}"
    out: dict[str, Any] = {"connected": True, "client_phase": "lobby"}

    try:
        raw_phase = _http_get_json(f"{base}/lol-gameflow/v1/gameflow-phase", headers=headers, local_tls=True)
        if isinstance(raw_phase, str):
            out["client_phase"] = _LCU_PHASE_MAP.get(raw_phase, "lobby")
            out["raw_phase"] = raw_phase
    except Exception:
        pass

    try:
        summ = _http_get_json(f"{base}/lol-summoner/v1/current-summoner", headers=headers, local_tls=True)
        if isinstance(summ, dict):
            gn = str(summ.get("gameName") or summ.get("displayName") or "").strip()
            tl = str(summ.get("tagLine") or "").strip()
            if gn:
                out["riot_id"] = f"{gn}#{tl}" if tl else gn
    except Exception:
        pass

    return out


def poll_live_client_api() -> dict[str, Any] | None:
    """Query official local Riot Live Client Data API (127.0.0.1:2999) when a match is active."""
    try:
        data = _http_get_json(
            "https://127.0.0.1:2999/liveclientdata/allgamedata",
            local_tls=True,
            timeout=1.8,
        )
        if not isinstance(data, dict):
            return None
    except Exception:
        return None

    game_data = data.get("gameData") or {}
    active_player = data.get("activePlayer") or {}
    all_players = data.get("allPlayers") or []
    elapsed = int(round(float(game_data.get("gameTime") or 0.0)))
    active_name = str(
        active_player.get("riotId")
        or active_player.get("riotIdGameName")
        or active_player.get("summonerName")
        or ""
    ).strip()

    lobby_rows: list[dict[str, Any]] = []
    for p in all_players[:8]:
        if not isinstance(p, dict):
            continue
        rid = str(p.get("riotId") or p.get("summonerName") or "").strip()
        if not rid:
            continue
        lobby_rows.append(
            {
                "riot_id": rid,
                "level": max(1, min(11, int(p.get("level") or 1))),
                # 127.0.0.1:2999/liveclientdata only reports isDead (not exact TFT tactician HP)
                "hp": 0 if p.get("isDead") else None,
                "eliminated": bool(p.get("isDead")),
                "is_focused": bool(active_name and rid.lower() == active_name.lower()),
            }
        )

    is_spectating = not bool(active_player.get("riotId") or active_player.get("summonerName"))
    return {
        "client_phase": "spectating" if is_spectating else "in_game",
        "elapsed_seconds": max(0, elapsed),
        "riot_id": active_name or None,
        "lobby_players": lobby_rows or None,
    }


def estimate_stage_round(elapsed_sec: int) -> str:
    sec = max(0, int(elapsed_sec))
    if sec < 120:
        return "1-3"
    if sec < 240:
        return "2-1"
    if sec < 390:
        return "2-5"
    if sec < 560:
        return "3-2"
    if sec < 740:
        return "3-5"
    if sec < 940:
        return "4-2"
    if sec < 1140:
        return "4-5"
    if sec < 1380:
        return "5-2"
    if sec < 1680:
        return "6-1"
    return "6-5"


def read_optional_state_file(state_file: str) -> dict[str, Any]:
    if not state_file:
        return {}
    p = Path(state_file).expanduser()
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def main() -> int:
    parser = argparse.ArgumentParser(description="TFT Live Guide — PC Companion Live Bridge")
    parser.add_argument("--server", required=True, help="Backend base URL (e.g. https://your-service.run.app or http://localhost:8000)")
    parser.add_argument("--room", default="", help="Existing Live Telemetry Room code (e.g. TFT-AB12)")
    parser.add_argument("--token", default="", help="Secret X-Host-Token for the room")
    parser.add_argument("--create", action="store_true", help="Automatically create a new Live Telemetry Room")
    parser.add_argument("--riot-id", default="", help="Fallback Riot ID (Name#Tag) if client is not yet open")
    parser.add_argument("--region", default="vn", help="Region code (default: vn)")
    parser.add_argument("--lockfile", default="", help="Optional explicit path to League Client lockfile")
    parser.add_argument("--state-file", default="", help="Optional JSON file watched for round/gold/augment/board updates")
    parser.add_argument("--interval", type=float, default=2.0, help="Polling interval in seconds (default: 2.0)")
    args = parser.parse_args()

    base_url = args.server.rstrip("/")
    room_code = args.room.strip().upper()
    host_token = args.token.strip()

    lcu_init = poll_lcu(args.lockfile)
    riot_id = args.riot_id.strip() or str(lcu_init.get("riot_id") or "") or "Player#VN2"

    if args.create or not room_code:
        print(f"[TFT Live Bridge] Đang tạo phòng Live mới cho {riot_id} trên {base_url}...")
        created = _http_post_json(
            f"{base_url}/api/live-session/create",
            {"riot_id": riot_id, "region": args.region, "queue_name": "Xếp hạng", "is_public": True},
        )
        room_code = created["room_code"]
        host_token = created["host_token"]
        print("============================================================")
        print(f"  PHÒNG LIVE ĐÃ MỞ : {room_code}")
        print(f"  LINK XEM TRỰC TIẾP: {base_url}{created['viewer_path']}")
        print(f"  HOST TOKEN        : {host_token}")
        print("============================================================")
    elif not host_token:
        print("[Lỗi] Khi dùng --room sẵn có, cần truyền thêm --token <HOST_TOKEN>.", file=sys.stderr)
        return 2

    push_url = f"{base_url}/api/live-session/{room_code}/push"
    push_headers = {"X-Host-Token": host_token}
    last_digest = ""
    match_started_iso = ""

    print(f"[TFT Live Bridge] Đang theo dõi Riot Client + Live Client API (127.0.0.1:2999) mỗi {args.interval:.1f}s. Nhấn Ctrl+C để dừng.")
    while True:
        try:
            lcu = poll_lcu(args.lockfile)
            live_api = poll_live_client_api()
            extra = read_optional_state_file(args.state_file)

            phase = str(extra.get("client_phase") or (live_api or {}).get("client_phase") or lcu.get("client_phase") or "offline")
            payload: dict[str, Any] = {
                "client_phase": phase,
                "companion_connected": True,
                "companion_source": f"PC Bridge ({platform.system()})",
            }
            detected_rid = str(extra.get("riot_id") or (live_api or {}).get("riot_id") or lcu.get("riot_id") or "").strip()
            if detected_rid:
                payload["riot_id"] = detected_rid

            if live_api:
                elapsed = int(live_api.get("elapsed_seconds") or 0)
                payload["elapsed_seconds"] = elapsed
                if not match_started_iso:
                    match_started_iso = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
                    payload["match_started_at"] = match_started_iso
                if "stage_round" not in extra:
                    payload["stage_round"] = estimate_stage_round(elapsed)
                if live_api.get("lobby_players") and "lobby_players" not in extra:
                    payload["lobby_players"] = live_api["lobby_players"]
            elif phase not in ("in_game", "spectating"):
                match_started_iso = ""

            # Merge optional structured telemetry fields from --state-file
            for field_name in (
                "stage_round",
                "hp",
                "gold",
                "level",
                "xp",
                "xp_to_next",
                "streak",
                "rerolls_this_round",
                "augments",
                "item_bench",
                "board_units",
                "bench_units",
                "lobby_players",
                "round_entry",
                "rounds",
            ):
                if field_name in extra and extra[field_name] is not None:
                    payload[field_name] = extra[field_name]

            digest = json.dumps(payload, sort_keys=True, ensure_ascii=False)
            if digest != last_digest:
                _http_post_json(push_url, payload, headers=push_headers)
                last_digest = digest
                print(
                    f"[{time.strftime('%H:%M:%S')}] Đồng bộ {room_code} · phase={phase}"
                    + (f" · t={payload.get('elapsed_seconds')}s" if "elapsed_seconds" in payload else "")
                    + (f" · {payload.get('stage_round')}" if "stage_round" in payload else "")
                )
        except KeyboardInterrupt:
            print("\n[TFT Live Bridge] Đang ngắt kết nối Companion...")
            try:
                _http_post_json(
                    push_url,
                    {"companion_connected": False, "client_phase": "offline"},
                    headers=push_headers,
                    timeout=3.0,
                )
            except Exception:
                pass
            return 0
        except urllib.error.HTTPError as exc:
            print(f"[Cảnh báo] Backend phản hồi HTTP {exc.code}: {exc.reason}", file=sys.stderr)
        except Exception as exc:
            print(f"[Cảnh báo] Lỗi đồng bộ: {exc}", file=sys.stderr)

        time.sleep(max(1.0, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
