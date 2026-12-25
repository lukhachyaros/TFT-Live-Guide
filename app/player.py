"""Multi-source Riot#ID player lookup, Set 19 match analyzer, and TFT coaching engine."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import httpx

from .config import Settings, get_settings
from .emblem_advisor import _compute_traits_with_emblems, resolve_emblem_trait
from .http_client import CaptchaBlockedError, PoliteHttpClient, UpstreamHttpError, make_async_transport
from .knowledge_base import (
    analyze_player_with_kb,
    build_gemini_kb_context,
    build_kb_coaching_tips,
    get_champion_bis_for_player,
)
from .live_session import live_session_manager
from .schemas import (
    CoachingTip,
    Comp,
    LiveCoachAlert,
    LiveLobbyContestedComp,
    LiveLobbyContestedUnit,
    LiveLobbyPlayer,
    LiveMatchResponse,
    LiveStageMilestone,
    MatchDetailResponse,
    MatchLobbyParticipant,
    MatchTrait,
    MatchUnit,
    MostPlayedEntry,
    PlayerAnalysisResponse,
    PlayerCompRecommendation,
    PlayerMatch,
    PlayerRankInfo,
    PlayerSearchCandidate,
    PlaystyleMetric,
    RadarAxisGrade,
    RatingPoint,
    RiotLiveStanding,
)
from .static_data import StaticCatalog

log = logging.getLogger("tft.player")

_VN_TZ = timezone(timedelta(hours=7))

_NEXT_F_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')
_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)
_RSC_REF_RE = re.compile(r"^\$([0-9a-fA-F]+)(?::(.+))?$")
_RSC_SPECIAL_RE = re.compile(r"^\$(?:[0-9a-fA-F]+(?::.*)?|[A-Za-z@][A-Za-z0-9_.:-]*)$")
_RSC_UNRESOLVED = object()
_TRAILING_TIER_RE = re.compile(r"_(\d+)$")
_VALID_MATCH_ID_RE = re.compile(r"^[A-Za-z0-9]{2,8}_\d{5,16}$")
_VALID_MATCH_DATA_URL_RE = re.compile(
    r"^https://matches(\d*)\.metatft\.com/[A-Za-z0-9]{2,8}_\d{5,16}\.json$"
)
_MATCH_DETAIL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_MATCH_DETAIL_CACHE_TTL_SEC = 900.0
_MATCH_DETAIL_CACHE_MAX = 120
_LIVE_MATCH_CACHE: dict[str, tuple[float, LiveMatchResponse]] = {}
_LIVE_MATCH_CACHE_MAX = 200
_RIOT_PUUID_CACHE: dict[tuple[str, str], tuple[float, str, str]] = {}
_RIOT_PUUID_CACHE_TTL_SEC = 1800.0
_RIOT_PUUID_CACHE_MAX = 400

# Riot account-v1 ONLY supports americas, asia, and europe (never sea)
_PLATFORM_TO_ACCOUNT_REGIONAL: dict[str, str] = {
    "VN2": "asia",
    "SG2": "asia",
    "TW2": "asia",
    "PH2": "asia",
    "TH2": "asia",
    "OC1": "asia",
    "KR": "asia",
    "JP1": "asia",
    "NA1": "americas",
    "BR1": "americas",
    "LA1": "americas",
    "LA2": "americas",
    "EUW1": "europe",
    "EUN1": "europe",
    "TR1": "europe",
    "RU1": "europe",
    "ME1": "europe",
}

# Riot tft-match-v1 uses sea for SEA/OCE platforms
_PLATFORM_TO_REGIONAL: dict[str, str] = {
    "VN2": "sea",
    "SG2": "sea",
    "TW2": "sea",
    "PH2": "sea",
    "TH2": "sea",
    "OC1": "sea",
    "KR": "asia",
    "JP1": "asia",
    "NA1": "americas",
    "BR1": "americas",
    "LA1": "americas",
    "LA2": "americas",
    "EUW1": "europe",
    "EUN1": "europe",
    "TR1": "europe",
    "RU1": "europe",
    "ME1": "europe",
}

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

_DEFAULT_TAGS_BY_REGION: dict[str, tuple[str, ...]] = {
    "vn": ("VN2", "VN", "0000"),
    "sg": ("SG2", "SG", "SEA"),
    "tw": ("TW2", "TW"),
    "kr": ("KR1", "KR"),
    "na": ("NA1", "NA"),
    "euw": ("EUW", "EUW1"),
    "eune": ("EUNE", "EUN1"),
    "jp": ("JP1", "JP"),
    "oce": ("OCE", "OC1"),
    "br": ("BR1",),
    "lan": ("LAN", "LA1"),
    "las": ("LAS", "LA2"),
    "tr": ("TR1",),
    "ru": ("RU1",),
    "me": ("ME1",),
}

AUTO_REGION_ORDER: tuple[str, ...] = ("vn", "sg", "kr", "na", "euw", "tw", "jp", "oce")

_QUEUE_LABELS: dict[str, str] = {
    "RANKED_TFT": "Xếp hạng Đơn/Đôi",
    "RANKED_TFT_DOUBLE_UP": "Cặp Đôi Hoàn Hảo",
    "RANKED_TFT_TURBO": "Xúc Xắc Siêu Tốc",
    "NORMAL_TFT": "Đấu Thường",
}

_QUEUE_ID_LABELS: dict[int, str] = {
    1100: "Xếp hạng",
    1160: "Cặp Đôi",
    1130: "Siêu Tốc",
    1090: "Đấu Thường",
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
_SEARCH_CACHE: dict[tuple[str, str], tuple[float, list[PlayerSearchCandidate]]] = {}


class PlayerNotFoundError(LookupError):
    """Raised when a player name or Riot#ID is not found across player profile sources."""


class PlayerLookupUnavailableError(RuntimeError):
    """Raised when all upstream player sources fail due to network/anti-bot errors."""


def _profile_icon_url(icon_id: int | None) -> str:
    cid = int(icon_id) if icon_id and int(icon_id) > 0 else 29
    return f"https://cdn.metatft.com/file/metatft/profileicons/profileicon{cid}.png"


