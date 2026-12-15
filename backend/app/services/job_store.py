import asyncio
from datetime import datetime, timezone
from uuid import uuid4

from app.models import (
    DownloadJob,
    DownloadJobType,
    DownloadStatus,
    TrackDownloadProgress,
    TrackDownloadStatus,
    TrackModel,
)


class JobStore:
    _jobs: dict[str, DownloadJob]
    _queues: dict[str, asyncio.Queue[dict[str, object] | None]]

    def __init__(self) -> None:
        self._jobs = {}
        self._queues = {}

    def create(self, name: str, type: DownloadJobType, tracks: list[TrackModel]) -> str:
        job_id = str(uuid4())

        job = DownloadJob(
            job_id=job_id,
            name=name,
            type=type,
            total=len(tracks),
            tracks=[
                TrackDownloadProgress(
                    spotify_id=t.spotify_id,
                    name=t.name,
                    artists=t.artists,
                    duration_seconds=t.duration_seconds,
                )
                for t in tracks
            ],
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._jobs[job_id] = job
        self._queues[job_id] = asyncio.Queue()
        return job_id

    def get(self, job_id: str) -> DownloadJob | None:
        return self._jobs.get(job_id)

    def get_queue(self, job_id: str) -> asyncio.Queue[dict[str, object] | None] | None:
        return self._queues.get(job_id)

    def update_progress(
        self,
        job_id: str,
        index: int,
        status: TrackDownloadStatus,
        percent: float,
        error: str | None = None,
    ) -> None:
        job = self._jobs[job_id]
        progress = job.tracks[index]
        progress.status = status
        progress.percent = percent
        progress.error = error
        self._notify(job_id)

    def mark_track_completed(self, job_id: str, index: int) -> None:
        job = self._jobs[job_id]
        progress = job.tracks[index]
        progress.status = TrackDownloadStatus.COMPLETED
        progress.percent = 100.0
        progress.error = None
        job.completed += 1
        self._notify(job_id)

    def mark_track_failed(
        self, job_id: str, index: int, error: str | None = None
    ) -> None:
        job = self._jobs[job_id]
        progress = job.tracks[index]
        progress.status = TrackDownloadStatus.FAILED
        progress.percent = 0.0
        if error is not None:
            progress.error = error
        job.failed += 1
        self._notify(job_id)

    def set_file_info(
        self,
        job_id: str,
        filename: str,
        file_size: int,
        expires_at: str | None = None,
    ) -> None:
        job = self._jobs[job_id]
        job.filename = filename
        job.file_size = file_size
        if expires_at is not None:
            job.expires_at = expires_at

    def set_expires_at(self, job_id: str, expires_at: str) -> None:
        job = self._jobs[job_id]
        job.expires_at = expires_at

    def set_status(self, job_id: str, status: DownloadStatus) -> None:
        self._jobs[job_id].status = status
        self._notify(job_id)

    def increment_completed(self, job_id: str) -> None:
        self._jobs[job_id].completed += 1

    def increment_failed(self, job_id: str) -> None:
        self._jobs[job_id].failed += 1

    def close_queue(self, job_id: str) -> None:
        queue = self._queues.get(job_id)
        if queue is not None:
            queue.put_nowait(None)

    def _calculate_overall(self, job: DownloadJob) -> float:
        if job.status == DownloadStatus.COMPLETED:
            return 100.0
        if job.status == DownloadStatus.PACKAGING:
            return 97.0
        if job.total <= 0:
            return 0.0

        completed_progress = sum(
            100.0 for t in job.tracks if t.status == TrackDownloadStatus.COMPLETED
        )
        downloading_progress = sum(
            t.percent for t in job.tracks if t.status == TrackDownloadStatus.DOWNLOADING
        )
        raw = (completed_progress + downloading_progress) / job.total
        if job.type == DownloadJobType.TRACK:
            return min(99.0, raw)
        return min(95.0, raw * 0.95)

    def _notify(self, job_id: str) -> None:
        queue = self._queues.get(job_id)
        if queue is not None:
            job = self._jobs[job_id]
            job.overall_progress = self._calculate_overall(job)
            queue.put_nowait(job.model_dump(mode="json"))
