"""Multi-source Riot#ID player lookup, Set 19 match analyzer, and TFT coaching engine."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx

from .config import Settings, get_settings
from .http_client import CaptchaBlockedError, PoliteHttpClient, UpstreamHttpError, make_async_transport
from .schemas import (
    CoachingTip,
    Comp,
    MatchTrait,
    MatchUnit,
    PlayerAnalysisResponse,
    PlayerCompRecommendation,
    PlayerMatch,
    PlayerRankInfo,
    PlaystyleMetric,
)
from .static_data import StaticCatalog

log = logging.getLogger("tft.player")

_NEXT_F_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')
_TRAILING_TIER_RE = re.compile(r"_(\d+)$")

REGION_MAP: dict[str, tuple[str, str]] = {
    "vn": ("vn", "VN2"),
    "vn2": ("vn", "VN2"),
    "sg": ("sg", "SG2"),
    "sg2": ("sg", "SG2"),
    "tw": ("tw", "TW2"),
    "tw2": ("tw", "TW2"),
    "ph": ("ph", "PH2"),
    "ph2": ("ph", "PH2"),
    "th": ("th", "TH2"),
    "th2": ("th", "TH2"),
    "kr": ("kr", "KR"),
    "na": ("na", "NA1"),
    "na1": ("na", "NA1"),
    "euw": ("euw", "EUW1"),
    "euw1": ("euw", "EUW1"),
    "eune": ("eune", "EUN1"),
    "eun1": ("eune", "EUN1"),
    "jp": ("jp", "JP1"),
    "jp1": ("jp", "JP1"),
    "oce": ("oce", "OC1"),
    "oc1": ("oce", "OC1"),
    "br": ("br", "BR1"),
    "br1": ("br", "BR1"),
    "lan": ("lan", "LA1"),
    "la1": ("lan", "LA1"),
    "las": ("las", "LA2"),
    "la2": ("las", "LA2"),
    "tr": ("tr", "TR1"),
    "tr1": ("tr", "TR1"),
    "ru": ("ru", "RU1"),
    "ru1": ("ru", "RU1"),
    "me": ("me", "ME1"),
    "me1": ("me", "ME1"),
}

AUTO_REGION_ORDER: tuple[str, ...] = ("vn", "sg", "kr", "na", "euw", "tw", "jp", "oce")

_QUEUE_LABELS: dict[str, str] = {
    "RANKED_TFT": "Xếp hạng Đơn/Đôi",
    "RANKED_TFT_DOUBLE_UP": "Cặp Đôi Hoàn Hảo",
    "RANKED_TFT_TURBO": "Xúc Xắc Siêu Tốc",
    "NORMAL_TFT": "Đấu Thường",
}

_TIER_TIERS_VI: dict[str, str] = {
    "IRON": "Sắt",
    "BRONZE": "Đồng",
    "SILVER": "Bạc",
    "GOLD": "Vàng",
    "PLATINUM": "Bạch Kim",
    "EMERALD": "Lục Bảo",
    "DIAMOND": "Kim Cương",
    "MASTER": "Cao Thủ",
    "GRANDMASTER": "Đại Cao Thủ",
    "CHALLENGER": "Thách Đấu",
}

_TIER_SCORE_MAP: dict[str, int] = {
    "IRON": 1,
    "BRONZE": 2,
    "SILVER": 3,
    "GOLD": 4,
    "PLATINUM": 5,
    "EMERALD": 6,
    "DIAMOND": 7,
    "MASTER": 8,
    "GRANDMASTER": 9,
    "CHALLENGER": 10,
}

# In-memory TTL cache keyed by (opgg_region, name_lower, tag_lower)
_PLAYER_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}


class PlayerNotFoundError(LookupError):
    """Raised when a Riot#ID is not found across player profile sources."""


class PlayerLookupUnavailableError(RuntimeError):
    """Raised when all upstream player sources fail due to network/anti-bot errors."""


def parse_riot_id(raw: str) -> tuple[str, str]:
    """Validate and split a Riot ID string formatted as `GameName#TagLine`."""
    cleaned = (raw or "").strip()
    if "#" not in cleaned:
        raise ValueError("Riot ID phải có định dạng Tên#Tag (ví dụ: baokho#2811).")
    parts = cleaned.split("#")
    if len(parts) != 2:
        raise ValueError("Riot ID chỉ được chứa duy nhất một dấu '#'.")
    name = parts[0].strip()
    tag = parts[1].strip()
    if not (1 <= len(name) <= 32):
        raise ValueError("Tên Riot ID phải dài từ 1 đến 32 ký tự.")
    if not (1 <= len(tag) <= 10) or any(ch.isspace() for ch in tag):
        raise ValueError("Tag Riot ID phải dài từ 1 đến 10 ký tự và không chứa khoảng trắng.")
    return name, tag


