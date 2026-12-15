import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import Depends
from starlette.requests import HTTPConnection

from app.config import Settings
from app.errors import RateLimitExceededError, ServiceUnavailableError
from app.security import extract_client_ip
from app.services.cache import CacheStore
from app.services.download_manager import DownloadManager
from app.services.health import ReadinessProbes
from app.services.rate_limiter import RateLimiter
from app.services.spotify import SpotifyService

logger = logging.getLogger(__name__)

RateLimitBucket = Literal["search", "metadata", "download"]


def get_settings(conn: HTTPConnection) -> Settings:
    settings: Settings | None = getattr(conn.app.state, "settings", None)
    if settings is None:
        raise ServiceUnavailableError("Application is not initialized", code="app_not_initialized")
    return settings


def get_readiness_probes(conn: HTTPConnection) -> ReadinessProbes:
    probes: ReadinessProbes | None = getattr(conn.app.state, "readiness_probes", None)
    if probes is None:
        return ReadinessProbes()
    return probes


def get_spotify_service(conn: HTTPConnection) -> SpotifyService:
    service: SpotifyService | None = getattr(conn.app.state, "spotify_service", None)
    if service is None:
        raise ServiceUnavailableError(
            "Spotify credentials are not configured",
            code="spotify_not_configured",
        )
    return service


def get_cache_store(conn: HTTPConnection) -> CacheStore | None:
    return getattr(conn.app.state, "cache_store", None)


def get_download_manager(conn: HTTPConnection) -> DownloadManager:
    manager: DownloadManager | None = getattr(conn.app.state, "download_manager", None)
    if manager is None:
        raise ServiceUnavailableError("Download service is not initialized")
    return manager


def get_rate_limiter(conn: HTTPConnection) -> RateLimiter:
    limiter: RateLimiter | None = getattr(conn.app.state, "rate_limiter", None)
    if limiter is None:
        raise ServiceUnavailableError(
            "Rate limiter is not initialized",
            code="app_not_initialized",
        )
    return limiter


SettingsDep = Annotated[Settings, Depends(get_settings)]
ReadinessProbesDep = Annotated[ReadinessProbes, Depends(get_readiness_probes)]
SpotifyServiceDep = Annotated[SpotifyService, Depends(get_spotify_service)]
CacheStoreDep = Annotated[CacheStore | None, Depends(get_cache_store)]
DownloadManagerDep = Annotated[DownloadManager, Depends(get_download_manager)]
RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


def get_client_ip(conn: HTTPConnection, settings: SettingsDep) -> str:
    return extract_client_ip(conn, trusted_proxy_hops=settings.trusted_proxy_hops)


ClientIPDep = Annotated[str, Depends(get_client_ip)]


def require_rate_limit(bucket: RateLimitBucket) -> Callable[..., Awaitable[None]]:
    """Dependency enforcing a per-IP sliding-window rate limit for a specific endpoint bucket."""

    async def _enforce(
        client_ip: ClientIPDep,
        settings: SettingsDep,
        limiter: RateLimiterDep,
    ) -> None:
        limit, window_seconds = settings.rate_limit_budget_for(bucket)
        decision = await limiter.check(
            bucket,
            client_ip,
            limit=limit,
            window_seconds=window_seconds,
        )
        if not decision.allowed:
            logger.warning(
                "Rate limit exceeded for bucket=%s client_ip=%s (limit=%d/%ss, retry_after=%s)",
                bucket,
                client_ip,
                limit,
                int(window_seconds),
                decision.retry_after,
            )
            raise RateLimitExceededError(
                "Too many requests; please retry shortly",
                retry_after=decision.retry_after if decision.retry_after is not None else 1,
            )

    return _enforce
