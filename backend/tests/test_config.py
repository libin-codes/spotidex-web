from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings


def _make_settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def test_settings_provides_conservative_free_tier_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in (
        "CLIENT_ID",
        "CLIENT_SECRET",
        "APP_ENV",
        "LOG_LEVEL",
        "LOG_FORMAT",
        "MAX_GLOBAL_CONCURRENT_TRACKS",
        "MAX_PER_JOB_CONCURRENT_TRACKS",
        "MAX_ACTIVE_JOBS",
        "MAX_ACTIVE_JOBS_PER_IP",
        "MAX_TRACKS_PER_JOB",
        "MAX_COLLECTION_BROWSE_TRACKS",
        "MAX_TEMP_DISK_MB",
        "MIN_FREE_DISK_MB",
        "ARTIFACT_TTL_SECONDS",
        "JOB_TOMBSTONE_TTL_SECONDS",
        "ABANDONMENT_GRACE_SECONDS",
        "AUDIO_BITRATE",
        "TRUSTED_PROXY_HOPS",
        "RATE_LIMIT_WINDOW_SECONDS",
        "RATE_LIMIT_SEARCH_PER_WINDOW",
        "RATE_LIMIT_METADATA_PER_WINDOW",
        "RATE_LIMIT_DOWNLOAD_PER_WINDOW",
        "RATE_LIMIT_SEARCH_WINDOW_SECONDS",
        "RATE_LIMIT_METADATA_WINDOW_SECONDS",
        "RATE_LIMIT_DOWNLOAD_WINDOW_SECONDS",
        "RATE_LIMIT_MAX_ENTRIES",
        "CORS_ORIGINS",
        "CACHE_DB_PATH",
        "YTDLP_PROXY",
        "YTDLP_COOKIES_FILE",
        "YTDLP_PO_TOKEN",
        "YTDLP_EXTRACTOR_ARGS",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = _make_settings()

    assert settings.client_id == ""
    assert settings.client_secret.get_secret_value() == ""
    assert settings.has_spotify_credentials is False
    assert settings.max_global_concurrent_tracks == 4
    assert settings.max_per_job_concurrent_tracks == 2
    assert settings.max_active_jobs == 10
    assert settings.max_active_jobs_per_ip == 2
    assert settings.max_tracks_per_job == 50
    assert settings.max_collection_browse_tracks == 500
    assert settings.max_temp_disk_mb == 1024
    assert settings.min_free_disk_mb == 128
    assert settings.artifact_ttl_seconds == 300
    assert settings.job_tombstone_ttl_seconds == 300
    assert settings.abandonment_grace_seconds == 120
    assert settings.audio_bitrate == "192"
    assert settings.trusted_proxy_hops == 0
    assert settings.rate_limit_window_seconds == 60
    assert settings.rate_limit_search_per_window == 30
    assert settings.rate_limit_metadata_per_window == 60
    assert settings.rate_limit_download_per_window == 10
    assert settings.rate_limit_search_window_seconds is None
    assert settings.rate_limit_metadata_window_seconds is None
    assert settings.rate_limit_download_window_seconds is None
    assert settings.rate_limit_max_entries == 10000
    assert settings.rate_limit_budget_for("search") == (30, 60.0)
    assert settings.rate_limit_budget_for("metadata") == (60, 60.0)
    assert settings.rate_limit_budget_for("download") == (10, 60.0)
    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.log_format == "auto"
    assert settings.resolved_log_format == "text"
    assert settings.ytdlp_proxy is None
    assert settings.ytdlp_cookies_file is None
    assert settings.ytdlp_po_token is None
    assert settings.ytdlp_extractor_args is None
    assert settings.cache_db_path.name == "cache.sqlite3"
    assert "http://localhost:5173" in settings.cors_origins


def test_settings_loads_from_environment_variables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache_path = tmp_path / "data" / "spotidex.db"
    cookies_path = tmp_path / "cookies.txt"
    monkeypatch.setenv("CLIENT_ID", "my-client-id")
    monkeypatch.setenv("CLIENT_SECRET", "my-super-secret")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_LEVEL", "warning")
    monkeypatch.setenv("LOG_FORMAT", "auto")
    monkeypatch.setenv("MAX_GLOBAL_CONCURRENT_TRACKS", "8")
    monkeypatch.setenv("MAX_PER_JOB_CONCURRENT_TRACKS", "4")
    monkeypatch.setenv("MAX_ACTIVE_JOBS", "20")
    monkeypatch.setenv("MAX_ACTIVE_JOBS_PER_IP", "3")
    monkeypatch.setenv("AUDIO_BITRATE", "192k")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "90")
    monkeypatch.setenv("RATE_LIMIT_SEARCH_PER_WINDOW", "25")
    monkeypatch.setenv("RATE_LIMIT_METADATA_PER_WINDOW", "80")
    monkeypatch.setenv("RATE_LIMIT_DOWNLOAD_PER_WINDOW", "6")
    monkeypatch.setenv("RATE_LIMIT_DOWNLOAD_WINDOW_SECONDS", "180")
    monkeypatch.setenv("RATE_LIMIT_MAX_ENTRIES", "5000")
    monkeypatch.setenv(
        "CORS_ORIGINS",
        "https://spotidex.vercel.app/, https://music.example.com",
    )
    monkeypatch.setenv("CACHE_DB_PATH", str(cache_path))
    monkeypatch.setenv("YTDLP_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.setenv("YTDLP_COOKIES_FILE", str(cookies_path))
    monkeypatch.setenv("YTDLP_PO_TOKEN", "web+token123")
    monkeypatch.setenv("YTDLP_EXTRACTOR_ARGS", "youtube:player_client=web")

    settings = _make_settings()

    assert settings.client_id == "my-client-id"
    assert settings.client_secret.get_secret_value() == "my-super-secret"
    assert "my-super-secret" not in repr(settings)
    assert settings.has_spotify_credentials is True
    assert settings.resolved_log_format == "json"
    assert settings.log_level == "WARNING"
    assert settings.max_global_concurrent_tracks == 8
    assert settings.max_per_job_concurrent_tracks == 4
    assert settings.audio_bitrate == "192"
    assert settings.trusted_proxy_hops == 1
    assert settings.rate_limit_budget_for("search") == (25, 90.0)
    assert settings.rate_limit_budget_for("metadata") == (80, 90.0)
    assert settings.rate_limit_budget_for("download") == (6, 180.0)
    assert settings.rate_limit_max_entries == 5000
    assert settings.cors_origins == [
        "https://spotidex.vercel.app",
        "https://music.example.com",
    ]
    assert settings.cache_db_path == cache_path
    assert settings.ytdlp_proxy == "socks5://127.0.0.1:1080"
    assert settings.ytdlp_cookies_file == cookies_path
    assert settings.ytdlp_po_token == "web+token123"
    assert settings.ytdlp_extractor_args == "youtube:player_client=web"


def test_settings_accepts_json_cors_origins_and_empty_optional_env_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com/"]')
    monkeypatch.setenv("YTDLP_PROXY", "")
    monkeypatch.setenv("YTDLP_COOKIES_FILE", "   ")
    monkeypatch.setenv("YTDLP_PO_TOKEN", "")
    monkeypatch.setenv("TEMP_DIR", "")

    settings = _make_settings()

    assert settings.cors_origins == ["https://app.example.com"]
    assert settings.ytdlp_proxy is None
    assert settings.ytdlp_cookies_file is None
    assert settings.ytdlp_po_token is None
    assert settings.temp_dir is None


def test_settings_accepts_vbr_audio_bitrate() -> None:
    settings = _make_settings(audio_bitrate="v2")
    assert settings.audio_bitrate == "V2"


def test_settings_defaults_cors_origins_empty_in_production_and_localhost_in_non_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)

    prod = _make_settings(app_env="production")
    assert prod.cors_origins == []

    dev = _make_settings(app_env="development")
    assert dev.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]

    test_env = _make_settings(app_env="test")
    assert test_env.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]

    explicit_empty_dev = _make_settings(app_env="development", cors_origins=[])
    assert explicit_empty_dev.cors_origins == []

    explicit_prod = _make_settings(
        app_env="production",
        cors_origins=["https://spotidex.vercel.app"],
    )
    assert explicit_prod.cors_origins == ["https://spotidex.vercel.app"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_global_concurrent_tracks": 0},
        {"max_per_job_concurrent_tracks": 5, "max_global_concurrent_tracks": 4},
        {"max_active_jobs_per_ip": 11, "max_active_jobs": 10},
        {"max_tracks_per_job": 0},
        {"max_collection_browse_tracks": 0},
        {"max_temp_disk_mb": 10},
        {"min_free_disk_mb": 0},
        {"artifact_ttl_seconds": 0},
        {"abandonment_grace_seconds": 0},
        {"trusted_proxy_hops": -1},
        {"spotify_timeout_seconds": 0},
        {"audio_bitrate": "999"},
        {"audio_bitrate": "banana"},
        {"ytdlp_proxy": "ftp://invalid.example.com"},
        {"cors_origins": ["not-a-url"]},
        {"cors_origins": ["https://*.example.com"]},
        {"cors_origins": ["https://app.example.com/path"]},
        {"cors_origins": ["https://app.example.com?foo=bar"]},
        {"cors_origins": ["https://user:pass@app.example.com"]},
        {"app_env": "production", "cors_origins": ["*"]},
        {"app_env": "production", "cors_origins": ["https://app.example.com", "*"]},
        {"rate_limit_window_seconds": 0},
        {"rate_limit_search_per_window": 0},
        {"rate_limit_metadata_per_window": 0},
        {"rate_limit_download_per_window": 0},
        {"rate_limit_search_window_seconds": 0},
        {"rate_limit_max_entries": 50},
    ],
)
def test_settings_rejects_invalid_configuration_values(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        _make_settings(**overrides)
