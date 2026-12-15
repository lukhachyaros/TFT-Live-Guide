"""Pydantic v2 schemas defining the TFT Live Guide API and domain contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ChampionSkill(BaseModel):
    """Active/passive ability details for a TFT champion."""

    name: str
    desc: str
    mana_start: int | None = None
    mana_max: int | None = None


class Champion(BaseModel):
    """Canonical Set 19 champion metadata with localized names and local icon."""

    id: str
    name: str
    name_en: str
    name_vi: str
    cost: int
    traits: list[str]
    trait_names: list[str] = Field(default_factory=list)
    icon_url: str
    role: str = "carry"
    range: int = 1
    skill: ChampionSkill
    is_unlockable: bool = False


class Trait(BaseModel):
    """Canonical Set 19 trait/synergy metadata."""

    id: str
    name: str
    name_en: str
    name_vi: str
    breakpoints: list[int]
    icon_url: str
    description: str = ""


class Item(BaseModel):
    """Canonical Set 19 item/emblem metadata."""

    id: str
    name: str
    name_en: str
    name_vi: str
    icon_url: str
    components: list[str] = Field(default_factory=list)
    desc: str = ""
    category: str = "craftable"


class CompTraitSummary(BaseModel):
    """Trait activation summary for a board or composition."""

    id: str
    name: str
    count: int
    active_breakpoint: int | None = None
    breakpoints: list[int] = Field(default_factory=list)
    icon_url: str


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
    source: str
    sources_contributing: list[str] = Field(default_factory=list)
    stats_formula: str = ""
    patch: str = "19.1c"
    fetched_at: str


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


class SourceStatus(BaseModel):
    """Health and telemetry status for a single upstream comp source."""

    name: str
    url: str
    ok: bool
    comps_count: int = 0
    latency_ms: int | None = None
    patch: str = "19.1c"
    fetched_at: str | None = None
    error: str | None = None


class HealthResponse(BaseModel):
    """Response schema for GET /api/health."""

    ok: bool
    set: int = 19
    set_name: str = "Prismatic Tour"
    patch: str = "19.1c"
    updated_at: str
    cache_ttl_seconds: int
    using_snapshot: bool
    assets_verified: bool
    counts: dict[str, int]
    sources: dict[str, SourceStatus]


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
    items: list[str] = Field(default_factory=list)
    item_names: list[str] = Field(default_factory=list)
    item_icons: list[str] = Field(default_factory=list)


class MatchTrait(BaseModel):
    """Trait active or fielded in a recorded match."""

    id: str
    name: str
    count: int
    style: int = 1
    icon_url: str


class PlayerMatch(BaseModel):
    """Normalized Set 19 match summary for a player."""

    id: str
    played_at: str
    placement: int
    level: int
    last_round: int = 0
    gold_left: int = 0
    damage_dealt: int = 0
    duration_seconds: int = 0
    queue_name: str = "Xếp hạng"
    patch: str = "19.1c"
    matched_comp_id: str | None = None
    matched_comp_name: str | None = None
    bis_alignment: float | None = None
    units: list[MatchUnit] = Field(default_factory=list)
    traits: list[MatchTrait] = Field(default_factory=list)
    augments: list[str] = Field(default_factory=list)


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
    riot_id: str
    game_name: str
    tag_line: str
    region: str
    summoner_level: int = 1
    profile_icon_id: int = 29
    updated_at: str
    sources_used: list[str] = Field(default_factory=list)
    ranks: list[PlayerRankInfo] = Field(default_factory=list)
    previous_seasons: list[dict[str, str]] = Field(default_factory=list)
    stats_summary: dict[str, Any] = Field(default_factory=dict)
    playstyle_tag: str
    playstyle_summary: str
    playstyle_metrics: list[PlaystyleMetric] = Field(default_factory=list)
    coaching_tips: list[CoachingTip] = Field(default_factory=list)
    recommended_comps: list[PlayerCompRecommendation] = Field(default_factory=list)
    matches: list[PlayerMatch] = Field(default_factory=list)
    coach_method: str


__all__ = [
    "Champion",
    "ChampionSkill",
    "CoachingTip",
    "Comp",
    "CompTraitSummary",
    "HealthResponse",
    "Item",
    "LevelStep",
    "MatchTrait",
    "MatchUnit",
    "PlayerAnalysisResponse",
    "PlayerCompRecommendation",
    "PlayerMatch",
    "PlayerRankInfo",
    "PlaystyleMetric",
    "SourceStatus",
    "SuggestRequest",
    "SuggestResponse",
    "SuggestedComp",
    "Trait",
]
