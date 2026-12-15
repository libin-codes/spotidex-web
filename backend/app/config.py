import json
import re
import tempfile
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.security import normalize_origin

_ALLOWED_CBR_BITRATES = frozenset({"96", "128", "160", "192", "256", "320"})
_VBR_BITRATE_RE = re.compile(r"^[vV]([0-9])$")
_ALLOWED_PROXY_SCHEMES = frozenset({"http", "https", "socks4", "socks5", "socks5h"})
_DEFAULT_DEV_CORS_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


def _default_cache_db_path() -> Path:
    return Path(tempfile.gettempdir()) / "spotidex-cache" / "cache.sqlite3"


class Settings(BaseSettings):
    """Typed runtime configuration with conservative free-tier-safe defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Environment & logging
    app_env: Literal["development", "production", "test"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["auto", "json", "text"] = "auto"

    # Spotify API credentials (optional at boot so /ready can report degraded)
    client_id: str = ""
    client_secret: SecretStr = Field(default=SecretStr(""))

    # Concurrency & job caps (conservative free-tier-safe defaults)
    max_global_concurrent_tracks: int = Field(default=4, ge=1, le=64)
    max_per_job_concurrent_tracks: int = Field(default=2, ge=1, le=32)
    max_active_jobs: int = Field(default=10, ge=1, le=500)
    max_active_jobs_per_ip: int = Field(default=2, ge=1, le=100)
    max_tracks_per_job: int = Field(default=50, ge=1, le=500)
    max_collection_browse_tracks: int = Field(default=500, ge=1, le=5000)

    # Timeouts & media caps
    spotify_timeout_seconds: float = Field(default=10.0, gt=0.0, le=120.0)
    cover_art_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)
    cover_art_max_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    ytdlp_socket_timeout_seconds: float = Field(default=15.0, gt=0.0, le=300.0)
    track_download_timeout_seconds: float = Field(default=180.0, gt=0.0, le=1800.0)
    max_raw_audio_filesize_mb: int = Field(default=50, ge=1, le=500)
    ws_heartbeat_interval_seconds: float = Field(default=25.0, gt=0.0, le=300.0)

    # Lifecycle TTLs
    artifact_ttl_seconds: int = Field(default=300, ge=1, le=86400)
    job_tombstone_ttl_seconds: int = Field(default=300, ge=1, le=86400)
    abandonment_grace_seconds: int = Field(default=120, ge=1, le=3600)

    # Persistent SQLite metadata & Source Match cache
    cache_db_path: Path = Field(default_factory=_default_cache_db_path)
    cache_track_ttl_seconds: int = Field(default=86400, ge=1)
    cache_collection_ttl_seconds: int = Field(default=3600, ge=1)
    cache_search_ttl_seconds: int = Field(default=300, ge=1)
    cache_source_match_ttl_seconds: int = Field(default=604800, ge=1)
    cache_max_rows: int = Field(default=50000, ge=100)

    # Ephemeral Artifact storage & disk safety floor
    temp_dir: Path | None = None
    max_temp_disk_mb: int = Field(default=1024, ge=32, le=102400)
    min_free_disk_mb: int = Field(default=128, ge=16, le=102400)

    # Audio encoding quality (CBR kbps e.g. "192" or VBR e.g. "V2")
    audio_bitrate: str = "192"

    # Public abuse protection & proxy settings
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    trusted_proxy_hops: int = Field(default=0, ge=0, le=10)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_search_per_window: int = Field(default=30, ge=1, le=10000)
    rate_limit_metadata_per_window: int = Field(default=60, ge=1, le=10000)
    rate_limit_download_per_window: int = Field(default=10, ge=1, le=1000)
    rate_limit_search_window_seconds: int | None = Field(default=None, ge=1, le=3600)
    rate_limit_metadata_window_seconds: int | None = Field(default=None, ge=1, le=3600)
    rate_limit_download_window_seconds: int | None = Field(default=None, ge=1, le=3600)
    rate_limit_max_entries: int = Field(default=10000, ge=100, le=500000)

    # Optional yt-dlp anti-bot hooks
    ytdlp_proxy: str | None = None
    ytdlp_cookies_file: Path | None = None
    ytdlp_po_token: str | None = None
    ytdlp_extractor_args: str | None = None

    @field_validator("app_env", "log_format", mode="before")
    @classmethod
    def _normalize_lower(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_upper(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator(
        "temp_dir",
        "rate_limit_search_window_seconds",
        "rate_limit_metadata_window_seconds",
        "rate_limit_download_window_seconds",
        "ytdlp_proxy",
        "ytdlp_cookies_file",
        "ytdlp_po_token",
        "ytdlp_extractor_args",
        mode="before",
    )
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("audio_bitrate", mode="before")
    @classmethod
    def _validate_audio_bitrate(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("AUDIO_BITRATE must be a string (e.g. '192' or 'V2')")
        cleaned = value.strip()
        if cleaned.lower().endswith("k"):
            cleaned = cleaned[:-1]
        if cleaned in _ALLOWED_CBR_BITRATES:
            return cleaned
        match = _VBR_BITRATE_RE.match(cleaned)
        if match is not None:
            return f"V{match.group(1)}"
        raise ValueError(
            "AUDIO_BITRATE must be one of 96, 128, 160, 192, 256, 320 (optional 'k' suffix) "
            "or a VBR quality 'V0'-'V9'"
        )

    @field_validator("ytdlp_proxy")
    @classmethod
    def _validate_ytdlp_proxy(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlparse(value.strip())
        if parsed.scheme.lower() not in _ALLOWED_PROXY_SCHEMES or not parsed.netloc:
            raise ValueError(
                "YTDLP_PROXY must be a valid http, https, socks4, socks5, or socks5h URL"
            )
        return value.strip()

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list of strings")
                raw_items = parsed
            else:
                raw_items = [part.strip() for part in stripped.split(",") if part.strip()]
        elif isinstance(value, (list, tuple)):
            raw_items = list(value)
        else:
            raise ValueError("CORS_ORIGINS must be a list or comma-separated string of origins")

        normalized: list[str] = []
        for item in raw_items:
            if not isinstance(item, str):
                raise ValueError("Each CORS origin must be a string")
            origin = item.strip().rstrip("/")
            if not origin:
                continue
            if origin == "*":
                normalized.append("*")
                continue
            canonical = normalize_origin(origin)
            if canonical is None:
                raise ValueError(f"Invalid CORS origin: {origin!r}")
            normalized.append(canonical)
        return normalized

    @model_validator(mode="after")
    def _validate_cross_field_bounds(self) -> Settings:
        if "cors_origins" not in self.model_fields_set and self.app_env != "production":
            self.cors_origins = list(_DEFAULT_DEV_CORS_ORIGINS)
        if self.max_per_job_concurrent_tracks > self.max_global_concurrent_tracks:
            raise ValueError(
                "MAX_PER_JOB_CONCURRENT_TRACKS cannot exceed MAX_GLOBAL_CONCURRENT_TRACKS"
            )
        if self.max_active_jobs_per_ip > self.max_active_jobs:
            raise ValueError("MAX_ACTIVE_JOBS_PER_IP cannot exceed MAX_ACTIVE_JOBS")
        if self.app_env == "production" and "*" in self.cors_origins:
            raise ValueError("Wildcard '*' CORS_ORIGINS is forbidden when APP_ENV=production")
        return self

    @property
    def has_spotify_credentials(self) -> bool:
        return bool(self.client_id.strip() and self.client_secret.get_secret_value().strip())

    @property
    def resolved_temp_dir(self) -> Path:
        return self.temp_dir if self.temp_dir is not None else Path(tempfile.gettempdir())

    @property
    def resolved_log_format(self) -> Literal["json", "text"]:
        if self.log_format == "auto":
            return "json" if self.app_env == "production" else "text"
        return self.log_format

    def rate_limit_budget_for(
        self,
        bucket: Literal["search", "metadata", "download"],
    ) -> tuple[int, float]:
        if bucket == "search":
            window = (
                self.rate_limit_search_window_seconds
                if self.rate_limit_search_window_seconds is not None
                else self.rate_limit_window_seconds
            )
            return self.rate_limit_search_per_window, float(window)
        if bucket == "metadata":
            window = (
                self.rate_limit_metadata_window_seconds
                if self.rate_limit_metadata_window_seconds is not None
                else self.rate_limit_window_seconds
            )
            return self.rate_limit_metadata_per_window, float(window)
        window = (
            self.rate_limit_download_window_seconds
            if self.rate_limit_download_window_seconds is not None
            else self.rate_limit_window_seconds
        )
        return self.rate_limit_download_per_window, float(window)
