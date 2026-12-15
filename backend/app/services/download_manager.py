import asyncio
import os
import re
import zipfile
from pathlib import Path

from fastapi import HTTPException

from app.services.downloader import download_track, MAX_CONCURRENT, MAX_RETRIES
from app.services.job_store import JobStore
from app.services.cleanup import CleanupManager
from app.models import (
    DownloadJob,
    DownloadJobType,
    DownloadStatus,
    TrackDownloadStatus,
    TrackModel,
)

ARCHIVE_FILENAME = "_archive.zip"


class DownloadManager:
    _instance: "DownloadManager | None" = None
    _job_store: JobStore
    _cleanup: CleanupManager

    def __new__(cls) -> "DownloadManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._job_store = JobStore()
            cls._instance._cleanup = CleanupManager()
        return cls._instance

    def create_job(self, name: str, type: DownloadJobType, tracks: list[TrackModel]) -> str:
        job_id = self._job_store.create(name, type, tracks)
        job_dir = self._cleanup.create_dir()
        self._cleanup.register(job_id, job_dir)
        return job_id

    def get_job(self, job_id: str) -> DownloadJob | None:
        return self._job_store.get(job_id)

    def get_job_dir(self, job_id: str) -> str | None:
        return self._cleanup.get_dir(job_id)

    def get_queue(self, job_id: str) -> asyncio.Queue[dict[str, object] | None] | None:
        return self._job_store.get_queue(job_id)

    def start_download(self, job_id: str, tracks: list[TrackModel]) -> asyncio.Task[None]:
        return asyncio.create_task(self._run_download(job_id, tracks))

    def cancel_cleanup_timer(self, job_id: str) -> None:
        self._cleanup.cancel_cleanup(job_id)

    def remove_job_dir(self, job_id: str) -> None:
        self._cleanup.remove_dir(job_id)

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
            raise HTTPException(status_code=404, detail="Job not found")

        if job.status != DownloadStatus.COMPLETED:
            raise HTTPException(status_code=409, detail="Download not completed")

        job_dir = self._cleanup.get_dir(job_id)
        if job_dir is None:
            raise HTTPException(status_code=410, detail="Download expired")

        dir_path = Path(job_dir)
        if job.type == DownloadJobType.TRACK:
            mp3_files = sorted(dir_path.glob("*.mp3"))
            if not mp3_files:
                raise HTTPException(status_code=410, detail="Download expired")
            file_path = mp3_files[0]
            media_type = "audio/mpeg"
            filename = job.filename or file_path.name
        else:
            zip_path = dir_path / ARCHIVE_FILENAME
            if not zip_path.is_file():
                raise HTTPException(status_code=410, detail="Download expired")
            file_path = zip_path
            media_type = "application/zip"
            filename = job.filename or self._build_zip_name(job.name)

        expires_at = self._cleanup.schedule_cleanup(job_id)
        self._job_store.set_expires_at(job_id, expires_at)

        return job, file_path, media_type, filename

    async def _run_download(self, job_id: str, tracks: list[TrackModel]) -> None:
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

                    attempt_done = False
                    last_reported = -1.0

                    def dispatch_progress(pct: float) -> None:
                        if not attempt_done:
                            self._job_store.update_progress(
                                job_id, i, TrackDownloadStatus.DOWNLOADING, pct
                            )

                    def on_progress(pct: float) -> None:
                        nonlocal last_reported
                        if (
                            pct >= 97.0
                            or last_reported < 0
                            or (pct - last_reported) >= 1.0
                        ):
                            last_reported = pct
                            loop.call_soon_threadsafe(dispatch_progress, pct)

                    try:
                        await asyncio.to_thread(
                            download_track, track, job_dir, on_progress
                        )
                        attempt_done = True
                        self._job_store.mark_track_completed(job_id, i)
                        return
                    except Exception as e:
                        attempt_done = True
                        last_error = str(e)
                        self._job_store.update_progress(
                            job_id, i, TrackDownloadStatus.DOWNLOADING, 0.0, last_error
                        )

                self._job_store.mark_track_failed(job_id, i, last_error)

        await asyncio.gather(
            *[download_one(i, t) for i, t in enumerate(tracks)]
        )

        job = self._job_store.get(job_id)
        assert job is not None

        if job.completed == 0 or job.failed == job.total:
            self._job_store.set_status(job_id, DownloadStatus.FAILED)
            self._job_store.close_queue(job_id)
            self._cleanup.remove_dir(job_id)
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
                ready_path, ready_name = await asyncio.to_thread(
                    self._build_zip_file, job_id
                )

            expires_at = self._cleanup.schedule_cleanup(job_id)
            self._job_store.set_file_info(
                job_id,
                filename=ready_name,
                file_size=ready_path.stat().st_size,
                expires_at=expires_at,
            )
            self._job_store.set_status(job_id, DownloadStatus.COMPLETED)
        except Exception:
            self._job_store.set_status(job_id, DownloadStatus.FAILED)
            self._cleanup.remove_dir(job_id)
        finally:
            self._job_store.close_queue(job_id)