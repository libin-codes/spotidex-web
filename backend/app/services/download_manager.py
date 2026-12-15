import asyncio
import logging
import os
import random
import re
import shutil
import threading
import time
import zipfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.config import Settings
from app.errors import (
    ArtifactExpiredError,
    ConflictError,
    NotFoundError,
    RateLimitExceededError,
    ServiceUnavailableError,
)
from app.logging import log_context
from app.models import (
    DownloadJob,
    DownloadJobType,
    DownloadStatus,
    TrackDownloadStatus,
    TrackModel,
)
from app.services.cache import CacheStore
from app.services.cleanup import CleanupManager
from app.services.downloader import (
    MAX_RETRIES,
    PermanentAudioDownloadError,
    TrackDownloader,
    build_track_stem,
    classify_download_error,
    download_track,
)
from app.services.event_broker import EventBroker, EventSubscription, InMemoryEventBroker
from app.services.health import DiskUsageProbe, default_disk_free_bytes
from app.services.job_store import InMemoryJobRepository, JobRepository
from app.services.source_matcher import DEFAULT_SOURCE_MATCH_TTL_SECONDS, SourceMatcher
from app.services.worker_pool import (
    DEFAULT_MAX_GLOBAL_CONCURRENT_TRACKS,
    DEFAULT_MAX_PER_JOB_CONCURRENT_TRACKS,
    TrackWorkerPool,
)

logger = logging.getLogger(__name__)

ARCHIVE_FILENAME = "_archive.zip"
DEFAULT_TOMBSTONE_TTL_SECONDS = 300.0
DEFAULT_RETRY_BASE_DELAY_SECONDS = 1.0
DEFAULT_RETRY_MAX_DELAY_SECONDS = 10.0
DEFAULT_MAX_ACTIVE_JOBS = 10
DEFAULT_MAX_ACTIVE_JOBS_PER_IP = 2
DEFAULT_MAX_TEMP_DISK_MB = 1024
DEFAULT_MIN_FREE_DISK_MB = 128
DEFAULT_CAPACITY_RETRY_AFTER_SECONDS = 5
DEFAULT_DISK_RETRY_AFTER_SECONDS = 30
_BYTES_PER_MIB = 1024 * 1024
DEFAULT_ABANDONMENT_GRACE_SECONDS = 120.0
DEFAULT_ABANDONMENT_CHECK_INTERVAL_SECONDS = 5.0
_INJECTED_CLOCK_CHECK_INTERVAL_SECONDS = 0.02

_DEFAULT_DOWNLOAD_TRACK = download_track


@dataclass(frozen=True, slots=True)
class PreparedArtifact:
    job: DownloadJob
    file_path: Path
    media_type: str
    filename: str
    stat_result: os.stat_result


def _resolve_unique_zip_filename(stem: str, used_names: set[str]) -> str:
    """Assign deterministic case-insensitive unique MP3 filenames inside a Collection ZIP."""
    candidate = f"{stem}.mp3"
    if candidate.casefold() not in used_names:
        used_names.add(candidate.casefold())
        return candidate
    suffix = 2
    while True:
        candidate = f"{stem} ({suffix}).mp3"
        if candidate.casefold() not in used_names:
            used_names.add(candidate.casefold())
            return candidate
        suffix += 1


