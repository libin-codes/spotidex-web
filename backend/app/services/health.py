import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings


def _default_ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def default_disk_free_bytes(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(path).free


@dataclass(frozen=True, slots=True)
class ReadinessProbes:
    """Injectable external-boundary probes for readiness checks."""

    ffmpeg_available: Callable[[], bool] = _default_ffmpeg_available
    disk_free_bytes: Callable[[Path], int] = default_disk_free_bytes


@dataclass(frozen=True, slots=True)
class DiskUsageProbe:
    """Injectable probe seam for temp-disk budget and free-space circuit breaker."""

    temp_used_bytes: Callable[[], int] | None = None
    disk_free_bytes: Callable[[Path], int] | None = None


@dataclass(frozen=True, slots=True)
class ReadinessReport:
    ready: bool
    checks: dict[str, dict[str, Any]]
    failed_checks: tuple[str, ...]


def _check_ffmpeg(probes: ReadinessProbes) -> dict[str, Any]:
    if probes.ffmpeg_available():
        return {"ok": True}
    return {"ok": False, "detail": "ffmpeg binary not found in PATH"}


def _check_temp_storage(settings: Settings, probes: ReadinessProbes) -> dict[str, Any]:
    temp_dir = settings.resolved_temp_dir
    try:
        temp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=temp_dir, prefix=".spotidex_probe_", delete=True):
            pass
        free_bytes = probes.disk_free_bytes(temp_dir)
    except OSError:
        return {"ok": False, "detail": "Temp storage directory is not writable"}

    free_mb = max(0, free_bytes // (1024 * 1024))
    if free_mb < settings.min_free_disk_mb:
        return {
            "ok": False,
            "free_mb": free_mb,
            "min_free_mb": settings.min_free_disk_mb,
            "detail": (
                f"Insufficient free disk space ({free_mb} MiB available, "
                f"{settings.min_free_disk_mb} MiB required)"
            ),
        }
    return {"ok": True, "free_mb": free_mb}


def _check_cache_path(settings: Settings) -> dict[str, Any]:
    cache_path = settings.cache_db_path
    try:
        if cache_path.is_dir():
            return {"ok": False, "detail": "Cache path points to a directory"}
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=cache_path.parent,
            prefix=".spotidex_cache_probe_",
            delete=True,
        ):
            pass
        if cache_path.exists():
            with cache_path.open("ab"):
                pass
    except OSError:
        return {"ok": False, "detail": "Cache path is not writable"}
    return {"ok": True}


def _check_spotify_credentials(settings: Settings) -> dict[str, Any]:
    if settings.has_spotify_credentials:
        return {"ok": True}
    return {"ok": False, "detail": "Spotify credentials are not configured"}


def evaluate_readiness(settings: Settings, probes: ReadinessProbes) -> ReadinessReport:
    """Evaluate all runtime readiness dependencies without leaking raw exceptions."""
    checks: dict[str, dict[str, Any]] = {
        "ffmpeg": _check_ffmpeg(probes),
        "temp_storage": _check_temp_storage(settings, probes),
        "cache_path": _check_cache_path(settings),
        "spotify_credentials": _check_spotify_credentials(settings),
    }
    failed = tuple(name for name, result in checks.items() if not result.get("ok", False))
    return ReadinessReport(ready=len(failed) == 0, checks=checks, failed_checks=failed)
