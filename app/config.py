"""Application settings loaded from environment variables (no hard-coded secrets)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _resolve_path(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else (ROOT / path)


def _env_int(name: str, default: int, fallback_name: str | None = None) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        raw = os.getenv(fallback_name) if fallback_name else None
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return float(raw.strip())


def _env_str(name: str, default: str) -> str:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip()


def _env_optional_str(name: str) -> str | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped or None


def _env_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS")
    if raw is None:
        raw = "http://localhost:8000,http://127.0.0.1:8000,https://lukhachyaros.github.io"
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


@dataclass
class Settings:
    """Runtime configuration populated from environment variables."""

    tft_set: int = field(default_factory=lambda: _env_int("TFT_SET", 19))
    tft_patch: str = field(default_factory=lambda: _env_str("TFT_PATCH", ""))
    cache_ttl_seconds: int = field(
        default_factory=lambda: _env_int("CACHE_TTL_SECONDS", 1800, fallback_name="COMPS_TTL_SECONDS")
    )
    static_ttl_seconds: int = field(
        default_factory=lambda: _env_int("STATIC_TTL_SECONDS", 21600, fallback_name="SET_TTL_SECONDS")
    )
    pbe_ttl_seconds: int = field(default_factory=lambda: _env_int("PBE_TTL_SECONDS", 3600))
    auto_sync_interval_sec: int = field(default_factory=lambda: _env_int("AUTO_SYNC_INTERVAL_SEC", 900))
    player_cache_ttl_seconds: int = field(default_factory=lambda: _env_int("PLAYER_CACHE_TTL_SECONDS", 300))
    live_match_cache_ttl_seconds: int = field(default_factory=lambda: _env_int("LIVE_MATCH_CACHE_TTL_SECONDS", 25))
    riot_api_key: str | None = field(default_factory=lambda: _env_optional_str("RIOT_API_KEY"))
    gemini_api_key: str | None = field(default_factory=lambda: _env_optional_str("GEMINI_API_KEY"))
    source_timeout_seconds: float = field(default_factory=lambda: _env_float("SOURCE_TIMEOUT_SECONDS", 15.0))
    rate_limit_seconds: float = field(default_factory=lambda: _env_float("RATE_LIMIT_SECONDS", 1.0))
    user_agent: str = field(default_factory=lambda: _env_str("USER_AGENT", "TFT-Live-Guide/2.0"))
    cors_origins: list[str] = field(default_factory=_env_cors_origins)
    refresh_token: str | None = field(default_factory=lambda: _env_optional_str("REFRESH_TOKEN"))
    log_level: str = field(default_factory=lambda: _env_str("LOG_LEVEL", "INFO").upper())
    snapshot_dir: Path = field(default_factory=lambda: _resolve_path(_env_str("SNAPSHOT_DIR", "data/snapshots")))
    web_dir: Path = field(default_factory=lambda: _resolve_path(_env_str("WEB_DIR", "web")))
    data_dir: Path = field(default_factory=lambda: _resolve_path(_env_str("DATA_DIR", "data")))
    comps_file: Path = field(default_factory=lambda: _resolve_path(_env_str("COMPS_FILE", "data/comps.json")))
    port: int = field(default_factory=lambda: _env_int("PORT", 8000))

    @classmethod
    def from_env(cls) -> Settings:
        """Create a fresh Settings snapshot from current environment variables."""
        return cls()


settings = Settings()


def get_settings() -> Settings:
    """Return a freshly evaluated Settings instance from environment variables."""
    return Settings.from_env()
