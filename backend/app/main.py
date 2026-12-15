import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.download import router as download_router
from app.api.health import router as health_router
from app.api.spotify import router as spotify_router
from app.config import Settings
from app.errors import register_exception_handlers
from app.logging import configure_logging
from app.middleware import DynamicCORSMiddleware, RequestContextMiddleware
from app.services.cleanup import CleanupManager
from app.services.download_manager import DownloadManager
from app.services.event_broker import EventBroker, InMemoryEventBroker
from app.services.health import ReadinessProbes
from app.services.job_store import InMemoryJobRepository, JobRepository
from app.services.spotify import SpotifyService

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    readiness_probes: ReadinessProbes | None = None,
    spotify_service: SpotifyService | None = None,
    job_repository: JobRepository | None = None,
    event_broker: EventBroker | None = None,
    download_manager: DownloadManager | None = None,
) -> FastAPI:
    """Construct the Spotidex FastAPI application with zero import-time IO or singletons."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved_settings = settings if settings is not None else Settings()
        app.state.settings = resolved_settings
        app.state.readiness_probes = (
            readiness_probes if readiness_probes is not None else ReadinessProbes()
        )

        configure_logging(resolved_settings)

        # Ensure cache parent directory exists for ephemeral-disk compatibility
        try:
            resolved_settings.cache_db_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            logger.warning(
                "Cache directory could not be initialized at %s",
                resolved_settings.cache_db_path.parent,
            )

        cleanup_manager = CleanupManager(
            temp_dir=resolved_settings.resolved_temp_dir,
            artifact_ttl_seconds=resolved_settings.artifact_ttl_seconds,
        )
        try:
            removed_orphans = cleanup_manager.cleanup_orphans()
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
            )
        )
        resolved_event_broker = event_broker if event_broker is not None else InMemoryEventBroker()
        resolved_download_manager = (
            download_manager
            if download_manager is not None
            else DownloadManager(
                job_repository=resolved_job_repo,
                event_broker=resolved_event_broker,
                cleanup=cleanup_manager,
                tombstone_ttl_seconds=resolved_settings.job_tombstone_ttl_seconds,
            )
        )

        resolved_spotify: SpotifyService | None
        if spotify_service is not None:
            resolved_spotify = spotify_service
        elif resolved_settings.has_spotify_credentials:
            resolved_spotify = SpotifyService(
                resolved_settings.client_id,
                resolved_settings.client_secret.get_secret_value(),
            )
        else:
            resolved_spotify = None
            logger.warning(
                "Spotify credentials are not configured; /ready will report degraded until set"
            )

        app.state.cleanup_manager = resolved_download_manager.cleanup_manager
        app.state.job_repository = resolved_download_manager.job_repository
        app.state.event_broker = resolved_download_manager.event_broker
        app.state.download_manager = resolved_download_manager
        app.state.spotify_service = resolved_spotify
        logger.info("Spotidex backend started (env=%s)", resolved_settings.app_env)

        try:
            yield
        finally:
            logger.info("Spotidex backend shutting down")
            await resolved_download_manager.shutdown()
            app.state.spotify_service = None
            app.state.download_manager = None
            app.state.event_broker = None
            app.state.job_repository = None
            app.state.cleanup_manager = None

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
