import asyncio
import logging
import os
import re
import zipfile
from collections.abc import Callable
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
from app.services.job_store import JobStore

logger = logging.getLogger(__name__)

ARCHIVE_FILENAME = "_archive.zip"


class DownloadManager:
    def __init__(
        self,
        *,
        job_store: JobStore | None = None,
        cleanup: CleanupManager | None = None,
    ) -> None:
        self._job_store = job_store if job_store is not None else JobStore()
        self._cleanup = cleanup if cleanup is not None else CleanupManager()
        self._active_tasks: set[asyncio.Task[None]] = set()

    def create_job(self, name: str, type: DownloadJobType, tracks: list[TrackModel]) -> str:
        job_id = self._job_store.create(name, type, tracks)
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
        return self._job_store.get(job_id)

    def get_job_dir(self, job_id: str) -> str | None:
        return self._cleanup.get_dir(job_id)

    def get_queue(self, job_id: str) -> asyncio.Queue[dict[str, object] | None] | None:
        return self._job_store.get_queue(job_id)

    def start_download(self, job_id: str, tracks: list[TrackModel]) -> asyncio.Task[None]:
        task = asyncio.create_task(self._run_download(job_id, tracks))
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)
        return task

    def cancel_cleanup_timer(self, job_id: str) -> None:
        self._cleanup.cancel_cleanup(job_id)

    def remove_job_dir(self, job_id: str) -> None:
        self._cleanup.remove_dir(job_id)

    async def shutdown(self) -> None:
        tasks = list(self._active_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._active_tasks.clear()
        await self._cleanup.shutdown()

    def _build_zip_name(self, name: str) -> str:
        safe_name = re.sub(r"[^\w\- ]", "", name)
        safe_name = re.sub(r"\s+", " ", safe_name).strip() or "spotidex-download"
        return f"{safe_name}.zip"

    def _build_zip_file(self, job_id: str) -> tuple[Path, str]:
        job_dir = self._cleanup.get_dir(job_id)
        assert job_dir is not None

        job = self._job_store.get(job_id)
        assert job is not None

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
        job = self._job_store.get(job_id)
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

        expires_at = self._cleanup.schedule_cleanup(job_id)
        self._job_store.set_expires_at(job_id, expires_at)

        return job, file_path, media_type, filename

    async def _run_download(self, job_id: str, tracks: list[TrackModel]) -> None:
        with log_context(job_id=job_id):
            job_dir = self._cleanup.get_dir(job_id)
            assert job_dir is not None

            loop = asyncio.get_running_loop()
            self._job_store.set_status(job_id, DownloadStatus.DOWNLOADING)

            semaphore = asyncio.Semaphore(MAX_CONCURRENT)

            async def download_one(i: int, track: TrackModel) -> None:
                async with semaphore:
                    last_error: str | None = None
                    for _attempt in range(MAX_RETRIES):
                        self._job_store.update_progress(
                            job_id, i, TrackDownloadStatus.DOWNLOADING, 0.0
                        )

                        attempt_state = {"done": False}
                        last_reported = -1.0

                        def dispatch_progress(
                            pct: float,
                            state: dict[str, bool] = attempt_state,
                        ) -> None:
                            if not state["done"]:
                                self._job_store.update_progress(
                                    job_id, i, TrackDownloadStatus.DOWNLOADING, pct
                                )

                        def on_progress(
                            pct: float,
                            dispatch: Callable[[float], None] = dispatch_progress,
                        ) -> None:
                            nonlocal last_reported
                            if pct >= 97.0 or last_reported < 0 or (pct - last_reported) >= 1.0:
                                last_reported = pct
                                loop.call_soon_threadsafe(dispatch, pct)

                        try:
                            await asyncio.to_thread(download_track, track, job_dir, on_progress)
                            attempt_state["done"] = True
                            self._job_store.mark_track_completed(job_id, i)
                            return
                        except asyncio.CancelledError:
                            attempt_state["done"] = True
                            raise
                        except Exception as e:
                            attempt_state["done"] = True
                            last_error = str(e)
                            self._job_store.update_progress(
                                job_id, i, TrackDownloadStatus.DOWNLOADING, 0.0, last_error
                            )

                    self._job_store.mark_track_failed(job_id, i, last_error)

            try:
                await asyncio.gather(*[download_one(i, t) for i, t in enumerate(tracks)])
            except asyncio.CancelledError:
                logger.info("Download Job cancelled during shutdown")
                self._job_store.close_queue(job_id)
                self._cleanup.remove_dir(job_id)
                raise

            job = self._job_store.get(job_id)
            assert job is not None

            if job.completed == 0 or job.failed == job.total:
                self._job_store.set_status(job_id, DownloadStatus.FAILED)
                self._job_store.close_queue(job_id)
                self._cleanup.remove_dir(job_id)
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
                    self._job_store.set_status(job_id, DownloadStatus.PACKAGING)
                    ready_path, ready_name = await asyncio.to_thread(self._build_zip_file, job_id)

                expires_at = self._cleanup.schedule_cleanup(job_id)
                self._job_store.set_file_info(
                    job_id,
                    filename=ready_name,
                    file_size=ready_path.stat().st_size,
                    expires_at=expires_at,
                )
                self._job_store.set_status(job_id, DownloadStatus.COMPLETED)
                logger.info("Download Job completed: %s", ready_name)
            except Exception:
                logger.exception("Download Job packaging failed")
                self._job_store.set_status(job_id, DownloadStatus.FAILED)
                self._cleanup.remove_dir(job_id)
            finally:
                self._job_store.close_queue(job_id)
