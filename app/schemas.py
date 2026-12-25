"""Pydantic v2 schemas defining the TFT Live Guide API and domain contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ChampionSkill(BaseModel):
    """Active/passive ability details for a TFT champion."""

    name: str
    desc: str
    icon_url: str = ""
    online_icon_url: str = ""
    mana_start: int | None = None
    mana_max: int | None = None
    desc_rich: str = ""
    passive: str = ""
    active: str = ""
    scalings: list[dict[str, Any]] = Field(default_factory=list)


class ChampionHeroAugment(BaseModel):
    """Set 19 Hero Augment transformation details (upgraded role, stats, ability, and carry BiS)."""

    augment_id: str
    name: str
    name_en: str = ""
    name_vi: str = ""
    tier: str = "Silver"
    desc: str = ""
    desc_vi: str = ""
    desc_rich: str = ""
    icon_url: str = ""
    online_icon_url: str = ""
    role: str = ""
    role_vi: str = ""
    damage_type: Literal["physical", "magic", "hybrid", "true"] = "magic"
    range: int = 1
    stats: dict[str, Any] = Field(default_factory=dict)
    skill: ChampionSkill
    recommended_items: list[str] = Field(default_factory=list)
    recommended_artifacts: list[str] = Field(default_factory=list)


class Champion(BaseModel):
    """Canonical Set 19 champion metadata with localized names and authentic icons."""

    id: str
    name: str
    name_en: str
    name_vi: str
    cost: int
    traits: list[str]
    trait_names: list[str] = Field(default_factory=list)
    icon_url: str
    online_icon_url: str = ""
    role: str = "carry"
    role_vi: str = ""
    damage_type: Literal["physical", "magic", "hybrid", "true"] = "magic"
    range: int = 1
    skill: ChampionSkill
    hero_augment: ChampionHeroAugment | None = None
    is_unlockable: bool = False
    team_planner_code: str = ""
    stats: dict[str, Any] = Field(default_factory=dict)


class TraitEffect(BaseModel):
    """Per-breakpoint activation tier effect for a Set 19 trait."""

    min_units: int
    max_units: int | None = None
    style: int = 0
    label: str = ""
    desc_vi: str = ""
    desc_en: str = ""
    desc_rich: str = ""


class TraitMemberBonus(BaseModel):
    """Per-member team buff granted by a trait (e.g., Heartsteel member bonuses)."""

    key: str
    champion_id: str | None = None
    item_id: str | None = None
    label_vi: str
    label_en: str
    value: str
    stat_vi: str
    stat_en: str
    stat_icons: list[str] = Field(default_factory=list)
    token: str = "stat"
    desc_vi: str = ""
    desc_en: str = ""


class Trait(BaseModel):
    """Canonical Set 19 trait/synergy metadata."""

    id: str
    name: str
    name_en: str
    name_vi: str
    breakpoints: list[int]
    breakpoint_styles: dict[str, int] = Field(default_factory=dict)
    is_unique: bool = False
    icon_url: str
    online_icon_url: str = ""
    description: str = ""
    description_en: str = ""
    description_vi: str = ""
    desc_rich: str = ""
    effects: list[TraitEffect] = Field(default_factory=list)
    member_bonuses: list[TraitMemberBonus] = Field(default_factory=list)


class Item(BaseModel):
    """Canonical Set 19 item/emblem metadata."""

    id: str
    name: str
    name_en: str
    name_vi: str
    icon_url: str
    online_icon_url: str = ""
    components: list[str] = Field(default_factory=list)
    desc: str = ""
    desc_en: str = ""
    desc_vi: str = ""
    desc_rich: str = ""
    category: str = "craftable"
    stats: list[dict[str, Any]] = Field(default_factory=list)
    is_unique: bool = False
    associated_traits: list[str] = Field(default_factory=list)


class Augment(BaseModel):
    """Canonical Set 19 augment metadata with rarity, descriptions, and authentic icons."""

    id: str
    name: str
    name_en: str
    name_vi: str
    tier: str = ""
    desc: str = ""
    desc_en: str = ""
    desc_vi: str = ""
    desc_rich: str = ""
    rounds: list[str] = Field(default_factory=list)
    icon_url: str = ""
    online_icon_url: str = ""
    aliases: list[str] = Field(default_factory=list)


class CompTraitSummary(BaseModel):
    """Trait activation summary for a board or composition."""

    id: str
    name: str
    count: int
    active_breakpoint: int | None = None
    breakpoints: list[int] = Field(default_factory=list)
    style: int = 0
    breakpoint_styles: dict[str, int] = Field(default_factory=dict)
    icon_url: str
    online_icon_url: str = ""


class LevelStep(BaseModel):
    """Stage-by-stage leveling and economy plan step."""

    level: str
    stage: str = ""
    gold_plan: str = ""
    notes: str = ""


class Comp(BaseModel):
    """Normalized and merged TFT team composition."""

    id: str
    name: str
    tier: str
    win_rate: float
    top4_rate: float | None = None
    avg_placement: float
    pick_rate: float
    champions: list[str]
    core_items: dict[str, list[str]]
    traits: list[CompTraitSummary]
    augments_suggested: list[str]
    early_game: str
    early_champions: list[str] = Field(default_factory=list)
    level_up_plan: list[LevelStep]
    positioning: dict[str, int] = Field(default_factory=dict)
    team_planner_code: str = ""
    source: str
    sources_contributing: list[str] = Field(default_factory=list)
    stats_formula: str = ""
    patch: str = ""
    fetched_at: str
    damage_profile: dict[str, Any] = Field(
        default_factory=lambda: {"physical": 50, "magic": 50, "true": 0, "tag": "hybrid"}
    )
    playstyle: str = ""
    difficulty: str = ""
    star_targets: list[str] = Field(default_factory=list)
    star_levels: dict[str, int] = Field(default_factory=dict)
    early_board: dict[str, int] = Field(default_factory=dict)
    mid_board: dict[str, int] = Field(default_factory=dict)
    item_holders: list[dict[str, Any]] = Field(default_factory=list)
    carousel_priority: list[str] = Field(default_factory=list)
    when_to_play: list[str] = Field(default_factory=list)
    augment_priority: list[str] = Field(default_factory=list)
    hero_augment: dict[str, Any] | None = None
    utility_coverage: dict[str, Any] = Field(
        default_factory=lambda: {
            "shred": False,
            "sunder": False,
            "wounds": False,
            "shred_sources": [],
            "sunder_sources": [],
            "wounds_sources": [],
        }
    )


class SuggestRequest(BaseModel):
    """Input payload for board-based composition recommendation."""

    champions: list[str] = Field(default_factory=list, max_length=28)
    items: list[str] = Field(default_factory=list, max_length=30)
    augments: list[str] = Field(default_factory=list, max_length=6)
    level: int = Field(default=7, ge=1, le=11)
    min_match_score: float = Field(default=0.0, ge=0.0, le=100.0)


class SuggestedComp(Comp):
    """Composition enriched with recommendation fit score and match explanations."""

    match_score: float
    match_level: Literal["high", "medium", "low", "none"]
    match_breakdown: dict[str, float]
    reasons: list[str]
    owned_champions: list[str]
    missing_champions: list[str]


class SuggestResponse(BaseModel):
    """Output payload returned by POST /api/suggest."""

    patch: str
    level: int
    board_count: int
    over_level_limit: bool
    active_traits: list[CompTraitSummary]
    total_candidates: int
    results: list[SuggestedComp]
    kb_board_insights: list[dict[str, Any]] = Field(default_factory=list)


class SourceStatus(BaseModel):
    """Health and telemetry status for a single upstream comp source."""

    name: str
    url: str
    ok: bool
    comps_count: int = 0
    latency_ms: int | None = None
    patch: str = ""
    fetched_at: str | None = None
    error: str | None = None


class HealthResponse(BaseModel):
    """Response schema for GET /api/health."""

    ok: bool
    set: int = 19
    set_name: str = "Prismatic Tour"
    patch: str = ""
    live_version: str = ""
    pbe_version: str = ""
    ddragon_version: str = ""
    ddragon_prev_version: str = ""
    live_release: str = ""
    pbe_release: str = ""
    synced_at: str = ""
    auto_sync_interval_sec: int = 900
    updated_at: str
    cache_ttl_seconds: int
    using_snapshot: bool
    assets_verified: bool
    counts: dict[str, int]
    sources: dict[str, SourceStatus]


class DiffField(BaseModel):
    """Single structured before/after field difference for PBE or patch comparison."""

    field: str
    label: str
    before: Any = None
    after: Any = None
    direction: Literal["buff", "nerf", "added", "removed", "changed"] = "changed"


class ChangeEntry(BaseModel):
    """Normalized patch-note or PBE-diff entry mapped to a canonical catalog entity."""

    id: str
    category: Literal["champions", "traits", "items", "artifacts", "augments", "systems"]
    name: str
    name_en: str = ""
    name_vi: str = ""
    icon_url: str = ""
    online_icon_url: str = ""
    change_type: Literal["added", "removed", "buffed", "nerfed", "adjusted"] = "adjusted"
    cost: int | None = None
    tier: str | None = None
    notes_vi: list[str] = Field(default_factory=list)
    notes_en: list[str] = Field(default_factory=list)
    diffs: list[DiffField] = Field(default_factory=list)


class PatchNotesSection(BaseModel):
    """Latest official Riot TFT patch notes merged with DDragon prev -> latest diff."""

    patch: str = ""
    title_vi: str = ""
    title_en: str = ""
    url_vi: str = ""
    url_en: str = ""
    published_at: str = ""
    ddragon_from: str = ""
    ddragon_to: str = ""
    summary: dict[str, int] = Field(default_factory=dict)
    champions: list[ChangeEntry] = Field(default_factory=list)
    traits: list[ChangeEntry] = Field(default_factory=list)
    items: list[ChangeEntry] = Field(default_factory=list)
    artifacts: list[ChangeEntry] = Field(default_factory=list)
    augments: list[ChangeEntry] = Field(default_factory=list)
    systems: list[ChangeEntry] = Field(default_factory=list)


class PbeDiffSection(BaseModel):
    """Automated 1:1 diff between Live and PBE Set 19 game data."""

    live_version: str = ""
    pbe_version: str = ""
    live_release: str = ""
    pbe_release: str = ""
    summary: dict[str, int] = Field(default_factory=dict)
    champions: list[ChangeEntry] = Field(default_factory=list)
    traits: list[ChangeEntry] = Field(default_factory=list)
    items: list[ChangeEntry] = Field(default_factory=list)
    artifacts: list[ChangeEntry] = Field(default_factory=list)
    augments: list[ChangeEntry] = Field(default_factory=list)


class PbeChangesResponse(BaseModel):
    """Combined payload returned by GET /api/pbe-changes and web/data/pbe_changes.json."""

    set: int = 19
    set_name: str = "Prismatic Tour"
    live_patch: str = ""
    live_version: str = ""
    pbe_version: str = ""
    ddragon_version: str = ""
    ddragon_prev_version: str = ""
    updated_at: str = ""
    patch_notes: PatchNotesSection
    pbe_diff: PbeDiffSection


class PbeCatalogResponse(BaseModel):
    """Full PBE catalog returned by GET /api/pbe/catalog and web/data/pbe_catalog.json."""

    env: Literal["pbe"] = "pbe"
    set: int = 19
    set_name: str = "Prismatic Tour"
    patch: str = ""
    version: str = ""
    release: str = ""
    ddragon_version: str = ""
    updated_at: str = ""
    counts: dict[str, int] = Field(default_factory=dict)
    champions: list[Champion] = Field(default_factory=list)
    traits: list[Trait] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    augments: list[Augment] = Field(default_factory=list)


class PlayerRankInfo(BaseModel):
    """Ranked or Double-Up standing summary for a TFT player."""

    queue_type: str
    queue_label: str
    tier: str | None = None
    division: str | None = None
    lp: int = 0
    games: int = 0
    top4_count: int = 0
    win_count: int = 0
    win_rate: float = 0.0
    top4_rate: float = 0.0
    avg_placement: float | None = None
    rank_position: int | None = None
    peak_rating: str | None = None


class MatchUnit(BaseModel):
    """Champion unit fielded by the player in a recorded match."""

    id: str
    name: str
    cost: int = 1
    star: int = 1
    icon_url: str
    online_icon_url: str = ""
    items: list[str] = Field(default_factory=list)
    item_names: list[str] = Field(default_factory=list)
    item_icons: list[str] = Field(default_factory=list)
    item_online_icons: list[str] = Field(default_factory=list)


class MatchTrait(BaseModel):
    """Trait active or fielded in a recorded match."""

    id: str
    name: str
    count: int
    style: int = 1
    icon_url: str
    online_icon_url: str = ""


class PlayerSearchCandidate(BaseModel):
    """Player search autocomplete candidate (supports lookup without #Tag)."""

    riot_id: str
    game_name: str
    tag_line: str
    region: str
    profile_icon_id: int = 29
    profile_icon_url: str = ""
    summoner_level: int = 1
    rating: str = ""
    rating_numeric: int = 0
    games: int = 0


class RatingPoint(BaseModel):
    """Single timestamped LP/rank data point for the progression line chart."""

    timestamp: str
    num_games: int = 0
    rating_text: str = ""
    rating_numeric: int = 0
    queue_id: int = 1100
    placement: int | None = None


class MostPlayedEntry(BaseModel):
    """Aggregated most-played champion, trait, or item performance stats."""

    id: str
    name: str
    kind: Literal["champion", "trait", "item"]
    cost: int = 1
    icon_url: str = ""
    online_icon_url: str = ""
    games: int = 0
    avg_placement: float = 4.5
    top4_rate: float = 50.0
    win_rate: float = 0.0
    top_tier_count: int | None = None


class RadarAxisGrade(BaseModel):
    """One of the 5 Tactics.tools-style pentagonal radar axes with S++..D grade & AI Coach explanation."""

    key: Literal["compositions", "econ", "flexibility", "execution", "items"]
    label: str
    label_en: str
    score: float
    grade: str
    current_metric: str
    benchmark: str
    how_measured: str
    diagnosis: str
    action_plan: str


class PlayerMatch(BaseModel):
    """Normalized Set 19 match summary for a player."""

    id: str
    played_at: str
    placement: int
    level: int
    last_round: int = 0
    round_label: str = ""
    gold_left: int = 0
    damage_dealt: int = 0
    players_eliminated: int = 0
    duration_seconds: int = 0
    queue_id: int = 1100
    queue_name: str = "Xếp hạng"
    patch: str = ""
    team_cost: int = 0
    avg_star: float = 1.0
    player_rating: str = ""
    player_rating_numeric: int | None = None
    lobby_avg_rating: str = ""
    match_data_shard: str = ""
    matched_comp_id: str | None = None
    matched_comp_name: str | None = None
    bis_alignment: float | None = None
    units: list[MatchUnit] = Field(default_factory=list)
    traits: list[MatchTrait] = Field(default_factory=list)
    augments: list[str] = Field(default_factory=list)
    augment_ids: list[str] = Field(default_factory=list)


class MatchLobbyParticipant(BaseModel):
    """Full participant row (Top 1 to Top 8) inside a detailed match breakdown."""

    placement: int
    puuid: str = ""
    riot_id: str
    game_name: str
    tag_line: str = ""
    region: str = "vn"
    profile_icon_id: int = 29
    profile_icon_url: str = ""
    summoner_level: int = 0
    rank_text: str = ""
    rank_tier: str = ""
    rank_icon_url: str = ""
    is_focused_player: bool = False
    level: int = 7
    last_round: int = 0
    round_label: str = ""
    time_eliminated: int = 0
    time_label: str = ""
    gold_left: int = 0
    damage_dealt: int = 0
    players_eliminated: int = 0
    team_cost: int = 0
    avg_star: float = 1.0
    matched_comp_id: str | None = None
    matched_comp_name: str | None = None
    bis_alignment: float | None = None
    team_planner_code: str = ""
    units: list[MatchUnit] = Field(default_factory=list)
    traits: list[MatchTrait] = Field(default_factory=list)
    augments: list[str] = Field(default_factory=list)
    augment_ids: list[str] = Field(default_factory=list)


class MatchDetailResponse(BaseModel):
    """Full 8-player (Top 1 to Top 8) detailed match lobby breakdown."""

    match_id: str
    region: str = "vn"
    patch: str = ""
    queue_id: int = 1100
    queue_name: str = "Xếp hạng"
    played_at: str = ""
    duration_seconds: int = 0
    duration_label: str = ""
    lobby_avg_rating: str = ""
    avg_team_cost: float = 0.0
    max_round_label: str = ""
    participants: list[MatchLobbyParticipant] = Field(default_factory=list)


class PlaystyleMetric(BaseModel):
    """Quantitative 0..100 playstyle indicator benchmarked against Set 19 norms."""

    key: str
    label: str
    score: float
    benchmark: str
    summary: str


class CoachingTip(BaseModel):
    """Metric-backed coaching insight and improvement advice."""

    severity: Literal["critical", "warning", "strength", "info"]
    category: str
    title: str
    metric: str
    advice: str


class PlayerCompRecommendation(BaseModel):
    """Comp tailored to the player's rank, comfort pool, and weaknesses."""

    category: Literal["comfort", "pivot", "remedy", "starter"]
    category_label: str
    fit_score: float
    rationale: str
    comp: Comp


class PlayerAnalysisResponse(BaseModel):
    """Full player profile, match history, playstyle diagnosis, and coaching payload."""

    found: bool = True
    puuid: str = ""
    riot_id: str
    game_name: str
    tag_line: str
    region: str
    summoner_level: int = 1
    profile_icon_id: int = 29
    profile_icon_url: str = ""
    rank_icon_url: str = ""
    server_rank: int | None = None
    server_total: int | None = None
    server_percentile: float | None = None
    top_carry: MostPlayedEntry | None = None
    updated_at: str
    sources_used: list[str] = Field(default_factory=list)
    ranks: list[PlayerRankInfo] = Field(default_factory=list)
    previous_seasons: list[dict[str, str]] = Field(default_factory=list)
    stats_summary: dict[str, Any] = Field(default_factory=dict)
    rating_history: list[RatingPoint] = Field(default_factory=list)
    most_played: dict[str, list[MostPlayedEntry]] = Field(default_factory=dict)
    radar_axes: list[RadarAxisGrade] = Field(default_factory=list)
    flex_profile: dict[str, Any] = Field(default_factory=dict)
    search_alternatives: list[PlayerSearchCandidate] = Field(default_factory=list)
    playstyle_tag: str
    playstyle_summary: str
    ai_overview: dict[str, Any] = Field(default_factory=dict)
    playstyle_metrics: list[PlaystyleMetric] = Field(default_factory=list)
    coaching_tips: list[CoachingTip] = Field(default_factory=list)
    recommended_comps: list[PlayerCompRecommendation] = Field(default_factory=list)
    matches: list[PlayerMatch] = Field(default_factory=list)
    coach_method: str


class LiveLobbyContestedComp(BaseModel):
    """Composition frequently played by multiple opponents in an active live lobby."""

    comp_id: str = ""
    comp_name: str
    tier: str = ""
    contesters: int = 0
    players: list[str] = Field(default_factory=list)


class LiveLobbyContestedUnit(BaseModel):
    """Carry/core champion likely contested across the active 8-player lobby."""

    champion_id: str
    champion_name: str
    cost: int = 1
    icon_url: str = ""
    online_icon_url: str = ""
    contesters: int = 0
    players: list[str] = Field(default_factory=list)


class LiveLobbyPlayer(BaseModel):
    """Scouted participant inside an active in-progress TFT match."""

    puuid: str = ""
    riot_id: str
    game_name: str
    tag_line: str = ""
    region: str = "vn"
    team_id: int = 0
    profile_icon_id: int = 29
    profile_icon_url: str = ""
    is_focused_player: bool = False
    is_streamer_mode: bool = False
    rank_text: str = ""
    rank_tier: str = ""
    avg_placement: float | None = None
    top4_rate: float | None = None
    win_rate: float | None = None
    recent_games: int = 0
    recent_placements: list[int] = Field(default_factory=list)
    predicted_win_chance: float | None = None
    predicted_top4_chance: float | None = None
    projected_rank: int | None = None
    playstyle_badge: str = ""
    likely_comps: list[str] = Field(default_factory=list)
    preferred_items: list[str] = Field(default_factory=list)
    preferred_augments: list[str] = Field(default_factory=list)
    favorite_units: list[MatchUnit] = Field(default_factory=list)


class LiveStageMilestone(BaseModel):
    """Estimated TFT stage/round checkpoint along the live match timeline."""

    stage: str
    label: str
    kind: Literal["pve", "augment", "carousel", "combat"] = "combat"
    est_seconds: int = 0
    state: Literal["done", "current", "upcoming"] = "upcoming"


class LiveCoachAlert(BaseModel):
    """Actionable real-time Set 19 coaching insight or mistake warning."""

    severity: Literal["critical", "warning", "tip", "strength"] = "tip"
    category: str = "Chiến thuật"
    title: str
    detail: str
    action: str = ""


class RiotLiveStanding(BaseModel):
    """Direct official Riot tft-league-v1 + tft-match-v1 standing and recency pulse."""

    tier: str = ""
    division: str = ""
    rank_label: str = ""
    lp: int = 0
    wins: int = 0
    losses: int = 0
    # Riot tft-league-v1 counts Top 4 as `wins` and Bot 4 (5-8) as `losses`.
    # Keep `win_rate` alongside `top4_rate` for backward compatibility.
    win_rate: float = 0.0
    top4_rate: float = 0.0
    hot_streak: bool = False
    last_match_id: str = ""
    last_match_ended_at: str = ""
    last_match_minutes_ago: int | None = None
    activity_hint: str = ""


class LiveMatchResponse(BaseModel):
    """Live TFT match status and 8-player lobby scout payload from Riot API + live telemetry."""

    status: Literal["in_game", "not_in_game", "dev_key_limited", "riot_key_required", "unavailable"] = "not_in_game"
    in_game: bool = False
    online_status: Literal[
        "in_game",
        "in_lobby",
        "matchmaking",
        "spectating",
        "recently_active",
        "offline_or_unknown",
    ] = "offline_or_unknown"
    online_label: str = ""
    riot_api_configured: bool = False
    checked_at: str = ""
    region: str = "vn"
    platform: str = "VN2"
    riot_id: str = ""
    puuid: str = ""
    game_id: str = ""
    queue_id: int = 0
    queue_name: str = ""
    game_start_time: int = 0
    started_at_iso: str = ""
    started_at_vn: str = ""
    elapsed_seconds: int = 0
    elapsed_label: str = ""
    estimated_stage: str = ""
    lobby_avg_rating: str = ""
    spectator_encryption_key: str = ""
    stage_timeline: list[LiveStageMilestone] = Field(default_factory=list)
    lobby_coach_tips: list[LiveCoachAlert] = Field(default_factory=list)
    riot_standing: RiotLiveStanding | None = None
    telemetry_room_code: str = ""
    telemetry_phase: str = ""
    telemetry_verified: bool = False
    participants: list[LiveLobbyPlayer] = Field(default_factory=list)
    contested_comps: list[LiveLobbyContestedComp] = Field(default_factory=list)
    contested_units: list[LiveLobbyContestedUnit] = Field(default_factory=list)
    note: str = ""


class LiveTelemetryBoardUnit(BaseModel):
    """Single unit placed on the live 4x7 hex board or bench in a Live Telemetry Room."""

    champion_id: str
    name: str = ""
    cost: int = 1
    star: int = Field(default=1, ge=1, le=4)
    hex_index: int | None = Field(default=None, ge=0, le=27)
    icon_url: str = ""
    online_icon_url: str = ""
    items: list[str] = Field(default_factory=list)
    item_names: list[str] = Field(default_factory=list)
    item_icons: list[str] = Field(default_factory=list)
    item_online_icons: list[str] = Field(default_factory=list)


class LiveTelemetryAugment(BaseModel):
    """Augment selected during a live match."""

    id: str
    name: str = ""
    tier: str = ""
    stage: str = ""
    icon_url: str = ""
    online_icon_url: str = ""
    desc: str = ""


class LiveTelemetryItem(BaseModel):
    """Uncombined component or completed item sitting on the live item bench."""

    id: str
    name: str = ""
    icon_url: str = ""
    online_icon_url: str = ""
    is_component: bool = False


class LiveTelemetryRoundEntry(BaseModel):
    """Chronological snapshot of one completed or active TFT round."""

    stage_round: str
    result: Literal["W", "L", "PVE", "LIVE"] = "LIVE"
    opponent: str = ""
    hp_after: int = 100
    hp_delta: int = 0
    gold_after: int = 0
    level: int = 1
    streak: int = 0
    augment_picked: str = ""
    items_crafted: list[str] = Field(default_factory=list)
    board_summary: str = ""
    note: str = ""
    timestamp: str = ""


class LiveTelemetryLobbyRow(BaseModel):
    """Live HP/Level/Gold standing of a player in the 8-player lobby."""

    riot_id: str
    hp: int | None = None
    level: int = 1
    gold: int | None = None
    streak: int = 0
    eliminated: bool = False
    is_focused: bool = False
    comp_hint: str = ""
    rank_text: str = ""


class LiveTelemetryCompHint(BaseModel):
    """Live recommended target/pivot comp computed from the current live board."""

    comp_id: str
    comp_name: str
    tier: str = "A"
    overlap_units: int = 0
    match_score: float = 0.0
    missing_core: list[str] = Field(default_factory=list)
    reason: str = ""


class LiveTelemetryAiSummary(BaseModel):
    """Real-time Set 19 AI coach assessment for the current live board state."""

    is_pregame: bool = False
    board_power: int = 50
    econ_grade: str = "B"
    win_rate_est: float = 12.5
    top4_rate_est: float = 50.0
    board_value_gold: int = 0
    item_tier_summary: str = ""
    active_traits: list[MatchTrait] = Field(default_factory=list)
    alerts: list[LiveCoachAlert] = Field(default_factory=list)
    suggested_comps: list[LiveTelemetryCompHint] = Field(default_factory=list)


class LiveSessionCreateRequest(BaseModel):
    """Payload to open a new real-time Live Telemetry Room."""

    riot_id: str = Field(..., min_length=1, max_length=60)
    region: str = Field(default="vn", max_length=10)
    queue_name: str = Field(default="Xếp hạng", max_length=40)
    is_public: bool = True


class LiveSessionCreateResponse(BaseModel):
    """Returned once when creating a Live Telemetry Room (includes secret host_token)."""

    room_code: str
    host_token: str
    viewer_path: str
    riot_id: str
    region: str
    created_at: str


class LiveSessionPushRequest(BaseModel):
    """Incremental or full live telemetry update pushed by PC Companion or Live Console."""

    client_phase: Literal[
        "offline",
        "lobby",
        "matchmaking",
        "loading",
        "in_game",
        "spectating",
        "end_of_game",
    ] | None = None
    riot_id: str | None = None
    region: str | None = None
    queue_name: str | None = None
    match_started_at: str | None = None
    elapsed_seconds: int | None = Field(default=None, ge=0, le=7200)
    stage_round: str | None = Field(default=None, max_length=12)
    hp: int | None = Field(default=None, ge=0, le=150)
    gold: int | None = Field(default=None, ge=0, le=500)
    level: int | None = Field(default=None, ge=1, le=11)
    xp: int | None = Field(default=None, ge=0, le=200)
    xp_to_next: int | None = Field(default=None, ge=0, le=200)
    streak: int | None = Field(default=None, ge=-30, le=30)
    rerolls_this_round: int | None = Field(default=None, ge=0, le=200)
    companion_connected: bool | None = None
    companion_source: str | None = Field(default=None, max_length=60)
    augments: list[LiveTelemetryAugment] | None = None
    item_bench: list[LiveTelemetryItem] | None = None
    board_units: list[LiveTelemetryBoardUnit] | None = None
    bench_units: list[LiveTelemetryBoardUnit] | None = None
    lobby_players: list[LiveTelemetryLobbyRow] | None = None
    round_entry: LiveTelemetryRoundEntry | None = None
    rounds: list[LiveTelemetryRoundEntry] | None = None


class LiveSessionState(BaseModel):
    """Full public real-time snapshot of an active Live Telemetry Room."""

    room_code: str
    riot_id: str
    region: str = "vn"
    queue_name: str = "Xếp hạng"
    is_public: bool = True
    created_at: str = ""
    updated_at: str = ""
    client_phase: Literal[
        "offline",
        "lobby",
        "matchmaking",
        "loading",
        "in_game",
        "spectating",
        "end_of_game",
    ] = "lobby"
    phase_label: str = "Đang ở sảnh chờ"
    companion_connected: bool = False
    companion_source: str = ""
    match_started_at: str = ""
    started_at_vn: str = ""
    elapsed_seconds: int = 0
    elapsed_label: str = "00:00"
    stage_round: str = "1-1"
    hp: int = 100
    gold: int = 0
    level: int = 1
    xp: int = 0
    xp_to_next: int = 2
    streak: int = 0
    rerolls_this_round: int = 0
    viewers_count: int = 0
    augments: list[LiveTelemetryAugment] = Field(default_factory=list)
    item_bench: list[LiveTelemetryItem] = Field(default_factory=list)
    board_units: list[LiveTelemetryBoardUnit] = Field(default_factory=list)
    bench_units: list[LiveTelemetryBoardUnit] = Field(default_factory=list)
    lobby_players: list[LiveTelemetryLobbyRow] = Field(default_factory=list)
    rounds: list[LiveTelemetryRoundEntry] = Field(default_factory=list)
    ai_summary: LiveTelemetryAiSummary = Field(default_factory=LiveTelemetryAiSummary)


class EmblemInfo(BaseModel):
    """Canonical Set 19 emblem item paired with its granted trait metadata."""

    id: str
    name: str
    name_en: str = ""
    name_vi: str = ""
    icon_url: str
    online_icon_url: str = ""
    components: list[str] = Field(default_factory=list)
    craft_type: Literal["spatula", "pan", "elusive"] = "elusive"
    desc: str = ""
    trait_id: str
    trait_name: str
    trait_icon_url: str = ""
    trait_online_icon_url: str = ""
    trait_breakpoints: list[int] = Field(default_factory=list)
    native_unit_count: int = 0


class EmblemAdvisorRequest(BaseModel):
    """Input payload for unlimited emblem optimal composition recommendation."""

    emblems: list[str] = Field(..., min_length=1)
    target_level: int = Field(default=8, ge=6, le=10)
    focus_mode: Literal["optimal", "vertical", "meta"] = "optimal"
    max_results: int = Field(default=12, ge=1, le=20)


class EmblemHolderAssignment(BaseModel):
    """Optimal non-native champion assigned to carry one or more emblems."""

    champion_id: str
    champion_name: str
    cost: int = 1
    emblem_ids: list[str] = Field(default_factory=list)
    emblem_names: list[str] = Field(default_factory=list)
    reason: str = ""


class EmblemTraitProgress(BaseModel):
    """Before/after breakpoint impact of the player's emblems on a target trait."""

    trait_id: str
    trait_name: str
    icon_url: str = ""
    online_icon_url: str = ""
    emblem_count: int = 0
    native_count: int = 0
    total_count: int = 0
    base_breakpoint: int | None = None
    active_breakpoint: int | None = None
    max_breakpoint: int = 0
    breakpoints: list[int] = Field(default_factory=list)
    is_max: bool = False
    is_prismatic: bool = False
    upgraded: bool = False


class EmblemSwapPlan(BaseModel):
    """Champion swap plan when upgrading a meta comp with emblems."""

    cut: list[str] = Field(default_factory=list)
    add: list[str] = Field(default_factory=list)
    summary: str = ""


class EmblemEarlyDefense(BaseModel):
    """Realistic Stage 2-3 (Lv.5) early-game defense plan showing how to hold HP with selected emblems."""

    stage: str = "2-5 · Cấp 5"
    target_level: int = 5
    champions: list[str] = Field(default_factory=list)
    positioning: dict[str, int] = Field(default_factory=dict)
    core_items: dict[str, list[str]] = Field(default_factory=dict)
    traits: list[CompTraitSummary] = Field(default_factory=list)
    emblem_holders: list[EmblemHolderAssignment] = Field(default_factory=list)
    star_levels: dict[str, int] = Field(default_factory=dict)
    transfer_plan: list[dict[str, str]] = Field(default_factory=list)
    total_gold_cost: int = 0
    tips: list[str] = Field(default_factory=list)
    team_planner_code: str = ""


class EmblemCompRecommendation(BaseModel):
    """Optimal focused or meta-upgraded composition tailored to selected emblems."""

    id: str
    name: str
    strategy_type: Literal["prismatic", "vertical", "duo_vertical", "meta_upgrade", "cap_swap"]
    strategy_label: str
    tier: str
    fit_score: float
    based_on_comp_id: str | None = None
    based_on_comp_name: str | None = None
    avg_placement: float | None = None
    win_rate: float | None = None
    top4_rate: float | None = None
    target_level: int = 8
    board_size: int = 8
    champions: list[str] = Field(default_factory=list)
    core_items: dict[str, list[str]] = Field(default_factory=dict)
    traits: list[CompTraitSummary] = Field(default_factory=list)
    emblem_holders: list[EmblemHolderAssignment] = Field(default_factory=list)
    emblem_trait_progress: list[EmblemTraitProgress] = Field(default_factory=list)
    swaps: EmblemSwapPlan = Field(default_factory=EmblemSwapPlan)
    reasons: list[str] = Field(default_factory=list)
    positioning: dict[str, int] = Field(default_factory=dict)
    team_planner_code: str = ""
    playstyle: str = "Thuần hệ"
    is_synthesized: bool = False
    star_levels: dict[str, int] = Field(default_factory=dict)
    early_defense: EmblemEarlyDefense | None = None


class EmblemAdvisorResponse(BaseModel):
    """Output payload returned by POST /api/emblem-advisor."""

    patch: str = ""
    target_level: int = 8
    focus_mode: str = "optimal"
    selected_emblems: list[EmblemInfo] = Field(default_factory=list)
    headline: str = ""
    summary: str = ""
    total_candidates: int = 0
    results: list[EmblemCompRecommendation] = Field(default_factory=list)


class UnlockPlannerRequest(BaseModel):
    """Input payload for POST /api/unlock-planner (Smeech, Collab -> Sona, Baron, Rakan, etc.)."""

    target: str = Field(default="smeech", max_length=40)
    emblems: list[str] = Field(default_factory=list)
    collab_group_id: int | None = Field(default=None, ge=1, le=40)
    collab_champions: list[str] = Field(default_factory=list, max_length=8)
    anchor_champions: list[str] = Field(default_factory=list, max_length=6)
    exclude_champions: list[str] = Field(default_factory=list, max_length=20)
    target_level: int = Field(default=9, ge=5, le=10)
    jazz_mode: Literal["any", "none", "prefer", "jazz2", "jazz3", "jazz4"] = "any"
    goal: Literal["balanced", "cheap", "max_traits", "no_5cost_no_unlock"] = "balanced"
    avoid_meta_comps: bool = True
    diverse_variants: bool = True
    max_plans: int = Field(default=4, ge=1, le=6)
    variant_seed: int = Field(default=0, ge=0, le=999)


class UnlockPlanCard(BaseModel):
    """Single actionable composition blueprint for unlocking and playing a Set 19 special champion."""

    id: str
    name: str
    archetype: str = ""
    tier: str = "S"
    target_level: int = 9
    phase_badge: str = ""
    shop_odds_badge: str = ""
    unlock_phase_label: str = ""
    final_phase_label: str = ""
    unlock_board: list[str] = Field(default_factory=list)
    final_board: list[str] = Field(default_factory=list)
    unlock_star_levels: dict[str, int] = Field(default_factory=dict)
    star_levels: dict[str, int] = Field(default_factory=dict)
    star_requirement_units: list[str] = Field(default_factory=list)
    star_requirement_summary: str = ""
    swap_out: str | None = None
    swap_out_name: str = ""
    swap_summary: str = ""
    collab_champions: list[str] = Field(default_factory=list)
    non_unique_traits: list[CompTraitSummary] = Field(default_factory=list)
    non_unique_count: int = 0
    traits: list[CompTraitSummary] = Field(default_factory=list)
    core_items: dict[str, list[str]] = Field(default_factory=dict)
    emblem_holders: list[EmblemHolderAssignment] = Field(default_factory=list)
    positioning: dict[str, int] = Field(default_factory=dict)
    team_planner_code: str = ""
    unlock_planner_code: str = ""
    producer_tip: str = ""
    roadmap: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    tank_count: int = 0
    carry_count: int = 0
    jazz_tier: int = 0
    jazz_count: int = 0
    jazz_bonus: dict[str, Any] = Field(default_factory=dict)
    total_gold_cost: int = 0
    meta_overlap_max: int = 0
    creative_web_label: str = ""
    novelty_badge: str = ""


class UnlockPlannerResponse(BaseModel):
    """Output payload returned by POST /api/unlock-planner."""

    patch: str = ""
    target: str
    target_name: str
    champion_id: str
    champion_name: str
    champion_cost: int = 5
    champion_icon_url: str = ""
    champion_online_icon_url: str = ""
    condition_vi: str = ""
    tip_vi: str = ""
    conflict_warning: str = ""
    selected_emblems: list[EmblemInfo] = Field(default_factory=list)
    collab_group_id: int | None = None
    collab_group_label: str = ""
    collab_champions: list[str] = Field(default_factory=list)
    plans: list[UnlockPlanCard] = Field(default_factory=list)


class UnitStarStat(BaseModel):
    """Per-star-level (1★/2★/3★) placement and pick share stats for a champion."""

    games: int = 0
    share: float = 0.0
    rate: float = 0.0
    avg_place: float = 4.5
    top4_rate: float = 50.0
    win_rate: float = 12.5


class UnitTopItem(BaseModel):
    """Top equipped item performance and delta on a specific champion."""

    item_id: str
    name: str
    category: str = ""
    icon_url: str = ""
    online_icon_url: str = ""
    games: int = 0
    avg_place: float = 4.5
    delta: float = 0.0
    delta_overall: float | None = None
    top4_rate: float = 50.0
    win_rate: float = 12.5


class UnitTopBuild(BaseModel):
    """Top multi-item BiS build performance and delta on a specific champion."""

    items: list[str] = Field(default_factory=list)
    item_names: list[str] = Field(default_factory=list)
    item_icons: list[str] = Field(default_factory=list)
    games: int = 0
    avg_place: float = 4.5
    delta: float = 0.0
    delta_overall: float | None = None
    top4_rate: float = 50.0
    win_rate: float = 12.5


class UnitBestPair(BaseModel):
    """Best co-occurring champion partner for a unit."""

    unit_id: str
    name: str
    cost: int = 1
    icon_url: str = ""
    online_icon_url: str = ""
    games: int = 0
    avg_place: float = 4.5
    delta: float = 0.0


class StatsCompRef(BaseModel):
    """Compact reference to a meta composition featuring a unit or trait."""

    id: str
    name: str
    tier: str = "A"
    avg_placement: float = 4.5


class UnitStatRow(BaseModel):
    """Aggregated Set 19 champion statistical row for /units."""

    id: str
    name: str
    name_vi: str = ""
    name_en: str = ""
    cost: int = 1
    traits: list[str] = Field(default_factory=list)
    trait_names: list[str] = Field(default_factory=list)
    icon_url: str = ""
    online_icon_url: str = ""
    role: str = ""
    role_vi: str = ""
    damage_type: str = "magic"
    is_unlockable: bool = False
    has_stats: bool = True
    games: int = 0
    pick_rate: float = 0.0
    play_pct: float = 0.0
    avg_place: float = 4.5
    item_avg_place: float | None = None
    three_item_avg_place: float | None = None
    delta: float = 0.0
    top4_rate: float = 50.0
    win_rate: float = 12.5
    places: list[int] = Field(default_factory=lambda: [0] * 8)
    star_stats: dict[str, UnitStarStat] = Field(default_factory=dict)
    top_items: list[UnitTopItem] = Field(default_factory=list)
    top_builds: list[UnitTopBuild] = Field(default_factory=list)
    best_pairs: list[UnitBestPair] = Field(default_factory=list)
    top_comps: list[StatsCompRef] = Field(default_factory=list)


class UnitStatsResponse(BaseModel):
    """Response payload for GET /api/stats/units and web/data/stats_units.json."""

    set: int = 19
    patch: str = ""
    rank: str = "diamond_plus"
    rank_label: str = "Kim Cương+"
    days: int = 2
    total_games: int = 0
    updated_at: str = ""
    units: list[UnitStatRow] = Field(default_factory=list)


class UnitPositionCell(BaseModel):
    """Hex cell placement frequency and combat win rate for a champion."""

    cell: int
    position: str
    count: int = 0
    win: int = 0
    win_rate: float = 0.0


class UnitDetailResponse(BaseModel):
    """On-demand detailed unit breakdown returned by GET /api/stats/units/{unit_id}."""

    unit_id: str
    name: str
    cost: int = 1
    icon_url: str = ""
    patch: str = ""
    rank: str = "diamond_plus"
    rank_label: str = "Kim Cương+"
    days: int = 2
    mode: Literal["live", "fallback"] = "live"
    games: int = 0
    avg_place: float = 4.5
    item_avg_place: float | None = None
    three_item_avg_place: float | None = None
    top4_rate: float = 50.0
    win_rate: float = 12.5
    places: list[int] = Field(default_factory=lambda: [0] * 8)
    levels: dict[str, UnitStarStat] = Field(default_factory=dict)
    items: list[UnitTopItem] = Field(default_factory=list)
    builds: list[UnitTopBuild] = Field(default_factory=list)
    position: list[UnitPositionCell] = Field(default_factory=list)


class ItemHolderStat(BaseModel):
    """Champion holder performance and baseline-adjusted delta for an item."""

    unit_id: str
    name: str
    cost: int = 1
    icon_url: str = ""
    online_icon_url: str = ""
    games: int = 0
    avg_place: float = 4.5
    delta: float = 0.0
    top4_rate: float = 50.0
    win_rate: float = 12.5


class ItemStatRow(BaseModel):
    """Aggregated Set 19 item statistical row for /items."""

    id: str
    name: str
    name_vi: str = ""
    name_en: str = ""
    category: str = "craftable"
    icon_url: str = ""
    online_icon_url: str = ""
    components: list[str] = Field(default_factory=list)
    component_icons: list[str] = Field(default_factory=list)
    desc_vi: str = ""
    stats: list[dict[str, Any]] = Field(default_factory=list)
    has_stats: bool = False
    games: int = 0
    pick_rate: float = 0.0
    play_pct: float = 0.0
    avg_place: float = 4.5
    delta: float = 0.0
    adj_delta: float = 0.0
    top4_rate: float = 50.0
    win_rate: float = 12.5
    places: list[int] = Field(default_factory=lambda: [0] * 8)
    best_holders: list[ItemHolderStat] = Field(default_factory=list)


class ItemStatsResponse(BaseModel):
    """Response payload for GET /api/stats/items and web/data/stats_items.json."""

    set: int = 19
    patch: str = ""
    rank: str = "diamond_plus"
    rank_label: str = "Kim Cương+"
    days: int = 2
    total_games: int = 0
    updated_at: str = ""
    items: list[ItemStatRow] = Field(default_factory=list)


class ItemDetailResponse(BaseModel):
    """On-demand detailed item holder breakdown returned by GET /api/stats/items/{item_id}."""

    item_id: str
    name: str
    category: str = "craftable"
    icon_url: str = ""
    patch: str = ""
    rank: str = "diamond_plus"
    rank_label: str = "Kim Cương+"
    days: int = 2
    mode: Literal["live", "fallback"] = "live"
    games: int = 0
    avg_place: float = 4.5
    delta: float = 0.0
    adj_delta: float = 0.0
    top4_rate: float = 50.0
    win_rate: float = 12.5
    places: list[int] = Field(default_factory=lambda: [0] * 8)
    best_holders: list[ItemHolderStat] = Field(default_factory=list)


class TraitUnitRef(BaseModel):
    """Compact champion reference belonging to a trait."""

    id: str
    name: str
    cost: int = 1
    icon_url: str = ""
    online_icon_url: str = ""


class TraitTierStatRow(BaseModel):
    """Per-breakpoint statistical row for a Set 19 trait tier on /traits."""

    key: str
    trait_id: str
    name: str
    name_vi: str = ""
    name_en: str = ""
    icon_url: str = ""
    online_icon_url: str = ""
    tier_index: int = 1
    min_units: int = 1
    tier_label: str = ""
    style: int = 1
    is_unique: bool = False
    has_emblem: bool = False
    has_stats: bool = False
    games: int = 0
    pick_rate: float = 0.0
    play_pct: float = 0.0
    avg_place: float = 4.5
    delta: float = 0.0
    top4_rate: float = 50.0
    win_rate: float = 12.5
    places: list[int] = Field(default_factory=lambda: [0] * 8)
    breakpoints: list[int] = Field(default_factory=list)
    effect_desc: str = ""
    units: list[TraitUnitRef] = Field(default_factory=list)
    top_comps: list[StatsCompRef] = Field(default_factory=list)


class TraitStatsResponse(BaseModel):
    """Response payload for GET /api/stats/traits and web/data/stats_traits.json."""

    set: int = 19
    patch: str = ""
    rank: str = "diamond_plus"
    rank_label: str = "Kim Cương+"
    days: int = 2
    total_games: int = 0
    updated_at: str = ""
    tiers: list[TraitTierStatRow] = Field(default_factory=list)


class ExplorerUnitItemFilter(BaseModel):
    """Filter requiring or excluding a specific item equipped on a specific champion."""

    unit_id: str = Field(..., min_length=1, max_length=80)
    item_id: str = Field(..., min_length=1, max_length=80)


class ExplorerTraitFilter(BaseModel):
    """Filter requiring or excluding a trait (optionally pinned to a specific tier_index)."""

    trait_id: str = Field(..., min_length=1, max_length=80)
    tier_index: int | None = Field(default=None, ge=1, le=10)


class ExplorerQueryRequest(BaseModel):
    """Input payload for POST /api/explorer/query (unlimited AND/OR/NOT filters & statistical slices)."""

    rank: Literal[
        "platinum_plus",
        "emerald_plus",
        "diamond_plus",
        "master_plus",
        "gm_plus",
        "challenger",
    ] = "diamond_plus"
    days: Literal[1, 2, 7] = 2
    queue: Literal["1100", "1160"] = "1100"
    include_units: list[str] = Field(default_factory=list, max_length=12)
    exclude_units: list[str] = Field(default_factory=list, max_length=12)
    or_units: list[list[str]] = Field(default_factory=list, max_length=6)
    include_items: list[str] = Field(default_factory=list, max_length=12)
    exclude_items: list[str] = Field(default_factory=list, max_length=12)
    or_items: list[list[str]] = Field(default_factory=list, max_length=6)
    include_unit_items: list[ExplorerUnitItemFilter] = Field(default_factory=list, max_length=12)
    exclude_unit_items: list[ExplorerUnitItemFilter] = Field(default_factory=list, max_length=12)
    include_traits: list[ExplorerTraitFilter] = Field(default_factory=list, max_length=12)
    exclude_traits: list[ExplorerTraitFilter] = Field(default_factory=list, max_length=12)
    level: int | None = Field(default=None, ge=4, le=11)
    levels: list[int] = Field(default_factory=list, max_length=8)
    exclude_levels: list[int] = Field(default_factory=list, max_length=8)
    placement: str | None = Field(default=None, max_length=32)
    min_games: int = Field(default=0, ge=0, le=50000)
    tab: Literal[
        "units",
        "unit_tier",
        "items",
        "traits",
        "unit_items",
        "unit_builds",
        "level",
        "rank",
    ] = "units"


class ExplorerSummary(BaseModel):
    """Filtered cohort KPI summary returned by Explorer."""

    games: int = 0
    pick_rate: float = 0.0
    avg_place: float = 4.5
    delta: float = 0.0
    top4_rate: float = 50.0
    win_rate: float = 12.5
    places: list[int] = Field(default_factory=lambda: [0] * 8)
    avg_level: float | None = None
    std_dev: float | None = None
    ci95: float | None = None
    top2_rate: float | None = None
    bot2_rate: float | None = None


class ExplorerRow(BaseModel):
    """Single conditional breakdown row inside an Explorer tab."""

    id: str
    secondary_id: str | None = None
    star: int | None = None
    build_items: list[str] | None = None
    build_item_names: list[str] | None = None
    build_item_icons: list[str] | None = None
    tier_index: int | None = None
    min_units: int | None = None
    style: int | None = None
    name: str
    sub_label: str | None = None
    cost: int | None = None
    category: str | None = None
    icon_url: str = ""
    online_icon_url: str = ""
    secondary_icon_url: str | None = None
    games: int = 0
    pick_rate: float = 0.0
    avg_place: float = 4.5
    delta: float = 0.0
    top4_rate: float = 50.0
    win_rate: float = 12.5
    ci95: float | None = None
    worst_case: float | None = None
    places: list[int] = Field(default_factory=lambda: [0] * 8)


class ExplorerQueryResponse(BaseModel):
    """Response payload for POST /api/explorer/query."""

    mode: Literal["live", "local_fallback"] = "live"
    patch: str = ""
    rank: str = "diamond_plus"
    rank_label: str = "Kim Cương+"
    days: int = 2
    total_games: int = 0
    baseline_avg: float = 4.5
    summary: ExplorerSummary
    tab: str = "units"
    rows: list[ExplorerRow] = Field(default_factory=list)


__all__ = [
    "Augment",
    "Champion",
    "ChampionSkill",
    "ChangeEntry",
    "CoachingTip",
    "Comp",
    "CompTraitSummary",
    "DiffField",
    "EmblemAdvisorRequest",
    "EmblemAdvisorResponse",
    "EmblemCompRecommendation",
    "EmblemEarlyDefense",
    "EmblemHolderAssignment",
    "EmblemInfo",
    "EmblemSwapPlan",
    "EmblemTraitProgress",
    "ExplorerQueryRequest",
    "ExplorerQueryResponse",
    "ExplorerRow",
    "ExplorerSummary",
    "ExplorerTraitFilter",
    "ExplorerUnitItemFilter",
    "HealthResponse",
    "Item",
    "ItemDetailResponse",
    "ItemHolderStat",
    "ItemStatRow",
    "ItemStatsResponse",
    "LevelStep",
    "LiveLobbyContestedComp",
    "LiveLobbyContestedUnit",
    "LiveLobbyPlayer",
    "LiveMatchResponse",
    "MatchDetailResponse",
    "MatchLobbyParticipant",
    "MatchTrait",
    "MatchUnit",
    "MostPlayedEntry",
    "PatchNotesSection",
    "PbeCatalogResponse",
    "PbeChangesResponse",
    "PbeDiffSection",
    "PlayerAnalysisResponse",
    "PlayerCompRecommendation",
    "PlayerMatch",
    "PlayerRankInfo",
    "PlayerSearchCandidate",
    "PlaystyleMetric",
    "RadarAxisGrade",
    "RatingPoint",
    "SourceStatus",
    "StatsCompRef",
    "SuggestRequest",
    "SuggestResponse",
    "SuggestedComp",
    "Trait",
    "TraitEffect",
    "TraitStatsResponse",
    "TraitTierStatRow",
    "TraitUnitRef",
    "UnitBestPair",
    "UnitDetailResponse",
    "UnitPositionCell",
    "UnitStarStat",
    "UnitStatRow",
    "UnitStatsResponse",
    "UnitTopBuild",
    "UnitTopItem",
    "UnlockPlanCard",
    "UnlockPlannerRequest",
    "UnlockPlannerResponse",
]