class DownloadManager:
    def __init__(
        self,
        *,
        job_repository: JobRepository | None = None,
        event_broker: EventBroker | None = None,
        cleanup: CleanupManager | None = None,
        tombstone_ttl_seconds: float = DEFAULT_TOMBSTONE_TTL_SECONDS,
        track_downloader: TrackDownloader | None = None,
        source_matcher: SourceMatcher | None = None,
        cache_store: CacheStore | None = None,
        settings: Settings | None = None,
        cover_art_transport: httpx.AsyncBaseTransport | None = None,
        max_retries: int = MAX_RETRIES,
        retry_base_delay_seconds: float = DEFAULT_RETRY_BASE_DELAY_SECONDS,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter_fn: Callable[[], float] = random.random,
        max_active_jobs: int | None = None,
        max_active_jobs_per_ip: int | None = None,
        max_temp_disk_mb: int | None = None,
        min_free_disk_mb: int | None = None,
        disk_probe: DiskUsageProbe | None = None,
        max_global_concurrent_tracks: int | None = None,
        max_per_job_concurrent_tracks: int | None = None,
        worker_pool: TrackWorkerPool | None = None,
        abandonment_grace_seconds: float | None = None,
        abandonment_check_interval_seconds: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_retries < 1:
            raise ValueError("max_retries must be at least 1")
        resolved_max_active_jobs = (
            max_active_jobs
            if max_active_jobs is not None
            else (settings.max_active_jobs if settings is not None else DEFAULT_MAX_ACTIVE_JOBS)
        )
        if resolved_max_active_jobs < 1:
            raise ValueError("max_active_jobs must be at least 1")
        self._max_active_jobs = resolved_max_active_jobs

        resolved_max_active_jobs_per_ip = (
            max_active_jobs_per_ip
            if max_active_jobs_per_ip is not None
            else (
                settings.max_active_jobs_per_ip
                if settings is not None
                else DEFAULT_MAX_ACTIVE_JOBS_PER_IP
            )
        )
        if resolved_max_active_jobs_per_ip < 1:
            raise ValueError("max_active_jobs_per_ip must be at least 1")
        self._max_active_jobs_per_ip = resolved_max_active_jobs_per_ip

        resolved_max_temp_disk_mb = (
            max_temp_disk_mb
            if max_temp_disk_mb is not None
            else (settings.max_temp_disk_mb if settings is not None else DEFAULT_MAX_TEMP_DISK_MB)
        )
        if resolved_max_temp_disk_mb < 1:
            raise ValueError("max_temp_disk_mb must be at least 1")
        self._max_temp_disk_bytes = resolved_max_temp_disk_mb * _BYTES_PER_MIB

        resolved_min_free_disk_mb = (
            min_free_disk_mb
            if min_free_disk_mb is not None
            else (settings.min_free_disk_mb if settings is not None else DEFAULT_MIN_FREE_DISK_MB)
        )
        if resolved_min_free_disk_mb < 1:
            raise ValueError("min_free_disk_mb must be at least 1")
        self._min_free_disk_bytes = resolved_min_free_disk_mb * _BYTES_PER_MIB

        resolved_grace = (
            float(abandonment_grace_seconds)
            if abandonment_grace_seconds is not None
            else float(
                settings.abandonment_grace_seconds
                if settings is not None
                else DEFAULT_ABANDONMENT_GRACE_SECONDS
            )
        )
        if resolved_grace <= 0:
            raise ValueError("abandonment_grace_seconds must be positive")
        self._abandonment_grace_seconds = resolved_grace

        if abandonment_check_interval_seconds is not None:
            if abandonment_check_interval_seconds <= 0:
                raise ValueError("abandonment_check_interval_seconds must be positive")
            self._abandonment_check_interval_seconds = float(abandonment_check_interval_seconds)
        elif clock is not None:
            self._abandonment_check_interval_seconds = _INJECTED_CLOCK_CHECK_INTERVAL_SECONDS
        else:
            self._abandonment_check_interval_seconds = min(
                DEFAULT_ABANDONMENT_CHECK_INTERVAL_SECONDS,
                max(0.05, self._abandonment_grace_seconds / 4.0),
            )
        self._clock: Callable[[], float] = clock if clock is not None else time.monotonic

        if worker_pool is not None:
            self._worker_pool = worker_pool
        else:
            resolved_max_global = (
                max_global_concurrent_tracks
                if max_global_concurrent_tracks is not None
                else (
                    settings.max_global_concurrent_tracks
                    if settings is not None
                    else DEFAULT_MAX_GLOBAL_CONCURRENT_TRACKS
                )
            )
            resolved_max_per_job = (
                max_per_job_concurrent_tracks
                if max_per_job_concurrent_tracks is not None
                else (
                    settings.max_per_job_concurrent_tracks
                    if settings is not None
                    else DEFAULT_MAX_PER_JOB_CONCURRENT_TRACKS
                )
            )
            self._worker_pool = TrackWorkerPool(
                max_global_concurrent_tracks=resolved_max_global,
                max_per_job_concurrent_tracks=resolved_max_per_job,
            )
        self._job_repo: JobRepository = (
            job_repository if job_repository is not None else InMemoryJobRepository()
        )
        self._event_broker: EventBroker = (
            event_broker if event_broker is not None else InMemoryEventBroker()
        )
        self._cleanup = cleanup if cleanup is not None else CleanupManager()
        self._temp_used_bytes_probe: Callable[[], int] = (
            disk_probe.temp_used_bytes
            if disk_probe is not None and disk_probe.temp_used_bytes is not None
            else self._cleanup.total_temp_bytes
        )
        self._disk_free_bytes_probe: Callable[[Path], int] = (
            disk_probe.disk_free_bytes
            if disk_probe is not None and disk_probe.disk_free_bytes is not None
            else default_disk_free_bytes
        )
        self._tombstone_ttl_seconds = tombstone_ttl_seconds
        self._max_retries = max_retries
        self._retry_base_delay_seconds = retry_base_delay_seconds
        self._sleep_fn = sleep_fn
        self._jitter_fn = jitter_fn

        if track_downloader is not None:
            self._track_downloader = track_downloader
            self._explicit_track_downloader: TrackDownloader | None = track_downloader
            self._owns_track_downloader = False
        else:
            resolved_matcher = (
                source_matcher
                if source_matcher is not None
                else SourceMatcher(
                    cache=cache_store,
                    cache_ttl_seconds=(
                        settings.cache_source_match_ttl_seconds
                        if settings is not None
                        else DEFAULT_SOURCE_MATCH_TTL_SECONDS
                    ),
                )
            )
            self._track_downloader = TrackDownloader(
                source_matcher=resolved_matcher,
                cover_art_transport=cover_art_transport,
                settings=settings,
            )
            self._explicit_track_downloader = None
            self._owns_track_downloader = True

        self._job_tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._eviction_timers: dict[str, asyncio.Task[None]] = {}
        self._last_observed_at: dict[str, float] = {}
        self._active_jobs_by_ip: dict[str, set[str]] = {}
        self._job_owner_ip: dict[str, str] = {}
        self._abandonment_watcher_task: asyncio.Task[None] | None = None
        self._shutting_down = False

    @property
    def job_repository(self) -> JobRepository:
        return self._job_repo

    @property
    def event_broker(self) -> EventBroker:
        return self._event_broker

    @property
    def cleanup_manager(self) -> CleanupManager:
        return self._cleanup

    @property
    def track_downloader(self) -> TrackDownloader:
        return self._track_downloader

    @property
    def source_matcher(self) -> SourceMatcher:
        return self._track_downloader.source_matcher

    @property
    def worker_pool(self) -> TrackWorkerPool:
        return self._worker_pool

    def start(self) -> None:
        if self._shutting_down:
            return
        self._worker_pool.start()
        if self._abandonment_watcher_task is None or self._abandonment_watcher_task.done():
            loop = asyncio.get_running_loop()
            self._abandonment_watcher_task = loop.create_task(
                self._run_abandonment_watcher(),
                name="spotidex-abandonment-watcher",
            )

    def active_background_tasks(self) -> tuple[asyncio.Task[None], ...]:
        """Return a snapshot of all strongly referenced background tasks."""
        tasks: list[asyncio.Task[None]] = [
            *self._worker_pool.worker_tasks,
            *self._job_tasks.values(),
            *self._eviction_timers.values(),
            *self._cleanup.active_timer_tasks(),
        ]
        if self._abandonment_watcher_task is not None:
            tasks.append(self._abandonment_watcher_task)
        return tuple(tasks)

    def active_job_count(self) -> int:
        return self._job_repo.active_job_count()

    def _release_job_owner(self, job_id: str) -> None:
        owner_ip = self._job_owner_ip.pop(job_id, None)
        if owner_ip is None:
            return
        owned = self._active_jobs_by_ip.get(owner_ip)
        if owned is not None:
            owned.discard(job_id)
            if not owned:
                del self._active_jobs_by_ip[owner_ip]

    def active_job_count_for_ip(self, client_ip: str) -> int:
        owned = self._active_jobs_by_ip.get(client_ip)
        if not owned:
            return 0
        stale: list[str] = []
        for job_id in owned:
            job = self._job_repo.get(job_id)
            if job is None or job.is_terminal:
                stale.append(job_id)
        for job_id in stale:
            owned.discard(job_id)
            self._job_owner_ip.pop(job_id, None)
        if not owned:
            self._active_jobs_by_ip.pop(client_ip, None)
            return 0
        return len(owned)

    def check_disk_budget(self) -> None:
        """Circuit breaker refusing new Download Jobs on temp-disk saturation or low headroom."""
        used_bytes = self._temp_used_bytes_probe()
        if used_bytes >= self._max_temp_disk_bytes:
            logger.warning(
                "Temp-disk circuit breaker tripped: active temp usage %d bytes >= budget %d bytes",
                used_bytes,
                self._max_temp_disk_bytes,
            )
            raise ServiceUnavailableError(
                "Temporary storage budget exceeded; please retry shortly",
                code="disk_budget_exceeded",
                retry_after=DEFAULT_DISK_RETRY_AFTER_SECONDS,
            )

        temp_root = self._cleanup.base_dir
        try:
            free_bytes = self._disk_free_bytes_probe(temp_root)
        except OSError as exc:
            logger.warning(
                "Temp-disk circuit breaker tripped: unable to probe free disk space at %s",
                temp_root,
                exc_info=exc,
            )
            raise ServiceUnavailableError(
                "Temporary storage is unavailable; please retry shortly",
                code="disk_budget_exceeded",
                retry_after=DEFAULT_DISK_RETRY_AFTER_SECONDS,
            ) from exc

        if free_bytes < self._min_free_disk_bytes:
            logger.warning(
                "Temp-disk circuit breaker tripped: free space %d bytes < floor %d bytes",
                free_bytes,
                self._min_free_disk_bytes,
            )
            raise ServiceUnavailableError(
                "Insufficient free disk space; please retry shortly",
                code="disk_budget_exceeded",
                retry_after=DEFAULT_DISK_RETRY_AFTER_SECONDS,
            )

    def check_capacity(self, *, client_ip: str | None = None) -> None:
        if self._shutting_down:
            raise ServiceUnavailableError(
                "Server is shutting down; please retry shortly",
                retry_after=DEFAULT_CAPACITY_RETRY_AFTER_SECONDS,
            )
        self.check_disk_budget()
        if self._job_repo.active_job_count() >= self._max_active_jobs:
            raise ServiceUnavailableError(
                "Too many active Download Jobs; please retry shortly",
                retry_after=DEFAULT_CAPACITY_RETRY_AFTER_SECONDS,
            )
        if (
            client_ip is not None
            and self.active_job_count_for_ip(client_ip) >= self._max_active_jobs_per_ip
        ):
            logger.warning(
                "Per-IP active Download Job cap exceeded for client_ip=%s (limit=%d)",
                client_ip,
                self._max_active_jobs_per_ip,
            )
            raise RateLimitExceededError(
                "Too many concurrent active Download Jobs from your IP; "
                "wait for an active Download Job to finish",
                code="active_job_limit_exceeded",
                retry_after=DEFAULT_CAPACITY_RETRY_AFTER_SECONDS,
            )

    def create_job(
        self,
        name: str,
        type: DownloadJobType,
        tracks: list[TrackModel],
        *,
        client_ip: str | None = None,
    ) -> str:
        self.check_capacity(client_ip=client_ip)
        job_dir = self._cleanup.create_dir()
        try:
            job = self._job_repo.create(name, type, tracks)
        except Exception:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
        job_id = job.job_id
        self._cleanup.register(job_id, job_dir)
        self._cancel_events[job_id] = threading.Event()
        self._last_observed_at[job_id] = self._clock()
        if client_ip is not None:
            self._job_owner_ip[job_id] = client_ip
            self._active_jobs_by_ip.setdefault(client_ip, set()).add(job_id)
        with log_context(job_id=job_id):
            logger.info(
                "Created Download Job (%s) with %d Track(s)",
                type.value,
                len(tracks),
            )
        return job_id

    def get_job(self, job_id: str) -> DownloadJob | None:
        return self._job_repo.get(job_id)

    def observe_job(self, job_id: str) -> DownloadJob | None:
        """Read a Download Job snapshot and record HTTP observer activity."""
        self.record_observer_activity(job_id)
        return self._job_repo.get(job_id)

    def record_observer_activity(self, job_id: str) -> None:
        if job_id in self._last_observed_at:
            self._last_observed_at[job_id] = self._clock()

    def get_job_dir(self, job_id: str) -> str | None:
        return self._cleanup.get_dir(job_id)

    @asynccontextmanager
    async def subscribe_job(self, job_id: str) -> AsyncIterator[EventSubscription]:
        self.record_observer_activity(job_id)
        async with self._event_broker.subscribe(job_id) as subscription:
            self.record_observer_activity(job_id)
            try:
                yield subscription
            finally:
                self.record_observer_activity(job_id)

    def subscriber_count(self, job_id: str) -> int:
        return self._event_broker.subscriber_count(job_id)

    def start_download(self, job_id: str, tracks: list[TrackModel]) -> asyncio.Task[None]:
        self.start()
        task = asyncio.create_task(self._run_download(job_id, tracks))
        self._job_tasks[job_id] = task
        task.add_done_callback(lambda _t, jid=job_id: self._job_tasks.pop(jid, None))
        return task

    def cancel_job(self, job_id: str) -> DownloadJob:
        return self._cancel_job_internal(job_id, reason="request")

    def _cancel_job_internal(self, job_id: str, *, reason: str) -> DownloadJob:
        job = self._job_repo.get(job_id)
        if job is None:
            raise NotFoundError("Download Job not found")

        if job.status == DownloadStatus.CANCELLED:
            return job
        if job.is_terminal:
            raise ConflictError("Download Job cannot be cancelled in its current state")

        cancel_event = self._cancel_events.get(job_id)
        if cancel_event is not None:
            cancel_event.set()

        cancelled_job = self._job_repo.set_status(job_id, DownloadStatus.CANCELLED)
        if cancelled_job is None:
            current = self._job_repo.get(job_id)
            if current is None:
                raise NotFoundError("Download Job not found")
            if current.status == DownloadStatus.CANCELLED:
                return current
            raise ConflictError("Download Job cannot be cancelled in its current state")

        self._last_observed_at.pop(job_id, None)
        self._release_job_owner(job_id)

        with log_context(job_id=job_id):
            if reason == "abandoned":
                logger.info(
                    "Download Job automatically cancelled due to inactivity "
                    "(no observers for %.1fs)",
                    self._abandonment_grace_seconds,
                )
            else:
                logger.info("Download Job cancelled by request")

        self._publish(cancelled_job)
        self._event_broker.close_job(job_id)
        self._worker_pool.cancel_job(job_id)

        task = self._job_tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()

        self._cleanup.remove_dir(job_id)
        self._enter_tombstone(job_id)
        return cancelled_job

    def sweep_abandoned_jobs(self) -> list[str]:
        """Auto-cancel in-progress Download Jobs with no active observers past grace window."""
        now = self._clock()
        abandoned_ids: list[str] = []
        for job_id, last_observed in list(self._last_observed_at.items()):
            job = self._job_repo.get(job_id)
            if job is None or job.is_terminal:
                self._last_observed_at.pop(job_id, None)
                continue
            if self._event_broker.subscriber_count(job_id) > 0:
                self._last_observed_at[job_id] = now
                continue
            if (now - last_observed) >= self._abandonment_grace_seconds:
                try:
                    self._cancel_job_internal(job_id, reason="abandoned")
                    abandoned_ids.append(job_id)
                except NotFoundError, ConflictError:
                    self._last_observed_at.pop(job_id, None)
        return abandoned_ids

    async def _run_abandonment_watcher(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._abandonment_check_interval_seconds)
                self.sweep_abandoned_jobs()
        except asyncio.CancelledError:
            pass

    def cancel_cleanup_timer(self, job_id: str) -> None:
        self._cleanup.cancel_cleanup(job_id)

    def remove_job_dir(self, job_id: str) -> None:
        self._cleanup.remove_dir(job_id)
        job = self._job_repo.get(job_id)
        if job is not None and job.status == DownloadStatus.COMPLETED:
            self._enter_tombstone(job_id)

    async def shutdown(self) -> None:
        self._shutting_down = True
        watcher = self._abandonment_watcher_task
        self._abandonment_watcher_task = None
        if watcher is not None:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)

        for cancel_event in list(self._cancel_events.values()):
            cancel_event.set()

        await self._worker_pool.shutdown()

        tasks = list(self._job_tasks.values())
        self._job_tasks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        eviction_timers = list(self._eviction_timers.values())
        self._eviction_timers.clear()
        for timer in eviction_timers:
            timer.cancel()
        if eviction_timers:
            await asyncio.gather(*eviction_timers, return_exceptions=True)

        self._cancel_events.clear()
        self._last_observed_at.clear()
        self._active_jobs_by_ip.clear()
        self._job_owner_ip.clear()
        self._event_broker.close_all()
        if self._owns_track_downloader:
            await self._track_downloader.close()
        await self._cleanup.shutdown()

    def _compute_retry_delay(self, attempt: int) -> float:
        base = min(
            self._retry_base_delay_seconds * (2**attempt),
            DEFAULT_RETRY_MAX_DELAY_SECONDS,
        )
        jitter_ratio = max(0.0, min(1.0, float(self._jitter_fn())))
        return base * (0.5 + 0.5 * jitter_ratio)

    def _publish(self, job: DownloadJob | None) -> None:
        if job is not None:
            self._event_broker.publish(job.job_id, job.model_dump(mode="json"))

    def _handle_artifact_expired(self, job_id: str) -> None:
        with log_context(job_id=job_id):
            logger.info("Artifact expired; transitioning Download Job to tombstone")
        self._enter_tombstone(job_id)

    def _enter_tombstone(self, job_id: str) -> None:
        tombstoned = self._job_repo.tombstone(job_id, self._tombstone_ttl_seconds)
        self._event_broker.close_job(job_id)
        self._cancel_events.pop(job_id, None)
        self._last_observed_at.pop(job_id, None)
        self._release_job_owner(job_id)
        if tombstoned and self._tombstone_ttl_seconds > 0:
            self._schedule_tombstone_eviction(job_id)

    def _schedule_tombstone_eviction(self, job_id: str) -> None:
        existing = self._eviction_timers.pop(job_id, None)
        if existing is not None:
            existing.cancel()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._eviction_timers[job_id] = loop.create_task(self._run_tombstone_eviction(job_id))

    async def _run_tombstone_eviction(self, job_id: str) -> None:
        current_task = asyncio.current_task()
        try:
            await asyncio.sleep(self._tombstone_ttl_seconds)
            if self._eviction_timers.get(job_id) is not current_task:
                return
            self._eviction_timers.pop(job_id, None)
            self._job_repo.evict(job_id)
            self._event_broker.close_job(job_id)
        except asyncio.CancelledError:
            pass

    def _build_zip_name(self, name: str) -> str:
        safe_name = re.sub(r"[^\w\- ]", "", name)
        safe_name = re.sub(r"\s+", " ", safe_name).strip() or "spotidex-download"
        return f"{safe_name}.zip"

    def _build_zip_file(
        self,
        job_id: str,
        tracks: list[TrackModel],
        completed_track_paths: dict[int, Path],
    ) -> tuple[Path, str]:
        job_dir = self._cleanup.get_dir(job_id)
        if job_dir is None:
            raise FileNotFoundError("Download Job working directory not found")

        job = self._job_repo.get(job_id)
        if job is None:
            raise FileNotFoundError("Download Job not found")

        zip_name = self._build_zip_name(job.name)
        entries: list[tuple[Path, str]] = []
        used_names: set[str] = set()
        for idx, track in enumerate(tracks):
            mp3_path = completed_track_paths.get(idx)
            if mp3_path is None or not mp3_path.is_file():
                continue
            arcname = _resolve_unique_zip_filename(build_track_stem(track), used_names)
            entries.append((mp3_path, arcname))

        if not entries:
            raise FileNotFoundError("No MP3 files available to package")

        job_dir_path = Path(job_dir)
        zip_path = job_dir_path / ARCHIVE_FILENAME
        tmp_path = job_dir_path / f"{ARCHIVE_FILENAME}.tmp"
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_STORED) as zf:
            for mp3_path, arcname in entries:
                zf.write(mp3_path, arcname)
        os.replace(tmp_path, zip_path)

        # Clean up per-track staging directories so completed Collection Jobs keep only the ZIP.
        for staging_dir in job_dir_path.glob(".track_*"):
            if staging_dir.is_dir():
                shutil.rmtree(staging_dir, ignore_errors=True)

        return zip_path, zip_name

    def _resolve_artifact(self, job_id: str) -> PreparedArtifact:
        job = self._job_repo.get(job_id)
        if job is None:
            raise NotFoundError("Download Job not found")

        if job.status != DownloadStatus.COMPLETED:
            raise ConflictError("Download Job not completed")

        if self._cleanup.is_expired(job_id):
            raise ArtifactExpiredError("Artifact expired")

        job_dir = self._cleanup.get_dir(job_id)
        if job_dir is None:
            raise ArtifactExpiredError("Artifact expired")

        dir_path = Path(job_dir)
        if job.type == DownloadJobType.TRACK:
            mp3_files = sorted(dir_path.glob("*.mp3"))
            if not mp3_files:
                raise ArtifactExpiredError("Artifact expired")
            file_path = mp3_files[0]
            media_type = "audio/mpeg"
            filename = job.filename or file_path.name
        else:
            zip_path = dir_path / ARCHIVE_FILENAME
            if not zip_path.is_file():
                raise ArtifactExpiredError("Artifact expired")
            file_path = zip_path
            media_type = "application/zip"
            filename = job.filename or self._build_zip_name(job.name)

        try:
            stat_result = os.stat(file_path)
        except OSError as exc:
            raise ArtifactExpiredError("Artifact expired") from exc

        return PreparedArtifact(
            job=job,
            file_path=file_path,
            media_type=media_type,
            filename=filename,
            stat_result=stat_result,
        )

    def inspect_file_serve(self, job_id: str) -> PreparedArtifact:
        """Strictly read-only Artifact lookup for HEAD checks (never mutates TTL or refcount)."""
        return self._resolve_artifact(job_id)

    def acquire_file_serve(self, job_id: str) -> tuple[PreparedArtifact, Callable[[], None]]:
        """Acquire a transfer-safe Artifact handle and refresh its 5-minute TTL for GET streams."""
        prepared = self._resolve_artifact(job_id)
        if not self._cleanup.begin_transfer(job_id):
            raise ArtifactExpiredError("Artifact expired")

        released = False

        def release() -> None:
            nonlocal released
            if not released:
                released = True
                self._cleanup.end_transfer(job_id)

        try:
            expires_at = self._cleanup.schedule_cleanup(
                job_id,
                on_expired=self._handle_artifact_expired,
            )
            updated = self._job_repo.set_expires_at(job_id, expires_at)
        except Exception:
            release()
            raise

        refreshed = PreparedArtifact(
            job=updated if updated is not None else prepared.job,
            file_path=prepared.file_path,
            media_type=prepared.media_type,
            filename=prepared.filename,
            stat_result=prepared.stat_result,
        )
        return refreshed, release

    async def _run_download(self, job_id: str, tracks: list[TrackModel]) -> None:
        try:
            await self._execute_download(job_id, tracks)
        finally:
            self._release_job_owner(job_id)

    async def _execute_download(self, job_id: str, tracks: list[TrackModel]) -> None:
        with log_context(job_id=job_id):
            cancel_event = self._cancel_events.get(job_id)
            if cancel_event is not None and cancel_event.is_set():
                self._cleanup.remove_dir(job_id)
                return

            job_dir = self._cleanup.get_dir(job_id)
            if job_dir is None:
                return

            loop = asyncio.get_running_loop()
            started = self._job_repo.set_status(job_id, DownloadStatus.DOWNLOADING)
            if started is None:
                return
            self._publish(started)

            is_collection = started.type != DownloadJobType.TRACK
            completed_track_paths: dict[int, Path] = {}

            async def download_one(i: int, track: TrackModel) -> None:
                if cancel_event is not None and cancel_event.is_set():
                    return

                target_dir = str(Path(job_dir) / f".track_{i:04d}") if is_collection else job_dir
                last_error: str | None = None
                for attempt in range(self._max_retries):
                    if cancel_event is not None and cancel_event.is_set():
                        return

                    async def _run_attempt() -> Path | None:
                        if cancel_event is not None and cancel_event.is_set():
                            return None

                        if is_collection:
                            stage_path = Path(target_dir)
                            shutil.rmtree(stage_path, ignore_errors=True)
                            stage_path.mkdir(parents=True, exist_ok=True)

                        self._publish(
                            self._job_repo.update_track_progress(
                                job_id, i, TrackDownloadStatus.DOWNLOADING, 0.0
                            )
                        )

                        attempt_state = {"done": False}
                        last_reported = -1.0

                        def dispatch_progress(
                            pct: float,
                            state: dict[str, bool] = attempt_state,
                        ) -> None:
                            if state["done"]:
                                return
                            if cancel_event is not None and cancel_event.is_set():
                                return
                            self._publish(
                                self._job_repo.update_track_progress(
                                    job_id, i, TrackDownloadStatus.DOWNLOADING, pct
                                )
                            )

                        def on_progress(
                            pct: float,
                            dispatch: Callable[[float], None] = dispatch_progress,
                        ) -> None:
                            nonlocal last_reported
                            if cancel_event is not None and cancel_event.is_set():
                                return
                            if pct >= 97.0 or last_reported < 0 or (pct - last_reported) >= 1.0:
                                last_reported = pct
                                loop.call_soon_threadsafe(dispatch, pct)

                        try:
                            produced: Path | None
                            if self._explicit_track_downloader is not None:
                                produced = await self._explicit_track_downloader.download(
                                    track,
                                    target_dir,
                                    on_progress,
                                    cancel_event=cancel_event,
                                )
                            elif download_track is not _DEFAULT_DOWNLOAD_TRACK:
                                produced = await asyncio.to_thread(
                                    download_track, track, target_dir, on_progress
                                )
                            else:
                                produced = await self._track_downloader.download(
                                    track,
                                    target_dir,
                                    on_progress,
                                    cancel_event=cancel_event,
                                )
                            if isinstance(produced, Path) and produced.is_file():
                                return produced
                            candidates = sorted(Path(target_dir).glob("*.mp3"))
                            if candidates:
                                return candidates[0]
                            raise PermanentAudioDownloadError(
                                "Audio extraction did not produce an MP3 file"
                            )
                        finally:
                            attempt_state["done"] = True

                    try:
                        produced_path = await self._worker_pool.submit(job_id, _run_attempt)
                        if cancel_event is not None and cancel_event.is_set():
                            return
                        if produced_path is not None:
                            completed_track_paths[i] = produced_path
                        self._publish(self._job_repo.mark_track_completed(job_id, i))
                        return
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        if cancel_event is not None and cancel_event.is_set():
                            return

                        classified = classify_download_error(exc)
                        last_error = classified.user_message
                        has_more_attempts = attempt + 1 < self._max_retries

                        if classified.retryable and has_more_attempts:
                            delay = self._compute_retry_delay(attempt)
                            logger.warning(
                                "Track Task attempt %d/%d failed transiently for %s; "
                                "retrying in %.2fs",
                                attempt + 1,
                                self._max_retries,
                                track.spotify_id,
                                delay,
                                exc_info=exc,
                            )
                            self._publish(
                                self._job_repo.update_track_progress(
                                    job_id, i, TrackDownloadStatus.DOWNLOADING, 0.0, None
                                )
                            )
                            await self._sleep_fn(delay)
                            continue

                        logger.error(
                            "Track Task failed for %s (%s): %s",
                            track.spotify_id,
                            "permanent" if not classified.retryable else "retries exhausted",
                            exc,
                            exc_info=exc,
                        )
                        break

                if cancel_event is not None and cancel_event.is_set():
                    return
                self._publish(self._job_repo.mark_track_failed(job_id, i, last_error))

            try:
                await asyncio.gather(*[download_one(i, t) for i, t in enumerate(tracks)])
            except asyncio.CancelledError:
                if self._shutting_down:
                    logger.info("Download Job cancelled during shutdown")
                    self._event_broker.close_job(job_id)
                elif cancel_event is not None and cancel_event.is_set():
                    logger.info("Download Job task stopped after cancellation")
                else:
                    logger.info("Download Job cancelled during shutdown")
                    self._event_broker.close_job(job_id)
                self._cleanup.remove_dir(job_id)
                raise

            if cancel_event is not None and cancel_event.is_set():
                self._cleanup.remove_dir(job_id)
                return

            job = self._job_repo.get(job_id)
            if job is None or job.is_terminal:
                return

            if job.completed == 0 or job.failed == job.total:
                self._publish(self._job_repo.set_status(job_id, DownloadStatus.FAILED))
                self._event_broker.close_job(job_id)
                self._cleanup.remove_dir(job_id)
                self._enter_tombstone(job_id)
                logger.warning("Download Job failed with %d failed Track(s)", job.failed)
                return

            try:
                if job.type == DownloadJobType.TRACK:
                    ready_path = completed_track_paths.get(0)
                    if ready_path is None or not ready_path.is_file():
                        mp3_files = sorted(Path(job_dir).glob("*.mp3"))
                        if not mp3_files:
                            raise FileNotFoundError("Downloaded MP3 file not found")
                        ready_path = mp3_files[0]
                    ready_name = ready_path.name
                else:
                    packaging_job = self._job_repo.set_status(job_id, DownloadStatus.PACKAGING)
                    if packaging_job is None:
                        return
                    self._publish(packaging_job)
                    ready_path, ready_name = await asyncio.to_thread(
                        self._build_zip_file,
                        job_id,
                        tracks,
                        completed_track_paths,
                    )

                if cancel_event is not None and cancel_event.is_set():
                    self._cleanup.remove_dir(job_id)
                    return

                expires_at = self._cleanup.schedule_cleanup(
                    job_id,
                    on_expired=self._handle_artifact_expired,
                )
                self._job_repo.set_file_info(
                    job_id,
                    filename=ready_name,
                    file_size=ready_path.stat().st_size,
                    expires_at=expires_at,
                )
                completed_job = self._job_repo.set_status(job_id, DownloadStatus.COMPLETED)
                self._publish(completed_job)
                self._event_broker.close_job(job_id)
                self._cancel_events.pop(job_id, None)
                self._last_observed_at.pop(job_id, None)
                self._release_job_owner(job_id)
                logger.info("Download Job completed: %s", ready_name)
            except asyncio.CancelledError:
                if self._shutting_down:
                    logger.info("Download Job packaging cancelled during shutdown")
                    self._event_broker.close_job(job_id)
                elif cancel_event is not None and cancel_event.is_set():
                    logger.info("Download Job packaging stopped after cancellation")
                else:
                    logger.info("Download Job packaging cancelled during shutdown")
                    self._event_broker.close_job(job_id)
                self._cleanup.remove_dir(job_id)
                raise
            except Exception:
                logger.exception("Download Job packaging failed")
                self._publish(self._job_repo.set_status(job_id, DownloadStatus.FAILED))
                self._event_broker.close_job(job_id)
                self._cleanup.remove_dir(job_id)
                self._enter_tombstone(job_id)
