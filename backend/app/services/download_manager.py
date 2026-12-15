import asyncio
import logging
import os
import re
import threading
import zipfile
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path

from app.errors import ArtifactExpiredError, ConflictError, NotFoundError
from app.logging import log_context
from app.models import (
    DownloadJob,
    DownloadJobType,
    DownloadStatus,
    TrackDownloadStatus,
    TrackModel,
)
from app.services.cleanup import CleanupManager
from app.services.downloader import MAX_CONCURRENT, MAX_RETRIES, download_track
from app.services.event_broker import EventBroker, EventSubscription, InMemoryEventBroker
from app.services.job_store import InMemoryJobRepository, JobRepository

logger = logging.getLogger(__name__)

ARCHIVE_FILENAME = "_archive.zip"
DEFAULT_TOMBSTONE_TTL_SECONDS = 300.0


class DownloadManager:
    def __init__(
        self,
        *,
        job_repository: JobRepository | None = None,
        event_broker: EventBroker | None = None,
        cleanup: CleanupManager | None = None,
        tombstone_ttl_seconds: float = DEFAULT_TOMBSTONE_TTL_SECONDS,
    ) -> None:
        self._job_repo: JobRepository = (
            job_repository if job_repository is not None else InMemoryJobRepository()
        )
        self._event_broker: EventBroker = (
            event_broker if event_broker is not None else InMemoryEventBroker()
        )
        self._cleanup = cleanup if cleanup is not None else CleanupManager()
        self._tombstone_ttl_seconds = tombstone_ttl_seconds
        self._job_tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._eviction_timers: dict[str, asyncio.Task[None]] = {}

    @property
    def job_repository(self) -> JobRepository:
        return self._job_repo

    @property
    def event_broker(self) -> EventBroker:
        return self._event_broker

    @property
    def cleanup_manager(self) -> CleanupManager:
        return self._cleanup

    def create_job(self, name: str, type: DownloadJobType, tracks: list[TrackModel]) -> str:
        job = self._job_repo.create(name, type, tracks)
        job_id = job.job_id
        self._cancel_events[job_id] = threading.Event()
        job_dir = self._cleanup.create_dir()
        self._cleanup.register(job_id, job_dir)
        with log_context(job_id=job_id):
            logger.info(
                "Created Download Job (%s) with %d Track(s)",
                type.value,
                len(tracks),
            )
        return job_id

    def get_job(self, job_id: str) -> DownloadJob | None:
        return self._job_repo.get(job_id)

    def get_job_dir(self, job_id: str) -> str | None:
        return self._cleanup.get_dir(job_id)

    def subscribe_job(self, job_id: str) -> AbstractAsyncContextManager[EventSubscription]:
        return self._event_broker.subscribe(job_id)

    def subscriber_count(self, job_id: str) -> int:
        return self._event_broker.subscriber_count(job_id)

    def start_download(self, job_id: str, tracks: list[TrackModel]) -> asyncio.Task[None]:
        task = asyncio.create_task(self._run_download(job_id, tracks))
        self._job_tasks[job_id] = task
        task.add_done_callback(lambda _t, jid=job_id: self._job_tasks.pop(jid, None))
        return task

    def cancel_job(self, job_id: str) -> DownloadJob:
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

        with log_context(job_id=job_id):
            logger.info("Download Job cancelled by request")

        self._publish(cancelled_job)
        self._event_broker.close_job(job_id)

        task = self._job_tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()

        self._cleanup.remove_dir(job_id)
        self._enter_tombstone(job_id)
        return cancelled_job

    def cancel_cleanup_timer(self, job_id: str) -> None:
        self._cleanup.cancel_cleanup(job_id)

    def remove_job_dir(self, job_id: str) -> None:
        self._cleanup.remove_dir(job_id)
        job = self._job_repo.get(job_id)
        if job is not None and job.status == DownloadStatus.COMPLETED:
            self._enter_tombstone(job_id)

    async def shutdown(self) -> None:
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
        self._event_broker.close_all()
        await self._cleanup.shutdown()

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
        try:
            await asyncio.sleep(self._tombstone_ttl_seconds)
            self._job_repo.evict(job_id)
            self._event_broker.close_job(job_id)
            self._eviction_timers.pop(job_id, None)
        except asyncio.CancelledError:
            pass

    def _build_zip_name(self, name: str) -> str:
        safe_name = re.sub(r"[^\w\- ]", "", name)
        safe_name = re.sub(r"\s+", " ", safe_name).strip() or "spotidex-download"
        return f"{safe_name}.zip"

    def _build_zip_file(self, job_id: str) -> tuple[Path, str]:
        job_dir = self._cleanup.get_dir(job_id)
        if job_dir is None:
            raise FileNotFoundError("Download Job working directory not found")

        job = self._job_repo.get(job_id)
        if job is None:
            raise FileNotFoundError("Download Job not found")

        zip_name = self._build_zip_name(job.name)
        mp3_files = sorted(Path(job_dir).glob("*.mp3"))
        if not mp3_files:
            raise FileNotFoundError("No MP3 files available to package")

        zip_path = Path(job_dir) / ARCHIVE_FILENAME
        tmp_path = Path(job_dir) / f"{ARCHIVE_FILENAME}.tmp"
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_STORED) as zf:
            for f in mp3_files:
                zf.write(f, f.name)
        os.replace(tmp_path, zip_path)

        return zip_path, zip_name

    def prepare_file_serve(self, job_id: str) -> tuple[DownloadJob, Path, str, str]:
        job = self._job_repo.get(job_id)
        if job is None:
            raise NotFoundError("Download Job not found")

        if job.status != DownloadStatus.COMPLETED:
            raise ConflictError("Download Job not completed")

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

        expires_at = self._cleanup.schedule_cleanup(
            job_id,
            on_expired=self._handle_artifact_expired,
        )
        updated = self._job_repo.set_expires_at(job_id, expires_at)

        return updated if updated is not None else job, file_path, media_type, filename

    async def _run_download(self, job_id: str, tracks: list[TrackModel]) -> None:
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

            semaphore = asyncio.Semaphore(MAX_CONCURRENT)

            async def download_one(i: int, track: TrackModel) -> None:
                async with semaphore:
                    if cancel_event is not None and cancel_event.is_set():
                        return

                    last_error: str | None = None
                    for _attempt in range(MAX_RETRIES):
                        if cancel_event is not None and cancel_event.is_set():
                            return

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
                            await asyncio.to_thread(download_track, track, job_dir, on_progress)
                            attempt_state["done"] = True
                            if cancel_event is not None and cancel_event.is_set():
                                return
                            self._publish(self._job_repo.mark_track_completed(job_id, i))
                            return
                        except asyncio.CancelledError:
                            attempt_state["done"] = True
                            raise
                        except Exception as e:
                            attempt_state["done"] = True
                            if cancel_event is not None and cancel_event.is_set():
                                return
                            last_error = str(e)
                            self._publish(
                                self._job_repo.update_track_progress(
                                    job_id, i, TrackDownloadStatus.DOWNLOADING, 0.0, last_error
                                )
                            )

                    if cancel_event is not None and cancel_event.is_set():
                        return
                    self._publish(self._job_repo.mark_track_failed(job_id, i, last_error))

            try:
                await asyncio.gather(*[download_one(i, t) for i, t in enumerate(tracks)])
            except asyncio.CancelledError:
                if cancel_event is not None and cancel_event.is_set():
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
                    ready_path, ready_name = await asyncio.to_thread(self._build_zip_file, job_id)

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
                logger.info("Download Job completed: %s", ready_name)
            except asyncio.CancelledError:
                if cancel_event is not None and cancel_event.is_set():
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