def _rank_icon_url(tier: str | None) -> str:
    t = str(tier or "").strip().lower()
    if t in {"iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "master", "grandmaster", "challenger"}:
        return f"https://cdn.metatft.com/file/metatft/ranks/{t}.png"
    return ""


def _format_tft_round(raw_round: int | float | None) -> str:
    """Convert raw TFT round integer (e.g. 32) into Stage-Round label (e.g. '5-7')."""
    if not raw_round:
        return ""
    r = max(1, int(round(float(raw_round))))
    if r <= 4:
        return f"1-{r}"
    adj = r - 5
    stage = 2 + (adj // 7)
    sub = (adj % 7) + 1
    return f"{stage}-{sub}"


def _score_to_grade(score: float) -> str:
    if score >= 92.0:
        return "S++"
    if score >= 85.0:
        return "S+"
    if score >= 77.0:
        return "S"
    if score >= 66.0:
        return "A"
    if score >= 53.0:
        return "B"
    if score >= 40.0:
        return "C"
    return "D"


def _queue_id_from_name(queue_name: str, fallback: int = 1100) -> int:
    low = (queue_name or "").lower()
    if "đôi" in low or "double" in low:
        return 1160
    if "siêu tốc" in low or "turbo" in low or "hyper" in low:
        return 1130
    if "thường" in low or "normal" in low:
        return 1090
    if "xếp hạng" in low or "ranked" in low:
        return 1100
    return fallback


def _normalize_riot_id_text(raw: str | None) -> str:
    """Normalize a Riot ID or game name string to canonical Unicode NFC."""
    return unicodedata.normalize("NFC", str(raw or "")).strip()


def parse_riot_id(raw: str) -> tuple[str, str]:
    """Validate and split a player query (`GameName` or `GameName#TagLine`).

    Tag is optional: when omitted, returns `(name, "")` so callers can resolve
    matching accounts automatically without requiring `#Tag`.
    """
    cleaned = _normalize_riot_id_text(raw)
    if not cleaned:
        raise ValueError("Hãy nhập tên người chơi hoặc Riot ID (ví dụ: Iplay2134 hoặc baokho#2811).")
    if "#" not in cleaned:
        if not (1 <= len(cleaned) <= 32):
            raise ValueError("Tên người chơi phải dài từ 1 đến 32 ký tự.")
        return cleaned, ""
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


async def _search_candidates_with_client(
    client: PoliteHttpClient,
    query: str,
    region: str = "vn",
    limit: int = 8,
) -> list[PlayerSearchCandidate]:
    """Query public player search index by player name (without requiring #Tag)."""
    q = (query or "").strip()
    if not q:
        return []
    norm_reg = normalize_region(region)
    cache_key = (norm_reg, q.lower())
    cached = _SEARCH_CACHE.get(cache_key)
    if cached and (time.monotonic() - cached[0]) < 120.0:
        return cached[1][:limit]

    url = f"https://api.metatft.com/public/search/{quote(q, safe='')}"
    try:
        payload = await client.get_json(url)
    except Exception as exc:
        log.info("player name search error", extra={"query": q, "error": str(exc)})
        return []

    rows = payload.get("data") if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        return []

    q_low = q.lower()
    q_base = q_low.split("#", 1)[0].strip()
    parsed_items: list[tuple[tuple[int, int, int, int, int], PlayerSearchCandidate]] = []
    seen_keys: set[tuple[str, str]] = set()

    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_riot_id = str(row.get("riot_id") or "").strip()
        if "#" not in raw_riot_id:
            continue
        g_name, g_tag = raw_riot_id.split("#", 1)
        g_name = g_name.strip()
        g_tag = g_tag.strip()
        if not g_name or not g_tag:
            continue
        raw_reg = str(row.get("region") or "").strip().lower()
        if raw_reg not in REGION_MAP:
            continue
        cand_reg = REGION_MAP[raw_reg][0]
        dedup = (cand_reg, f"{g_name.lower()}#{g_tag.lower()}")
        if dedup in seen_keys:
            continue
        seen_keys.add(dedup)

        icon_id = int(row.get("profile_icon_id") or 29)
        games = int(row.get("rating_num_played") or 0)
        rating_num = int(row.get("rating_numeric") or 0)
        cand = PlayerSearchCandidate(
            riot_id=f"{g_name}#{g_tag}",
            game_name=g_name,
            tag_line=g_tag,
            region=cand_reg,
            profile_icon_id=icon_id,
            profile_icon_url=_profile_icon_url(icon_id),
            summoner_level=int(row.get("summoner_level") or 1),
            rating=str(row.get("rating") or ""),
            rating_numeric=rating_num,
            games=games,
        )

        exact_name = 0 if g_name.lower() == q_base else 1
        same_reg = 0 if (norm_reg == "auto" or cand_reg == norm_reg) else 1
        prefix_name = 0 if g_name.lower().startswith(q_base) else 1
        rank_key = (
            0 if (exact_name == 0 and same_reg == 0) else 1,
            exact_name,
            same_reg,
            prefix_name,
            -games,
            -rating_num,
        )
        parsed_items.append((rank_key, cand))

    parsed_items.sort(key=lambda pair: pair[0])
    out = [cand for _, cand in parsed_items]
    _SEARCH_CACHE[cache_key] = (time.monotonic(), out)
    return out[:limit]


async def search_players_by_name(
    query: str,
    region: str = "vn",
    *,
    limit: int = 8,
    settings: Settings | None = None,
) -> list[PlayerSearchCandidate]:
    """Search TFT accounts by player name without requiring #Tag."""
    cfg = settings or get_settings()
    async with PoliteHttpClient(
        user_agent=cfg.user_agent,
        min_interval=min(0.3, cfg.rate_limit_seconds),
        timeout=min(8.0, cfg.source_timeout_seconds),
        max_retries=1,
    ) as client:
        return await _search_candidates_with_client(client, query, region=region, limit=limit)


async def _resolve_tag_via_tactics_tools(
    client: PoliteHttpClient,
    name: str,
    region_code: str,
) -> tuple[str, str] | None:
    """Fallback tag resolver for name-only lookup when search index hasn't cached the player yet."""
    url = f"https://tactics.tools/player/{quote(region_code, safe='')}/{quote(name, safe='')}"
    try:
        html = await client.get_text(url)
    except Exception:
        return None
    m = _NEXT_DATA_RE.search(html)
    if not m:
        return None
    try:
        nd = json.loads(m.group(1))
        pinfo = ((nd.get("props") or {}).get("pageProps") or {}).get("initialData") or {}
        pi = pinfo.get("playerInfo") or {}
        r_name = str(pi.get("name") or "").strip()
        r_tag = str(pi.get("tag") or "").strip()
        if r_name and r_tag:
            return r_name, r_tag
    except Exception:
        return None
    return None


def _is_rsc_pointer(val: Any) -> bool:
    """Return True when a value is a Next.js / React Flight RSC pointer or sentinel (e.g. '$47:1:props:...')."""
    if not isinstance(val, str):
        return False
    s = val.strip()
    if len(s) < 2 or s[0] != "$" or s[1] == "$":
        return False
    return ":" in s or bool(_RSC_SPECIAL_RE.match(s))


def _clean_item_key(raw: Any) -> str | None:
    """Extract a valid item key string, rejecting empty values and unresolved RSC pointer strings."""
    if isinstance(raw, dict):
        val = raw.get("key") or raw.get("id") or raw.get("apiName")
        if not isinstance(val, str):
            return None
        s = val.strip()
    elif isinstance(raw, str):
        s = raw.strip()
    else:
        return None
    if not s or _is_rsc_pointer(s):
        return None
    return s


def _resolve_rsc_ref(
    ref: str,
    rsc_rows: dict[str, Any],
    *,
    max_depth: int = 8,
) -> Any:
    """Follow a Next.js Flight RSC pointer (e.g. '$47:1:props:data:matches:...') across parsed stream rows."""
    cur: Any = ref
    visited_refs: set[str] = set()
    for _ in range(max_depth):
        if not isinstance(cur, str):
            return cur
        m = _RSC_REF_RE.match(cur)
        if not m:
            return cur
        if cur in visited_refs:
            return _RSC_UNRESOLVED
        visited_refs.add(cur)
        root_id = m.group(1)
        path = m.group(2)
        if root_id not in rsc_rows:
            return _RSC_UNRESOLVED
        node: Any = rsc_rows[root_id]
        if path:
            for seg in path.split(":"):
                if isinstance(node, list):
                    # React element tuple: ["$", type, key, props]
                    if len(node) >= 4 and node[0] == "$" and seg in ("type", "key", "props"):
                        node = node[{"type": 1, "key": 2, "props": 3}[seg]]
                    elif seg.isdigit():
                        idx = int(seg)
                        if 0 <= idx < len(node):
                            node = node[idx]
                        else:
                            return _RSC_UNRESOLVED
                    else:
                        return _RSC_UNRESOLVED
                elif isinstance(node, dict) and seg in node:
                    node = node[seg]
                else:
                    return _RSC_UNRESOLVED
        cur = node
    return _RSC_UNRESOLVED if _is_rsc_pointer(cur) else cur


def _dereference_rsc_tree(root: Any, rsc_rows: dict[str, Any]) -> Any:
    """Resolve RSC pointer strings throughout an extracted OP.GG data tree with cycle protection."""
    obj_memo: dict[int, Any] = {}
    ref_memo: dict[str, Any] = {}
    active_objs: set[int] = set()
    active_refs: set[str] = set()

    def _walk(node: Any, depth: int = 0) -> Any:
        if depth > 24:
            return None if _is_rsc_pointer(node) else node
        if isinstance(node, str):
            if node.startswith("$$"):
                return node[1:]
            if not _is_rsc_pointer(node):
                return node
            if node in ref_memo:
                return ref_memo[node]
            if node in active_refs:
                return None
            active_refs.add(node)
            try:
                target = _resolve_rsc_ref(node, rsc_rows)
                if target is _RSC_UNRESOLVED:
                    ref_memo[node] = None
                    return None
                resolved = _walk(target, depth + 1)
                ref_memo[node] = resolved
                return resolved
            finally:
                active_refs.discard(node)
        if isinstance(node, dict):
            oid = id(node)
            if oid in obj_memo:
                return obj_memo[oid]
            if oid in active_objs:
                return {}
            active_objs.add(oid)
            try:
                out_dict = {k: _walk(v, depth + 1) for k, v in node.items()}
                obj_memo[oid] = out_dict
                return out_dict
            finally:
                active_objs.discard(oid)
        if isinstance(node, list):
            oid = id(node)
            if oid in obj_memo:
                return obj_memo[oid]
            if oid in active_objs:
                return []
            active_objs.add(oid)
            try:
                out_list = [_walk(item, depth + 1) for item in node]
                obj_memo[oid] = out_list
                return out_list
            finally:
                active_objs.discard(oid)
        return node

    return _walk(root, 0)


def _extract_opgg_summoner_data(html: str) -> dict[str, Any] | None:
    """Decode OP.GG Next.js RSC stream, resolve Flight references, and extract the summoner `data` object."""
    chunks: list[str] = []
    for match in _NEXT_F_PUSH_RE.finditer(html):
        try:
            chunks.append(json.loads(f'"{match.group(1)}"'))
        except json.JSONDecodeError:
            continue
    stream = "".join(chunks)
    rsc_rows: dict[str, Any] = {}
    candidate_rids: list[str] = []
    for line in stream.splitlines():
        if ":" not in line:
            continue
        rid, payload_raw = line.split(":", 1)
        rid = rid.strip()
        if not rid:
            continue
        try:
            parsed = json.loads(payload_raw)
        except json.JSONDecodeError:
            continue
        rsc_rows[rid] = parsed
        if '"puuid"' in line and '"profile"' in line:
            candidate_rids.append(rid)

    for rid in candidate_rids:
        data = _find_profile_dict(rsc_rows[rid])
        if data is not None:
            resolved = _dereference_rsc_tree(data, rsc_rows)
            if isinstance(resolved, dict):
                return resolved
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
        r"(?:\s+(IV|III|II|I)(?=\s|$))?(?:\s+(-?\d+)\s*LP)?",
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
    puuid = ""
    game_name = name
    tag_line = tag
    summoner_level = 1
    profile_icon_id = 29
    updated_at = _utc_iso_now()
    previous_seasons: list[dict[str, str]] = []

    if opgg_data:
        sources_used.append("opgg")
        prof = opgg_data.get("profile") or {}
        if prof.get("puuid"):
            puuid = str(prof["puuid"]).strip()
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
        if summoner.get("puuid"):
            puuid = str(summoner["puuid"]).strip()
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
            if tier_mt and (not entry["tier"] or mt_total >= entry["games"]):
                entry["tier"] = tier_mt
                entry["division"] = div_mt
                entry["lp"] = lp_mt
            if len(mt_placements) == 8 and sum(mt_placements) > 0:
                total_g = sum(int(x) for x in mt_placements)
                wins = int(mt_placements[0])
                top4s = sum(int(x) for x in mt_placements[:4])
                avg_p = sum((idx + 1) * int(cnt) for idx, cnt in enumerate(mt_placements)) / total_g
                if total_g >= entry["games"]:
                    entry["games"] = total_g
                    entry["win_count"] = wins
                    entry["top4_count"] = top4s
                    entry["win_rate"] = round(wins / total_g * 100.0, 1)
                    entry["top4_rate"] = round(top4s / total_g * 100.0, 1)
                    entry["avg_placement"] = round(avg_p, 2)
                if total_g >= int(season_summary.get("games") or 0):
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
                u_key = str(u.get("key") or "").strip()
                if not u_key or _is_rsc_pointer(u_key):
                    continue
                u_name = str(u.get("name") or "").strip()
                if _is_rsc_pointer(u_name):
                    u_name = ""
                item_keys = []
                for it in u.get("items") or []:
                    clean_it = _clean_item_key(it)
                    if clean_it:
                        item_keys.append(clean_it)
                star = int(u.get("observedStar") or u.get("star") or 1)
                units_parsed.append(
                    {
                        "key": u_key,
                        "name": u_name,
                        "cost": int(u.get("cost") or 1),
                        "star": max(1, min(3, star)),
                        "items": item_keys,
                    }
                )
            traits_parsed = [
                {
                    "key": str(tr.get("key") or "").strip(),
                    "name": "" if _is_rsc_pointer(tr.get("name")) else str(tr.get("name") or "").strip(),
                    "count": int(tr.get("count") or 0),
                    "style": int(tr.get("style") or 0),
                }
                for tr in m.get("traits") or []
                if isinstance(tr, dict)
                and int(tr.get("count") or 0) > 0
                and not _is_rsc_pointer(tr.get("key"))
            ]
            q_name = str(m.get("queueName") or "Xếp hạng")
            q_id = int(m.get("queueId") or _queue_id_from_name(q_name, 1100))
            matches_by_id[mid] = {
                "id": mid,
                "played_at": _timestamp_to_iso(m.get("playedAt") or m.get("startedAt")),
                "placement": int(m.get("placement") or 8),
                "level": int(m.get("level") or 7),
                "last_round": int(m.get("lastRound") or 0),
                "gold_left": int(m.get("goldLeft") or 0),
                "damage_dealt": int(m.get("damage") or 0),
                "players_eliminated": int(m.get("playersEliminated") or 0),
                "duration_seconds": int(round(float(m.get("durationSeconds") or 0))),
                "queue_id": q_id,
                "queue_name": _QUEUE_ID_LABELS.get(q_id, q_name),
                "patch": str(m.get("version") or ""),
                "player_rating": "",
                "player_rating_numeric": None,
                "lobby_avg_rating": "",
                "match_data_shard": "",
                "units": units_parsed,
                "traits": traits_parsed,
                "augments": [
                    str(a).strip()
                    for a in (m.get("augments") or [])
                    if isinstance(a, str) and a.strip() and not _is_rsc_pointer(a)
                ],
            }

    server_rank_num: int | None = None
    server_total_num: int | None = None
    rating_history_raw: list[dict[str, Any]] = []

    if metatft_data:
        sr_obj = metatft_data.get("server_rank")
        if isinstance(sr_obj, dict):
            if sr_obj.get("rank"):
                server_rank_num = int(sr_obj["rank"])
            if sr_obj.get("total"):
                server_total_num = int(sr_obj["total"])

        for rc in metatft_data.get("ranked_rating_changes") or []:
            if not isinstance(rc, dict):
                continue
            if rc.get("tft_set_name") not in ("TFTSet19", None):
                continue
            r_num = rc.get("rating_numeric")
            if r_num is None:
                continue
            rating_history_raw.append(
                {
                    "timestamp": _timestamp_to_iso(rc.get("created_timestamp")),
                    "num_games": int(rc.get("num_games") or 0),
                    "rating_text": str(rc.get("rating_text") or ""),
                    "rating_numeric": int(r_num),
                    "queue_id": int(rc.get("queue_id") or 1100),
                }
            )
        rating_history_raw.sort(key=lambda pt: (pt["num_games"], pt["timestamp"]))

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
                    "key": str(u.get("character_id") or "").strip(),
                    "name": "",
                    "cost": 1,
                    "star": max(1, min(3, int(u.get("tier") or 1))),
                    "items": [
                        clean_it
                        for x in (u.get("itemNames") or [])
                        if (clean_it := _clean_item_key(x))
                    ],
                }
                for u in summary.get("units") or []
                if isinstance(u, dict) and u.get("character_id")
            ]
            mt_traits = []
            for tr in summary.get("traits") or []:
                if isinstance(tr, str) and tr and not _is_rsc_pointer(tr):
                    tier_m = _TRAILING_TIER_RE.search(tr)
                    base_tid = _TRAILING_TIER_RE.sub("", tr)
                    style = int(tier_m.group(1)) if tier_m else 1
                    mt_traits.append({"key": base_tid, "name": base_tid, "count": style, "style": style})

            mt_augs = [
                str(a).strip()
                for a in (summary.get("augments") or [])
                if isinstance(a, str) and a.strip() and not _is_rsc_pointer(a)
            ]
            q_id = int(m.get("queue_id") or 1100)
            p_rating = str(summary.get("player_rating") or "")
            p_rating_num = (
                int(summary["player_rating_numeric"])
                if summary.get("player_rating_numeric") is not None
                else None
            )
            raw_m_url = str(m.get("match_data_url") or "").strip()
            shard_m = _VALID_MATCH_DATA_URL_RE.match(raw_m_url)
            safe_shard = shard_m.group(1) if shard_m else ""
            lobby_avg = _localize_rating_text(str(m.get("avg_rating") or ""))
            mt_elims = int(summary.get("players_eliminated") or 0)
            if mid in matches_by_id:
                existing = matches_by_id[mid]
                existing["queue_id"] = q_id
                existing["queue_name"] = _QUEUE_ID_LABELS.get(q_id, existing["queue_name"])
                if p_rating:
                    existing["player_rating"] = p_rating
                if p_rating_num is not None:
                    existing["player_rating_numeric"] = p_rating_num
                if lobby_avg:
                    existing["lobby_avg_rating"] = lobby_avg
                if safe_shard:
                    existing["match_data_shard"] = safe_shard
                if mt_elims > existing.get("players_eliminated", 0):
                    existing["players_eliminated"] = mt_elims
                if mt_units:
                    if not existing["units"]:
                        existing["units"] = mt_units
                    else:
                        # MetaTFT reliably gives exact unit star tiers (1..3) and clean Riot itemNames
                        mt_by_key: dict[str, list[dict[str, Any]]] = {}
                        for mu in mt_units:
                            mt_by_key.setdefault(mu["key"].lower(), []).append(mu)
                        for eu in existing["units"]:
                            bucket = mt_by_key.get(str(eu.get("key") or "").lower())
                            if bucket:
                                if len(bucket) > 1:
                                    eu_item_cnt = len(eu.get("items") or [])
                                    eu_star = int(eu.get("star") or 1)
                                    best_idx = min(
                                        range(len(bucket)),
                                        key=lambda idx: (
                                            abs(len(bucket[idx]["items"]) - eu_item_cnt),
                                            abs(bucket[idx]["star"] - eu_star),
                                        ),
                                    )
                                    mu = bucket.pop(best_idx)
                                else:
                                    mu = bucket.pop(0)
                                eu["star"] = mu["star"]
                                if mu["items"]:
                                    eu["items"] = list(mu["items"])
                                else:
                                    eu["items"] = [
                                        clean_it
                                        for raw_it in (eu.get("items") or [])
                                        if (clean_it := _clean_item_key(raw_it))
                                    ]
                            else:
                                eu["items"] = [
                                    clean_it
                                    for raw_it in (eu.get("items") or [])
                                    if (clean_it := _clean_item_key(raw_it))
                                ]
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
                    "players_eliminated": mt_elims,
                    "duration_seconds": int(round(float(m.get("game_duration") or summary.get("time_eliminated") or 0))),
                    "queue_id": q_id,
                    "queue_name": _QUEUE_ID_LABELS.get(q_id, "Xếp hạng"),
                    "patch": str(m.get("patch") or ""),
                    "player_rating": p_rating,
                    "player_rating_numeric": p_rating_num,
                    "lobby_avg_rating": lobby_avg,
                    "match_data_shard": safe_shard,
                    "units": mt_units,
                    "traits": mt_traits,
                    "augments": mt_augs,
                }

    sorted_matches = sorted(matches_by_id.values(), key=lambda x: x["played_at"], reverse=True)[:50]

    # Attach approximate match placement to rating_history points by chronological alignment
    ranked_matches_asc = [m for m in reversed(sorted_matches) if m.get("queue_id") == 1100]
    if rating_history_raw and ranked_matches_asc:
        offset = max(0, len(rating_history_raw) - len(ranked_matches_asc))
        for idx_m, rm in enumerate(ranked_matches_asc):
            pt_idx = offset + idx_m
            if 0 <= pt_idx < len(rating_history_raw):
                rating_history_raw[pt_idx]["placement"] = rm["placement"]

    return {
        "puuid": puuid,
        "riot_id": f"{game_name}#{tag_line}",
        "game_name": game_name,
        "tag_line": tag_line,
        "region": region_code,
        "summoner_level": summoner_level,
        "profile_icon_id": profile_icon_id,
        "server_rank": server_rank_num,
        "server_total": server_total_num,
        "rating_history": rating_history_raw[-50:],
        "updated_at": updated_at,
        "sources_used": sources_used,
        "ranks": list(ranks_by_queue.values()),
        "previous_seasons": previous_seasons[:4],
        "season_summary": season_summary,
        "matches": sorted_matches,
        "search_alternatives": [],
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
    """Fetch and cache player profile & Set 19 match history (with or without #Tag)."""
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
    search_alts: list[dict[str, Any]] = []

    async with PoliteHttpClient(
        user_agent=cfg.user_agent,
        min_interval=min(0.6, cfg.rate_limit_seconds),
        timeout=cfg.source_timeout_seconds,
        max_retries=2,
    ) as client:
        # When user omits #Tag, resolve real Name#Tag automatically via search index + fallback resolvers
        if not tag:
            candidates = [
                c
                for c in await _search_candidates_with_client(client, name, region=norm_reg, limit=8)
                if str(c.region or "").strip().lower() in REGION_MAP
            ]
            if candidates:
                primary = candidates[0]
                search_alts = [
                    c.model_dump()
                    for c in candidates[1:7]
                    if str(c.region or "").strip().lower() in REGION_MAP
                ]
                resolved_reg = REGION_MAP[primary.region.strip().lower()][0]
                bundle, errs = await _fetch_for_single_region(
                    client, primary.game_name, primary.tag_line, resolved_reg, refresh
                )
                all_errors.extend(errs)
                if bundle is not None:
                    bundle["search_alternatives"] = search_alts
                    _PLAYER_CACHE[cache_key] = (time.monotonic(), bundle)
                    _PLAYER_CACHE[(resolved_reg, primary.game_name.lower(), primary.tag_line.lower())] = (
                        time.monotonic(),
                        bundle,
                    )
                    return bundle

            # Secondary fallback: tactics.tools name resolver & common default regional tags
            for reg_code in regions_to_probe[:3]:
                tt_hit = await _resolve_tag_via_tactics_tools(client, name, reg_code)
                if tt_hit:
                    r_name, r_tag = tt_hit
                    bundle, errs = await _fetch_for_single_region(client, r_name, r_tag, reg_code, refresh)
                    all_errors.extend(errs)
                    if bundle is not None:
                        bundle["search_alternatives"] = search_alts
                        _PLAYER_CACHE[cache_key] = (time.monotonic(), bundle)
                        return bundle
                for def_tag in _DEFAULT_TAGS_BY_REGION.get(reg_code, ()):
                    bundle, errs = await _fetch_for_single_region(client, name, def_tag, reg_code, refresh)
                    all_errors.extend(errs)
                    if bundle is not None:
                        bundle["search_alternatives"] = search_alts
                        _PLAYER_CACHE[cache_key] = (time.monotonic(), bundle)
                        return bundle

            raise PlayerNotFoundError(
                f"Không tìm thấy tài khoản '{name}' ở khu vực '{norm_reg.upper()}'. "
                f"Hãy thử chọn khu vực 'Tự động' hoặc thêm #Tag (vd: {name}#VN2)."
            )

        for reg_code in regions_to_probe:
            bundle, errs = await _fetch_for_single_region(client, name, tag, reg_code, refresh)
            all_errors.extend(errs)
            if bundle is not None:
                _PLAYER_CACHE[cache_key] = (time.monotonic(), bundle)
                return bundle

    if all_errors and len(all_errors) >= 2 * len(regions_to_probe):
        raise PlayerLookupUnavailableError(
            f"Không thể kết nối tới máy chủ tra cứu cho {name}#{tag}: {all_errors[0]}"
        )
    raise PlayerNotFoundError(
        f"Không tìm thấy tài khoản '{name}#{tag}' ở khu vực '{norm_reg.upper()}'."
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
    kb_context: str = "",
    player_context: dict[str, Any] | None = None,
) -> str | None:
    """Generate a unique Vietnamese AI coaching overview via Gemini API (graceful timeout)."""
    patch_label = f" Patch {patch}" if patch else ""
    kb_block = f"\nNgữ cảnh Mùa 19: {kb_context}" if kb_context else ""
    p_ctx_block = (
        f"\nDữ liệu riêng của người chơi: {json.dumps(player_context, ensure_ascii=False)}"
        if player_context
        else ""
    )
    prompt = (
        f"Bạn là huấn luyện viên TFT Set 19{patch_label}. Hãy viết một đoạn tổng quan ĐỘC BẢN (2-3 câu ngắn, tự nhiên, "
        f"tiếng Việt) chỉ dành riêng cho người chơi này dựa đúng trên lịch sử đấu & lối chơi thật (TUYỆT ĐỐI không dùng mẫu chung, "
        f"không bịa số, nêu tên bài tủ/chủ lực/phong độ gần đây nếu có):\n"
        f"Tài khoản: {riot_id}\nPhong cách: {playstyle_tag}\n"
        f"Số liệu: {json.dumps(stats_summary, ensure_ascii=False)}"
        f"{p_ctx_block}"
        f"\nNhận định gốc: {base_summary}\n"
        f"Điểm cần chú ý: {'; '.join(t.title + ': ' + t.metric for t in tips[:3])}"
        f"{kb_block}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.45, "maxOutputTokens": 240},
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


def _build_player_ai_overview(
    *,
    riot_id: str,
    total_games: int,
    avg_place: float,
    top4_rate: float,
    win_rate: float,
    bot2_rate: float,
    avg_level: float,
    avg_team_cost: float,
    avg_star_level: float,
    avg_eliminated_round: str,
    avg_bis: float,
    contested_rate: float,
    distinct_comps: int,
    top_comps_detail: list[dict[str, Any]],
    top_carry_name: str = "",
    top_carry_games: int = 0,
    top_carry_avg: float = 0.0,
    top_trait_names: list[str] | None = None,
    recent_placements: list[int] | None = None,
    anti_heal_pct: int | None = None,
    playstyle_tag: str = "",
) -> dict[str, Any]:
    """Synthesize a unique, match-grounded Vietnamese AI overview for one player (no boilerplate)."""
    if total_games <= 0:
        return {
            "headline": f"Hồ sơ mới · {riot_id}",
            "narrative": (
                f"{riot_id} chưa có trận Mùa 19 nào để phân tích. "
                "Sau 3–5 trận đầu, AI sẽ tổng hợp phong độ, bài tủ và điểm yếu riêng của bạn."
            ),
            "focus_area": "Chơi vài trận xếp hạng để AI tạo hồ sơ cá nhân hóa.",
            "signature_tags": ["Chưa có dữ liệu Mùa 19"],
            "source": "ai_synth",
        }

    # Tempo / identity fingerprint
    if avg_level <= 7.5 and avg_star_level >= 2.2:
        tempo_label = "Reroll 3★"
    elif avg_level >= 8.45:
        tempo_label = "Fast 9 Cap Board"
    else:
        tempo_label = "Fast 8 Ổn Định"

    recent = [p for p in (recent_placements or []) if isinstance(p, int)][:5]
    recent_avg = (sum(recent) / len(recent)) if recent else avg_place
    form_delta = avg_place - recent_avg  # positive means improving recently

    if len(recent) >= 3 and form_delta >= 0.45:
        form_txt = f"5 trận gần đây đang vào tay (TB {recent_avg:.2f}, tốt hơn TB mùa {form_delta:.2f} bậc)"
    elif len(recent) >= 3 and form_delta <= -0.45:
        form_txt = f"5 trận gần nhất hơi tụt nhịp (TB {recent_avg:.2f}, chậm hơn TB mùa {abs(form_delta):.2f} bậc)"
    elif len(recent) >= 3:
        form_txt = f"phong độ 5 trận gần đây giữ ổn định quanh {recent_avg:.2f}"
    else:
        form_txt = f"Hạng TB {avg_place:.2f} sau {total_games} trận"

    # Best/most-played comp & carry anchors
    comp_anchor = ""
    if top_comps_detail:
        c0 = top_comps_detail[0]
        comp_anchor = f"{c0['name']} ({c0['games']} trận, TB {c0['avg_placement']:.2f})"
        if len(top_comps_detail) >= 2:
            c1 = top_comps_detail[1]
            comp_anchor += f" và {c1['name']} ({c1['games']} trận, TB {c1['avg_placement']:.2f})"

    traits_clean = [t for t in (top_trait_names or []) if t][:2]
    carry_clause = (
        f"Chủ lực ruột là {top_carry_name} ({top_carry_games} trận, TB {top_carry_avg:.2f})"
        if top_carry_name and top_carry_games >= 2
        else ""
    )

    sentences: list[str] = [
        f"{riot_id} thiên về lối đánh {tempo_label} (Lv.{avg_level:.1f} · đội ~{avg_team_cost:.0f}g · dừng TB {avg_eliminated_round}) với {form_txt}."
    ]
    if comp_anchor:
        sentences.append(f"Trục bài chủ lực: {comp_anchor}.")
    elif traits_clean:
        sentences.append(f"Tộc/hệ xuất hiện nhiều nhất: {' & '.join(traits_clean)} ({distinct_comps} khung bài khác nhau).")

    if carry_clause:
        sentences.append(f"{carry_clause} · Top 4 {top4_rate:.1f}% / Top 1 {win_rate:.1f}%.")
    else:
        sentences.append(f"Hiệu suất hiện tại: Top 4 {top4_rate:.1f}% · Top 1 {win_rate:.1f}% · Out-top (7–8) {bot2_rate:.1f}%.")

    # Dynamically pick the single sharpest gap as focus_area
    gaps: list[tuple[float, str]] = []
    if top4_rate >= 50.0 and win_rate < 12.0:
        gaps.append((90.0 - win_rate, f"Giữ Top 4 ổn ({top4_rate:.1f}%) nhưng khó chốt #1 ({win_rate:.1f}%): sau khi ổn khung Lv.8, giữ vàng lên Lv.9 kẹp tướng 5 vàng."))
    if bot2_rate >= 22.0:
        gaps.append((bot2_rate * 2.5, f"Tỷ lệ Top 7–8 còn cao ({bot2_rate:.1f}%): roll nhẹ ở 3-2 hoặc 4-1 để khóa cặp Tank 2★ trước khi tích tiền."))
    if contested_rate >= 55.0:
        gaps.append((contested_rate, f"Độ tranh bài cao ({contested_rate:.0f}%): scout vòng 3-5 để xoay sang biến thể ít bị tranh."))
    if avg_bis > 0 and avg_bis < 48.0:
        gaps.append((85.0 - avg_bis, f"Độ khớp đồ chuẩn (BIS) mới {avg_bis:.0f}%: ưu tiên định hướng chủ lực trước khi ghép món thứ 2."))
    if anti_heal_pct is not None and anti_heal_pct < 40 and total_games >= 4:
        gaps.append((70.0 - anti_heal_pct, f"Giảm hồi máu mới {anti_heal_pct}% số trận: ghép sớm Quỷ Thư / Bùa Đỏ / Áo Choàng Lửa để đè meta Tank hồi phục."))
    if not gaps:
        focus_area = f"Đang cân bằng tốt — tiếp tục duy trì {distinct_comps} khung bài tủ và tối ưu nâng cấp lên Lv.9 khi máu khỏe."
    else:
        gaps.sort(key=lambda x: -x[0])
        focus_area = gaps[0][1]

    sig_tags = [tempo_label]
    if traits_clean:
        sig_tags.append(traits_clean[0])
    if top_carry_name:
        sig_tags.append(f"Carry: {top_carry_name}")
    if len(recent) >= 3:
        sig_tags.append(f"Gần đây: {recent_avg:.2f}")

    headline = playstyle_tag or (f"{tempo_label} · {traits_clean[0]}" if traits_clean else tempo_label)
    return {
        "headline": headline,
        "narrative": " ".join(sentences),
        "focus_area": focus_area,
        "signature_tags": sig_tags[:4],
        "source": "ai_synth",
    }


def _build_flex_pivot_branches(
    comps: list[Comp],
    catalog: StaticCatalog,
    *,
    comp_freq: Counter[str] | None = None,
    comp_perf: dict[str, list[int]] | None = None,
    champ_perf: dict[str, list[int]] | None = None,
    trait_freq: Counter[str] | None = None,
) -> list[dict[str, Any]]:
    """Build 3 personalized Flex Decision Branches (AP, AD, Emblem) from the player's own matches."""
    sorted_comps = sorted(comps, key=lambda c: (0 if c.tier in {"S+", "S"} else 1, c.avg_placement))
    c_freq = comp_freq or Counter()
    c_perf = comp_perf or {}
    ch_perf = champ_perf or {}
    top_traits = {tid for tid, _ in (trait_freq or Counter()).most_common(4)}
    top_trait_id = (trait_freq.most_common(1)[0][0] if trait_freq else "")

    def _role_matches(comp: Comp, mode: str) -> bool:
        core_roles = [
            (catalog.champions[cid].role or "").lower()
            for cid in comp.core_items
            if cid in catalog.champions
        ]
        if mode == "ap":
            return any("magic" in r or "caster" in r for r in core_roles)
        if mode == "ad":
            return any("attack" in r or "marksman" in r or "fighter" in r for r in core_roles)
        return True

    def _score_comp(comp: Comp, mode: str) -> float:
        if mode != "emblem" and not _role_matches(comp, mode):
            return -999.0
        pl = c_perf.get(comp.id, [])
        p_games = len(pl) or c_freq.get(comp.id, 0)
        p_avg = (sum(pl) / len(pl)) if pl else 0.0
        champ_overlap = sum(1 for cid in comp.champions if cid in ch_perf)
        trait_overlap = sum(1 for t in comp.traits if t.active_breakpoint is not None and t.id in top_traits)
        meta_score = (5.0 - float(comp.avg_placement or 4.5)) * 12.0
        player_bonus = (min(28.0, p_games * 7.0) + (4.5 - p_avg) * 14.0) if (pl and p_games > 0) else 0.0
        tier_bonus = 8.0 if comp.tier == "S+" else (5.0 if comp.tier == "S" else 0.0)
        return meta_score + player_bonus + champ_overlap * 4.0 + trait_overlap * 8.0 + tier_bonus

    def _pick(mode: str, exclude: set[str]) -> Comp | None:
        best: Comp | None = None
        best_score = -999.0
        for comp in sorted_comps:
            if comp.id in exclude:
                continue
            sc = _score_comp(comp, mode)
            if sc > best_score:
                best_score = sc
                best = comp
        return best or next((c for c in sorted_comps if c.id not in exclude), None)

    def _concise_line(comp: Comp | None, fallback: str) -> str:
        if not comp:
            return fallback
        pl = c_perf.get(comp.id, [])
        if pl:
            avg = sum(pl) / len(pl)
            return f"Bạn: {len(pl)} trận · Hạng TB {avg:.2f} (Meta {comp.avg_placement:.2f})."
        overlap = sum(1 for cid in comp.champions if cid in ch_perf)
        if overlap >= 2:
            return f"Khớp {overlap} tướng quen · Meta TB {comp.avg_placement:.2f}."
        return fallback

    def _comp_card_mini(comp: Comp) -> dict[str, Any]:
        top_units = []
        ordered = list(comp.core_items.keys()) + [c for c in comp.champions if c not in comp.core_items]
        for cid in ordered[:4]:
            ch = catalog.champions.get(cid)
            if ch:
                top_units.append(
                    {
                        "id": ch.id,
                        "name": ch.name,
                        "cost": ch.cost,
                        "icon_url": ch.icon_url,
                        "online_icon_url": ch.online_icon_url,
                    }
                )
        return {
            "id": comp.id,
            "name": comp.name,
            "tier": comp.tier,
            "avg_placement": comp.avg_placement,
            "units": top_units,
        }

    def _resolve_item_icons(item_refs: list[str]) -> list[dict[str, Any]]:
        out = []
        for ref in item_refs:
            it = catalog.resolve_item(ref)
            if it:
                out.append(
                    {
                        "id": it.id,
                        "name": it.name,
                        "icon_url": it.icon_url,
                        "online_icon_url": it.online_icon_url,
                    }
                )
        return out

    used: set[str] = set()
    ap_primary = _pick("ap", used)
    if ap_primary:
        used.add(ap_primary.id)
    ad_primary = _pick("ad", used)
    if ad_primary:
        used.add(ad_primary.id)
    emb_comp = _pick("emblem", used)

    branches: list[dict[str, Any]] = []
    if ap_primary:
        ap_mini = _comp_card_mini(ap_primary)
        branches.append(
            {
                "key": "ap",
                "title": "Hướng Phép (AP)",
                "trigger_label": "Nước Mắt / Gậy Quá Khổ",
                "opener_items": _resolve_item_icons(["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"]),
                "target_comp_id": ap_mini["id"],
                "target_comp_name": ap_mini["name"],
                "target_comp_tier": ap_mini["tier"],
                "target_units": ap_mini["units"],
                "how_to_pivot": _concise_line(ap_primary, "Slam Bùa Xanh / Quỷ Thư sớm, chốt ở Lv.8."),
                "route_link": "",
            }
        )
    if ad_primary:
        ad_mini = _comp_card_mini(ad_primary)
        branches.append(
            {
                "key": "ad",
                "title": "Hướng Vật Lý (AD)",
                "trigger_label": "Cung / Kiếm BF / Găng",
                "opener_items": _resolve_item_icons(["DA_GuinsoosRageblade", "DA_InfinityEdge", "DA_LastWhisper"]),
                "target_comp_id": ad_mini["id"],
                "target_comp_name": ad_mini["name"],
                "target_comp_tier": ad_mini["tier"],
                "target_units": ad_mini["units"],
                "how_to_pivot": _concise_line(ad_primary, "Slam Vô Cực / Cung Xanh sớm, chốt chủ lực AD trống."),
                "route_link": "",
            }
        )

    return branches


def _build_personalized_level_timeline(
    avg_level: float,
    avg_eliminated_round: str,
    avg_star_level: float,
    is_fresh: bool = False,
) -> list[dict[str, Any]]:
    """Return a concise 4-step level tempo tailored to the player's actual avg level & stars."""
    if is_fresh or avg_level <= 0:
        return [
            {"stage": "2-1", "target_lvl": 4, "note": "Giữ máu, ghép 1 đồ sớm"},
            {"stage": "3-2", "target_lvl": 6, "note": "Ổn định Tank 2★, tích 50g"},
            {"stage": "4-2", "target_lvl": 8, "note": "Roll Carry 4g 2★ + Tank"},
            {"stage": "5-1+", "target_lvl": 9, "note": "Kẹp 5g chốt mốc cuối"},
        ]
    if avg_level <= 7.5 and avg_star_level >= 2.2:
        return [
            {"stage": "2-1", "target_lvl": 4, "note": "Giữ lõi tướng Reroll, tích vàng"},
            {"stage": "3-2", "target_lvl": 6, "note": "Slow-roll trên 50g tìm chủ lực 3★"},
            {"stage": "4-2", "target_lvl": 7, "note": f"Hoàn tất 3★ (Cấp TB: {avg_level:.1f})"},
            {"stage": "5-1+", "target_lvl": 8, "note": f"Kẹp hệ cuối (Dừng TB: {avg_eliminated_round})"},
        ]
    if avg_level >= 8.4:
        return [
            {"stage": "2-1", "target_lvl": 4, "note": "Đánh chuỗi giữ vàng lên cấp nhanh"},
            {"stage": "3-2", "target_lvl": 6, "note": "Chỉ roll khi máu dưới 65"},
            {"stage": "4-2", "target_lvl": 8, "note": "Ổn định khung 2★ rồi giữ vàng"},
            {"stage": "5-1+", "target_lvl": 9, "note": f"Sở trường Lv.9 (TB: {avg_level:.1f} · {avg_eliminated_round})"},
        ]
    return [
        {"stage": "2-1", "target_lvl": 4, "note": "Ghép 1 đồ sớm giữ máu"},
        {"stage": "3-2", "target_lvl": 6, "note": "Kẹp Tank 2★, giữ 50 vàng"},
        {"stage": "4-2", "target_lvl": 8, "note": f"Chốt khung Lv.8 (TB: {avg_level:.1f})"},
        {"stage": "5-1+", "target_lvl": 9, "note": f"Lên Lv.9 nếu máu khỏe ({avg_eliminated_round})"},
    ]


def _extract_emblem_trait_counts(units: list[MatchUnit], catalog: StaticCatalog) -> Counter[str]:
    """Count emblem-granted traits from equipped items across a board's units."""
    counts: Counter[str] = Counter()
    for unit in units:
        for iid in unit.items:
            it = catalog.items.get(iid) or catalog.resolve_item(iid)
            if it is None:
                continue
            if it.category == "emblem" or "emblem" in it.id.lower() or "emblem" in (it.name_en or "").lower():
                tr = resolve_emblem_trait(it, catalog)
                if tr is not None:
                    counts[tr.id] += 1
    return counts


async def build_player_analysis(
    raw_bundle: dict[str, Any],
    comps: list[Comp],
    catalog: StaticCatalog,
    *,
    gemini_api_key: str | None = None,
) -> PlayerAnalysisResponse:
    """Resolve entities to authentic assets, run Tactics.tools-grade diagnosis, and build AI Coach playbook."""
    active_patch = catalog.patch or (comps[0].patch if comps and comps[0].patch else "") or "Set 19"
    ranks = [PlayerRankInfo(**r) for r in raw_bundle.get("ranks") or []]
    resolved_matches: list[PlayerMatch] = []

    comp_by_id = {c.id: c for c in comps}
    comp_freq: Counter[str] = Counter()
    comp_placements: dict[str, list[int]] = {}
    trait_freq: Counter[str] = Counter()
    champ_perf: dict[str, list[int]] = {}
    trait_perf: dict[str, list[int]] = {}
    trait_max_count: dict[str, int] = {}
    item_perf: dict[str, list[int]] = {}
    carry_perf: dict[str, list[int]] = {}
    carry_item_counts: dict[str, Counter[str]] = {}
    bis_scores: list[float] = []
    full_item_carry_games = 0
    contested_games = 0

    for rm in raw_bundle.get("matches") or []:
        units_out: list[MatchUnit] = []
        unit_ids: list[str] = []
        unit_items_by_id: dict[str, list[str]] = {}
        placement = int(rm["placement"])
        team_cost = 0
        star_sum = 0
        max_items_on_unit = 0

        for ru in rm.get("units") or []:
            champ = catalog.resolve_champion(str(ru.get("key") or "")) or (
                catalog.resolve_champion(str(ru.get("name") or "")) if ru.get("name") else None
            )
            cid = champ.id if champ else str(ru.get("key") or "unknown")
            cname = champ.name if champ else str(ru.get("name") or cid)
            ccost = champ.cost if champ else int(ru.get("cost") or 1)
            cicon = champ.icon_url if champ else ""
            conline = champ.online_icon_url if champ else ""
            star = max(1, min(3, int(ru.get("star") or 1)))
            mult = 1 if star == 1 else (3 if star == 2 else 9)
            team_cost += ccost * mult
            star_sum += star

            item_ids: list[str] = []
            item_names: list[str] = []
            item_icons: list[str] = []
            item_online_icons: list[str] = []
            for raw_item in ru.get("items") or []:
                clean_raw = _clean_item_key(raw_item)
                if not clean_raw:
                    continue
                it = catalog.resolve_item(clean_raw)
                if it is not None:
                    item_ids.append(it.id)
                    item_names.append(it.name)
                    item_icons.append(it.icon_url)
                    item_online_icons.append(it.online_icon_url)
                    item_perf.setdefault(it.id, []).append(placement)
                else:
                    item_ids.append(clean_raw)
                    item_names.append(clean_raw)
                    item_icons.append("")
                    item_online_icons.append("")

            if cid not in unit_ids:
                unit_ids.append(cid)
                champ_perf.setdefault(cid, []).append(placement)
            if item_ids:
                unit_items_by_id[cid] = item_ids
                max_items_on_unit = max(max_items_on_unit, len(item_ids))
                if len(item_ids) >= 2:
                    carry_perf.setdefault(cid, []).append(placement)
                    carry_counter = carry_item_counts.setdefault(cid, Counter())
                    for iid in item_ids:
                        carry_counter[iid] += 1

            units_out.append(
                MatchUnit(
                    id=cid,
                    name=cname,
                    cost=ccost,
                    star=star,
                    icon_url=cicon,
                    online_icon_url=conline,
                    items=item_ids,
                    item_names=item_names,
                    item_icons=item_icons,
                    item_online_icons=item_online_icons,
                )
            )

        if max_items_on_unit >= 3:
            full_item_carry_games += 1
        avg_star_match = round(star_sum / len(units_out), 2) if units_out else 1.0

        # Compute traits cleanly via StaticCatalog (including equipped emblems), falling back to raw match traits
        emblem_counts = _extract_emblem_trait_counts(units_out, catalog)
        computed_traits = (
            _compute_traits_with_emblems(unit_ids, emblem_counts, catalog)
            if emblem_counts
            else catalog.compute_traits(unit_ids)
        )
        traits_out: list[MatchTrait] = []
        if computed_traits:
            for tr in computed_traits:
                if tr.active_breakpoint is not None or len(traits_out) < 5:
                    style = (
                        3
                        if tr.active_breakpoint and tr.breakpoints and tr.active_breakpoint >= tr.breakpoints[-1]
                        else (2 if tr.active_breakpoint else 0)
                    )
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
                        trait_perf.setdefault(tr.id, []).append(placement)
                        trait_max_count[tr.id] = max(trait_max_count.get(tr.id, 0), tr.active_breakpoint)
        else:
            for rtr in rm.get("traits") or []:
                raw_tkey = str(rtr.get("key") or "").strip()
                raw_tname = str(rtr.get("name") or "").strip()
                if _is_rsc_pointer(raw_tkey) or _is_rsc_pointer(raw_tname):
                    continue
                t_obj = catalog.resolve_trait(raw_tkey) or catalog.resolve_trait(raw_tname)
                tid_out = t_obj.id if t_obj else raw_tkey
                cnt_out = int(rtr.get("count") or 1)
                traits_out.append(
                    MatchTrait(
                        id=tid_out,
                        name=t_obj.name if t_obj else raw_tname,
                        count=cnt_out,
                        style=int(rtr.get("style") or 1),
                        icon_url=t_obj.icon_url if t_obj else "",
                        online_icon_url=t_obj.online_icon_url if t_obj else "",
                    )
                )
                if tid_out:
                    trait_perf.setdefault(tid_out, []).append(placement)
                    trait_max_count[tid_out] = max(trait_max_count.get(tid_out, 0), cnt_out)

        matched_comp, bis_align = _match_game_to_comp(unit_ids, unit_items_by_id, comps, catalog)
        if matched_comp is not None:
            comp_freq[matched_comp.id] += 1
            comp_placements.setdefault(matched_comp.id, []).append(placement)
            if (matched_comp.pick_rate or 0.0) >= 0.45 or matched_comp.tier in ("S+", "S"):
                contested_games += 1
        if bis_align is not None:
            bis_scores.append(bis_align)

        augments_resolved: list[str] = []
        augment_ids_resolved: list[str] = []
        for raw_aug in rm.get("augments") or []:
            aug_str = str(raw_aug or "").strip()
            if not aug_str or _is_rsc_pointer(aug_str):
                continue
            aug_obj = catalog.resolve_augment_obj(aug_str) if hasattr(catalog, "resolve_augment_obj") else None
            if aug_obj is not None:
                augments_resolved.append(aug_obj.name)
                augment_ids_resolved.append(aug_obj.id)
            else:
                augments_resolved.append(catalog.resolve_augment(aug_str))
                augment_ids_resolved.append(aug_str)

        q_id = int(rm.get("queue_id") or _queue_id_from_name(str(rm.get("queue_name") or ""), 1100))
        q_name = str(rm.get("queue_name") or _QUEUE_ID_LABELS.get(q_id, "Xếp hạng"))
        last_rnd = int(rm.get("last_round") or 0)

        resolved_matches.append(
            PlayerMatch(
                id=str(rm["id"]),
                played_at=str(rm["played_at"]),
                placement=placement,
                level=int(rm["level"]),
                last_round=last_rnd,
                round_label=_format_tft_round(last_rnd),
                gold_left=int(rm.get("gold_left") or 0),
                damage_dealt=int(rm.get("damage_dealt") or 0),
                players_eliminated=int(rm.get("players_eliminated") or 0),
                duration_seconds=int(round(float(rm.get("duration_seconds") or 0))),
                queue_id=q_id,
                queue_name=q_name,
                patch=str(rm.get("patch") or active_patch),
                team_cost=team_cost,
                avg_star=avg_star_match,
                player_rating=str(rm.get("player_rating") or ""),
                player_rating_numeric=rm.get("player_rating_numeric"),
                lobby_avg_rating=str(rm.get("lobby_avg_rating") or ""),
                match_data_shard=str(rm.get("match_data_shard") or ""),
                matched_comp_id=matched_comp.id if matched_comp else None,
                matched_comp_name=matched_comp.name if matched_comp else None,
                bis_alignment=bis_align,
                units=units_out,
                traits=traits_out[:6],
                augments=augments_resolved,
                augment_ids=augment_ids_resolved,
            )
        )

    # Aggregate season + recent matches stats
    season_sum = raw_bundle.get("season_summary") or {}
    total_games = int(season_sum.get("games") or 0)
    placements_hist = (
        [int(x) for x in (season_sum.get("placements") or [])]
        if len(season_sum.get("placements") or []) == 8
        else []
    )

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

    n_recent = len(resolved_matches)
    avg_level = round(sum(m.level for m in resolved_matches) / n_recent, 2) if n_recent else 0.0
    avg_bis = round(sum(bis_scores) / len(bis_scores), 1) if bis_scores else 0.0
    damages_valid = [m.damage_dealt for m in resolved_matches if m.damage_dealt > 0]
    avg_damage = round(sum(damages_valid) / len(damages_valid), 1) if damages_valid else 0.0
    rounds_valid = [m.last_round for m in resolved_matches if m.last_round > 0]
    avg_last_round = round(sum(rounds_valid) / len(rounds_valid), 1) if rounds_valid else 0.0
    avg_eliminated_round = _format_tft_round(avg_last_round) if avg_last_round > 0 else "—"
    avg_star_level = round(sum(m.avg_star for m in resolved_matches) / n_recent, 2) if n_recent else 0.0
    costs_valid = [m.team_cost for m in resolved_matches if m.team_cost > 0]
    avg_team_cost = round(sum(costs_valid) / len(costs_valid), 1) if costs_valid else 0.0
    contested_rate = round((contested_games / n_recent) * 100.0, 1) if n_recent else 0.0

    bot4_matches = [m for m in resolved_matches if m.placement >= 5]
    bot4_high_gold = [m for m in bot4_matches if m.gold_left >= 20]

    # Build LP rating history & recent 20 LP delta
    rating_history = [RatingPoint(**pt) for pt in (raw_bundle.get("rating_history") or [])]
    recent20_lp_delta: int | None = None
    if len(rating_history) >= 2:
        newest_pt = rating_history[-1]
        base_idx = max(0, len(rating_history) - 20)
        recent20_lp_delta = newest_pt.rating_numeric - rating_history[base_idx].rating_numeric

    # Server rank percentile
    server_rank = raw_bundle.get("server_rank")
    server_total = raw_bundle.get("server_total")
    server_percentile: float | None = None
    if server_rank and server_total and int(server_total) > 0:
        raw_pct = min(99.9, max(0.01, (int(server_rank) / int(server_total)) * 100.0))
        server_percentile = round(raw_pct, 2 if raw_pct < 0.1 else 1)

    # Most Played Champions (7), Traits (6), Items (6) & Top Carry
    def _build_mp_entry(
        eid: str,
        name: str,
        kind: str,
        icon_url: str,
        online_url: str,
        places: list[int],
        cost: int = 1,
        top_tier_count: int | None = None,
    ) -> MostPlayedEntry:
        g = len(places)
        return MostPlayedEntry(
            id=eid,
            name=name,
            kind=kind,  # type: ignore[arg-type]
            cost=cost,
            icon_url=icon_url,
            online_icon_url=online_url,
            games=g,
            avg_placement=round(sum(places) / g, 2) if g else 4.5,
            top4_rate=round(sum(1 for p in places if p <= 4) / g * 100.0, 1) if g else 0.0,
            win_rate=round(sum(1 for p in places if p == 1) / g * 100.0, 1) if g else 0.0,
            top_tier_count=top_tier_count,
        )

    mp_champs: list[MostPlayedEntry] = []
    for cid, places in sorted(champ_perf.items(), key=lambda x: (-len(x[1]), sum(x[1]) / len(x[1])))[:7]:
        ch = catalog.champions.get(cid)
        mp_champs.append(
            _build_mp_entry(
                cid,
                ch.name if ch else cid,
                "champion",
                ch.icon_url if ch else "",
                ch.online_icon_url if ch else "",
                places,
                cost=ch.cost if ch else 1,
            )
        )

    mp_traits: list[MostPlayedEntry] = []
    for tid, places in sorted(trait_perf.items(), key=lambda x: (-len(x[1]), sum(x[1]) / len(x[1])))[:6]:
        tr = catalog.traits.get(tid)
        mp_traits.append(
            _build_mp_entry(
                tid,
                tr.name if tr else tid,
                "trait",
                tr.icon_url if tr else "",
                tr.online_icon_url if tr else "",
                places,
                top_tier_count=trait_max_count.get(tid),
            )
        )

    mp_items: list[MostPlayedEntry] = []
    for iid, places in sorted(item_perf.items(), key=lambda x: (-len(x[1]), sum(x[1]) / len(x[1])))[:6]:
        it = catalog.items.get(iid)
        mp_items.append(
            _build_mp_entry(
                iid,
                it.name if it else iid,
                "item",
                it.icon_url if it else "",
                it.online_icon_url if it else "",
                places,
            )
        )

    _tank_item_hints = (
        "warmog", "gargoyle", "bramble", "dragonclaw", "sunfire", "redemption",
        "protectorsvow", "steadfast", "evenshroud", "ionic", "crownguard", "adaptivehelm",
        "giáp", "thú tượng", "nỏ sét", "vuốt rồng", "dây chuyền",
    )

    def _is_offensive_carry(cid: str) -> bool:
        cnts = carry_item_counts.get(cid)
        if not cnts:
            return False
        off = 0
        tot = 0
        for iid, c_val in cnts.items():
            it_obj = catalog.items.get(iid)
            txt = f"{iid} {it_obj.name if it_obj else ''}".lower()
            tot += c_val
            if not any(h in txt for h in _tank_item_hints):
                off += c_val
        return tot > 0 and (off / tot) >= 0.45

    top_carry: MostPlayedEntry | None = None
    if carry_perf:
        offensive_carries = [(cid, pl) for cid, pl in carry_perf.items() if _is_offensive_carry(cid)]
        pool = offensive_carries if offensive_carries else list(carry_perf.items())
        tc_id, tc_places = sorted(
            pool,
            key=lambda x: (-len(x[1]), sum(x[1]) / len(x[1])),
        )[0]
        ch = catalog.champions.get(tc_id)
        top_carry = _build_mp_entry(
            tc_id,
            ch.name if ch else tc_id,
            "champion",
            ch.icon_url if ch else "",
            ch.online_icon_url if ch else "",
            tc_places,
            cost=ch.cost if ch else 4,
        )
    elif mp_champs:
        top_carry = mp_champs[0]

    most_played = {
        "champions": mp_champs,
        "traits": mp_traits,
        "items": mp_items,
    }

    stats_summary: dict[str, Any] = {
        "games": total_games,
        "recent_games_analyzed": n_recent,
        "win_rate": win_rate,
        "top4_rate": top4_rate,
        "bot2_rate": bot2_rate,
        "avg_placement": avg_place,
        "avg_level": avg_level,
        "avg_bis_alignment": avg_bis,
        "avg_damage": avg_damage,
        "avg_last_round": avg_last_round,
        "avg_eliminated_round": avg_eliminated_round,
        "avg_star_level": avg_star_level,
        "avg_team_cost": avg_team_cost,
        "contested_rate": contested_rate,
        "recent20_lp_delta": recent20_lp_delta,
        "placements": placements_hist,
    }

    top_rank = ranks[0] if ranks else None
    profile_icon_url = _profile_icon_url(raw_bundle.get("profile_icon_id"))
    rank_icon_url = _rank_icon_url(top_rank.tier if top_rank else None)

    tips: list[CoachingTip] = []
    metrics: list[PlaystyleMetric] = []
    radar_axes: list[RadarAxisGrade] = []
    recs: list[PlayerCompRecommendation] = []
    flex_profile: dict[str, Any] = {}
    coach_method = f"AI Coach Phân Tích 5 Trục & Đối Sánh Meta Patch {active_patch}"
    pivot_branches = _build_flex_pivot_branches(comps, catalog)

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
            f"Tài khoản hiện có 0 trận Đấu Trường Chân Lý Mùa 19 (Prismatic Tour).{prev_desc} "
            f"Dưới đây là lộ trình khởi đầu chuẩn Patch {active_patch} và 4 đội hình ổn định nhất để bắt đầu leo rank."
        )
        metrics = [
            PlaystyleMetric(key="win_conversion", label="Chốt Top 1", score=50.0, benchmark="Mục tiêu >12.5%", summary="Chưa có dữ liệu Mùa 19 — ưu tiên học khung đội hình mạnh cuối trận."),
            PlaystyleMetric(key="top4_stability", label="Giữ Top 4", score=50.0, benchmark="Mục tiêu >50%", summary="Tập trung giữ máu Stage 2–3 để vào Top 4 an toàn."),
            PlaystyleMetric(key="econ_tempo", label="Nhịp kinh tế", score=50.0, benchmark="Mốc 50 vàng", summary="Giữ 50 vàng tích lợi tức, lên cấp chuẩn 2-1 / 3-2 / 4-2."),
            PlaystyleMetric(key="item_efficiency", label="Ghép đồ chuẩn", score=50.0, benchmark="Mục tiêu >=65%", summary="Ghép sớm 1 đồ Tank + 1 đồ Carry giữ chuỗi thắng."),
            PlaystyleMetric(key="flexibility", label="Xoay bài Mùa 19", score=50.0, benchmark="2–3 khung bài", summary="Làm quen trước 2 đội hình ít tướng Mở khóa."),
        ]
        radar_axes = [
            RadarAxisGrade(
                key="compositions", label="Đội hình", label_en="Compositions", score=55.0, grade="B",
                current_metric="0 trận Mùa 19", benchmark="Khớp Meta ≥70%",
                how_measured="Đo mức độ hoàn thiện khung đội hình meta, kích đủ tộc/hệ chủ lực và chọn bài phù hợp lobby.",
                diagnosis="Chưa có trận Mùa 19 nào — hãy bắt đầu với 2 bài S/A ổn định bên dưới.",
                action_plan="Học kỹ 1 bài AP + 1 bài AD từ Tier List để không bị động khi đi chợ.",
            ),
            RadarAxisGrade(
                key="econ", label="Kinh tế", label_en="Econ", score=55.0, grade="B",
                current_metric="Chuẩn mốc 50g", benchmark="Cấp TB ≥8.0 · Đội ≥80g",
                how_measured="Đo nhịp lên cấp (Cấp TB), tổng giá trị vàng đội hình cuối trận và khả năng tránh chết ôm vàng.",
                diagnosis="Giữ kỷ luật lợi tức 50 vàng ở Stage 3 và lên cấp 8 ở vòng 4-2.",
                action_plan="Theo đúng lộ trình 2-1 (Lv.4) → 3-2 (Lv.6) → 4-2 (Lv.8).",
            ),
            RadarAxisGrade(
                key="flexibility", label="Linh hoạt", label_en="Flexibility", score=55.0, grade="B",
                current_metric="Chưa ghi nhận", benchmark="Xoay 3–5 bài",
                how_measured="Đo độ đa dạng đội hình, bể tướng chủ lực và khả năng xoay bài mượt theo mảnh đồ & ấn đầu trận.",
                diagnosis="Khởi đầu nên luyện 2 khung bài khác mảnh đồ (1 AP + 1 AD) trước khi flex rộng.",
                action_plan="Mở đồ AP → đi nhánh Phép; mở đồ AD → đi nhánh Xạ thủ/Đấu sĩ; có Ấn → đánh thuần hệ.",
            ),
            RadarAxisGrade(
                key="execution", label="Vận hành", label_en="Execution", score=55.0, grade="B",
                current_metric="Top 4 mục tiêu ≥50%", benchmark="Hạng TB ≤4.30",
                how_measured="Đo hiệu quả chuyển hóa sức mạnh bàn cờ thành Top 4, Top 1, số sao trung bình và tránh out-top sớm.",
                diagnosis="Ưu tiên giữ máu đầu trận bằng tướng 2★ và xếp tank hàng 1 bảo vệ chủ lực góc hàng 4.",
                action_plan="Dùng bàn cờ 4×7 để luyện vị trí xếp bài trước khi vào trận xếp hạng.",
            ),
            RadarAxisGrade(
                key="items", label="Trang bị", label_en="Items", score=55.0, grade="B",
                current_metric="Mục tiêu BIS ≥65%", benchmark="3 đồ Carry + 3 đồ Tank",
                how_measured="Đo tỷ lệ khớp trang bị chuẩn (BIS) trên chủ lực và thói quen ghép đủ 3 món cho Carry/Tank chính.",
                diagnosis="Ghép đồ đa dụng sớm ở Stage 2 thay vì ôm 5–6 mảnh đến tận Stage 4.",
                action_plan="Luôn ưu tiên 1 món hồi năng lượng/tốc đánh (Shojin/Cuồng Đao) + 1 món Tank (Giáp Máu/Thú Tượng).",
            ),
        ]
        kb_insights = analyze_player_with_kb(
            resolved_matches,
            most_played,
            top_carry,
            comp_freq,
            comps,
            catalog,
        )
        flex_profile = {
            "archetype": "balanced",
            "archetype_label": "Khởi đầu chuẩn Meta (2 Khung AP/AD)",
            "archetype_summary": "Chưa có trận Mùa 19 — khuyến nghị làm quen 1 bài Phép + 1 bài Vật Lý để flex tự nhiên theo đồ nhặt được.",
            "flex_spectrum_pct": 50,
            "distinct_comps": 0,
            "contested_rate": 0.0,
            "top_comps": [],
            "top_carry_bis": None,
            "pivot_branches": pivot_branches,
            "level_timeline": _build_personalized_level_timeline(0.0, "—", 0.0, is_fresh=True),
            "best_match": None,
            "worst_match": None,
            "kb_insights": kb_insights,
        }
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
        # 5-Axis Quantitative Scoring (Tactics.tools-inspired S++..D radar + backward-compatible metrics)
        top4_cnt = max(1, round(total_games * (top4_rate / 100.0)))
        win_cnt = round(total_games * (win_rate / 100.0))
        conv_ratio = win_cnt / top4_cnt

        # 1) Compositions Axis
        meta_matched_cnt = sum(1 for m in resolved_matches if m.matched_comp_id)
        meta_match_pct = (meta_matched_cnt / n_recent * 100.0) if n_recent else 50.0
        comp_score = round(
            min(
                98.0,
                max(
                    22.0,
                    meta_match_pct * 0.55 + max(0.0, (5.5 - avg_place) * 18.0) + (top4_rate - 45.0) * 0.45,
                ),
            ),
            1,
        )

        # 2) Econ Axis (Level + Team Gold Cost + Survival Round - Unspent Gold Dying)
        if n_recent:
            high_gold_penalty = (len(bot4_high_gold) / n_recent) * 40.0
            lvl_pts = max(0.0, min(42.0, (avg_level - 6.2) * 19.0))
            cost_pts = max(0.0, min(38.0, (avg_team_cost - 38.0) * 0.72)) if avg_team_cost > 0 else 24.0
            rnd_pts = max(0.0, min(20.0, (avg_last_round - 22.0) * 1.8)) if avg_last_round > 0 else 12.0
            econ_base = lvl_pts + cost_pts + rnd_pts - high_gold_penalty
        else:
            econ_base = 55.0 + (top4_rate - 45.0) * 0.5
        econ_score = round(min(98.0, max(20.0, econ_base)), 1)

        # 3) Flexibility Axis (Comp diversity + Carry diversity + Holding Top4 across lines)
        distinct_comps = len(comp_freq)
        distinct_carries = len(carry_perf)
        if n_recent:
            comp_div = min(1.0, distinct_comps / max(1.0, min(n_recent * 0.45, 7.0)))
            carry_div = min(1.0, distinct_carries / max(1.0, min(n_recent * 0.55, 9.0)))
            perf_bonus = max(0.0, min(28.0, (top4_rate - 35.0) * 0.85))
            flex_score = round(min(98.0, max(24.0, comp_div * 42.0 + carry_div * 30.0 + perf_bonus)), 1)
        else:
            flex_score = round(min(90.0, max(40.0, top4_rate)), 1)

        # 4) Execution Axis (Avg Placement, Top4%, Win%, Avoiding Bot2, Star Level)
        exec_base = (
            max(0.0, (5.8 - avg_place) * 32.0)
            + (top4_rate - 40.0) * 0.9
            + win_rate * 0.85
            - bot2_rate * 0.45
            + max(0.0, (avg_star_level - 1.65) * 18.0)
        )
        execution_score = round(min(99.0, max(20.0, exec_base)), 1)

        # 5) Items Axis (BIS alignment + Full 3-item carry completion)
        full_carry_pct = (full_item_carry_games / n_recent * 100.0) if n_recent else 65.0
        if bis_scores:
            item_score = round(min(98.0, max(18.0, avg_bis * 0.82 + full_carry_pct * 0.22)), 1)
        else:
            item_score = round(min(86.0, max(32.0, full_carry_pct * 0.65 + (top4_rate - 35.0) * 0.5)), 1)

        # Legacy 5 playstyle_metrics (kept for backward compatibility)
        win_conv_score = round(min(100.0, max(10.0, (win_rate / 16.0) * 65.0 + conv_ratio * 35.0)), 1)
        stability_score = round(min(100.0, max(10.0, top4_rate * 1.25 - bot2_rate * 0.45)), 1)
        metrics = [
            PlaystyleMetric(key="win_conversion", label="Chốt Top 1", score=win_conv_score, benchmark=f"{win_rate:.1f}% (Chuẩn 12.5%)", summary=f"Tỷ lệ thắng hạng 1 đạt {win_rate:.1f}% ({conv_ratio*100:.0f}% trận Top 4 chuyển hóa thành Top 1)."),
            PlaystyleMetric(key="top4_stability", label="Giữ Top 4", score=stability_score, benchmark=f"{top4_rate:.1f}% (Chuẩn 50%)", summary=f"Vào Top 4 {top4_rate:.1f}% · Hạng 7–8 chiếm {bot2_rate:.1f}% · Hạng TB {avg_place:.2f}."),
            PlaystyleMetric(key="econ_tempo", label="Kinh tế & Nhịp cấp", score=econ_score, benchmark=f"Cấp TB {avg_level:.2f} · Đội {avg_team_cost:.0f}g", summary=(f"Có {len(bot4_high_gold)}/{len(bot4_matches)} trận out-top với >=20 vàng chưa tiêu." if bot4_matches else f"Cấp TB {avg_level:.2f}, giá trị đội hình trung bình {avg_team_cost:.1f} vàng.")),
            PlaystyleMetric(key="item_efficiency", label="Đồ chuẩn (BIS)", score=item_score, benchmark=(f"{avg_bis:.0f}% khớp BIS" if bis_scores else f"{full_carry_pct:.0f}% đủ 3 đồ"), summary=(f"Độ khớp trang bị cốt lõi đạt {avg_bis:.1f}% qua {len(bis_scores)} trận." if bis_scores else "Tập trung dồn đủ 3 món cho Carry & Tank chính.")),
            PlaystyleMetric(key="flexibility", label="Linh hoạt bể tướng", score=flex_score, benchmark=f"{distinct_comps} bài / {n_recent} trận", summary=f"Đã xoay {distinct_comps} khung đội hình và {distinct_carries} chủ lực khác nhau trong {n_recent} trận gần nhất."),
        ]

        # Build Tactics.tools 5-axis Pentagonal Radar Grades with clear AI Coach explanations
        radar_axes = [
            RadarAxisGrade(
                key="compositions",
                label="Đội hình",
                label_en="Compositions",
                score=comp_score,
                grade=_score_to_grade(comp_score),
                current_metric=f"{meta_match_pct:.0f}% khớp Meta · {distinct_comps} bài",
                benchmark="Chuẩn ≥75% khớp khung Meta",
                how_measured="AI đối chiếu bàn cờ cuối trận của bạn với Tier List Patch hiện tại: độ khớp khung tướng chủ lực, kích đủ tộc/hệ và tránh kẹp tướng rác cuối game.",
                diagnosis=(
                    f"Bạn hoàn thiện đúng khung bài meta rất chắc ({meta_match_pct:.0f}% trận khớp khung chuẩn)."
                    if comp_score >= 75
                    else f"Có {max(0, n_recent - meta_matched_cnt)}/{n_recent} trận bàn cờ cuối trận hơi rời rạc hoặc kẹp thiếu tướng chủ chốt (khớp meta {meta_match_pct:.0f}%)."
                ),
                action_plan=(
                    "Tiếp tục bám chắc các khung bài S/A và chú ý thay tướng 1–2 vàng cuối trận bằng tướng 5 vàng đa dụng."
                    if comp_score >= 75
                    else "Ở vòng 4-1/4-2, chốt rõ 1 bài đích trong Tier List thay vì giữ nửa bài này nửa bài kia."
                ),
            ),
            RadarAxisGrade(
                key="econ",
                label="Kinh tế",
                label_en="Econ",
                score=econ_score,
                grade=_score_to_grade(econ_score),
                current_metric=f"Lv.{avg_level:.2f} · Đội {avg_team_cost:.1f}g · Vòng {avg_eliminated_round}",
                benchmark="Chuẩn Lv.8.1+ · Đội ≥80g · Vòng 5-6+",
                how_measured="AI tính đồng thời Cấp trung bình, Giá trị vàng thực tế của đội hình cuối trận (1★=giá, 2★=3×giá, 3★=9×giá), Vòng dừng trung bình và số trận chết ôm vàng.",
                diagnosis=(
                    f"Quản lý kinh tế tốt: lên trung bình Lv.{avg_level:.2f}, xây đội hình trị giá {avg_team_cost:.1f} vàng và trụ tới vòng {avg_eliminated_round}."
                    if econ_score >= 70
                    else f"Nhịp kinh tế còn bị chậm hoặc roll hụt (Lv.{avg_level:.2f}, giá trị đội {avg_team_cost:.1f} vàng, dừng TB ở vòng {avg_eliminated_round})."
                ),
                action_plan=(
                    "Khi đã đủ mạnh ở Lv.8 (≥70g bàn cờ), ưu tiên tích lên Lv.9 thay vì roll cạn tiền tìm 3★."
                    if econ_score >= 70
                    else "Hạn chế bấm nút Roll trước 3-2. Giữ mốc 50 vàng lấy +5 lợi tức mỗi vòng để lên Lv.8 đúng 4-2 với ≥30 vàng xả bài."
                ),
            ),
            RadarAxisGrade(
                key="flexibility",
                label="Linh hoạt",
                label_en="Flexibility",
                score=flex_score,
                grade=_score_to_grade(flex_score),
                current_metric=f"{distinct_comps} bài · {distinct_carries} chủ lực · Tranh {contested_rate:.0f}%",
                benchmark="Chuẩn 4–6 bài · Tranh <60%",
                how_measured="AI đo số lượng khung bài & chủ lực khác nhau bạn vận hành hiệu quả (Top 4%) thay vì cố ép 1 bài duy nhất kể cả khi bị 2–3 nhà tranh trong lobby.",
                diagnosis=(
                    f"Điểm mạnh nổi bật! Bạn xoay bài cực kỳ linh hoạt ({distinct_comps} bài & {distinct_carries} chủ lực) mà vẫn giữ Top 4 {top4_rate:.1f}%."
                    if flex_score >= 78
                    else f"Bạn đang đánh khá cố định quanh {max(1, distinct_comps)} khung bài quen (tỷ lệ gặp lobby tranh bài ~{contested_rate:.0f}%)."
                ),
                action_plan=(
                    "Phát huy khả năng flex theo đồ đầu trận, và tận dụng nhánh Ấn Tộc/Hệ (/emblems) khi nhặt sớm Ấn để đánh sâu 6/7/10."
                    if flex_score >= 78
                    else "Mở rộng thêm 1 bài xoay chung mảnh đồ (xem Sơ đồ Flex bên dưới) để né tranh bài ở vòng 4-1."
                ),
            ),
            RadarAxisGrade(
                key="execution",
                label="Vận hành",
                label_en="Execution",
                score=execution_score,
                grade=_score_to_grade(execution_score),
                current_metric=f"Hạng TB {avg_place:.2f} · Top 4 {top4_rate:.1f}% · {avg_star_level:.2f}★",
                benchmark="Chuẩn Hạng ≤4.20 · Top 4 ≥55% · Win ≥14%",
                how_measured="AI đo hiệu quả chốt thứ hạng thực tế: Hạng TB, tỷ lệ Top 4, tỷ lệ Top 1, hạn chế Top 7–8 và độ nâng cấp sao trung bình (Avg. star level).",
                diagnosis=(
                    f"Vận hành giao tranh & giữ máu rất chắc tay (Hạng TB {avg_place:.2f}, Top 4 {top4_rate:.1f}%, sao TB {avg_star_level:.2f}★)."
                    if execution_score >= 75
                    else f"Khả năng giữ máu giữa trận hoặc chốt Top 1 chưa tối ưu (Hạng TB {avg_place:.2f}, rớt Top 7–8 {bot2_rate:.1f}%)."
                ),
                action_plan=(
                    "Tối ưu xếp vị trí góc hàng 4 tránh sát thủ/khống chế diện rộng ở Stage 5–6 để nâng Win Rate lên trên 15%."
                    if execution_score >= 75
                    else "Khi máu xuống dưới 40 HP ở Stage 4, xả vàng mạnh nâng Tank 2★ + Carry 2★ ngay lập tức để cắt chuỗi thua."
                ),
            ),
            RadarAxisGrade(
                key="items",
                label="Trang bị",
                label_en="Items",
                score=item_score,
                grade=_score_to_grade(item_score),
                current_metric=(
                    f"Khớp BIS {avg_bis:.0f}% · Đủ 3 đồ {full_carry_pct:.0f}%"
                    if bis_scores
                    else f"Đủ 3 đồ {full_carry_pct:.0f}% trận"
                ),
                benchmark="Chuẩn BIS ≥68% · Đủ 3 đồ ≥85%",
                how_measured="AI chấm độ khớp đồ chuẩn (BIS) của các chủ lực bạn lắp trang bị so với đồ tối ưu Patch hiện tại, cộng điểm hoàn thiện đủ 3 món cho Carry chính.",
                diagnosis=(
                    f"Lựa chọn trang bị chuẩn xác ({avg_bis:.0f}% khớp BIS, {full_carry_pct:.0f}% trận hoàn thiện đủ 3 đồ chủ lực)."
                    if item_score >= 70
                    else f"Trục cần cải thiện nhất: độ khớp đồ chuẩn BIS mới đạt {avg_bis:.0f}% — nhiều trận ghép lệch mảnh hoặc chia đồ lẻ cho nhiều tướng."
                ),
                action_plan=(
                    "Tiếp tục ưu tiên ghép sớm 1 đồ hồi năng lượng/tốc đánh + 1 đồ chống chịu đầu game."
                    if item_score >= 70
                    else "Xem so sánh 'Đồ bạn hay ghép vs Bộ 3 đồ chuẩn' cho Top Carry ngay bên dưới và ưu tiên lấy đúng mảnh cần ở vòng đi chợ!"
                ),
            ),
        ]

        # Build Flex Archetype & Illustrated Coaching Data
        top_comp_share = (comp_freq.most_common(1)[0][1] / max(1, meta_matched_cnt)) if comp_freq and meta_matched_cnt else 0.0
        if distinct_comps <= 2 or top_comp_share >= 0.58:
            archetype = "one_trick"
            archetype_label = "Thuần Bài Tủ (One-Trick / Force)"
            archetype_summary = (
                f"Bạn tập trung rất sâu vào {max(1, distinct_comps)} khung bài quen thuộc — dễ nắm nhịp roll & xếp vị trí, "
                f"nhưng dễ tụt hạng khi bị 2 nhà tranh chung trong lobby."
            )
            flex_spectrum_pct = max(12, min(32, round(distinct_comps * 12)))
        elif distinct_comps >= 5 and top_comp_share <= 0.36:
            archetype = "flexible"
            archetype_label = "Flex Linh Hoạt (Xoay Bài Theo Đồ & Shop)"
            archetype_summary = (
                f"Bạn chơi rất linh hoạt qua {distinct_comps} đội hình và {distinct_carries} chủ lực khác nhau! "
                f"Hãy giữ điểm mạnh né tranh bài, đồng thời chú ý ghép đúng 3 đồ chuẩn cho chủ lực chính."
            )
            flex_spectrum_pct = max(72, min(95, round(60 + distinct_comps * 5)))
        else:
            archetype = "balanced"
            archetype_label = "Cân Bằng 2–4 Bài Tủ (Core Flex)"
            archetype_summary = (
                f"Lối chơi leo rank hiệu quả nhất: xoay vòng chắc chắn quanh {distinct_comps} bài chủ lực quen tay "
                f"tùy theo mảnh trang bị và lõi nâng cấp mở đầu."
            )
            flex_spectrum_pct = max(40, min(68, round(35 + distinct_comps * 8)))

        top_comps_detail = []
        for comp_id, cnt in comp_freq.most_common(4):
            c_obj = comp_by_id.get(comp_id)
            pls = comp_placements.get(comp_id, [])
            if not c_obj or not pls:
                continue
            top_comps_detail.append(
                {
                    "id": c_obj.id,
                    "name": c_obj.name,
                    "tier": c_obj.tier,
                    "games": cnt,
                    "avg_placement": round(sum(pls) / len(pls), 2),
                    "top4_rate": round(sum(1 for p in pls if p <= 4) / len(pls) * 100.0, 1),
                    "contested": bool((c_obj.pick_rate or 0.0) >= 0.45 or c_obj.tier in ("S+", "S")),
                }
            )

        # Illustrated Top Carry BIS comparison: Player's actual built items vs Meta BIS + Set 19 KB!
        top_carry_bis = None
        if top_carry is not None:
            tc_id = top_carry.id
            built_counter = carry_item_counts.get(tc_id, Counter())
            built_items = []
            for iid, cnt in built_counter.most_common(3):
                it = catalog.items.get(iid)
                if it:
                    built_items.append(
                        {
                            "id": it.id,
                            "name": it.name,
                            "icon_url": it.icon_url,
                            "online_icon_url": it.online_icon_url,
                            "count": cnt,
                        }
                    )
            # Find meta BIS items for this champion across Set 19 comps
            bis_votes: Counter[str] = Counter()
            comp_vote_count = 0
            for c_obj in comps:
                for raw_u, raw_its in c_obj.core_items.items():
                    ch_res = catalog.resolve_champion(raw_u)
                    if (ch_res.id if ch_res else raw_u) == tc_id:
                        comp_vote_count += 1
                        w = 3 if c_obj.tier in ("S+", "S") else 1
                        for ri in raw_its:
                            it_res = catalog.resolve_item(ri)
                            if it_res and it_res.category != "emblem":
                                bis_votes[it_res.id] += w
            meta_bis_items = []
            for iid, _ in bis_votes.most_common(3):
                it = catalog.items.get(iid)
                if it:
                    meta_bis_items.append(
                        {
                            "id": it.id,
                            "name": it.name,
                            "icon_url": it.icon_url,
                            "online_icon_url": it.online_icon_url,
                        }
                    )
            kb_bis_info = get_champion_bis_for_player(tc_id, catalog) or {}
            kb_bis_items = kb_bis_info.get("kb_bis_items") or []
            kb_avoid_items = kb_bis_info.get("kb_avoid_items") or []
            kb_note = str(kb_bis_info.get("kb_note") or "")
            if (comp_vote_count < 3 or len(meta_bis_items) < 3) and kb_bis_items:
                meta_bis_items = list(kb_bis_items[:3])
            top_carry_bis = {
                "champion": top_carry.model_dump(),
                "player_items": built_items,
                "meta_bis_items": meta_bis_items,
                "kb_bis_items": kb_bis_items,
                "kb_avoid_items": kb_avoid_items,
                "kb_note": kb_note,
            }

        best_m = min(resolved_matches, key=lambda m: (m.placement, -m.team_cost)) if resolved_matches else None
        worst_m = max(resolved_matches, key=lambda m: (m.placement, m.gold_left, -m.level)) if resolved_matches else None
        kb_insights = analyze_player_with_kb(
            resolved_matches,
            most_played,
            top_carry,
            comp_freq,
            comps,
            catalog,
        )

        flex_profile = {
            "archetype": archetype,
            "archetype_label": archetype_label,
            "archetype_summary": archetype_summary,
            "flex_spectrum_pct": flex_spectrum_pct,
            "distinct_comps": distinct_comps,
            "contested_rate": contested_rate,
            "top_comps": top_comps_detail,
            "top_carry_bis": top_carry_bis,
            "pivot_branches": _build_flex_pivot_branches(
                comps,
                catalog,
                comp_freq=comp_freq,
                comp_perf=comp_placements,
                champ_perf=champ_perf,
                trait_freq=trait_freq,
            ),
            "level_timeline": _build_personalized_level_timeline(avg_level, avg_eliminated_round, avg_star_level),
            "best_match": (
                {
                    "placement": best_m.placement,
                    "level": best_m.level,
                    "round_label": best_m.round_label,
                    "team_cost": best_m.team_cost,
                    "comp_name": best_m.matched_comp_name or "Đội hình linh hoạt",
                    "bis_alignment": best_m.bis_alignment,
                    "units": [u.model_dump() for u in best_m.units[:8]],
                }
                if best_m
                else None
            ),
            "worst_match": (
                {
                    "placement": worst_m.placement,
                    "level": worst_m.level,
                    "round_label": worst_m.round_label,
                    "team_cost": worst_m.team_cost,
                    "gold_left": worst_m.gold_left,
                    "comp_name": worst_m.matched_comp_name or "Chưa chốt khung rõ",
                    "bis_alignment": worst_m.bis_alignment,
                    "units": [u.model_dump() for u in worst_m.units[:8]],
                }
                if worst_m and worst_m.placement >= 5
                else None
            ),
            "kb_insights": kb_insights,
        }

        # Classify Playstyle Tag
        if avg_level >= 8.2 and distinct_comps >= 4 and top4_rate >= 52.0:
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
            playstyle_tag = archetype_label

        rank_str = (
            f"{_TIER_TIERS_VI.get(top_rank.tier or '', top_rank.tier or '')} {top_rank.division or ''} ({top_rank.lp} LP)".strip()
            if top_rank and top_rank.tier
            else "Chưa xếp hạng"
        )
        playstyle_summary = (
            f"{raw_bundle['riot_id']} đang ở mức rank {rank_str} với {total_games} trận Mùa 19 "
            f"(Hạng TB {avg_place:.2f}, Top 4 {top4_rate:.1f}%, Win Rate {win_rate:.1f}%). "
            f"Cấp TB {avg_level:.2f} · Giá trị đội hình TB {avg_team_cost:.1f} vàng · Dừng TB vòng {avg_eliminated_round}."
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

        # Only inject unlock/positioning KB tips not already shown in the Item Audit card above
        kb_tips = build_kb_coaching_tips(
            kb_insights=kb_insights,
            played_champ_ids=set(champ_perf.keys()),
            played_trait_ids=set(trait_perf.keys()),
            comp_names=[c["name"] for c in top_comps_detail],
            max_tips=2,
        )
        existing_titles = {t.title for t in tips}
        for kt in kb_tips:
            title_low = (kt.title or "").lower()
            if any(k in title_low for k in ("bậc c", "giảm hồi máu", "cuồng đao / bùa đỏ", "shojin / nanh nashor")):
                continue
            if kt.title not in existing_titles:
                tips.append(kt)
                existing_titles.add(kt.title)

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
                            category_label="Mở rộng bể tướng (Flex)",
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

        recent_places = [m.placement for m in resolved_matches[:5]]
        top_trait_names_list = [t.name for t in most_played.get("traits", [])[:3]]
        audit_obj = kb_insights.get("item_audit") if isinstance(kb_insights, dict) else None
        anti_heal_pct_val: int | None = None
        if isinstance(audit_obj, dict) and audit_obj.get("total_games"):
            anti_heal_pct_val = round(
                (float(audit_obj.get("anti_heal_games") or 0) / max(1.0, float(audit_obj["total_games"]))) * 100
            )
        ai_overview = _build_player_ai_overview(
            riot_id=raw_bundle["riot_id"],
            total_games=total_games,
            avg_place=avg_place,
            top4_rate=top4_rate,
            win_rate=win_rate,
            bot2_rate=bot2_rate,
            avg_level=avg_level,
            avg_team_cost=avg_team_cost,
            avg_star_level=avg_star_level,
            avg_eliminated_round=avg_eliminated_round,
            avg_bis=avg_bis,
            contested_rate=contested_rate,
            distinct_comps=distinct_comps,
            top_comps_detail=top_comps_detail,
            top_carry_name=top_carry.name if top_carry else "",
            top_carry_games=top_carry.games if top_carry else 0,
            top_carry_avg=top_carry.avg_placement if top_carry else 0.0,
            top_trait_names=top_trait_names_list,
            recent_placements=recent_places,
            anti_heal_pct=anti_heal_pct_val,
            playstyle_tag=playstyle_tag,
        )
        playstyle_summary = ai_overview["narrative"]

        if gemini_api_key:
            kb_ctx = build_gemini_kb_context(
                kb_insights,
                top_carry.id if top_carry else None,
                [c["name"] for c in top_comps_detail],
                catalog,
            )
            p_ctx = {
                "top_comps": [
                    {"name": c["name"], "games": c["games"], "avg": c["avg_placement"]}
                    for c in top_comps_detail[:3]
                ],
                "top_carry": (
                    {"name": top_carry.name, "games": top_carry.games, "avg": top_carry.avg_placement}
                    if top_carry
                    else None
                ),
                "top_traits": top_trait_names_list,
                "recent_5_placements": recent_places,
                "avg_level": round(avg_level, 2),
                "avg_team_cost": round(avg_team_cost, 1),
                "contested_rate": round(contested_rate, 1),
            }
            polished = await _polish_summary_with_gemini(
                gemini_api_key,
                raw_bundle["riot_id"],
                playstyle_tag,
                playstyle_summary,
                tips,
                stats_summary,
                patch=active_patch,
                kb_context=kb_ctx,
                player_context=p_ctx,
            )
            if polished:
                playstyle_summary = polished
                ai_overview["narrative"] = polished
                ai_overview["source"] = "gemini"
                coach_method = f"AI Coach (Gemini) · Patch {active_patch}"

    search_alts = [
        alt_obj
        for alt in (raw_bundle.get("search_alternatives") or [])
        for alt_obj in [PlayerSearchCandidate(**alt) if isinstance(alt, dict) else alt]
        if str(alt_obj.region or "").strip().lower() in REGION_MAP
    ]

    return PlayerAnalysisResponse(
        found=True,
        puuid=str(raw_bundle.get("puuid") or ""),
        riot_id=raw_bundle["riot_id"],
        game_name=raw_bundle["game_name"],
        tag_line=raw_bundle["tag_line"],
        region=raw_bundle["region"],
        summoner_level=raw_bundle["summoner_level"],
        profile_icon_id=raw_bundle["profile_icon_id"],
        profile_icon_url=profile_icon_url,
        rank_icon_url=rank_icon_url,
        server_rank=server_rank,
        server_total=server_total,
        server_percentile=server_percentile,
        top_carry=top_carry,
        updated_at=raw_bundle["updated_at"],
        sources_used=raw_bundle["sources_used"],
        ranks=ranks,
        previous_seasons=raw_bundle.get("previous_seasons") or [],
        stats_summary=stats_summary,
        rating_history=rating_history,
        most_played=most_played,
        radar_axes=radar_axes,
        flex_profile=flex_profile,
        search_alternatives=search_alts,
        playstyle_tag=playstyle_tag,
        playstyle_summary=playstyle_summary,
        ai_overview=ai_overview if "ai_overview" in locals() else _build_player_ai_overview(
            riot_id=raw_bundle["riot_id"],
            total_games=0,
            avg_place=0.0,
            top4_rate=0.0,
            win_rate=0.0,
            bot2_rate=0.0,
            avg_level=0.0,
            avg_team_cost=0.0,
            avg_star_level=0.0,
            avg_eliminated_round="—",
            avg_bis=0.0,
            contested_rate=0.0,
            distinct_comps=0,
            top_comps_detail=[],
        ),
        playstyle_metrics=metrics,
        coaching_tips=tips,
        recommended_comps=recs,
        matches=resolved_matches,
        coach_method=coach_method,
    )


def _format_duration_mmss(seconds: int | float | None) -> str:
    """Format duration seconds as MM:SS."""
    if not seconds:
        return "—"
    total = max(0, int(round(float(seconds))))
    mins, secs = divmod(total, 60)
    return f"{mins}:{secs:02d}"


def _localize_rating_text(rating_text: str | None) -> str:
    """Translate Riot tier string like 'GOLD I 66 LP' into Vietnamese 'Vàng I · 66 LP'."""
    if not rating_text:
        return ""
    tier, div, lp = _parse_rating_text(rating_text)
    if not tier:
        return rating_text.strip()
    vi_tier = _TIER_TIERS_VI.get(tier.upper(), tier.title())
    parts = [vi_tier]
    if div:
        parts.append(div)
    base = " ".join(parts)
    return f"{base} · {lp} LP" if lp > 0 or "LP" in rating_text.upper() else base


def _region_code_from_match_or_server(raw_server: str | None, fallback: str = "vn") -> str:
    """Normalize a Riot server prefix (e.g. VN2, KR, NA1) into a short region slug."""
    if raw_server:
        key = raw_server.strip().lower().split("_")[0]
        if key in REGION_MAP:
            return REGION_MAP[key][0]
    fb = (fallback or "vn").strip().lower()
    return REGION_MAP.get(fb, ("vn", "VN2"))[0]


async def fetch_raw_match_detail(
    match_id: str,
    *,
    match_data_shard: str = "",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Fetch full 8-player Riot Match v5 JSON for a Set 19 match with strict shard allowlist & TTL cache."""
    clean_id = (match_id or "").strip()
    if not _VALID_MATCH_ID_RE.match(clean_id):
        raise ValueError(f"Mã trận đấu không hợp lệ: '{match_id}'")

    now = time.monotonic()
    cached = _MATCH_DETAIL_CACHE.get(clean_id)
    if cached and (now - cached[0]) < _MATCH_DETAIL_CACHE_TTL_SEC:
        return cached[1]

    candidate_urls: list[str] = []
    clean_shard = (match_data_shard or "").strip()
    shard_order: list[str] = []
    if clean_shard in {"1", "2", "3"}:
        shard_order.append(clean_shard)
    for host_num in ("3", "2", "1", ""):
        if host_num not in shard_order:
            shard_order.append(host_num)
    for host_num in shard_order:
        candidate_urls.append(f"https://matches{host_num}.metatft.com/{clean_id}.json")

    cfg = settings or get_settings()
    last_err: Exception | None = None
    async with PoliteHttpClient(
        timeout=min(cfg.source_timeout_seconds, 12.0),
        max_retries=1,
    ) as client:
        for url in candidate_urls:
            try:
                payload = await client.get_json(url)
                if isinstance(payload, dict) and isinstance(payload.get("info"), dict):
                    if len(_MATCH_DETAIL_CACHE) >= _MATCH_DETAIL_CACHE_MAX:
                        oldest_key = min(_MATCH_DETAIL_CACHE, key=lambda k: _MATCH_DETAIL_CACHE[k][0])
                        _MATCH_DETAIL_CACHE.pop(oldest_key, None)
                    _MATCH_DETAIL_CACHE[clean_id] = (now, payload)
                    return payload
            except UpstreamHttpError as exc:
                last_err = exc
                if exc.status_code == 404:
                    continue
            except Exception as exc:
                last_err = exc
                continue

    if isinstance(last_err, UpstreamHttpError) and last_err.status_code == 404:
        raise PlayerNotFoundError(f"Không tìm thấy dữ liệu chi tiết cho trận đấu {clean_id}.")
    raise PlayerLookupUnavailableError(f"Không thể tải chi tiết trận đấu {clean_id} lúc này.")


def build_match_detail_response(
    match_id: str,
    raw_match: dict[str, Any],
    comps: list[Comp],
    catalog: StaticCatalog,
    *,
    region: str = "vn",
    focus_riot_id: str = "",
) -> MatchDetailResponse:
    """Normalize an 8-player match payload into Top 1..8 MatchDetailResponse with authentic Set 19 assets."""
    info = raw_match.get("info") if isinstance(raw_match.get("info"), dict) else {}
    meta_extra = raw_match.get("_metatft") if isinstance(raw_match.get("_metatft"), dict) else {}

    pinfo_by_puuid: dict[str, dict[str, Any]] = {}
    for pi in meta_extra.get("participant_info") or []:
        if isinstance(pi, dict) and pi.get("puuid"):
            pinfo_by_puuid[str(pi["puuid"])] = pi

    focus_norm = _normalize_riot_id_text(focus_riot_id).lower()
    default_region = _region_code_from_match_or_server(match_id, fallback=region)

    participants_out: list[MatchLobbyParticipant] = []
    rating_nums: list[int] = []
    max_last_round = 0

    raw_parts = info.get("participants") or []
    for rp in raw_parts:
        if not isinstance(rp, dict):
            continue
        puuid = str(rp.get("puuid") or "")
        pinfo = pinfo_by_puuid.get(puuid) or {}

        g_name = _normalize_riot_id_text(rp.get("riotIdGameName"))
        t_line = _normalize_riot_id_text(rp.get("riotIdTagline"))
        if not g_name and pinfo.get("riot_id"):
            full_r = _normalize_riot_id_text(pinfo["riot_id"])
            if "#" in full_r:
                g_name, t_line = full_r.split("#", 1)
                g_name = g_name.strip()
                t_line = t_line.strip()
            else:
                g_name = full_r
        if not g_name:
            g_name = "Người chơi"
        riot_id_full = f"{g_name}#{t_line}" if t_line else g_name

        p_region = _region_code_from_match_or_server(
            str(pinfo.get("summoner_region") or ""),
            fallback=default_region,
        )
        icon_id = int(pinfo.get("profile_icon_id") or 29)
        s_level = int(pinfo.get("summoner_level") or 0)

        ranked_obj = pinfo.get("ranked") if isinstance(pinfo.get("ranked"), dict) else {}
        raw_r_text = str(ranked_obj.get("rating_text") or "")
        r_tier, _, _ = _parse_rating_text(raw_r_text)
        r_text_vi = _localize_rating_text(raw_r_text)
        if ranked_obj.get("rating_numeric") is not None:
            try:
                rating_nums.append(int(ranked_obj["rating_numeric"]))
            except (TypeError, ValueError):
                pass

        units_out: list[MatchUnit] = []
        unit_ids: list[str] = []
        unit_items_by_id: dict[str, list[str]] = {}
        team_cost = 0
        star_sum = 0

        for ru in rp.get("units") or []:
            if not isinstance(ru, dict):
                continue
            raw_cid = str(ru.get("character_id") or ru.get("key") or "")
            champ = catalog.resolve_champion(raw_cid) or (
                catalog.resolve_champion(str(ru.get("name") or "")) if ru.get("name") else None
            )
            cid = champ.id if champ else raw_cid
            if not cid:
                continue
            cname = champ.name if champ else str(ru.get("name") or cid)
            ccost = champ.cost if champ else max(1, int(ru.get("rarity") or 0) + 1)
            cicon = champ.icon_url if champ else ""
            conline = champ.online_icon_url if champ else ""
            star = max(1, min(3, int(ru.get("tier") or ru.get("star") or 1)))
            mult = 1 if star == 1 else (3 if star == 2 else 9)
            team_cost += ccost * mult
            star_sum += star

            item_ids: list[str] = []
            item_names: list[str] = []
            item_icons: list[str] = []
            item_online_icons: list[str] = []
            for raw_item in ru.get("itemNames") or ru.get("items") or []:
                clean_raw = _clean_item_key(raw_item)
                if not clean_raw:
                    continue
                it = catalog.resolve_item(clean_raw)
                if it is not None:
                    item_ids.append(it.id)
                    item_names.append(it.name)
                    item_icons.append(it.icon_url)
                    item_online_icons.append(it.online_icon_url)
                else:
                    item_ids.append(clean_raw)
                    item_names.append(clean_raw)
                    item_icons.append("")
                    item_online_icons.append("")

            if cid not in unit_ids:
                unit_ids.append(cid)
            if item_ids:
                unit_items_by_id[cid] = item_ids

            units_out.append(
                MatchUnit(
                    id=cid,
                    name=cname,
                    cost=ccost,
                    star=star,
                    icon_url=cicon,
                    online_icon_url=conline,
                    items=item_ids,
                    item_names=item_names,
                    item_icons=item_icons,
                    item_online_icons=item_online_icons,
                )
            )

        # Sort units cleanly: highest star & cost & itemized first
        units_out.sort(key=lambda u: (-len(u.items), -u.cost, -u.star, u.name))
        avg_star = round(star_sum / len(units_out), 2) if units_out else 1.0

        # Prefer Riot's real rp["traits"] (preserves emblem & augment bonuses);
        # fall back to StaticCatalog + equipped emblem items only when absent.
        trait_entries: list[tuple[MatchTrait, bool]] = []
        seen_tids: set[str] = set()
        for rtr in rp.get("traits") or []:
            if not isinstance(rtr, dict):
                continue
            tier_curr = int(rtr.get("tier_current") or 0)
            raw_style = int(rtr.get("style") or 0)
            if tier_curr <= 0 and raw_style <= 0:
                continue
            raw_tname = str(rtr.get("name") or "").strip()
            if not raw_tname or _is_rsc_pointer(raw_tname):
                continue
            t_obj = catalog.resolve_trait(raw_tname)
            tid_out = t_obj.id if t_obj else raw_tname
            if tid_out in seen_tids:
                continue
            seen_tids.add(tid_out)
            is_unique = bool(
                (t_obj and t_obj.is_unique)
                or raw_tname.lower().endswith(("uniquetrait", "superstartrait"))
            )
            style_out = raw_style if raw_style > 0 else max(1, tier_curr)
            trait_entries.append(
                (
                    MatchTrait(
                        id=tid_out,
                        name=t_obj.name if t_obj else raw_tname,
                        count=max(1, int(rtr.get("num_units") or 1)),
                        style=style_out,
                        icon_url=t_obj.icon_url if t_obj else "",
                        online_icon_url=t_obj.online_icon_url if t_obj else "",
                    ),
                    is_unique,
                )
            )

        if not trait_entries:
            emblem_counts = _extract_emblem_trait_counts(units_out, catalog)
            computed_traits = (
                _compute_traits_with_emblems(unit_ids, emblem_counts, catalog)
                if emblem_counts
                else catalog.compute_traits(unit_ids)
            )
            for tr in computed_traits:
                if tr.active_breakpoint is not None:
                    t_obj = catalog.traits.get(tr.id)
                    is_unique = bool((t_obj and t_obj.is_unique) or tr.style == 5)
                    if is_unique:
                        m_style = 3
                    elif tr.style >= 4:
                        m_style = 5
                    elif tr.style == 3:
                        m_style = 4
                    elif tr.style == 2:
                        m_style = 2
                    else:
                        m_style = 1
                    trait_entries.append(
                        (
                            MatchTrait(
                                id=tr.id,
                                name=tr.name,
                                count=tr.count,
                                style=m_style,
                                icon_url=tr.icon_url,
                                online_icon_url=tr.online_icon_url,
                            ),
                            is_unique,
                        )
                    )

        # Keep multi-unit core synergies ahead of 1-unit unique traits so unique traits
        # never crowd core traits off the top-8 display slice.
        trait_entries.sort(key=lambda pair: (1 if pair[1] else 0, -pair[0].style, -pair[0].count, pair[0].name))
        traits_out: list[MatchTrait] = [pair[0] for pair in trait_entries]

        augments_resolved: list[str] = []
        augment_ids_resolved: list[str] = []
        for raw_aug in rp.get("augments") or []:
            aug_str = str(raw_aug or "").strip()
            if not aug_str or _is_rsc_pointer(aug_str):
                continue
            aug_obj = catalog.resolve_augment_obj(aug_str) if hasattr(catalog, "resolve_augment_obj") else None
            if aug_obj is not None:
                augments_resolved.append(aug_obj.name)
                augment_ids_resolved.append(aug_obj.id)
            else:
                augments_resolved.append(catalog.resolve_augment(aug_str))
                augment_ids_resolved.append(aug_str)

        matched_comp, bis_align = _match_game_to_comp(unit_ids, unit_items_by_id, comps, catalog)
        last_rnd = int(rp.get("last_round") or 0)
        max_last_round = max(max_last_round, last_rnd)
        time_elim = int(round(float(rp.get("time_eliminated") or 0)))

        is_focus = False
        if focus_norm:
            if riot_id_full.lower() == focus_norm or g_name.lower() == focus_norm:
                is_focus = True

        participants_out.append(
            MatchLobbyParticipant(
                placement=max(1, min(8, int(rp.get("placement") or 8))),
                puuid=puuid,
                riot_id=riot_id_full,
                game_name=g_name,
                tag_line=t_line,
                region=p_region,
                profile_icon_id=icon_id,
                profile_icon_url=_profile_icon_url(icon_id),
                summoner_level=s_level,
                rank_text=r_text_vi,
                rank_tier=r_tier or "",
                rank_icon_url=_rank_icon_url(r_tier),
                is_focused_player=is_focus,
                level=int(rp.get("level") or 7),
                last_round=last_rnd,
                round_label=_format_tft_round(last_rnd),
                time_eliminated=time_elim,
                time_label=_format_duration_mmss(time_elim),
                gold_left=int(rp.get("gold_left") or 0),
                damage_dealt=int(rp.get("total_damage_to_players") or 0),
                players_eliminated=int(rp.get("players_eliminated") or 0),
                team_cost=team_cost,
                avg_star=avg_star,
                matched_comp_id=matched_comp.id if matched_comp else None,
                matched_comp_name=matched_comp.name if matched_comp else None,
                bis_alignment=bis_align,
                team_planner_code=catalog.build_team_planner_code(unit_ids),
                units=units_out,
                traits=traits_out[:8],
                augments=augments_resolved,
                augment_ids=augment_ids_resolved,
            )
        )

    participants_out.sort(key=lambda pt: (pt.placement, -pt.last_round, -pt.team_cost))

    # Derive lobby average rank text from median ranked participant if available
    lobby_avg_rating = ""
    if rating_nums:
        avg_r = sum(rating_nums) / len(rating_nums)
        # Pick participant whose rating_numeric is closest to the lobby mean
        best_r_text = ""
        best_diff = 1e9
        for pi in pinfo_by_puuid.values():
            rk = pi.get("ranked") if isinstance(pi.get("ranked"), dict) else {}
            if rk.get("rating_numeric") is not None and rk.get("rating_text"):
                diff = abs(int(rk["rating_numeric"]) - avg_r)
                if diff < best_diff:
                    best_diff = diff
                    best_r_text = str(rk["rating_text"])
        if best_r_text:
            lobby_avg_rating = _localize_rating_text(best_r_text)

    q_id = int(info.get("queue_id") or info.get("queueId") or 1100)
    duration_sec = int(round(float(info.get("game_length") or 0)))
    if not duration_sec and participants_out:
        duration_sec = max(pt.time_eliminated for pt in participants_out)
    avg_cost = (
        round(sum(pt.team_cost for pt in participants_out) / len(participants_out), 1)
        if participants_out
        else 0.0
    )

    return MatchDetailResponse(
        match_id=match_id,
        region=default_region,
        patch=str(meta_extra.get("patch") or catalog.patch or ""),
        queue_id=q_id,
        queue_name=_QUEUE_ID_LABELS.get(q_id, "Xếp hạng"),
        played_at=_timestamp_to_iso(info.get("game_datetime") or info.get("gameCreation")),
        duration_seconds=duration_sec,
        duration_label=_format_duration_mmss(duration_sec),
        lobby_avg_rating=lobby_avg_rating,
        avg_team_cost=avg_cost,
        max_round_label=_format_tft_round(max_last_round) if max_last_round else "",
        participants=participants_out,
    )


async def fetch_and_build_match_detail(
    match_id: str,
    comps: list[Comp],
    catalog: StaticCatalog,
    *,
    region: str = "vn",
    focus_riot_id: str = "",
    match_data_shard: str = "",
    settings: Settings | None = None,
) -> MatchDetailResponse:
    """Fetch and normalize full 8-player (Top 1..8) match breakdown."""
    raw = await fetch_raw_match_detail(
        match_id,
        match_data_shard=match_data_shard,
        settings=settings,
    )
    return build_match_detail_response(
        match_id,
        raw,
        comps,
        catalog,
        region=region,
        focus_riot_id=focus_riot_id,
    )


def estimate_tft_stage(elapsed_seconds: int) -> str:
    """Estimate the current TFT stage window from real elapsed game duration."""
    sec = max(0, int(elapsed_seconds or 0))
    if sec < 90:
        return "Vòng 1-1 ~ 1-3 (Mở màn)"
    if sec < 240:
        return "Vòng 2-1 ~ 2-3 (Lõi 1)"
    if sec < 420:
        return "Vòng 2-4 ~ 2-7 (Chợ & Quái)"
    if sec < 630:
        return "Vòng 3-1 ~ 3-3 (Lõi 2)"
    if sec < 810:
        return "Vòng 3-4 ~ 3-7 (Giữa trận)"
    if sec < 1050:
        return "Vòng 4-1 ~ 4-3 (Lõi 3 · Roll Lv.8)"
    if sec < 1260:
        return "Vòng 4-4 ~ 4-7 (Chốt khung)"
    if sec < 1560:
        return "Vòng 5-1 ~ 5-6 (Cuối trận)"
    if sec < 1860:
        return "Vòng 6-1 ~ 6-6 (Top 4)"
    return "Vòng 7-1+ (Chung kết)"


async def fetch_metatft_player_by_puuid(
    client: PoliteHttpClient,
    puuid: str,
    metatft_server: str,
) -> dict[str, Any] | None:
    """Fetch a lobby opponent's recent Set 19 summary by PUUID for live lobby scouting."""
    clean_puuid = (puuid or "").strip()
    if not clean_puuid:
        return None
    url = (
        f"https://api.metatft.com/public/profile/lookup_by_puuid/"
        f"{quote(metatft_server, safe='')}/{quote(clean_puuid, safe='')}"
        f"?source=full_profile&tft_set=TFTSet19"
    )
    try:
        payload = await client.get_json(url)
        if isinstance(payload, dict) and payload.get("summoner"):
            return payload
    except (UpstreamHttpError, CaptchaBlockedError):
        return None
    except Exception:
        return None
    return None


def _build_live_stage_timeline(elapsed_sec: int) -> list[LiveStageMilestone]:
    """Build estimated TFT Stage/Round milestone track for a live in-progress game."""
    checkpoints: list[tuple[str, str, str, int]] = [
        ("1-1", "Mở màn", "pve", 0),
        ("2-1", "Lõi #1", "augment", 125),
        ("2-4", "Đi chợ", "carousel", 300),
        ("3-2", "Lõi #2", "augment", 560),
        ("3-4", "Đi chợ", "carousel", 690),
        ("4-2", "Lõi #3", "augment", 940),
        ("4-4", "Đi chợ", "carousel", 1080),
        ("5-1", "Late Game", "combat", 1290),
        ("6-1", "Top 4", "combat", 1620),
    ]
    sec = max(0, int(elapsed_sec or 0))
    current_idx = 0
    for idx, (_, _, _, t_est) in enumerate(checkpoints):
        if sec >= t_est:
            current_idx = idx
    out: list[LiveStageMilestone] = []
    for idx, (st, lbl, kind, t_est) in enumerate(checkpoints):
        st_state = "done" if idx < current_idx else ("current" if idx == current_idx else "upcoming")
        out.append(
            LiveStageMilestone(
                stage=st,
                label=lbl,
                kind=kind,  # type: ignore[arg-type]
                est_seconds=t_est,
                state=st_state,  # type: ignore[arg-type]
            )
        )
    return out


def _format_epoch_ms_vn(epoch_ms: int) -> tuple[str, str]:
    """Return (ISO-UTC, 'HH:mm:ss · dd/MM' GMT+7 Vietnam time) for a millisecond epoch."""
    if not epoch_ms or epoch_ms <= 0:
        return "", ""
    try:
        dt_utc = datetime.fromtimestamp(float(epoch_ms) / 1000.0, tz=timezone.utc)
        iso_utc = dt_utc.isoformat(timespec="seconds").replace("+00:00", "Z")
        vn_str = dt_utc.astimezone(_VN_TZ).strftime("%H:%M:%S · %d/%m")
        return iso_utc, vn_str
    except Exception:
        return "", ""


def _build_live_lobby_coach_tips(
    *,
    elapsed_sec: int,
    participants: list[LiveLobbyPlayer],
    contested_comps: list[LiveLobbyContestedComp],
    contested_units: list[LiveLobbyContestedUnit],
) -> list[LiveCoachAlert]:
    """Generate real-time Set 19 KB tactical tips tailored to the current 8-player lobby & stage."""
    tips: list[LiveCoachAlert] = []
    focus = next((p for p in participants if p.is_focused_player), None)

    if contested_comps:
        top_c = contested_comps[0]
        tips.append(
            LiveCoachAlert(
                severity="warning" if top_c.contesters >= 3 else "tip",
                category="Tranh bài",
                title=f"Cảnh báo trùng bài: {top_c.comp_name} ({top_c.contesters} nhà hay đánh)",
                detail=f"Các nhà cùng thiên hướng: {', '.join(top_c.players)}. Dễ thiếu tướng 4 vàng ở Stage 4 nếu roll chậm.",
                action="Lên cấp 7–8 sớm hơn 1–2 vòng hoặc chuẩn bị bài Flex không bị tranh để xoay hướng.",
            )
        )

    if contested_units:
        top_u = contested_units[0]
        tips.append(
            LiveCoachAlert(
                severity="tip",
                category="Bể tướng",
                title=f"Tướng tủ hot trong phòng: {top_u.champion_name} ({top_u.contesters} nhà)",
                detail=f"Người chơi hay cầm: {', '.join(top_u.players)}.",
                action="Theo dõi mốc roll của các nhà này trước vòng 4-1 / 4-2 để tránh kẹt 1★.",
            )
        )

    if elapsed_sec < 480:
        tips.append(
            LiveCoachAlert(
                severity="tip",
                category="Nhịp độ Stage 2",
                title="Ưu tiên ghép đồ hiệu ứng giữ máu & lợi tức",
                detail="Mùa 19 đầu trận nên ghép sớm Quỷ Thư Morello, Thú Tượng Thạch Giáp, Cung Xanh hoặc Nỏ Sét — tránh ghép Cuồng Đao/Bùa Đỏ trên Đồ Tể.",
                action="Không mở khóa tướng kích hệ sớm nếu chưa bỏ vào sân ngay để tránh loãng bể tướng và hụt lợi tức.",
            )
        )
    elif elapsed_sec < 920:
        tips.append(
            LiveCoachAlert(
                severity="tip",
                category="Nhịp độ Stage 3",
                title="Chuẩn bị mốc Lõi #2 (3-2) & nhịp lên cấp 7/8",
                detail="Nếu đang chuỗi thắng dài hoặc dư tiền 8-Bit, có thể đột phá cấp 7 ở 3-3/3-5 để mở khóa 4 vàng sớm và đè máu lobby.",
                action="Giữ dàn tank Flex đa dụng (Amumu, K'Sante, Garen, Alistar, Rell) để xoay mượt sang bài 4–5 vàng.",
            )
        )
    else:
        tips.append(
            LiveCoachAlert(
                severity="tip",
                category="Late Game",
                title="Scout xếp bài khắc chế & hoàn thiện đồ cắt hồi máu",
                detail="Cuối trận Mùa 19 nhớ kiểm tra góc xếp Alistar (A2/A6), Janna (C2/C6), Locke (A3/A5) và tránh xếp solo tank nếu gặp Viego/Smeech.",
                action="Đảm bảo có Quỷ Thư / Bùa Đỏ cắt hồi máu dàn tank Vương Miện Hoàng Gia và giữ vị trí chủ lực an toàn.",
            )
        )

    if focus and focus.predicted_win_chance is not None:
        tips.append(
            LiveCoachAlert(
                severity="strength" if (focus.projected_rank or 8) <= 3 else "tip",
                category="Dự đoán phòng",
                title=f"Dự phóng phong độ: Hạng #{focus.projected_rank or '?'} · Top 1 ~{focus.predicted_win_chance:.1f}%",
                detail=f"Tính dựa trên phong độ 15 trận gần nhất của cả 8 nhà trong phòng (TB {focus.avg_placement if focus.avg_placement is not None else '?'}, Top 4 {focus.top4_rate if focus.top4_rate is not None else '?'}%).",
                action="Mở rộng lợi thế bằng cách giữ máu tốt Stage 2–3 và chọn Lõi giao tranh ở 4-2.",
            )
        )
    return tips[:4]


def _resolve_riot_match_end_time(
    info: dict[str, Any],
    *,
    now_sec: float | None = None,
) -> tuple[str, int | None]:
    """Compute (last_match_ended_at ISO UTC, last_match_minutes_ago) from Riot tft-match-v1 info.

    In Riot tft-match-v1, ``info.game_datetime`` is ALREADY the match END timestamp (ms),
    whereas ``info.gameCreation`` is the match START timestamp (ms). Only add ``game_length``
    when the timestamp came from ``gameCreation`` (or equals ``gameCreation`` within 60s),
    and always clamp ``end_sec <= now`` so ended_at is never in the future.
    """
    now_ts = time.time() if now_sec is None else float(now_sec)
    raw_dt = info.get("game_datetime")
    raw_creation = info.get("gameCreation")
    g_dt = float(raw_dt) if isinstance(raw_dt, (int, float)) and raw_dt > 0 else 0.0
    g_creation = float(raw_creation) if isinstance(raw_creation, (int, float)) and raw_creation > 0 else 0.0
    g_len_sec = max(0.0, float(info.get("game_length") or 0.0))

    if g_dt > 0:
        dt_sec = g_dt / 1000.0 if g_dt > 1e11 else g_dt
        if g_creation > 0:
            creation_sec = g_creation / 1000.0 if g_creation > 1e11 else g_creation
            if abs(dt_sec - creation_sec) <= 60.0 and g_len_sec > 0.0:
                end_sec = creation_sec + g_len_sec
            else:
                end_sec = dt_sec
        else:
            end_sec = dt_sec
    elif g_creation > 0:
        creation_sec = g_creation / 1000.0 if g_creation > 1e11 else g_creation
        end_sec = creation_sec + g_len_sec
    else:
        return "", None

    end_sec = min(end_sec, now_ts)
    ended_iso = (
        datetime.fromtimestamp(end_sec, tz=timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )
    mins_ago = max(0, int(round((now_ts - end_sec) / 60.0)))
    return ended_iso, mins_ago


async def _fetch_riot_live_standing(
    riot_client: httpx.AsyncClient,
    platform: str,
    riot_puuid: str,
) -> RiotLiveStanding | None:
    """Fetch official Riot tft-league-v1 + latest tft-match-v1 recency directly using RIOT_API_KEY."""
    if not riot_puuid:
        return None
    q_puuid = quote(riot_puuid, safe="")
    match_regional = _PLATFORM_TO_REGIONAL.get(platform, "sea")
    league_url = f"https://{platform.lower()}.api.riotgames.com/tft/league/v1/by-puuid/{q_puuid}"
    match_ids_url = f"https://{match_regional}.api.riotgames.com/tft/match/v1/matches/by-puuid/{q_puuid}/ids?count=1"

    try:
        league_resp, ids_resp = await asyncio.gather(
            riot_client.get(league_url),
            riot_client.get(match_ids_url),
            return_exceptions=True,
        )
    except Exception:
        return None

    tier = ""
    division = ""
    lp = 0
    wins = 0
    losses = 0
    hot_streak = False
    if isinstance(league_resp, httpx.Response) and league_resp.status_code == 200:
        try:
            entries = league_resp.json()
            if isinstance(entries, list):
                ranked_entry = next(
                    (e for e in entries if isinstance(e, dict) and e.get("queueType") == "RANKED_TFT"),
                    entries[0] if entries and isinstance(entries[0], dict) else None,
                )
                if ranked_entry:
                    tier = str(ranked_entry.get("tier") or "").upper()
                    division = str(ranked_entry.get("rank") or "")
                    lp = int(ranked_entry.get("leaguePoints") or 0)
                    wins = int(ranked_entry.get("wins") or 0)
                    losses = int(ranked_entry.get("losses") or 0)
                    hot_streak = bool(ranked_entry.get("hotStreak"))
        except Exception:
            pass

    last_match_id = ""
    last_ended_iso = ""
    mins_ago: int | None = None
    if isinstance(ids_resp, httpx.Response) and ids_resp.status_code == 200:
        try:
            ids_data = ids_resp.json()
            if isinstance(ids_data, list) and ids_data:
                last_match_id = str(ids_data[0] or "").strip()
        except Exception:
            pass

    if last_match_id:
        try:
            m_resp = await riot_client.get(
                f"https://{match_regional}.api.riotgames.com/tft/match/v1/matches/{quote(last_match_id, safe='')}"
            )
            if m_resp.status_code == 200:
                info = (m_resp.json() or {}).get("info") or {}
                if isinstance(info, dict):
                    last_ended_iso, mins_ago = _resolve_riot_match_end_time(info)
        except Exception:
            pass

    total_games = wins + losses
    # Riot tft-league-v1 counts Top 4 placements as wins and 5th-8th as losses.
    top4_rate = round((wins / total_games) * 100.0, 1) if total_games > 0 else 0.0
    tier_vi = _TIER_TIERS_VI.get(tier, tier.title()) if tier else ""
    if tier in {"MASTER", "GRANDMASTER", "CHALLENGER"}:
        rank_label = f"{tier_vi} · {lp} LP"
    elif tier_vi:
        rank_label = f"{tier_vi} {division} · {lp} LP".strip()
    else:
        rank_label = ""

    activity_hint = ""
    if mins_ago is not None:
        if mins_ago <= 15:
            activity_hint = f"Vừa xong ván {mins_ago} phút trước — rất có thể đang online / tìm trận mới"
        elif mins_ago <= 45:
            activity_hint = f"Hoạt động gần đây ({mins_ago} phút trước)"
        elif mins_ago < 1440:
            activity_hint = f"Ván gần nhất cách đây {mins_ago // 60} giờ"
        else:
            activity_hint = f"Ván gần nhất cách đây {mins_ago // 1440} ngày"

    if not rank_label and not last_match_id:
        return None
    return RiotLiveStanding(
        tier=tier,
        division=division,
        rank_label=rank_label,
        lp=lp,
        wins=wins,
        losses=losses,
        win_rate=top4_rate,
        top4_rate=top4_rate,
        hot_streak=hot_streak,
        last_match_id=last_match_id,
        last_match_ended_at=last_ended_iso,
        last_match_minutes_ago=mins_ago,
        activity_hint=activity_hint,
    )


def _summarize_mt_profile_for_live(
    mt_payload: dict[str, Any] | None,
    comps: list[Comp],
    catalog: StaticCatalog,
) -> dict[str, Any]:
    """Extract rank, recent placement, win rate, likely comps, preferred items/augments, and carries."""
    if not isinstance(mt_payload, dict):
        return {}

    ranked = mt_payload.get("ranked") if isinstance(mt_payload.get("ranked"), dict) else {}
    raw_rating = str(ranked.get("rating_text") or "")
    tier, _, _ = _parse_rating_text(raw_rating)
    rating_num = ranked.get("rating_numeric")
    rank_text = _localize_rating_text(raw_rating)

    raw_matches = mt_payload.get("matches") or []
    recent = [m for m in raw_matches if isinstance(m, dict)][:15]
    placements: list[int] = []
    comp_counter: Counter[str] = Counter()
    comp_id_by_name: dict[str, tuple[str, str]] = {}
    unit_counter: Counter[str] = Counter()
    item_counter: Counter[str] = Counter()
    aug_counter: Counter[str] = Counter()

    comp_unit_sets = [
        (c, {catalog.resolve_champion(cid).id if catalog.resolve_champion(cid) else cid for cid in c.champions})
        for c in comps
        if c.champions
    ]
    for m in recent:
        pl = int(m.get("placement") or 0)
        if 1 <= pl <= 8:
            placements.append(pl)
        summary = m.get("summary") if isinstance(m.get("summary"), dict) else {}
        unit_ids: list[str] = []
        for raw_aug in summary.get("augments") or []:
            if not raw_aug:
                continue
            aug = catalog.augments.get(str(raw_aug))
            aug_label = (aug.name_vi or aug.name) if aug else str(raw_aug).split("_")[-1]
            if aug_label:
                aug_counter[aug_label] += 1
        for u in summary.get("units") or []:
            if not isinstance(u, dict):
                continue
            raw_cid = str(u.get("character_id") or "")
            ch = catalog.resolve_champion(raw_cid)
            if not ch:
                continue
            unit_ids.append(ch.id)
            raw_items = u.get("itemNames") or []
            for raw_it in raw_items:
                it = catalog.resolve_item(str(raw_it))
                if it and (it.components or it.category in {"emblem", "artifact", "radiant"}):
                    item_counter[it.name_vi or it.name] += 1
            item_cnt = len(raw_items)
            if item_cnt >= 2 or ch.cost >= 4:
                unit_counter[ch.id] += 2 if item_cnt >= 2 else 1
        if unit_ids:
            u_set = set(unit_ids)
            best_comp: Comp | None = None
            best_ov = 0
            for c, c_set in comp_unit_sets:
                ov = len(u_set & c_set)
                if ov > best_ov:
                    best_ov = ov
                    best_comp = c
            if best_comp and best_ov >= 3:
                comp_counter[best_comp.name] += 1
                comp_id_by_name[best_comp.name] = (best_comp.id, best_comp.tier)

    recent_games = len(placements)
    avg_pl = round(sum(placements) / recent_games, 2) if recent_games else None
    top4_rate = round(sum(1 for x in placements if x <= 4) / recent_games * 100.0, 1) if recent_games else None
    win_rate = round(sum(1 for x in placements if x == 1) / recent_games * 100.0, 1) if recent_games else None

    top_comps = comp_counter.most_common(2)
    likely_comps = [name for name, _ in top_comps]
    playstyle_badge = ""
    if recent_games >= 4 and top_comps:
        top1_share = top_comps[0][1] / recent_games
        top2_share = sum(cnt for _, cnt in top_comps) / recent_games
        if top1_share >= 0.45:
            playstyle_badge = "One-Trick"
        elif top2_share >= 0.65:
            playstyle_badge = "Chuyên 2 bài"
        else:
            playstyle_badge = "Linh hoạt"

    fav_units: list[MatchUnit] = []
    for cid, _ in unit_counter.most_common(3):
        ch = catalog.champions.get(cid)
        if not ch:
            continue
        fav_units.append(
            MatchUnit(
                id=ch.id,
                name=ch.name_vi or ch.name,
                cost=ch.cost,
                star=2,
                icon_url=ch.icon_url,
                online_icon_url=ch.online_icon_url,
            )
        )

    return {
        "rank_text": rank_text,
        "rank_tier": (tier or "").upper(),
        "rating_numeric": int(rating_num) if rating_num is not None else None,
        "raw_rating": raw_rating,
        "avg_placement": avg_pl,
        "top4_rate": top4_rate,
        "win_rate": win_rate,
        "recent_games": recent_games,
        "recent_placements": placements[:5],
        "playstyle_badge": playstyle_badge,
        "likely_comps": likely_comps,
        "preferred_items": [name for name, _ in item_counter.most_common(3)],
        "preferred_augments": [name for name, _ in aug_counter.most_common(3)],
        "comp_id_by_name": comp_id_by_name,
        "favorite_units": fav_units,
    }


def build_live_match_response(
    active_game: dict[str, Any],
    *,
    participant_profiles: dict[str, dict[str, Any]],
    comps: list[Comp],
    catalog: StaticCatalog,
    region: str,
    platform: str,
    focus_riot_id: str = "",
    focus_puuid: str = "",
    now_epoch_sec: float | None = None,
    riot_standing: RiotLiveStanding | None = None,
    telemetry_room_code: str = "",
    telemetry_phase: str = "",
    telemetry_verified: bool = False,
) -> LiveMatchResponse:
    """Transform a Riot spectator-tft-v5 ActiveGame payload + opponent summaries into LiveMatchResponse."""
    now_ts = float(now_epoch_sec if now_epoch_sec is not None else time.time())
    game_start_ms = int(active_game.get("gameStartTime") or 0)
    raw_len = int(active_game.get("gameLength") or 0)
    elapsed_sec = raw_len
    if game_start_ms > 0:
        calc = int(round(now_ts - (game_start_ms / 1000.0)))
        if calc > 0:
            elapsed_sec = max(elapsed_sec, calc)
    elapsed_sec = max(0, elapsed_sec)
    started_iso, started_vn = _format_epoch_ms_vn(game_start_ms)

    observers = active_game.get("observers") if isinstance(active_game.get("observers"), dict) else {}
    enc_key = str(observers.get("encryptionKey") or "").strip()

    q_id = int(active_game.get("gameQueueConfigId") or 1100)
    queue_name = _QUEUE_ID_LABELS.get(q_id, "Đấu Trường Chân Lý")
    focus_clean = _normalize_riot_id_text(focus_riot_id)
    focus_norm = focus_clean.lower()
    focus_puuid_clean = (focus_puuid or "").strip()

    participants_out: list[LiveLobbyPlayer] = []
    strength_scores: list[float] = []
    comp_players: dict[str, list[str]] = {}
    comp_meta: dict[str, tuple[str, str]] = {}
    unit_players: dict[str, list[str]] = {}
    unit_meta: dict[str, MatchUnit] = {}
    ratings_for_avg: list[tuple[int, str]] = []

    raw_parts = active_game.get("participants") or []
    anon_idx = 0
    for rp in raw_parts:
        if not isinstance(rp, dict):
            continue
        puuid = str(rp.get("puuid") or "").strip()
        raw_rid = _normalize_riot_id_text(rp.get("riotId"))
        is_streamer = not puuid or not raw_rid
        if "#" in raw_rid:
            g_name, t_line = raw_rid.split("#", 1)
            g_name = g_name.strip()
            t_line = t_line.strip()
        else:
            g_name = raw_rid
            t_line = ""
        if not g_name:
            anon_idx += 1
            g_name = f"Ẩn danh #{anon_idx}"
        full_rid = f"{g_name}#{t_line}" if t_line else g_name
        icon_id = int(rp.get("profileIconId") or 29)
        is_focus = bool(
            (focus_puuid_clean and puuid and puuid == focus_puuid_clean)
            or (focus_norm and (full_rid.lower() == focus_norm or g_name.lower() == focus_norm))
        )

        mt_prof = (
            (participant_profiles.get(puuid) if puuid else None)
            or participant_profiles.get(full_rid.lower())
            or participant_profiles.get(full_rid)
        )
        summary = _summarize_mt_profile_for_live(mt_prof, comps, catalog)
        rating_num = summary.get("rating_numeric")
        if rating_num is not None and summary.get("raw_rating"):
            ratings_for_avg.append((int(rating_num), str(summary["raw_rating"])))

        likely_comps = list(summary.get("likely_comps") or [])
        for cname in likely_comps:
            comp_players.setdefault(cname, []).append(g_name)
            if cname in (summary.get("comp_id_by_name") or {}):
                comp_meta[cname] = summary["comp_id_by_name"][cname]

        fav_units: list[MatchUnit] = list(summary.get("favorite_units") or [])
        for fu in fav_units:
            unit_players.setdefault(fu.id, []).append(g_name)
            unit_meta[fu.id] = fu

        # Composite lobby strength score for transparent win/top4 projection
        avg_pl_val = float(summary["avg_placement"]) if summary.get("avg_placement") is not None else 4.5
        wr_val = float(summary["win_rate"]) if summary.get("win_rate") is not None else 12.5
        r_bonus = ((int(rating_num) - 1800) / 700.0) if rating_num is not None else 0.0
        strength = (4.5 - avg_pl_val) * 0.72 + ((wr_val - 12.5) / 25.0) * 0.35 + r_bonus * 0.4
        strength_scores.append(strength)

        participants_out.append(
            LiveLobbyPlayer(
                puuid=puuid,
                riot_id=full_rid,
                game_name=g_name,
                tag_line=t_line,
                region=region,
                team_id=int(rp.get("teamId") or 0),
                profile_icon_id=icon_id,
                profile_icon_url=_profile_icon_url(icon_id),
                is_focused_player=is_focus,
                is_streamer_mode=is_streamer,
                rank_text=str(summary.get("rank_text") or ""),
                rank_tier=str(summary.get("rank_tier") or ""),
                avg_placement=summary.get("avg_placement"),
                top4_rate=summary.get("top4_rate"),
                win_rate=summary.get("win_rate"),
                recent_games=int(summary.get("recent_games") or 0),
                recent_placements=list(summary.get("recent_placements") or []),
                playstyle_badge="Streamer Mode" if is_streamer else str(summary.get("playstyle_badge") or ""),
                likely_comps=likely_comps,
                preferred_items=list(summary.get("preferred_items") or []),
                preferred_augments=list(summary.get("preferred_augments") or []),
                favorite_units=fav_units,
            )
        )

    # Softmax normalize predicted Win Rate (sums to 100%) and Top-4 probability across the lobby
    if participants_out:
        max_s = max(strength_scores) if strength_scores else 0.0
        exps = [math.exp(max(-4.0, min(4.0, s - max_s))) for s in strength_scores]
        sum_exp = sum(exps) or 1.0
        ranked_indices = sorted(range(len(participants_out)), key=lambda idx: -strength_scores[idx])
        proj_rank_by_idx = {idx: rank + 1 for rank, idx in enumerate(ranked_indices)}
        for idx, p_obj in enumerate(participants_out):
            w_pct = round((exps[idx] / sum_exp) * 100.0, 1)
            t4_pct = round(max(12.0, min(88.0, 50.0 + strength_scores[idx] * 22.0)), 1)
            p_obj.predicted_win_chance = w_pct
            p_obj.predicted_top4_chance = t4_pct
            p_obj.projected_rank = proj_rank_by_idx[idx]

    participants_out.sort(
        key=lambda p: (
            0 if p.is_focused_player else 1,
            p.projected_rank if p.projected_rank is not None else 9,
            p.game_name.lower(),
        )
    )

    lobby_avg_rating = ""
    if ratings_for_avg:
        avg_r = sum(n for n, _ in ratings_for_avg) / len(ratings_for_avg)
        closest = min(ratings_for_avg, key=lambda pair: abs(pair[0] - avg_r))
        lobby_avg_rating = _localize_rating_text(closest[1])

    contested_comps = [
        LiveLobbyContestedComp(
            comp_id=comp_meta.get(cname, ("", ""))[0],
            comp_name=cname,
            tier=comp_meta.get(cname, ("", ""))[1],
            contesters=len(names),
            players=names[:6],
        )
        for cname, names in sorted(comp_players.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if len(names) >= 2
    ][:4]
    contested_units = [
        LiveLobbyContestedUnit(
            champion_id=uid,
            champion_name=unit_meta[uid].name,
            cost=unit_meta[uid].cost,
            icon_url=unit_meta[uid].icon_url,
            online_icon_url=unit_meta[uid].online_icon_url,
            contesters=len(names),
            players=names[:6],
        )
        for uid, names in sorted(unit_players.items(), key=lambda kv: (-len(kv[1]), -unit_meta[kv[0]].cost, kv[0]))
        if len(names) >= 2
    ][:6]

    stage_timeline = _build_live_stage_timeline(elapsed_sec)
    lobby_coach_tips = _build_live_lobby_coach_tips(
        elapsed_sec=elapsed_sec,
        participants=participants_out,
        contested_comps=contested_comps,
        contested_units=contested_units,
    )

    return LiveMatchResponse(
        status="in_game",
        in_game=True,
        online_status="in_game",
        online_label="ONLINE · ĐANG TRONG TRẬN",
        riot_api_configured=True,
        checked_at=_utc_iso_now(),
        region=region,
        platform=platform,
        riot_id=focus_clean or focus_riot_id,
        puuid=focus_puuid_clean,
        game_id=str(active_game.get("gameId") or ""),
        queue_id=q_id,
        queue_name=queue_name,
        game_start_time=game_start_ms,
        started_at_iso=started_iso,
        started_at_vn=started_vn,
        elapsed_seconds=elapsed_sec,
        elapsed_label=_format_duration_mmss(elapsed_sec),
        estimated_stage=estimate_tft_stage(elapsed_sec),
        lobby_avg_rating=lobby_avg_rating,
        spectator_encryption_key=enc_key,
        stage_timeline=stage_timeline,
        lobby_coach_tips=lobby_coach_tips,
        riot_standing=riot_standing,
        telemetry_room_code=telemetry_room_code,
        telemetry_phase=telemetry_phase,
        telemetry_verified=telemetry_verified,
        participants=participants_out,
        contested_comps=contested_comps,
        contested_units=contested_units,
        note=(
            "Trận đấu đang diễn ra trực tiếp qua Riot Spectator v5. "
            "Riot khóa số vàng/lõi/bàn cờ giữa trận từ xa để chống gian lận — hãy kết nối Phòng Live Telemetry (PC Companion) để xem trực tiếp từng vòng đấu, vàng, 3 lõi, đồ và xếp bài 4×7 theo thời gian thực."
        ),
    )


def _cache_live_match_result(cache_key: str, now_mono: float, result: LiveMatchResponse) -> None:
    """Insert into _LIVE_MATCH_CACHE while enforcing _LIVE_MATCH_CACHE_MAX eviction."""
    if cache_key not in _LIVE_MATCH_CACHE and len(_LIVE_MATCH_CACHE) >= _LIVE_MATCH_CACHE_MAX:
        oldest = min(_LIVE_MATCH_CACHE, key=lambda k: _LIVE_MATCH_CACHE[k][0])
        _LIVE_MATCH_CACHE.pop(oldest, None)
    _LIVE_MATCH_CACHE[cache_key] = (now_mono, result)


def _cache_riot_puuid(
    cache_key: tuple[str, str],
    now_mono: float,
    key_fp: str,
    riot_puuid: str,
) -> None:
    """Insert into bounded _RIOT_PUUID_CACHE keyed by (platform, riot_id_lower)."""
    if cache_key not in _RIOT_PUUID_CACHE and len(_RIOT_PUUID_CACHE) >= _RIOT_PUUID_CACHE_MAX:
        oldest = min(_RIOT_PUUID_CACHE, key=lambda k: _RIOT_PUUID_CACHE[k][0])
        _RIOT_PUUID_CACHE.pop(oldest, None)
    _RIOT_PUUID_CACHE[cache_key] = (now_mono, key_fp, riot_puuid)


def _online_status_from_signals(
    telemetry_phase: str,
    standing: RiotLiveStanding | None,
    *,
    telemetry_verified: bool = False,
) -> tuple[str, str]:
    """Resolve honest online status + Vietnamese label from verified PC Companion telemetry & Riot recency.

    Anti-spoof guard: unverified manual/sandbox rooms (``companion_connected=False``) NEVER override
    online_status / in_game presence on ``/player``.
    """
    if telemetry_verified:
        if telemetry_phase in ("in_game", "loading"):
            return "in_game", "ONLINE · ĐANG TRONG TRẬN (Live Telemetry)"
        if telemetry_phase == "spectating":
            return "spectating", "ONLINE · ĐANG THEO DÕI TRẬN (Live Telemetry)"
        if telemetry_phase == "matchmaking":
            return "matchmaking", "ONLINE · ĐANG TÌM TRẬN"
        if telemetry_phase == "lobby":
            return "in_lobby", "ONLINE · ĐANG Ở SẢNH CHỜ"
    if standing and standing.last_match_minutes_ago is not None and standing.last_match_minutes_ago <= 25:
        return "recently_active", f"HOẠT ĐỘNG GẦN ĐÂY · Vừa xong ván {standing.last_match_minutes_ago} phút trước"
    return "offline_or_unknown", "CHƯA VÀO TRẬN (Riot ẩn trạng thái online ngoài sảnh chờ)"


async def fetch_live_match_scout(
    riot_id: str,
    region: str,
    comps: list[Comp],
    catalog: StaticCatalog,
    *,
    puuid: str = "",
    refresh: bool = False,
    settings: Settings | None = None,
) -> LiveMatchResponse:
    """Check if a player is currently in an active TFT match via Riot API + active Live Telemetry Room."""
    _ = puuid  # Never feed third-party PUUIDs (encrypted per API key) to Riot spectator-tft-v5
    cfg = settings or get_settings()
    raw_reg_norm = normalize_region(region)
    region_was_auto = raw_reg_norm == "auto"
    reg_norm = "vn" if region_was_auto else raw_reg_norm
    _, platform = REGION_MAP.get(reg_norm, ("vn", "VN2"))
    clean_rid = _normalize_riot_id_text(riot_id)
    name, tag = parse_riot_id(clean_rid)

    # Check if this player has an active Live Telemetry Room (only companion_connected=True may promote online/in_game)
    active_room = await live_session_manager.find_by_riot_id(clean_rid)
    tel_code = active_room.room_code if active_room else ""
    tel_phase = active_room.client_phase if active_room else ""
    tel_verified = bool(active_room and active_room.companion_connected)

    if not cfg.riot_api_key:
        online_st, online_lbl = _online_status_from_signals(
            tel_phase, None, telemetry_verified=tel_verified
        )
        return LiveMatchResponse(
            status="riot_key_required",
            in_game=bool(tel_verified and tel_phase in ("in_game", "loading")),
            online_status=online_st,  # type: ignore[arg-type]
            online_label=online_lbl,
            riot_api_configured=False,
            checked_at=_utc_iso_now(),
            region=reg_norm,
            platform=platform,
            riot_id=clean_rid,
            puuid="",
            telemetry_room_code=tel_code,
            telemetry_phase=tel_phase,
            telemetry_verified=tel_verified,
            note=(
                "Backend chưa cấu hình RIOT_API_KEY để kiểm tra trực tiếp qua Riot Spectator v5. "
                "Bạn vẫn có thể mở Phòng Live Telemetry (PC Companion) để chiếu trực tiếp từng vòng đấu ngay bây giờ."
            ),
        )

    # Resolve name-only queries (without #Tag) via public search index before calling Riot account-v1
    if not tag:
        candidates = [
            c
            for c in await search_players_by_name(
                name,
                region="auto" if region_was_auto else reg_norm,
                limit=5,
                settings=cfg,
            )
            if str(c.region or "").strip().lower() in REGION_MAP
        ]
        if candidates:
            primary = candidates[0]
            name = _normalize_riot_id_text(primary.game_name)
            tag = _normalize_riot_id_text(primary.tag_line)
            clean_rid = _normalize_riot_id_text(primary.riot_id)
            if region_was_auto:
                reg_norm = REGION_MAP[primary.region.strip().lower()][0]
                _, platform = REGION_MAP[reg_norm]
            if not active_room or not tel_verified:
                resolved_room = await live_session_manager.find_by_riot_id(clean_rid)
                if resolved_room and (not active_room or resolved_room.companion_connected):
                    active_room = resolved_room
                    tel_code = active_room.room_code
                    tel_phase = active_room.client_phase
                    tel_verified = bool(active_room.companion_connected)

    if not tag:
        online_st, online_lbl = _online_status_from_signals(
            tel_phase, None, telemetry_verified=tel_verified
        )
        return LiveMatchResponse(
            status="unavailable",
            in_game=bool(tel_verified and tel_phase in ("in_game", "loading")),
            online_status=online_st,  # type: ignore[arg-type]
            online_label=online_lbl,
            riot_api_configured=True,
            checked_at=_utc_iso_now(),
            region=reg_norm,
            platform=platform,
            riot_id=clean_rid,
            telemetry_room_code=tel_code,
            telemetry_phase=tel_phase,
            telemetry_verified=tel_verified,
            note=f"Không tìm thấy #Tag cho '{name}' để tra cứu Riot account-v1.",
        )

    canonical_rid = f"{name}#{tag}"
    if not active_room or not tel_verified:
        resolved_room = await live_session_manager.find_by_riot_id(canonical_rid)
        if resolved_room and (not active_room or resolved_room.companion_connected):
            active_room = resolved_room
            tel_code = active_room.room_code
            tel_phase = active_room.client_phase
            tel_verified = bool(active_room.companion_connected)

    verified_in_game = bool(tel_verified and tel_phase in ("in_game", "loading"))
    cache_key = f"{platform}:{canonical_rid.lower()}"
    now_mono = time.monotonic()
    if not refresh and not tel_code:
        cached = _LIVE_MATCH_CACHE.get(cache_key)
        if cached and (now_mono - cached[0]) < cfg.live_match_cache_ttl_seconds:
            return cached[1]

    # Step 1: ALWAYS resolve PUUID via Riot account-v1 on asia/americas/europe (NEVER sea)
    key_fp = hashlib.sha256(cfg.riot_api_key.encode("utf-8")).hexdigest()[:12]
    puuid_cache_key = (platform, canonical_rid.lower())
    riot_puuid = ""
    cached_puuid = _RIOT_PUUID_CACHE.get(puuid_cache_key)
    if (
        cached_puuid
        and cached_puuid[1] == key_fp
        and (now_mono - cached_puuid[0]) < _RIOT_PUUID_CACHE_TTL_SEC
    ):
        riot_puuid = cached_puuid[2]

    riot_headers = {"X-Riot-Token": cfg.riot_api_key, "Accept": "application/json"}
    riot_standing: RiotLiveStanding | None = None
    async with httpx.AsyncClient(
        timeout=min(cfg.source_timeout_seconds, 10.0),
        headers=riot_headers,
        transport=make_async_transport(),
    ) as riot_client:
        if not riot_puuid:
            account_regional = _PLATFORM_TO_ACCOUNT_REGIONAL.get(platform, "asia")
            acc_url = (
                f"https://{account_regional}.api.riotgames.com/riot/account/v1/accounts/"
                f"by-riot-id/{quote(name, safe='')}/{quote(tag, safe='')}"
            )
            try:
                acc_resp = await riot_client.get(acc_url)
            except Exception as exc:
                log.warning("riot account-v1 lookup failed", extra={"error": str(exc)})
                online_st, online_lbl = _online_status_from_signals(
                    tel_phase, None, telemetry_verified=tel_verified
                )
                return LiveMatchResponse(
                    status="unavailable",
                    in_game=verified_in_game,
                    online_status=online_st,  # type: ignore[arg-type]
                    online_label=online_lbl,
                    riot_api_configured=True,
                    checked_at=_utc_iso_now(),
                    region=reg_norm,
                    platform=platform,
                    riot_id=canonical_rid,
                    telemetry_room_code=tel_code,
                    telemetry_phase=tel_phase,
                    telemetry_verified=tel_verified,
                    note="Không thể kết nối Riot account-v1 để xác thực Riot ID lúc này.",
                )

            if acc_resp.status_code == 200:
                acc_json = acc_resp.json()
                riot_puuid = str(acc_json.get("puuid") or "").strip()
                if riot_puuid:
                    _cache_riot_puuid(puuid_cache_key, now_mono, key_fp, riot_puuid)
            elif acc_resp.status_code in (401, 403):
                online_st, online_lbl = _online_status_from_signals(
                    tel_phase, None, telemetry_verified=tel_verified
                )
                return LiveMatchResponse(
                    status="unavailable",
                    in_game=verified_in_game,
                    online_status=online_st,  # type: ignore[arg-type]
                    online_label=online_lbl,
                    riot_api_configured=True,
                    checked_at=_utc_iso_now(),
                    region=reg_norm,
                    platform=platform,
                    riot_id=canonical_rid,
                    telemetry_room_code=tel_code,
                    telemetry_phase=tel_phase,
                    telemetry_verified=tel_verified,
                    note="RIOT_API_KEY đã hết hạn (Development Key hết hạn sau 24h) hoặc không hợp lệ.",
                )
            elif acc_resp.status_code == 404:
                online_st, online_lbl = _online_status_from_signals(
                    tel_phase, None, telemetry_verified=tel_verified
                )
                return LiveMatchResponse(
                    status="unavailable",
                    in_game=verified_in_game,
                    online_status=online_st,  # type: ignore[arg-type]
                    online_label=online_lbl,
                    riot_api_configured=True,
                    checked_at=_utc_iso_now(),
                    region=reg_norm,
                    platform=platform,
                    riot_id=canonical_rid,
                    telemetry_room_code=tel_code,
                    telemetry_phase=tel_phase,
                    telemetry_verified=tel_verified,
                    note=f"Không tìm thấy Riot ID '{canonical_rid}' trên máy chủ Riot.",
                )
            elif acc_resp.status_code == 429:
                online_st, online_lbl = _online_status_from_signals(
                    tel_phase, None, telemetry_verified=tel_verified
                )
                return LiveMatchResponse(
                    status="unavailable",
                    in_game=verified_in_game,
                    online_status=online_st,  # type: ignore[arg-type]
                    online_label=online_lbl,
                    riot_api_configured=True,
                    checked_at=_utc_iso_now(),
                    region=reg_norm,
                    platform=platform,
                    riot_id=canonical_rid,
                    telemetry_room_code=tel_code,
                    telemetry_phase=tel_phase,
                    telemetry_verified=tel_verified,
                    note="Riot API đang giới hạn tần suất (HTTP 429). Vui lòng thử lại sau vài giây.",
                )

        if not riot_puuid:
            online_st, online_lbl = _online_status_from_signals(
                tel_phase, None, telemetry_verified=tel_verified
            )
            return LiveMatchResponse(
                status="unavailable",
                in_game=verified_in_game,
                online_status=online_st,  # type: ignore[arg-type]
                online_label=online_lbl,
                riot_api_configured=True,
                checked_at=_utc_iso_now(),
                region=reg_norm,
                platform=platform,
                riot_id=canonical_rid,
                telemetry_room_code=tel_code,
                telemetry_phase=tel_phase,
                telemetry_verified=tel_verified,
                note="Không xác định được mã định danh PUUID để kiểm tra trận đang diễn ra.",
            )

        # Step 2: Concurrently query Riot spectator-tft-v5 AND official Riot tft-league/match standing
        spec_url = (
            f"https://{platform.lower()}.api.riotgames.com/lol/spectator/tft/v5/"
            f"active-games/by-puuid/{quote(riot_puuid, safe='')}"
        )
        spec_res, standing_res = await asyncio.gather(
            riot_client.get(spec_url),
            _fetch_riot_live_standing(riot_client, platform, riot_puuid),
            return_exceptions=True,
        )
        if isinstance(standing_res, RiotLiveStanding):
            riot_standing = standing_res

        if isinstance(spec_res, Exception):
            log.warning("riot spectator-tft-v5 request error", extra={"platform": platform, "error": str(spec_res)})
            online_st, online_lbl = _online_status_from_signals(
                tel_phase, riot_standing, telemetry_verified=tel_verified
            )
            return LiveMatchResponse(
                status="unavailable",
                in_game=verified_in_game,
                online_status=online_st,  # type: ignore[arg-type]
                online_label=online_lbl,
                riot_api_configured=True,
                checked_at=_utc_iso_now(),
                region=reg_norm,
                platform=platform,
                riot_id=canonical_rid,
                puuid=riot_puuid,
                riot_standing=riot_standing,
                telemetry_room_code=tel_code,
                telemetry_phase=tel_phase,
                telemetry_verified=tel_verified,
                note="Không thể kết nối Riot Spectator API lúc này.",
            )

        spec_resp = spec_res

        if spec_resp.status_code == 404:
            online_st, online_lbl = _online_status_from_signals(
                tel_phase, riot_standing, telemetry_verified=tel_verified
            )
            res = LiveMatchResponse(
                status="not_in_game",
                in_game=verified_in_game,
                online_status=online_st,  # type: ignore[arg-type]
                online_label=online_lbl,
                riot_api_configured=True,
                checked_at=_utc_iso_now(),
                region=reg_norm,
                platform=platform,
                riot_id=canonical_rid,
                puuid=riot_puuid,
                riot_standing=riot_standing,
                telemetry_room_code=tel_code,
                telemetry_phase=tel_phase,
                telemetry_verified=tel_verified,
                note="Người chơi hiện không ở trong trận Đấu Trường Chân Lý nào.",
            )
            if not tel_code:
                _cache_live_match_result(cache_key, now_mono, res)
            return res

        if spec_resp.status_code == 400:
            _RIOT_PUUID_CACHE.pop(puuid_cache_key, None)
            online_st, online_lbl = _online_status_from_signals(
                tel_phase, riot_standing, telemetry_verified=tel_verified
            )
            return LiveMatchResponse(
                status="unavailable",
                in_game=verified_in_game,
                online_status=online_st,  # type: ignore[arg-type]
                online_label=online_lbl,
                riot_api_configured=True,
                checked_at=_utc_iso_now(),
                region=reg_norm,
                platform=platform,
                riot_id=canonical_rid,
                puuid=riot_puuid,
                riot_standing=riot_standing,
                telemetry_room_code=tel_code,
                telemetry_phase=tel_phase,
                telemetry_verified=tel_verified,
                note="Riot Spectator API từ chối PUUID (HTTP 400). Vui lòng thử kiểm tra lại.",
            )

        if spec_resp.status_code in (401, 403):
            online_st, online_lbl = _online_status_from_signals(
                tel_phase, riot_standing, telemetry_verified=tel_verified
            )
            res = LiveMatchResponse(
                status="dev_key_limited",
                in_game=verified_in_game,
                online_status=online_st,  # type: ignore[arg-type]
                online_label=online_lbl,
                riot_api_configured=True,
                checked_at=_utc_iso_now(),
                region=reg_norm,
                platform=platform,
                riot_id=canonical_rid,
                puuid=riot_puuid,
                riot_standing=riot_standing,
                telemetry_room_code=tel_code,
                telemetry_phase=tel_phase,
                telemetry_verified=tel_verified,
                note=(
                    "Đã xác thực Riot API chính thức (đọc trực tiếp Rank/LP, tỉ lệ Top 4 & trận vừa kết thúc). "
                    "Quyền check 'Đang trong trận' từ xa (spectator-tft-v5) đang chờ Riot duyệt Production Key — "
                    "hiện tại bạn có thể mở Phòng Live Telemetry + PC Companion để chiếu trực tiếp từng vòng đấu ngay lập tức."
                ),
            )
            if not tel_code:
                _cache_live_match_result(cache_key, now_mono, res)
            return res

        if spec_resp.status_code != 200:
            online_st, online_lbl = _online_status_from_signals(
                tel_phase, riot_standing, telemetry_verified=tel_verified
            )
            return LiveMatchResponse(
                status="unavailable",
                in_game=verified_in_game,
                online_status=online_st,  # type: ignore[arg-type]
                online_label=online_lbl,
                riot_api_configured=True,
                checked_at=_utc_iso_now(),
                region=reg_norm,
                platform=platform,
                riot_id=canonical_rid,
                puuid=riot_puuid,
                riot_standing=riot_standing,
                telemetry_room_code=tel_code,
                telemetry_phase=tel_phase,
                telemetry_verified=tel_verified,
                note=f"Riot Spectator API tạm thời phản hồi HTTP {spec_resp.status_code}.",
            )

        active_game = spec_resp.json()

    # Step 3: Enrich live lobby participants concurrently via lookup_by_riotid (not key-scoped PUUID)
    opp_targets: list[tuple[str, str, str, str]] = []
    for rp in (active_game.get("participants") or [])[:8]:
        if not isinstance(rp, dict):
            continue
        rp_puuid = str(rp.get("puuid") or "").strip()
        raw_rid = _normalize_riot_id_text(rp.get("riotId"))
        if "#" not in raw_rid:
            continue
        g_name, t_line = raw_rid.split("#", 1)
        g_name = g_name.strip()
        t_line = t_line.strip()
        if not g_name or not t_line:
            continue
        opp_targets.append((rp_puuid, f"{g_name}#{t_line}".lower(), g_name, t_line))

    participant_profiles: dict[str, dict[str, Any]] = {}
    if opp_targets:
        async with PoliteHttpClient(
            user_agent=cfg.user_agent,
            timeout=8.0,
            min_interval=0.15,
            max_retries=0,
        ) as mt_client:
            fetched = await asyncio.gather(
                *(fetch_metatft_player(mt_client, g_name, t_line, platform) for _, _, g_name, t_line in opp_targets),
                return_exceptions=True,
            )
            for (rp_puuid, rid_low, _, _), payload in zip(opp_targets, fetched):
                if isinstance(payload, dict):
                    if rp_puuid:
                        participant_profiles[rp_puuid] = payload
                    participant_profiles[rid_low] = payload

    result = build_live_match_response(
        active_game,
        participant_profiles=participant_profiles,
        comps=comps,
        catalog=catalog,
        region=reg_norm,
        platform=platform,
        focus_riot_id=canonical_rid,
        focus_puuid=riot_puuid,
        riot_standing=riot_standing,
        telemetry_room_code=tel_code,
        telemetry_phase=tel_phase,
        telemetry_verified=tel_verified,
    )
    if not tel_code:
        _cache_live_match_result(cache_key, now_mono, result)
    return result


__all__ = [
    "AUTO_REGION_ORDER",
    "PlayerLookupUnavailableError",
    "PlayerNotFoundError",
    "REGION_MAP",
    "build_live_match_response",
    "build_match_detail_response",
    "build_player_analysis",
    "estimate_tft_stage",
    "fetch_and_build_match_detail",
    "fetch_live_match_scout",
    "fetch_metatft_player_by_puuid",
    "fetch_player_raw",
    "fetch_raw_match_detail",
    "normalize_region",
    "parse_riot_id",
    "search_players_by_name",
]
