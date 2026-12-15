import logging
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.api.download import router as download_router
from app.api.health import router as health_router
from app.api.spotify import router as spotify_router
from app.config import Settings
from app.errors import register_exception_handlers
from app.logging import configure_logging
from app.middleware import DynamicCORSMiddleware, RequestContextMiddleware
from app.services.artifact_store import ArtifactStore
from app.services.cache import CacheStore, SQLiteCacheStore
from app.services.download_manager import DownloadManager
from app.services.downloader import TrackDownloader
from app.services.event_broker import EventBroker, InMemoryEventBroker
from app.services.health import DiskUsageProbe, ReadinessProbes
from app.services.job_store import InMemoryJobRepository, JobRepository
from app.services.rate_limiter import InMemorySlidingWindowRateLimiter, RateLimiter
from app.services.source_matcher import SourceMatcher
from app.services.spotify import SpotifyService

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    readiness_probes: ReadinessProbes | None = None,
    disk_probe: DiskUsageProbe | None = None,
    spotify_service: SpotifyService | None = None,
    spotify_transport: httpx.AsyncBaseTransport | None = None,
    cover_art_transport: httpx.AsyncBaseTransport | None = None,
    source_matcher: SourceMatcher | None = None,
    track_downloader: TrackDownloader | None = None,
    cache_store: CacheStore | None = None,
    clock: Callable[[], float] | None = None,
    job_repository: JobRepository | None = None,
    event_broker: EventBroker | None = None,
    download_manager: DownloadManager | None = None,
    rate_limiter: RateLimiter | None = None,
) -> FastAPI:
    """Construct the Spotidex FastAPI application with zero import-time IO or singletons."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved_settings = settings if settings is not None else Settings()
        app.state.settings = resolved_settings
        resolved_readiness_probes = (
            readiness_probes if readiness_probes is not None else ReadinessProbes()
        )
        app.state.readiness_probes = resolved_readiness_probes

        configure_logging(resolved_settings)

        resolved_cache_store: CacheStore | None
        owns_cache_store = False
        if cache_store is not None:
            resolved_cache_store = cache_store
        else:
            try:
                resolved_cache_store = SQLiteCacheStore(
                    db_path=resolved_settings.cache_db_path,
                    max_rows=resolved_settings.cache_max_rows,
                    clock=clock if clock is not None else time.time,
                )
                owns_cache_store = True
            except OSError, sqlite3.Error:
                resolved_cache_store = None
                logger.warning(
                    "SQLite cache init failed at %s; continuing without metadata cache",
                    resolved_settings.cache_db_path,
                )

        artifact_store = ArtifactStore(
            temp_dir=resolved_settings.resolved_temp_dir,
            artifact_ttl_seconds=resolved_settings.artifact_ttl_seconds,
            clock=clock,
        )
        try:
            removed_orphans = artifact_store.sweep_orphans()
            if removed_orphans:
                logger.info("Removed %d orphaned temp director(ies) on startup", removed_orphans)
        except OSError:
            logger.warning(
                "Temp storage directory could not be scanned at %s",
                resolved_settings.resolved_temp_dir,
            )

        resolved_job_repo = (
            job_repository
            if job_repository is not None
            else InMemoryJobRepository(
                max_jobs=max(resolved_settings.max_active_jobs * 10, 100),
                max_tombstones=max(resolved_settings.max_active_jobs * 20, 200),
                clock=clock if clock is not None else time.monotonic,
            )
        )
        resolved_event_broker = event_broker if event_broker is not None else InMemoryEventBroker()
        resolved_disk_probe = DiskUsageProbe(
            temp_used_bytes=(
                disk_probe.temp_used_bytes
                if disk_probe is not None and disk_probe.temp_used_bytes is not None
                else artifact_store.total_used_bytes
            ),
            disk_free_bytes=(
                disk_probe.disk_free_bytes
                if disk_probe is not None and disk_probe.disk_free_bytes is not None
                else resolved_readiness_probes.disk_free_bytes
            ),
        )
        resolved_download_manager = (
            download_manager
            if download_manager is not None
            else DownloadManager(
                job_repository=resolved_job_repo,
                event_broker=resolved_event_broker,
                artifact_store=artifact_store,
                tombstone_ttl_seconds=resolved_settings.job_tombstone_ttl_seconds,
                track_downloader=track_downloader,
                source_matcher=source_matcher,
                cache_store=resolved_cache_store,
                settings=resolved_settings,
                cover_art_transport=cover_art_transport,
                disk_probe=resolved_disk_probe,
                clock=clock,
            )
        )

        resolved_spotify: SpotifyService | None
        owns_spotify = False
        if spotify_service is not None:
            resolved_spotify = spotify_service
        elif resolved_settings.has_spotify_credentials:
            resolved_spotify = SpotifyService(
                resolved_settings.client_id,
                resolved_settings.client_secret.get_secret_value(),
                cache=resolved_cache_store,
                transport=spotify_transport,
                timeout_seconds=resolved_settings.spotify_timeout_seconds,
                max_collection_browse_tracks=resolved_settings.max_collection_browse_tracks,
                track_ttl_seconds=resolved_settings.cache_track_ttl_seconds,
                collection_ttl_seconds=resolved_settings.cache_collection_ttl_seconds,
                search_ttl_seconds=resolved_settings.cache_search_ttl_seconds,
                clock=clock,
            )
            owns_spotify = True
        else:
            resolved_spotify = None
            logger.warning(
                "Spotify credentials are not configured; /ready will report degraded until set"
            )

        resolved_download_manager.start()

        resolved_rate_limiter: RateLimiter = (
            rate_limiter
            if rate_limiter is not None
            else InMemorySlidingWindowRateLimiter(
                max_entries=resolved_settings.rate_limit_max_entries,
                clock=clock if clock is not None else time.monotonic,
            )
        )

        app.state.cache_store = resolved_cache_store
        app.state.artifact_store = resolved_download_manager.artifact_store
        app.state.job_repository = resolved_download_manager.job_repository
        app.state.event_broker = resolved_download_manager.event_broker
        app.state.source_matcher = resolved_download_manager.source_matcher
        app.state.download_manager = resolved_download_manager
        app.state.spotify_service = resolved_spotify
        app.state.rate_limiter = resolved_rate_limiter
        logger.info("Spotidex backend started (env=%s)", resolved_settings.app_env)

        try:
            yield
        finally:
            logger.info("Spotidex backend shutting down")
            await resolved_download_manager.shutdown()
            if owns_spotify and resolved_spotify is not None:
                await resolved_spotify.close()
            if owns_cache_store and resolved_cache_store is not None:
                await resolved_cache_store.close()
            app.state.spotify_service = None
            app.state.cache_store = None
            app.state.download_manager = None
            app.state.source_matcher = None
            app.state.event_broker = None
            app.state.job_repository = None
            app.state.artifact_store = None
            app.state.rate_limiter = None

    application = FastAPI(
        title="Spotidex API",
        version="1.0",
        lifespan=lifespan,
    )
    register_exception_handlers(application)
    application.add_middleware(DynamicCORSMiddleware)
    application.add_middleware(RequestContextMiddleware)

    application.include_router(health_router)
    application.include_router(spotify_router)
    application.include_router(download_router)
    return application


app = create_app()