def normalize_region(region: str | None) -> str:
    """Normalize a user-provided region code or `'auto'`."""
    cleaned = (region or "vn").strip().lower()
    if cleaned == "auto":
        return "auto"
    if cleaned in REGION_MAP:
        return REGION_MAP[cleaned][0]
    raise ValueError(f"Khu vực '{region}' không được hỗ trợ.")


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _timestamp_to_iso(raw_ts: Any) -> str:
    if isinstance(raw_ts, str) and raw_ts.strip():
        return raw_ts.strip()
    if isinstance(raw_ts, (int, float)) and raw_ts > 0:
        sec = float(raw_ts) / 1000.0 if raw_ts > 1e11 else float(raw_ts)
        return datetime.fromtimestamp(sec, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return _utc_iso_now()


def _extract_opgg_summoner_data(html: str) -> dict[str, Any] | None:
    """Decode OP.GG Next.js RSC stream and extract the summoner `data` object."""
    chunks: list[str] = []
    for match in _NEXT_F_PUSH_RE.finditer(html):
        try:
            chunks.append(json.loads(f'"{match.group(1)}"'))
        except json.JSONDecodeError:
            continue
    stream = "".join(chunks)
    for line in stream.splitlines():
        if '"puuid"' not in line or '"profile"' not in line:
            continue
        if ":" not in line:
            continue
        _, payload_raw = line.split(":", 1)
        try:
            parsed = json.loads(payload_raw)
        except json.JSONDecodeError:
            continue
        data = _find_profile_dict(parsed)
        if data is not None:
            return data
    return None


def _find_profile_dict(node: Any) -> dict[str, Any] | None:
    if isinstance(node, dict):
        if isinstance(node.get("profile"), dict) and "puuid" in node["profile"]:
            return node
        if isinstance(node.get("data"), dict):
            found = _find_profile_dict(node["data"])
            if found is not None:
                return found
        for val in node.values():
            if isinstance(val, (dict, list)):
                found = _find_profile_dict(val)
                if found is not None:
                    return found
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                found = _find_profile_dict(item)
                if found is not None:
                    return found
    return None


async def fetch_opgg_player(
    client: PoliteHttpClient,
    name: str,
    tag: str,
    opgg_region: str,
) -> dict[str, Any] | None:
    """Fetch player profile, Set 19 season ranks, and recent matches from OP.GG."""
    slug = f"{quote(name, safe='')}-{quote(tag, safe='')}"
    url = f"https://op.gg/vi/tft/summoners/{opgg_region}/{slug}"
    try:
        html = await client.get_text(url)
    except UpstreamHttpError as exc:
        if exc.status_code == 404:
            return None
        raise
    data = _extract_opgg_summoner_data(html)
    if not data or not isinstance(data.get("profile"), dict):
        return None
    return data


async def fetch_metatft_player(
    client: PoliteHttpClient,
    name: str,
    tag: str,
    metatft_server: str,
    force_refresh: bool = False,
) -> dict[str, Any] | None:
    """Fetch player profile and Set 19 match details from MetaTFT public profile API."""
    q_name = quote(name, safe="")
    q_tag = quote(tag, safe="")
    lookup_url = (
        f"https://api.metatft.com/public/profile/lookup_by_riotid/"
        f"{metatft_server}/{q_name}/{q_tag}?source=full_profile&tft_set=TFTSet19"
    )
    refresh_url = f"https://api.metatft.com/public/profile/refresh_by_riotid/{metatft_server}/{q_name}/{q_tag}"

    if force_refresh:
        try:
            await client.get_json(refresh_url)
            await asyncio.sleep(1.2)
        except (UpstreamHttpError, CaptchaBlockedError):
            pass

    for attempt in range(2):
        try:
            payload = await client.get_json(lookup_url)
            if isinstance(payload, dict) and payload.get("summoner"):
                return payload
            return None
        except UpstreamHttpError as exc:
            if exc.status_code == 404:
                if attempt == 0:
                    try:
                        await client.get_json(refresh_url)
                        await asyncio.sleep(1.5)
                        continue
                    except UpstreamHttpError:
                        return None
                return None
            raise
    return None


def _parse_rating_text(rating_text: str | None) -> tuple[str | None, str | None, int]:
    """Parse `'CHALLENGER I 1194 LP'` or `'GOLD IV 45 LP'` into `(tier, division, lp)`."""
    text = (rating_text or "").strip()
    if not text:
        return None, None, 0
    m = re.match(
        r"^(IRON|BRONZE|SILVER|GOLD|PLATINUM|EMERALD|DIAMOND|MASTER|GRANDMASTER|CHALLENGER)"
        r"(?:\s+(I|II|III|IV))?(?:\s+(-?\d+)\s*LP)?",
        text.upper(),
    )
    if not m:
        return None, None, 0
    tier = m.group(1)
    division = m.group(2)
    lp = int(m.group(3) or 0)
    return tier, division, lp


def _normalize_raw_matches_and_ranks(
    opgg_data: dict[str, Any] | None,
    metatft_data: dict[str, Any] | None,
    region_code: str,
    name: str,
    tag: str,
) -> dict[str, Any]:
    """Combine OP.GG and MetaTFT raw payloads into a single normalized raw player bundle."""
    sources_used: list[str] = []
    game_name = name
    tag_line = tag
    summoner_level = 1
    profile_icon_id = 29
    updated_at = _utc_iso_now()
    previous_seasons: list[dict[str, str]] = []

    if opgg_data:
        sources_used.append("opgg")
        prof = opgg_data.get("profile") or {}
        game_name = str(prof.get("gameName") or game_name)
        tag_line = str(prof.get("tagLine") or tag_line)
        summoner_level = max(summoner_level, int(prof.get("level") or 1))
        profile_icon_id = int(prof.get("profileIconId") or profile_icon_id)
        if prof.get("updatedAt"):
            updated_at = str(prof["updatedAt"])
        for prev in prof.get("previousSeasons") or []:
            if isinstance(prev, dict) and prev.get("tier"):
                previous_seasons.append(
                    {
                        "set": str(prev.get("setName") or prev.get("set") or ""),
                        "tier": str(prev.get("tier") or ""),
                        "division": str(prev.get("division") or ""),
                    }
                )

    if metatft_data:
        sources_used.append("metatft")
        summoner = metatft_data.get("summoner") or {}
        riot_id_mt = str(summoner.get("riot_id") or "")
        if "#" in riot_id_mt:
            mt_name, mt_tag = riot_id_mt.split("#", 1)
            if mt_name.strip():
                game_name = mt_name.strip()
            if mt_tag.strip():
                tag_line = mt_tag.strip()
        summoner_level = max(summoner_level, int(summoner.get("summoner_level") or 1))
        if summoner.get("profile_icon_id"):
            profile_icon_id = int(summoner["profile_icon_id"])

    # Normalize Ranks
    ranks_by_queue: dict[str, dict[str, Any]] = {}
    season_summary: dict[str, Any] = {}

    if opgg_data:
        season_obj = opgg_data.get("season") or {}
        if isinstance(season_obj.get("summary"), dict):
            season_summary = dict(season_obj["summary"])
        raw_ranks = list(season_obj.get("ranks") or []) or list((opgg_data.get("profile") or {}).get("ranks") or [])
        for r in raw_ranks:
            if not isinstance(r, dict):
                continue
            qtype = str(r.get("queueType") or "RANKED_TFT")
            tier = r.get("tier")
            games = int(r.get("games") or 0)
            if not tier and games <= 0:
                continue
            top4 = int(r.get("top4Count") or 0)
            ranks_by_queue[qtype] = {
                "queue_type": qtype,
                "queue_label": _QUEUE_LABELS.get(qtype, qtype),
                "tier": str(tier).upper() if tier else None,
                "division": str(r.get("division")) if r.get("division") else None,
                "lp": int(r.get("points") or 0),
                "games": games,
                "top4_count": top4,
                "win_count": 0,
                "win_rate": 0.0,
                "top4_rate": round(top4 / games * 100.0, 1) if games > 0 else 0.0,
                "avg_placement": None,
                "rank_position": r.get("rankPosition"),
                "peak_rating": None,
            }

    if metatft_data:
        ranked_mt = metatft_data.get("ranked") or {}
        tier_mt, div_mt, lp_mt = _parse_rating_text(ranked_mt.get("rating_text"))
        mt_season = (metatft_data.get("ranked_season_stats") or {}).get("1100") or {}
        mt_placements = mt_season.get("placements") or []
        mt_total = int(mt_season.get("total") or ranked_mt.get("num_games") or 0)

        if tier_mt or mt_total > 0:
            entry = ranks_by_queue.setdefault(
                "RANKED_TFT",
                {
                    "queue_type": "RANKED_TFT",
                    "queue_label": _QUEUE_LABELS["RANKED_TFT"],
                    "tier": tier_mt,
                    "division": div_mt,
                    "lp": lp_mt,
                    "games": mt_total,
                    "top4_count": 0,
                    "win_count": 0,
                    "win_rate": 0.0,
                    "top4_rate": 0.0,
                    "avg_placement": None,
                    "rank_position": None,
                    "peak_rating": ranked_mt.get("peak_rating"),
                },
            )
            if ranked_mt.get("peak_rating"):
                entry["peak_rating"] = str(ranked_mt["peak_rating"])
            if not entry["tier"] and tier_mt:
                entry["tier"] = tier_mt
                entry["division"] = div_mt
                entry["lp"] = lp_mt
            if len(mt_placements) == 8 and sum(mt_placements) > 0:
                total_g = sum(int(x) for x in mt_placements)
                wins = int(mt_placements[0])
                top4s = sum(int(x) for x in mt_placements[:4])
                avg_p = sum((idx + 1) * int(cnt) for idx, cnt in enumerate(mt_placements)) / total_g
                entry["games"] = max(entry["games"], total_g)
                entry["win_count"] = wins
                entry["top4_count"] = max(entry["top4_count"], top4s)
                entry["win_rate"] = round(wins / total_g * 100.0, 1)
                entry["top4_rate"] = round(top4s / total_g * 100.0, 1)
                entry["avg_placement"] = round(avg_p, 2)
                if not season_summary.get("games"):
                    season_summary = {
                        "games": total_g,
                        "placements": [int(x) for x in mt_placements],
                        "averagePlacement": avg_p,
                        "winRate": wins / total_g,
                        "top4Rate": top4s / total_g,
                    }

    # Enrich RANKED_TFT with season_summary if win_count/avg_placement still missing
    if season_summary and "RANKED_TFT" in ranks_by_queue:
        rk = ranks_by_queue["RANKED_TFT"]
        placements = season_summary.get("placements") or []
        games = int(season_summary.get("games") or rk["games"] or 0)
        if games > 0 and len(placements) == 8:
            wins = int(placements[0])
            rk["win_count"] = max(rk["win_count"], wins)
            rk["win_rate"] = round(wins / games * 100.0, 1)
        if season_summary.get("top4Rate") is not None and rk["top4_rate"] == 0.0:
            rk["top4_rate"] = round(float(season_summary["top4Rate"]) * 100.0, 1)
        if season_summary.get("averagePlacement") is not None and rk["avg_placement"] is None:
            rk["avg_placement"] = round(float(season_summary["averagePlacement"]), 2)

    # Merge recent Set 19 matches by match ID
    matches_by_id: dict[str, dict[str, Any]] = {}

    if opgg_data:
        for m in (opgg_data.get("matches") or {}).get("matches") or []:
            if not isinstance(m, dict):
                continue
            m_set = m.get("set")
            if m_set not in (19, "19", None):
                continue
            mid = str(m.get("id") or "")
            if not mid:
                continue
            units_parsed = []
            for u in m.get("units") or []:
                if not isinstance(u, dict):
                    continue
                item_keys = []
                for it in u.get("items") or []:
                    if isinstance(it, dict) and it.get("key"):
                        item_keys.append(str(it["key"]))
                    elif isinstance(it, str):
                        item_keys.append(it)
                star = int(u.get("observedStar") or u.get("star") or 1)
                units_parsed.append(
                    {
                        "key": str(u.get("key") or ""),
                        "name": str(u.get("name") or ""),
                        "cost": int(u.get("cost") or 1),
                        "star": max(1, min(3, star)),
                        "items": item_keys,
                    }
                )
            traits_parsed = [
                {
                    "key": str(tr.get("key") or ""),
                    "name": str(tr.get("name") or ""),
                    "count": int(tr.get("count") or 0),
                    "style": int(tr.get("style") or 0),
                }
                for tr in m.get("traits") or []
                if isinstance(tr, dict) and int(tr.get("count") or 0) > 0
            ]
            matches_by_id[mid] = {
                "id": mid,
                "played_at": _timestamp_to_iso(m.get("playedAt") or m.get("startedAt")),
                "placement": int(m.get("placement") or 8),
                "level": int(m.get("level") or 7),
                "last_round": int(m.get("lastRound") or 0),
                "gold_left": int(m.get("goldLeft") or 0),
                "damage_dealt": int(m.get("damage") or 0),
                "duration_seconds": int(round(float(m.get("durationSeconds") or 0))),
                "queue_name": str(m.get("queueName") or "Xếp hạng"),
                "patch": str(m.get("version") or ""),
                "units": units_parsed,
                "traits": traits_parsed,
                "augments": [str(a) for a in (m.get("augments") or []) if a],
            }

    if metatft_data:
        for m in metatft_data.get("matches") or []:
            if not isinstance(m, dict):
                continue
            if m.get("tft_set") not in ("TFTSet19", None):
                continue
            mid = str(m.get("riot_match_id") or "")
            if not mid:
                continue
            summary = m.get("summary") or {}
            mt_units = [
                {
                    "key": str(u.get("character_id") or ""),
                    "name": "",
                    "cost": 1,
                    "star": max(1, min(3, int(u.get("tier") or 1))),
                    "items": [str(x) for x in (u.get("itemNames") or []) if x],
                }
                for u in summary.get("units") or []
                if isinstance(u, dict) and u.get("character_id")
            ]
            mt_traits = []
            for tr in summary.get("traits") or []:
                if isinstance(tr, str) and tr:
                    tier_m = _TRAILING_TIER_RE.search(tr)
                    base_tid = _TRAILING_TIER_RE.sub("", tr)
                    style = int(tier_m.group(1)) if tier_m else 1
                    mt_traits.append({"key": base_tid, "name": base_tid, "count": style, "style": style})

            mt_augs = [str(a) for a in (summary.get("augments") or []) if a]
            if mid in matches_by_id:
                existing = matches_by_id[mid]
                if mt_units:
                    # MetaTFT reliably gives exact unit star tiers (1..3)
                    mt_star_by_key = {}
                    for mu in mt_units:
                        mt_star_by_key.setdefault(mu["key"], []).append(mu["star"])
                    for eu in existing["units"]:
                        stars = mt_star_by_key.get(eu["key"])
                        if stars:
                            eu["star"] = stars.pop(0)
                if mt_augs and not existing["augments"]:
                    existing["augments"] = mt_augs
            else:
                matches_by_id[mid] = {
                    "id": mid,
                    "played_at": _timestamp_to_iso(m.get("match_timestamp")),
                    "placement": int(m.get("placement") or 8),
                    "level": int(summary.get("level") or 7),
                    "last_round": int(summary.get("last_round") or 0),
                    "gold_left": 0,
                    "damage_dealt": int(summary.get("total_damage_to_players") or 0),
                    "duration_seconds": int(round(float(m.get("game_duration") or summary.get("time_eliminated") or 0))),
                    "queue_name": "Xếp hạng" if m.get("queue_id") == 1100 else "Đấu thường",
                    "patch": str(m.get("patch") or ""),
                    "units": mt_units,
                    "traits": mt_traits,
                    "augments": mt_augs,
                }

    sorted_matches = sorted(matches_by_id.values(), key=lambda x: x["played_at"], reverse=True)[:20]

    return {
        "riot_id": f"{game_name}#{tag_line}",
        "game_name": game_name,
        "tag_line": tag_line,
        "region": region_code,
        "summoner_level": summoner_level,
        "profile_icon_id": profile_icon_id,
        "updated_at": updated_at,
        "sources_used": sources_used,
        "ranks": list(ranks_by_queue.values()),
        "previous_seasons": previous_seasons[:4],
        "season_summary": season_summary,
        "matches": sorted_matches,
    }


async def _fetch_for_single_region(
    client: PoliteHttpClient,
    name: str,
    tag: str,
    region_code: str,
    refresh: bool,
) -> tuple[dict[str, Any] | None, list[Exception]]:
    opgg_reg, mt_srv = REGION_MAP[region_code]
    results = await asyncio.gather(
        fetch_opgg_player(client, name, tag, opgg_reg),
        fetch_metatft_player(client, name, tag, mt_srv, force_refresh=refresh),
        return_exceptions=True,
    )
    errors: list[Exception] = []
    opgg_data: dict[str, Any] | None = None
    metatft_data: dict[str, Any] | None = None

    if isinstance(results[0], Exception):
        errors.append(results[0])
        log.warning("opgg player lookup error", extra={"riot_id": f"{name}#{tag}", "region": region_code, "error": str(results[0])})
    else:
        opgg_data = results[0]

    if isinstance(results[1], Exception):
        errors.append(results[1])
        log.warning("metatft player lookup error", extra={"riot_id": f"{name}#{tag}", "region": region_code, "error": str(results[1])})
    else:
        metatft_data = results[1]

    if opgg_data is None and metatft_data is None:
        return None, errors

    return _normalize_raw_matches_and_ranks(opgg_data, metatft_data, region_code, name, tag), errors


async def fetch_player_raw(
    riot_id: str,
    region: str = "vn",
    *,
    refresh: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Fetch and cache multi-source Riot#ID player profile & Set 19 match history."""
    cfg = settings or get_settings()
    name, tag = parse_riot_id(riot_id)
    norm_reg = normalize_region(region)

    regions_to_probe = list(AUTO_REGION_ORDER) if norm_reg == "auto" else [norm_reg]
    cache_key = (norm_reg, name.lower(), tag.lower())
    ttl = float(max(0, cfg.player_cache_ttl_seconds))

    if not refresh and ttl > 0:
        cached = _PLAYER_CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < ttl:
            return cached[1]

    all_errors: list[Exception] = []
    async with PoliteHttpClient(
        user_agent=cfg.user_agent,
        min_interval=min(0.6, cfg.rate_limit_seconds),
        timeout=cfg.source_timeout_seconds,
        max_retries=2,
    ) as client:
        for reg_code in regions_to_probe:
            bundle, errs = await _fetch_for_single_region(client, name, tag, reg_code, refresh)
            all_errors.extend(errs)
            if bundle is not None:
                _PLAYER_CACHE[cache_key] = (time.monotonic(), bundle)
                return bundle

    if all_errors and len(all_errors) >= 2 * len(regions_to_probe):
        raise PlayerLookupUnavailableError(
            f"Không thể kết nối tới OP.GG / MetaTFT để tra cứu {name}#{tag}: {all_errors[0]}"
        )
    raise PlayerNotFoundError(
        f"Không tìm thấy tài khoản Riot ID '{name}#{tag}' ở khu vực '{norm_reg.upper()}'."
    )


def _match_game_to_comp(
    unit_ids: list[str],
    unit_items_by_id: dict[str, list[str]],
    comps: list[Comp],
    catalog: StaticCatalog,
) -> tuple[Comp | None, float | None]:
    """Identify the closest meta comp for a played board and measure BIS item alignment."""
    if not unit_ids or not comps:
        return None, None
    u_set = set(unit_ids)
    best_comp: Comp | None = None
    best_score = 0.0

    for comp in comps:
        c_set = {
            (catalog.resolve_champion(cid).id if catalog.resolve_champion(cid) else cid)
            for cid in comp.champions
        }
        if not c_set:
            continue
        union = u_set | c_set
        jaccard = len(u_set & c_set) / len(union) if union else 0.0
        core_hits = sum(1 for cid in comp.core_items if cid in u_set)
        score = jaccard + 0.08 * core_hits
        if score > best_score:
            best_score = score
            best_comp = comp

    if best_comp is None or best_score < 0.35:
        return None, None

    # Compute BIS item alignment across units in core_items (including component & Radiant affinity)
    total_player_items = 0.0
    matched_bis_credits = 0.0
    for cid, expected_items in best_comp.core_items.items():
        canon = catalog.resolve_champion(cid)
        key = canon.id if canon else cid
        player_items = unit_items_by_id.get(key) or []
        if not player_items:
            continue
        expected_ids = [
            (catalog.resolve_item(it).id if catalog.resolve_item(it) else it)
            for it in expected_items
        ]
        expected_set = set(expected_ids)
        expected_bases = {re.sub(r"_?Radiant$", "", eid) for eid in expected_set}
        expected_components: set[str] = set()
        for eid in expected_set:
            eobj = catalog.items.get(eid)
            if eobj and eobj.components:
                expected_components.update(eobj.components)

        for raw_pit in player_items:
            p_obj = catalog.resolve_item(raw_pit)
            pid = p_obj.id if p_obj else raw_pit
            p_base = re.sub(r"_?Radiant$", "", pid)
            total_player_items += 1.0
            if pid in expected_set or p_base in expected_bases:
                matched_bis_credits += 1.0
            elif p_obj and p_obj.components and expected_components:
                comp_overlap = len(set(p_obj.components) & expected_components)
                if comp_overlap > 0:
                    matched_bis_credits += 0.45 * min(2, comp_overlap) / 2.0

    bis_alignment = (
        round(min(100.0, matched_bis_credits / total_player_items * 100.0), 1)
        if total_player_items > 0
        else None
    )
    return best_comp, bis_alignment


def _build_starter_recommendations(
    comps: list[Comp],
    catalog: StaticCatalog,
) -> list[PlayerCompRecommendation]:
    """Select 4 beginner-friendly, stable Set 19 meta comps for unranked/0-game players."""
    scored: list[tuple[float, Comp]] = []
    for comp in comps:
        unlock_cnt = sum(
            1
            for cid in comp.champions
            if (c := catalog.champions.get(cid)) is not None and c.is_unlockable
        )
        t4 = comp.top4_rate if comp.top4_rate is not None else max(40.0, 100.0 - comp.avg_placement * 10.0)
        tier_bonus = {"S+": 12.0, "S": 9.0, "A": 5.0, "B": 1.0}.get(comp.tier, 0.0)
        score = t4 * 0.75 + comp.win_rate * 1.4 + tier_bonus - unlock_cnt * 4.5
        scored.append((score, comp))

    scored.sort(key=lambda pair: (-pair[0], -pair[1].win_rate))
    recs: list[PlayerCompRecommendation] = []
    for idx, (score, comp) in enumerate(scored[:4]):
        unlock_cnt = sum(
            1
            for cid in comp.champions
            if (c := catalog.champions.get(cid)) is not None and c.is_unlockable
        )
        t4_str = f"{comp.top4_rate:.1f}%" if comp.top4_rate is not None else f"Hạng TB {comp.avg_placement:.2f}"
        unlock_note = (
            "Không cần mở khóa tướng đặc biệt"
            if unlock_cnt == 0
            else f"Chỉ {unlock_cnt} tướng mở khóa"
        )
        recs.append(
            PlayerCompRecommendation(
                category="starter",
                category_label="Khuyên dùng khởi đầu" if idx < 2 else "Dễ xoay bài giữ Top 4",
                fit_score=round(min(99.0, max(60.0, score)), 1),
                rationale=(
                    f"Tier {comp.tier} · Win Rate {comp.win_rate:.1f}% · Top 4 {t4_str}. "
                    f"{unlock_note}, khung đội hình rõ Tank/Carry rất phù hợp để làm quen Set 19."
                ),
                comp=comp,
            )
        )
    return recs


async def _polish_summary_with_gemini(
    api_key: str,
    riot_id: str,
    playstyle_tag: str,
    base_summary: str,
    tips: list[CoachingTip],
    stats_summary: dict[str, Any],
    patch: str = "",
) -> str | None:
    """Optionally refine the Vietnamese coaching summary via Gemini API (graceful timeout)."""
    patch_label = f" Patch {patch}" if patch else ""
    prompt = (
        f"Bạn là huấn luyện viên TFT Set 19{patch_label}. Hãy tóm tắt lại lời khuyên sau thành 2 câu "
        f"tiếng Việt súc tích, thực tế dựa đúng số liệu (không bịa thêm số):\n"
        f"Tài khoản: {riot_id}\nPhong cách: {playstyle_tag}\n"
        f"Số liệu: {json.dumps(stats_summary, ensure_ascii=False)}\n"
        f"Nhận định gốc: {base_summary}\n"
        f"Các điểm chính: {'; '.join(t.title + ': ' + t.metric for t in tips[:3])}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 180},
    }
    try:
        async with httpx.AsyncClient(timeout=6.0, transport=make_async_transport()) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                return None
            data = resp.json()
            text = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
                .strip()
            )
            return text or None
    except Exception as exc:
        log.info("gemini summary fallback to statistical coach", extra={"error": str(exc)})
        return None


async def build_player_analysis(
    raw_bundle: dict[str, Any],
    comps: list[Comp],
    catalog: StaticCatalog,
    *,
    gemini_api_key: str | None = None,
) -> PlayerAnalysisResponse:
    """Resolve entities to authentic assets, run quantitative diagnosis, and recommend comps."""
    active_patch = catalog.patch or (comps[0].patch if comps and comps[0].patch else "") or "Set 19"
    ranks = [PlayerRankInfo(**r) for r in raw_bundle.get("ranks") or []]
    resolved_matches: list[PlayerMatch] = []

    comp_freq: Counter[str] = Counter()
    trait_freq: Counter[str] = Counter()
    carry_perf: dict[str, list[int]] = {}
    bis_scores: list[float] = []

    for rm in raw_bundle.get("matches") or []:
        units_out: list[MatchUnit] = []
        unit_ids: list[str] = []
        unit_items_by_id: dict[str, list[str]] = {}

        for ru in rm.get("units") or []:
            champ = catalog.resolve_champion(str(ru.get("key") or "")) or (
                catalog.resolve_champion(str(ru.get("name") or "")) if ru.get("name") else None
            )
            cid = champ.id if champ else str(ru.get("key") or "unknown")
            cname = champ.name if champ else str(ru.get("name") or cid)
            ccost = champ.cost if champ else int(ru.get("cost") or 1)
            cicon = champ.icon_url if champ else ""
            conline = champ.online_icon_url if champ else ""

            item_ids: list[str] = []
            item_names: list[str] = []
            item_icons: list[str] = []
            item_online_icons: list[str] = []
            for raw_item in ru.get("items") or []:
                it = catalog.resolve_item(str(raw_item))
                if it is not None:
                    item_ids.append(it.id)
                    item_names.append(it.name)
                    item_icons.append(it.icon_url)
                    item_online_icons.append(it.online_icon_url)
                else:
                    item_ids.append(str(raw_item))
                    item_names.append(str(raw_item))
                    item_icons.append("")
                    item_online_icons.append("")

            if cid not in unit_ids:
                unit_ids.append(cid)
            if item_ids:
                unit_items_by_id[cid] = item_ids
                carry_perf.setdefault(cid, []).append(int(rm["placement"]))

            units_out.append(
                MatchUnit(
                    id=cid,
                    name=cname,
                    cost=ccost,
                    star=int(ru.get("star") or 1),
                    icon_url=cicon,
                    online_icon_url=conline,
                    items=item_ids,
                    item_names=item_names,
                    item_icons=item_icons,
                    item_online_icons=item_online_icons,
                )
            )

        # Compute traits cleanly via StaticCatalog when available, falling back to match traits
        computed_traits = catalog.compute_traits(unit_ids)
        traits_out: list[MatchTrait] = []
        if computed_traits:
            for tr in computed_traits:
                if tr.active_breakpoint is not None or len(traits_out) < 5:
                    style = 3 if tr.active_breakpoint and tr.breakpoints and tr.active_breakpoint >= tr.breakpoints[-1] else (2 if tr.active_breakpoint else 0)
                    traits_out.append(
                        MatchTrait(
                            id=tr.id,
                            name=tr.name,
                            count=tr.count,
                            style=style,
                            icon_url=tr.icon_url,
                            online_icon_url=tr.online_icon_url,
                        )
                    )
                    if tr.active_breakpoint is not None:
                        trait_freq[tr.id] += 1
        else:
            for rtr in rm.get("traits") or []:
                t_obj = catalog.resolve_trait(str(rtr.get("key") or "")) or catalog.resolve_trait(str(rtr.get("name") or ""))
                traits_out.append(
                    MatchTrait(
                        id=t_obj.id if t_obj else str(rtr.get("key") or ""),
                        name=t_obj.name if t_obj else str(rtr.get("name") or ""),
                        count=int(rtr.get("count") or 1),
                        style=int(rtr.get("style") or 1),
                        icon_url=t_obj.icon_url if t_obj else "",
                        online_icon_url=t_obj.online_icon_url if t_obj else "",
                    )
                )

        matched_comp, bis_align = _match_game_to_comp(unit_ids, unit_items_by_id, comps, catalog)
        if matched_comp is not None:
            comp_freq[matched_comp.id] += 1
        if bis_align is not None:
            bis_scores.append(bis_align)

        augments_resolved: list[str] = []
        augment_ids_resolved: list[str] = []
        for raw_aug in rm.get("augments") or []:
            aug_obj = catalog.resolve_augment_obj(str(raw_aug)) if hasattr(catalog, "resolve_augment_obj") else None
            if aug_obj is not None:
                augments_resolved.append(aug_obj.name)
                augment_ids_resolved.append(aug_obj.id)
            else:
                augments_resolved.append(catalog.resolve_augment(str(raw_aug)))
                augment_ids_resolved.append(str(raw_aug))

        resolved_matches.append(
            PlayerMatch(
                id=str(rm["id"]),
                played_at=str(rm["played_at"]),
                placement=int(rm["placement"]),
                level=int(rm["level"]),
                last_round=int(rm.get("last_round") or 0),
                gold_left=int(rm.get("gold_left") or 0),
                damage_dealt=int(rm.get("damage_dealt") or 0),
                duration_seconds=int(rm.get("duration_seconds") or 0),
                queue_name=str(rm.get("queue_name") or "Xếp hạng"),
                patch=str(rm.get("patch") or active_patch),
                matched_comp_id=matched_comp.id if matched_comp else None,
                matched_comp_name=matched_comp.name if matched_comp else None,
                bis_alignment=bis_align,
                units=units_out,
                traits=traits_out[:6],
                augments=augments_resolved,
                augment_ids=augment_ids_resolved,
            )
        )

    # Aggregate stats across season + recent matches
    season_sum = raw_bundle.get("season_summary") or {}
    total_games = int(season_sum.get("games") or 0)
    placements_hist = [int(x) for x in (season_sum.get("placements") or [])] if len(season_sum.get("placements") or []) == 8 else []

    if total_games == 0 and resolved_matches:
        total_games = len(resolved_matches)
        placements_hist = [0] * 8
        for m in resolved_matches:
            idx = min(7, max(0, m.placement - 1))
            placements_hist[idx] += 1

    if total_games > 0 and placements_hist:
        win_rate = round(placements_hist[0] / total_games * 100.0, 1)
        top4_rate = round(sum(placements_hist[:4]) / total_games * 100.0, 1)
        bot2_rate = round(sum(placements_hist[6:]) / total_games * 100.0, 1)
        avg_place = round(sum((i + 1) * c for i, c in enumerate(placements_hist)) / total_games, 2)
    elif resolved_matches:
        n_m = len(resolved_matches)
        win_rate = round(sum(1 for m in resolved_matches if m.placement == 1) / n_m * 100.0, 1)
        top4_rate = round(sum(1 for m in resolved_matches if m.placement <= 4) / n_m * 100.0, 1)
        bot2_rate = round(sum(1 for m in resolved_matches if m.placement >= 7) / n_m * 100.0, 1)
        avg_place = round(sum(m.placement for m in resolved_matches) / n_m, 2)
    else:
        win_rate = 0.0
        top4_rate = 0.0
        bot2_rate = 0.0
        avg_place = 0.0

    avg_level = (
        round(sum(m.level for m in resolved_matches) / len(resolved_matches), 1)
        if resolved_matches
        else 0.0
    )
    avg_bis = round(sum(bis_scores) / len(bis_scores), 1) if bis_scores else 0.0
    bot4_matches = [m for m in resolved_matches if m.placement >= 5]
    bot4_high_gold = [m for m in bot4_matches if m.gold_left >= 20]

    stats_summary: dict[str, Any] = {
        "games": total_games,
        "recent_games_analyzed": len(resolved_matches),
        "win_rate": win_rate,
        "top4_rate": top4_rate,
        "bot2_rate": bot2_rate,
        "avg_placement": avg_place,
        "avg_level": avg_level,
        "avg_bis_alignment": avg_bis,
        "placements": placements_hist,
    }

    # Build Diagnosis, Tips & Recommendations
    tips: list[CoachingTip] = []
    metrics: list[PlaystyleMetric] = []
    recs: list[PlayerCompRecommendation] = []
    coach_method = f"Phân tích định lượng đa nguồn (OP.GG + MetaTFT) & Đối sánh Meta Patch {active_patch}"

    if total_games == 0 and not resolved_matches:
        primary_reg = raw_bundle["region"].upper()
        prev_desc = (
            f" Từng đạt hạng {raw_bundle['previous_seasons'][0]['tier']} ở mùa trước."
            if raw_bundle.get("previous_seasons")
            else ""
        )
        playstyle_tag = "Tài khoản mới / Chưa có trận Mùa 19"
        playstyle_summary = (
            f"Đã xác thực tài khoản {raw_bundle['riot_id']} tại máy chủ {primary_reg} (Cấp {raw_bundle['summoner_level']}). "
            f"Tài khoản hiện có 0 trận Đấu Trường Chân Lý Mùa 19 (Prismatic Tour) trên OP.GG & MetaTFT.{prev_desc} "
            f"Dưới đây là lộ trình khởi đầu chuẩn Patch {active_patch} và 4 đội hình ổn định nhất để bắt đầu leo rank."
        )
        metrics = [
            PlaystyleMetric(key="win_conversion", label="Chốt Top 1", score=50.0, benchmark="Mục tiêu >12.5%", summary="Chưa có dữ liệu Mùa 19 — ưu tiên học khung đội hình mạnh cuối trận."),
            PlaystyleMetric(key="top4_stability", label="Giữ Top 4", score=50.0, benchmark="Mục tiêu >50%", summary="Tập trung giữ máu Stage 2–3 để vào Top 4 an toàn."),
            PlaystyleMetric(key="econ_tempo", label="Nhịp kinh tế", score=50.0, benchmark="Mốc 50 vàng", summary="Giữ 50 vàng tích lợi tức, lên cấp chuẩn 2-1 / 3-2 / 4-2."),
            PlaystyleMetric(key="item_efficiency", label="Ghép đồ chuẩn", score=50.0, benchmark="Mục tiêu >=65%", summary="Ghép sớm 1 đồ Tank + 1 đồ Carry giữ chuỗi thắng."),
            PlaystyleMetric(key="flexibility", label="Xoay bài Mùa 19", score=50.0, benchmark="2–3 khung bài", summary="Làm quen trước 2 đội hình ít tướng Mở khóa."),
        ]
        tips = [
            CoachingTip(
                severity="info",
                category="Nhịp lên cấp",
                title="Giữ mốc kinh tế chuẩn Set 19",
                metric="Cấp 4 (2-1) → Cấp 6 (3-2) → Cấp 8 (4-2)",
                advice="Không roll cạn tiền ở đầu trận trừ khi chơi bài Reroll 1–2 vàng. Tích lũy 50 vàng ở Stage 3 để giữ lợi tức tối đa trước khi xả vàng hoàn thiện đội hình ở vòng 4-2.",
            ),
            CoachingTip(
                severity="info",
                category="Cơ chế Mùa 19",
                title="Chú ý 32 tướng Mở khóa (Unlockable)",
                metric="Đạt điều kiện mở khóa trước khi roll",
                advice="Các tướng có nhãn 'Mở' ở Panel 1 sẽ không xuất hiện trong cửa hàng cho đến khi bạn hoàn thành điều kiện trong trận (đủ sao, đủ mốc tộc/hệ hoặc lắp trang bị yêu cầu).",
            ),
            CoachingTip(
                severity="strength",
                category="Trang bị",
                title="Ghép đồ sớm (Slam Items) giữ máu",
                metric="1 đồ Thủ + 1 đồ Sát thương",
                advice="Ưu tiên ghép ngay trang bị đa dụng như Giáp Máu Warmog, Thú Tượng Thạch Giáp (Tank) hoặc Ngọn Giáo Shojin, Cuồng Đao Guinsoo (Carry) cho tướng giữ hộ 2 sao thay vì ôm mảnh đến Stage 4.",
            ),
            CoachingTip(
                severity="info",
                category="Thực hành",
                title="Dùng chế độ 'Lắp thử' trên bàn cờ 4×7",
                metric="4 đội hình khởi đầu bên dưới",
                advice="Bấm nút 'Lắp thử lên bàn cờ' ở các đội hình gợi ý bên dưới để xem vị trí Tanker hàng 1–2 và Carry hàng 3–4, sau đó thử ghép tướng đang ra trong cửa hàng ở Panel 1.",
            ),
        ]
        recs = _build_starter_recommendations(comps, catalog)
    else:
        # Quantitative 5-axis scoring
        top4_cnt = max(1, round(total_games * (top4_rate / 100.0)))
        win_cnt = round(total_games * (win_rate / 100.0))
        conv_ratio = win_cnt / top4_cnt

        win_conv_score = round(min(100.0, max(10.0, (win_rate / 16.0) * 65.0 + conv_ratio * 35.0)), 1)
        stability_score = round(min(100.0, max(10.0, top4_rate * 1.25 - bot2_rate * 0.45)), 1)

        if resolved_matches:
            high_gold_penalty = (len(bot4_high_gold) / len(resolved_matches)) * 45.0
            econ_base = 75.0 + max(-15.0, min(20.0, (avg_level - 7.5) * 12.0)) - high_gold_penalty
        else:
            econ_base = 55.0 + (top4_rate - 45.0) * 0.5
        econ_score = round(min(100.0, max(15.0, econ_base)), 1)

        item_score = (
            round(min(100.0, max(20.0, avg_bis * 0.9 + 15.0)), 1)
            if bis_scores
            else round(min(85.0, max(40.0, top4_rate * 1.1)), 1)
        )

        distinct_comps = len(comp_freq)
        if resolved_matches:
            flex_ratio = distinct_comps / max(1, min(len(resolved_matches), 8))
            flex_score = round(min(100.0, max(25.0, flex_ratio * 75.0 + (top4_rate / 100.0) * 25.0)), 1)
        else:
            flex_score = round(min(90.0, max(40.0, top4_rate)), 1)

        metrics = [
            PlaystyleMetric(key="win_conversion", label="Chốt Top 1", score=win_conv_score, benchmark=f"{win_rate:.1f}% (Chuẩn 12.5%)", summary=f"Tỷ lệ thắng hạng 1 đạt {win_rate:.1f}% ({conv_ratio*100:.0f}% trận Top 4 chuyển hóa thành Top 1)."),
            PlaystyleMetric(key="top4_stability", label="Giữ Top 4", score=stability_score, benchmark=f"{top4_rate:.1f}% (Chuẩn 50%)", summary=f"Vào Top 4 {top4_rate:.1f}% · Hạng 7–8 chiếm {bot2_rate:.1f}% · Hạng TB {avg_place:.2f}."),
            PlaystyleMetric(key="econ_tempo", label="Kinh tế & Nhịp cấp", score=econ_score, benchmark=f"Cấp TB {avg_level:.1f}", summary=(f"Có {len(bot4_high_gold)}/{len(bot4_matches)} trận out-top với >=20 vàng chưa tiêu." if bot4_matches else "Quản lý vàng và nhịp lên cấp ổn định.")),
            PlaystyleMetric(key="item_efficiency", label="Đồ chuẩn (BIS)", score=item_score, benchmark=(f"{avg_bis:.0f}% khớp BIS" if bis_scores else "Đa dụng"), summary=(f"Độ khớp trang bị cốt lõi trung bình đạt {avg_bis:.1f}% qua {len(bis_scores)} trận." if bis_scores else "Chưa đủ mẫu đối chiếu trang bị chuẩn.")),
            PlaystyleMetric(key="flexibility", label="Linh hoạt bể tướng", score=flex_score, benchmark=f"{distinct_comps} bài / {len(resolved_matches)} trận", summary=f"Đã xoay {distinct_comps} khung đội hình khác nhau trong {len(resolved_matches)} trận gần nhất."),
        ]

        # Classify Playstyle Tag
        if avg_level >= 8.3 and distinct_comps >= 4 and top4_rate >= 52.0:
            playstyle_tag = "Cao Thủ Fast 8/9 Linh Hoạt"
        elif top4_rate >= 54.0 and win_rate < 12.0:
            playstyle_tag = "Giữ Máu Ổn Định — Cần Đột Phá Top 1"
        elif avg_level <= 7.4 and win_rate >= 13.0:
            playstyle_tag = "Chuyên Gia Reroll Sát Thủ"
        elif bot2_rate >= 28.0:
            playstyle_tag = "Lối Chơi Mạo Hiểm (Biên Độ Cao)"
        elif win_rate >= 16.0 and top4_rate >= 55.0:
            playstyle_tag = "Áp Đảo Lobby — Chốt Bài Xuất Sắc"
        else:
            playstyle_tag = "Cân Bằng Đa Dạng"

        top_rank = ranks[0] if ranks else None
        rank_str = (
            f"{_TIER_TIERS_VI.get(top_rank.tier or '', top_rank.tier or '')} {top_rank.division or ''} ({top_rank.lp} LP)".strip()
            if top_rank and top_rank.tier
            else "Chưa xếp hạng"
        )
        playstyle_summary = (
            f"{raw_bundle['riot_id']} đang ở mức rank {rank_str} với {total_games} trận Mùa 19 "
            f"(Hạng TB {avg_place:.2f}, Top 4 {top4_rate:.1f}%, Win Rate {win_rate:.1f}%). "
            f"Cấp độ trung bình cuối trận là {avg_level:.1f}."
        )

        # Evidence-backed Coaching Tips
        if len(bot4_high_gold) >= 2 and (len(bot4_high_gold) / max(1, len(bot4_matches))) >= 0.30:
            avg_unspent = round(sum(m.gold_left for m in bot4_high_gold) / len(bot4_high_gold))
            tips.append(
                CoachingTip(
                    severity="critical",
                    category="Kinh tế & Roll",
                    title="Chết ôm vàng trong các trận thua",
                    metric=f"{len(bot4_high_gold)}/{len(bot4_matches)} trận out-top còn TB {avg_unspent} vàng",
                    advice="Khi máu xuống dưới 35 HP hoặc chuẩn bị đối đầu nhà mạnh ở Stage 4, hãy chấp nhận xả cạn vàng (All-in) để nâng cấp hàng thủ 2 sao hoặc tìm đủ khung tộc hệ thay vì giữ lợi tức.",
                )
            )
        if bot2_rate >= 25.0:
            tips.append(
                CoachingTip(
                    severity="critical",
                    category="Giữ máu đầu/giữa trận",
                    title="Tỷ lệ rớt Top 7–8 còn cao",
                    metric=f"{bot2_rate:.1f}% trận dừng ở hạng 7–8",
                    advice="Tránh bán máu quá sâu ở Stage 2 hoặc chờ đồ hoàn hảo quá lâu. Roll nhẹ ở vòng 3-2 (Level 6) nếu chưa có cặp đôi 2 sao ở tuyến trước.",
                )
            )
        if win_rate < 11.0 and top4_rate >= 50.0:
            tips.append(
                CoachingTip(
                    severity="warning",
                    category="Cuối trận (Cap Board)",
                    title="Giữ Top 4 tốt nhưng khó chốt Top 1",
                    metric=f"Top 4 {top4_rate:.1f}% nhưng Win Rate chỉ {win_rate:.1f}%",
                    advice="Sau khi ổn định khung bài ở Level 8, ưu tiên giữ máu để lên Level 9 kẹp thêm tướng 5 vàng đa dụng/tướng Mở khóa thay vì cố roll 3 sao tướng giá trung bình.",
                )
            )
        if bis_scores and avg_bis < 45.0 and top4_rate < 55.0:
            tips.append(
                CoachingTip(
                    severity="warning",
                    category="Trang bị",
                    title="Độ khớp trang bị cốt lõi (BIS) còn thấp",
                    metric=f"Trung bình {avg_bis:.0f}% khớp đồ chuẩn",
                    advice="Ưu tiên chọn mảnh công/thủ phù hợp chủ lực ở vòng đi chợ và định hướng sớm 1 trong 2 chủ lực chính trước khi ghép đồ thứ 2.",
                )
            )
        elif bis_scores and avg_bis < 55.0 and top4_rate >= 55.0:
            tips.append(
                CoachingTip(
                    severity="strength",
                    category="Trang bị",
                    title="Linh hoạt ghép đồ giữ nhịp (Flex Slam)",
                    metric=f"Top 4 {top4_rate:.1f}% · Tương thích mảnh/BIS {avg_bis:.0f}%",
                    advice="Bạn ghép đồ sớm rất linh hoạt để giữ máu và xoay bài thay vì cố chờ đúng 3 món BIS cứng nhắc.",
                )
            )

        # Highlight strongest carry / trait
        best_carries = sorted(
            ((cid, len(ps), sum(ps) / len(ps)) for cid, ps in carry_perf.items() if len(ps) >= 2),
            key=lambda x: (x[2], -x[1]),
        )
        if best_carries:
            bc_id, bc_games, bc_avg = best_carries[0]
            bc_name = catalog.champions[bc_id].name if bc_id in catalog.champions else bc_id
            tips.append(
                CoachingTip(
                    severity="strength",
                    category="Thế mạnh bể tướng",
                    title=f"Chủ lực hiệu quả nhất: {bc_name}",
                    metric=f"Hạng TB {bc_avg:.2f} qua {bc_games} trận",
                    advice=f"Bạn vận hành rất tốt các bài xoay quanh {bc_name}. Tiếp tục ưu tiên giữ khung này khi ra đồ đẹp ở Stage 2–3.",
                )
            )
        if not tips:
            tips.append(
                CoachingTip(
                    severity="strength",
                    category="Phong độ tổng thể",
                    title="Chỉ số ổn định toàn diện",
                    metric=f"Top 4 {top4_rate:.1f}% · Hạng TB {avg_place:.2f}",
                    advice="Duy trì kỷ luật ghép đồ sớm và linh hoạt chuyển đổi giữa 2–3 bài S/S+ tùy theo lõi nâng cấp và mảnh trang bị đầu trận.",
                )
            )

        # Personalized Comp Recommendations (Comfort, Pivot, Remedy)
        top_traits = {tid for tid, _ in trait_freq.most_common(5)}
        top_carries = {cid for cid, ps in carry_perf.items() if (sum(ps) / len(ps)) <= 4.5}

        ranked_candidates: list[tuple[float, Comp, str]] = []
        for comp in comps:
            c_traits = {t.id for t in comp.traits if t.active_breakpoint is not None}
            c_champs = set(comp.champions)
            trait_overlap = len(top_traits & c_traits)
            carry_overlap = len(top_carries & c_champs)
            played_cnt = comp_freq.get(comp.id, 0)
            comfort_score = min(
                99.0,
                round(comp.win_rate * 2.2 + trait_overlap * 14.0 + carry_overlap * 16.0 + min(played_cnt, 3) * 6.0, 1),
            )
            reason_parts = []
            if carry_overlap:
                shared_names = [catalog.champions[c].name for c in (top_carries & c_champs) if c in catalog.champions]
                reason_parts.append(f"Trùng chủ lực sở trường: {', '.join(shared_names[:2])}")
            if trait_overlap:
                t_names = [catalog.traits[t].name for t in (top_traits & c_traits) if t in catalog.traits]
                reason_parts.append(f"Hợp tộc hệ hay dùng ({', '.join(t_names[:2])})")
            comp_patch = comp.patch or active_patch
            reason_parts.append(f"Win Rate Patch {comp_patch} đạt {comp.win_rate:.1f}% (Hạng TB {comp.avg_placement:.2f})")
            ranked_candidates.append((comfort_score, comp, ". ".join(reason_parts) + "."))

        ranked_candidates.sort(key=lambda x: (-x[0], -x[1].win_rate))
        used_comp_ids: set[str] = set()

        # 1-2 Comfort picks (cap at 1 when comp pool is tiny so pivot/remedy slots stay available)
        max_comfort = 2 if len(comps) >= 4 else 1
        for score, comp, rationale in ranked_candidates:
            if len(recs) >= max_comfort:
                break
            recs.append(
                PlayerCompRecommendation(
                    category="comfort",
                    category_label="Đội hình Tủ leo rank",
                    fit_score=score,
                    rationale=rationale,
                    comp=comp,
                )
            )
            used_comp_ids.add(comp.id)

        # 1 Pivot pick (reserve at least 1 unused comp for Remedy when pool >= 2)
        if len(comps) - len(used_comp_ids) >= 2:
            for score, comp, _ in sorted(
                ranked_candidates,
                key=lambda x: (-(1 if comp_freq.get(x[1].id, 0) == 0 else 0), -x[1].win_rate, -x[0]),
            ):
                if comp.id in used_comp_ids:
                    continue
                if comp.tier in ("S+", "S", "A"):
                    recs.append(
                        PlayerCompRecommendation(
                            category="pivot",
                            category_label="Mở rộng bể tướng (Pivot)",
                            fit_score=round(min(96.0, max(58.0, score * 0.92)), 1),
                            rationale=(
                                f"Bài Tier {comp.tier} ({comp.win_rate:.1f}% Win Rate) giúp bạn bổ sung phương án xoay bài "
                                f"khi bị tranh bài sở trường trong lobby."
                            ),
                            comp=comp,
                        )
                    )
                    used_comp_ids.add(comp.id)
                    break

        # 1 Remedy pick (fix weakness: stability if bot2 high, else high-cap top1)
        need_stability = bot2_rate >= 25.0 or top4_rate < 48.0
        remedy_pool = [c for c in comps if c.id not in used_comp_ids]
        if need_stability:
            remedy_pool.sort(key=lambda c: (-(c.top4_rate or 0.0), c.avg_placement))
        else:
            remedy_pool.sort(key=lambda c: (-c.win_rate, c.avg_placement))
        if remedy_pool:
            rem = remedy_pool[0]
            t4_str = f"{rem.top4_rate:.1f}%" if rem.top4_rate is not None else f"Hạng TB {rem.avg_placement:.2f}"
            recs.append(
                PlayerCompRecommendation(
                    category="remedy",
                    category_label="Khắc phục điểm yếu",
                    fit_score=round(min(97.0, max(62.0, rem.win_rate * 2.5 + 45.0)), 1),
                    rationale=(
                        f"Tỷ lệ vào Top 4 cao ({t4_str}) giúp giảm tối đa các trận out-top sớm."
                        if need_stability
                        else f"Khả năng chốt Top 1 rất cao ({rem.win_rate:.1f}% Win Rate) phù hợp cải thiện tỷ lệ thắng hạng 1."
                    ),
                    comp=rem,
                )
            )

        if gemini_api_key:
            polished = await _polish_summary_with_gemini(
                gemini_api_key,
                raw_bundle["riot_id"],
                playstyle_tag,
                playstyle_summary,
                tips,
                stats_summary,
                patch=active_patch,
            )
            if polished:
                playstyle_summary = polished
                coach_method = "Gemini AI Coach + Phân tích định lượng đa nguồn (OP.GG + MetaTFT)"

    return PlayerAnalysisResponse(
        found=True,
        riot_id=raw_bundle["riot_id"],
        game_name=raw_bundle["game_name"],
        tag_line=raw_bundle["tag_line"],
        region=raw_bundle["region"],
        summoner_level=raw_bundle["summoner_level"],
        profile_icon_id=raw_bundle["profile_icon_id"],
        updated_at=raw_bundle["updated_at"],
        sources_used=raw_bundle["sources_used"],
        ranks=ranks,
        previous_seasons=raw_bundle.get("previous_seasons") or [],
        stats_summary=stats_summary,
        playstyle_tag=playstyle_tag,
        playstyle_summary=playstyle_summary,
        playstyle_metrics=metrics,
        coaching_tips=tips,
        recommended_comps=recs,
        matches=resolved_matches,
        coach_method=coach_method,
    )


__all__ = [
    "AUTO_REGION_ORDER",
    "PlayerLookupUnavailableError",
    "PlayerNotFoundError",
    "REGION_MAP",
    "build_player_analysis",
    "fetch_player_raw",
    "normalize_region",
    "parse_riot_id",
]
