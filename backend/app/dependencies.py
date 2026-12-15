from typing import Annotated

from fastapi import Depends
from starlette.requests import HTTPConnection

from app.config import Settings
from app.errors import ServiceUnavailableError
from app.services.cache import CacheStore
from app.services.download_manager import DownloadManager
from app.services.health import ReadinessProbes
from app.services.spotify import SpotifyService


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


SettingsDep = Annotated[Settings, Depends(get_settings)]
ReadinessProbesDep = Annotated[ReadinessProbes, Depends(get_readiness_probes)]
SpotifyServiceDep = Annotated[SpotifyService, Depends(get_spotify_service)]
CacheStoreDep = Annotated[CacheStore | None, Depends(get_cache_store)]
DownloadManagerDep = Annotated[DownloadManager, Depends(get_download_manager)]
